import hmac
import math
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from string import ascii_lowercase, digits

from flask import current_app, g, jsonify, request, session


class Problem(Exception):
    def __init__(self, message, status=400):
        self.message = message
        self.status = status


def now():
    return int(time.time())


def setting(name):
    return current_app.config[name]


def data_path(folder):
    return setting("DATA_DIR") / folder


def db():
    if "db" not in g:
        g.db = sqlite3.connect(data_path("campus.sqlite3"), timeout=8, isolation_level=None)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
        g.db.execute("PRAGMA synchronous=FULL")
    return g.db


def close_db(_error=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


@contextmanager
def write():
    connection = db()
    connection.execute("BEGIN IMMEDIATE")
    try:
        device = g.get("device")
        if device and not connection.execute("SELECT 1 FROM user_devices WHERE id=?", (device["id"],)).fetchone():
            raise Problem("该设备会话已注销，请重新登录。", 401)
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def migrate():
    for folder in ("", "images", "maps", "tmp"):
        data_path(folder).mkdir(parents=True, exist_ok=True)
    connection = db()
    connection.execute("PRAGMA journal_mode=WAL")
    with write():
        connection.execute("CREATE TABLE IF NOT EXISTS schema_versions (version TEXT PRIMARY KEY)")
        applied = {row[0] for row in connection.execute("SELECT version FROM schema_versions")}
        migrations = Path(current_app.root_path).parent / "migrations"
        for path in sorted(migrations.glob("*.sql")):
            if path.name in applied:
                continue
            pending = ""
            for line in path.read_text(encoding="utf8").splitlines(keepends=True):
                pending += line
                if sqlite3.complete_statement(pending):
                    connection.execute(pending)
                    pending = ""
            if pending.strip():
                raise RuntimeError(f"Incomplete SQL migration: {path.name}")
            connection.execute("INSERT INTO schema_versions VALUES (?)", (path.name,))


def one(sql, args=()):
    return db().execute(sql, args).fetchone()


def service_enabled():
    return bool(one("SELECT enabled FROM site_service WHERE id=1")["enabled"])


def rows(sql, args=()):
    return db().execute(sql, args).fetchall()


def digest(purpose, value):
    return hmac.digest(setting("SECRET_KEY").encode(), f"{purpose}:{value}".encode(), "sha256").hex()


def csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


def require_csrf():
    supplied = request.headers.get("X-CSRF-Token", "")
    if not session.get("csrf") or not hmac.compare_digest(session["csrf"], supplied):
        raise Problem("页面会话已失效，请刷新后再试。", 403)


def read_device():
    if "device" not in g:
        cookie = request.cookies.get("campus_device", "")
        g.device = None
        if re.fullmatch(r"[a-z0-9]{16}\.[a-zA-Z0-9_-]{43}", cookie):
            device_id, token = cookie.split(".")
            g.device = one(
                "SELECT user_id,id FROM user_devices WHERE id=? AND token_hash=?",
                (device_id, digest("device", token)),
            )
    return g.device


def user():
    device = read_device()
    if device is None:
        raise Problem("请先登录或刷新页面。", 401)
    return device["user_id"]


def new_device(number):
    alphabet = ascii_lowercase + digits
    while True:
        device_id = "".join(secrets.choice(alphabet) for _ in range(16))
        if not any(c.isdigit() for c in device_id) or not any(c.isalpha() for c in device_id):
            continue
        token = secrets.token_urlsafe(32)
        cursor = db().execute(
            "INSERT OR IGNORE INTO user_devices VALUES (?,?,?,?)",
            (device_id, number, digest("device", token), now()),
        )
        if cursor.rowcount:
            return f"{device_id}.{token}"


def account_response(payload, cookie=None):
    response = jsonify(payload)
    if cookie:
        response.set_cookie(
            "campus_device", cookie, httponly=True, secure=setting("SECURE_COOKIE"),
            samesite="Lax", max_age=365 * 86400,
        )
    return response


def new_recovery(number):
    code = secrets.token_hex(16)
    db().execute("UPDATE users SET recovery_hash=? WHERE number=?", (digest("recovery", code), number))
    return "-".join(code[index:index + 8] for index in range(0, len(code), 8))


def new_account(email=None):
    occupied = {row[0] for row in rows("SELECT number FROM users")}
    available = [n for n in range(1000, 10000) if n not in occupied]
    if not available:
        raise Problem("四位用户编号已全部分配。已有账号仍可登录。", 503)
    number = secrets.choice(available)
    db().execute("INSERT INTO users(number,email,created_at,reclaimable_guest) VALUES (?,?,?,?)",
                 (number, email, now(), int(email is None)))
    return number, new_recovery(number)


def payload():
    if request.is_json:
        value = request.get_json()
        if not isinstance(value, dict):
            raise Problem("请求格式不正确。")
        return value
    return request.form


def string(data, key, max_length, required=False):
    value = data.get(key, "")
    if not isinstance(value, str):
        raise Problem(f"字段 {key} 格式不正确。")
    value = value.strip()
    if len(value) > max_length or (required and not value):
        raise Problem(f"字段 {key} 长度不正确，最多 {max_length} 字。")
    return value


def integer(data, key, default=None, minimum=1, maximum=9_007_199_254_740_991):
    value = data.get(key)
    if value is None or value == "":
        return default
    if not re.fullmatch(r"[0-9]{1,16}", str(value)) or not minimum <= int(value) <= maximum:
        raise Problem(f"字段 {key} 无效。")
    return int(value)


def date_value(data, key):
    value = string(data, key, 10)
    if not value:
        return None
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise Problem("日期须使用 YYYY-MM-DD。")


def parse_coordinate(value, lower, upper):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise Problem("地图坐标必须为数字。")
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        raise Problem("地图坐标必须为数字。") from None
    if not math.isfinite(value) or not lower <= value <= upper:
        raise Problem("地图坐标超出范围。")
    return value


def map_coordinates(data):
    longitude = parse_coordinate(data.get("longitude"), -180, 180)
    latitude = parse_coordinate(data.get("latitude"), -90, 90)
    if (longitude is None) != (latitude is None):
        raise Problem("请填写完整的地图坐标。")
    return longitude, latitude


def client_key():
    return digest("client", request.remote_addr or "unknown")[:32]


def rate(bucket, limit, seconds):
    cutoff = now() - seconds
    count = one("SELECT count(*) FROM rate_events WHERE bucket=? AND at>?", (bucket, cutoff))[0]
    if count >= limit:
        raise Problem("操作太频繁，请稍后再试。", 429)
    db().execute("INSERT INTO rate_events VALUES (?,?)", (bucket, now()))


def table(kind):
    if kind not in ("found", "lost"):
        raise Problem("找不到该类启事。", 404)
    return f"{kind}_items"


def queue_delete(filename, folder="images"):
    if filename:
        db().execute("INSERT OR IGNORE INTO file_deletions VALUES (?)", (f"{folder}/{filename}",))


def active_area(area_id, handoff=False):
    if not area_id:
        return None
    area = one("SELECT * FROM campus_areas WHERE id=? AND active=1", (area_id,))
    if area is None or (handoff and not area["handoff"]):
        raise Problem("请选择可用的校园地点。")
    return area


def positive_env(name, default, minimum=1):
    value = int(os.getenv(name, default))
    if value < minimum:
        raise RuntimeError(f"{name} must be >= {minimum}")
    return value
