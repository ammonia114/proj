import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

import click
from flask import current_app

from .core import data_path, db, migrate, now, queue_delete, rows, setting, write
from .items import DAY
from .maps import BUNDLED_MAPS, resource_file

SNAPSHOT_ID = re.compile(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}")
ASSET = re.compile(
    r"(?:images/[0-9a-f]{32}\.webp|maps/(?:[0-9a-f]{32}\.(?:webp|glb)|"
    + "|".join(map(re.escape, BUNDLED_MAPS)) + "))"
)


@contextmanager
def maintenance_lock():
    data_path("").mkdir(parents=True, exist_ok=True)
    with data_path(".maintenance.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def cleanup():
    stamp = now()
    cutoff = stamp - setting("GRACE_DAYS") * DAY
    for kind in ("found", "lost"):
        name = f"{kind}_items"
        while True:
            with write():
                due = rows(
                    f"""SELECT id,image,expires_at FROM {name} WHERE expires_at<=?
                       OR (image IS NOT NULL AND image_expires<=?) LIMIT 250""", (cutoff, stamp),
                )
                for record in due:
                    identifier = record["id"]
                    queue_delete(record["image"])
                    if record["expires_at"] <= cutoff:
                        db().execute("DELETE FROM favorites WHERE kind=? AND item_id=?", (kind, identifier))
                        db().execute(f"DELETE FROM {name} WHERE id=?", (identifier,))
                    else:
                        db().execute(f"UPDATE {name} SET image=NULL,image_expires=NULL WHERE id=?", (identifier,))
            if len(due) < 250:
                break
    with write():
        db().execute("DELETE FROM email_challenges WHERE expires_at<=?", (stamp,))
        db().execute("DELETE FROM admin_sessions WHERE expires_at<=?", (stamp,))
        db().execute("DELETE FROM rate_events WHERE at<=?", (stamp - DAY,))
    failed = 0
    for row in rows("SELECT filename FROM file_deletions"):
        name = row["filename"]
        if not ASSET.fullmatch(name):
            current_app.logger.error("Unexpected cleanup path %r", name)
            continue
        try:
            data_path(name).unlink(missing_ok=True)
        except OSError:
            failed += 1
            continue
        with write():
            db().execute("DELETE FROM file_deletions WHERE filename=?", (name,))
    for folder in ("images", "maps", "tmp"):
        for file in data_path(folder).iterdir():
            if not file.is_file() or file.stat().st_mtime > stamp - DAY:
                continue
            if folder == "images":
                exists = db().execute(
                    "SELECT 1 FROM found_items WHERE image=? UNION ALL SELECT 1 FROM lost_items WHERE image=?",
                    (file.name, file.name),
                ).fetchone()
            elif folder == "maps":
                exists = db().execute("SELECT 1 FROM campus_maps WHERE filename=?", (file.name,)).fetchone()
            else:
                exists = not file.name.endswith(".part")
            if not exists:
                try:
                    file.unlink(missing_ok=True)
                except OSError:
                    failed += 1
    if failed:
        raise click.ClickException(f"{failed} files could not be removed and will be retried")


def file_hash(file):
    with file.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def paths_in(connection):
    return {
        *(f"images/{entry[0]}" for entry in connection.execute(
            "SELECT image FROM found_items WHERE image IS NOT NULL UNION SELECT image FROM lost_items WHERE image IS NOT NULL")),
        *(f"maps/{entry[0]}" for entry in connection.execute("SELECT filename FROM campus_maps")),
    }


def valid_db(file, *, check_assets=False):
    with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise click.ClickException("SQLite integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise click.ClickException("SQLite foreign key check failed")
        if check_assets:
            return paths_in(connection)
    return None


def checked_manifest(snapshot):
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or any(not ASSET.fullmatch(key) or not re.fullmatch("[0-9a-f]{64}", value)
                                            for key, value in manifest.items()):
        raise click.ClickException("Invalid backup manifest")
    return manifest


def rotate(root, newest, preserved):
    required = {newest}
    if preserved:
        required.add(root / preserved)
    snapshots = sorted(
        (path for path in root.iterdir() if path.is_dir() and SNAPSHOT_ID.fullmatch(path.name)),
        key=lambda path: (path in required, path.name), reverse=True,
    )
    blobs = root / "blobs"
    refs = set()
    used = 0
    for path in snapshots:
        assets = set(checked_manifest(path).values())
        overhead = sum(file.stat().st_size for file in path.iterdir() if file.is_file())
        new_total = used + overhead + sum((blobs / key).stat().st_size for key in assets - refs)
        fresh = path.stat().st_mtime >= now() - setting("BACKUP_DAYS") * DAY
        if path in required and new_total > setting("BACKUP_MAX_BYTES"):
            raise click.ClickException("Required snapshots exceed the backup size limit")
        if path in required or fresh and new_total <= setting("BACKUP_MAX_BYTES"):
            refs.update(assets)
            used = new_total
        else:
            shutil.rmtree(path)
    for file in blobs.iterdir():
        if file.name not in refs and file.is_file():
            file.unlink()


def backup(config, preserved=None):
    root = setting("BACKUP_DIR")
    if preserved:
        verify_backup(preserved)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    blobs = root / "blobs"
    blobs.mkdir(mode=0o700, exist_ok=True)
    snapshot_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + secrets.token_hex(4)
    final = root / snapshot_id
    tmp = root / (".stage-" + snapshot_id)
    tmp.mkdir(mode=0o700)
    try:
        database = tmp / "campus.sqlite3"
        with closing(sqlite3.connect(database)) as destination:
            db().backup(destination, pages=100, sleep=0.05)
            destination.execute("PRAGMA journal_mode=DELETE")
            paths = paths_in(destination)
        manifest = {}
        for name in sorted(paths):
            if not ASSET.fullmatch(name):
                raise click.ClickException(f"Unexpected asset name: {name}")
            source = resource_file(Path(name).name) if name.startswith("maps/") else data_path(name)
            if not source.is_file():
                raise click.ClickException(f"Asset missing: {name}")
            key = file_hash(source)
            manifest[name] = key
            target = blobs / key
            if not target.exists():
                upload = blobs / (key + ".part")
                shutil.copyfile(source, upload)
                os.replace(upload, target)
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        if config:
            with (tmp / "config.env").open("xb") as output:
                if os.name != "nt":
                    os.fchmod(output.fileno(), 0o600)
                with config.open("rb") as source:
                    shutil.copyfileobj(source, output)
        valid_db(database)
        os.replace(tmp, final)
        try:
            rotate(root, final, preserved)
        except BaseException:
            shutil.rmtree(final)
            raise
        click.echo(snapshot_id)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)


def verify_backup(identifier):
    if not SNAPSHOT_ID.fullmatch(identifier):
        raise click.ClickException("Invalid snapshot ID")
    root = setting("BACKUP_DIR")
    snapshot = root / identifier
    source_db = snapshot / "campus.sqlite3"
    if not source_db.is_file():
        raise click.ClickException("Snapshot not found")
    manifest = checked_manifest(snapshot)
    if valid_db(source_db, check_assets=True) != set(manifest):
        raise click.ClickException("Backup asset manifest does not match the database")
    for key in set(manifest.values()):
        file = root / "blobs" / key
        if not file.is_file() or file_hash(file) != key:
            raise click.ClickException("Snapshot asset missing or corrupted")
    return source_db, manifest


def restore(identifier):
    source_db, manifest = verify_backup(identifier)
    root = setting("BACKUP_DIR")
    for folder in ("images", "maps", "tmp"):
        data_path(folder).mkdir(exist_ok=True)
    for name, key in manifest.items():
        target = data_path(name)
        if target.is_file() and file_hash(target) == key:
            continue
        temporary = target.with_suffix(target.suffix + ".restore")
        shutil.copyfile(root / "blobs" / key, temporary)
        os.replace(temporary, target)
    replacement = data_path("tmp/campus.sqlite3.restore")
    shutil.copyfile(source_db, replacement)
    for suffix in ("-wal", "-shm"):
        data_path(f"campus.sqlite3{suffix}").unlink(missing_ok=True)
    os.replace(replacement, data_path("campus.sqlite3"))


def register(app):
    @app.cli.command("migrate")
    def migrate_cli():
        with maintenance_lock():
            migrate()
        click.echo("Migrations applied")

    @app.cli.command("cleanup")
    def cleanup_cli():
        with maintenance_lock():
            cleanup()
        click.echo("Cleanup complete")

    @app.cli.command("backup")
    @click.option("--config", type=click.Path(exists=True, dir_okay=False, path_type=Path))
    @click.option("--preserve", help="Also retain this snapshot when rotating backups.")
    def backup_cli(config, preserve):
        with maintenance_lock():
            backup(config, preserve)

    @app.cli.command("restore")
    @click.argument("snapshot")
    @click.option("--offline", is_flag=True, help="Confirm application writers have been stopped.")
    def restore_cli(snapshot, offline):
        if not offline:
            raise click.ClickException("Stop application writers and pass --offline")
        with maintenance_lock():
            restore(snapshot)
            migrate()
            cleanup()
        click.echo(f"Restored {snapshot}")

    @app.cli.command("verify-backup")
    @click.argument("snapshot")
    def verify_backup_cli(snapshot):
        with maintenance_lock():
            verify_backup(snapshot)
        click.echo(f"Verified {snapshot}")
