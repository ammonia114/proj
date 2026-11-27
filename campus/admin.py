import hmac
import secrets

from flask import Blueprint, jsonify, request, session
from werkzeug.security import check_password_hash

from .core import Problem, client_key, csrf, db, digest, integer, now, one, payload, rate, rows, service_enabled, setting, string, table, write
from .items import add_credit, item_row
from .maps import map_record, resource_file, save_area, save_point, upload_map
from .messages import mark_chat_update, normalized

bp = Blueprint("admin", __name__)


def logged_in():
    state = session.get("admin")
    if not configured() or not state or not isinstance(state[1], str):
        return False
    name, token, fingerprint = state
    if name != setting("ADMIN_USER") or not hmac.compare_digest(fingerprint, digest("admin", setting("ADMIN_PASSWORD_HASH"))):
        return False
    return one("SELECT 1 FROM admin_sessions WHERE token_hash=? AND expires_at>?", (digest("admin-session", token), now())) is not None


def configured():
    return bool(setting("ADMIN_USER") and setting("ADMIN_PASSWORD_HASH"))


def revoke_session():
    state = session.pop("admin", None)
    if state and isinstance(state[1], str):
        db().execute("DELETE FROM admin_sessions WHERE token_hash=?", (digest("admin-session", state[1]),))


def require_admin():
    if not logged_in():
        raise Problem("请先登录管理后台。", 401)


def audit(action, kind, identifier, reason):
    db().execute("INSERT INTO moderation_actions(action,target_type,target_id,reason,created_at) VALUES (?,?,?,?,?)",
                 (action, kind, str(identifier), reason, now()))


@bp.get("/admin/session")
def admin_session():
    authenticated = logged_in()
    return jsonify(csrf=csrf(), authenticated=authenticated, configured=configured(),
                   username=setting("ADMIN_USER") if authenticated else None)


@bp.post("/admin/login")
def admin_login():
    data = payload()
    name = string(data, "username", 120, True)
    password = string(data, "password", 500, True)
    if not configured():
        raise Problem("管理后台尚未配置。", 503)
    with write():
        rate(f"admin:{client_key()}", 8, 900)
    valid = check_password_hash(setting("ADMIN_PASSWORD_HASH"), password)
    if not valid or not hmac.compare_digest(name.encode(), setting("ADMIN_USER").encode()):
        raise Problem("管理员凭据无效。", 401)
    token = secrets.token_urlsafe(32)
    stamp = now()
    with write():
        revoke_session()
        db().execute("INSERT INTO admin_sessions VALUES (?,?)", (digest("admin-session", token), stamp + 8 * 3600))
    session["admin"] = [name, token, digest("admin", setting("ADMIN_PASSWORD_HASH"))]
    return jsonify(ok=True, username=name)


@bp.post("/admin/logout")
def admin_logout():
    with write():
        revoke_session()
    return jsonify(ok=True)


@bp.get("/admin/service")
def get_service():
    require_admin()
    return jsonify(enabled=service_enabled())


@bp.patch("/admin/service")
def set_service():
    require_admin()
    data = payload()
    enabled = data.get("enabled")
    reason = string(data, "reason", 500, True)
    if type(enabled) is not bool:
        raise Problem("请选择服务状态。")
    with write():
        if service_enabled() != enabled:
            db().execute("UPDATE site_service SET enabled=? WHERE id=1", (int(enabled),))
            audit("enable" if enabled else "disable", "service", "public", reason)
    return jsonify(enabled=enabled)


@bp.get("/admin/posts")
def posts():
    require_admin()
    args = request.args
    kind = string(args, "kind", 5)
    visibility = string(args, "visibility", 10)
    search = string(args, "q", 100)
    page = integer(args, "page", 1, maximum=100_000)
    if kind not in ("", "found", "lost") or visibility not in ("", "visible", "hidden", "withdrawn"):
        raise Problem("无效的帖子筛选。")
    sources = " UNION ALL ".join(
        f"SELECT '{name}' AS kind,id,user_id,tag,features,place,visibility,created_at,expires_at FROM {table(name)}"
        for name in ((kind,) if kind else ("found", "lost"))
    )
    filters, values = [], []
    if visibility:
        filters.append("visibility=?")
        values.append(visibility)
    if search:
        filters.append("(instr(lower(tag || ' ' || features || ' ' || place),lower(?))>0 OR CAST(id AS TEXT)=?)")
        values.extend((search, search))
    where = "WHERE " + " AND ".join(filters) if filters else ""
    entries = rows(f"SELECT * FROM ({sources}) {where} ORDER BY created_at DESC,kind,id DESC LIMIT 51 OFFSET ?",
                   (*values, (page - 1) * 50))
    stamp = now()
    return jsonify(posts=[dict(record, expired=record["expires_at"] <= stamp) for record in entries[:50]],
                   page=page, more=len(entries) > 50)

def target_record(kind, identifier):
    if kind == "chat":
        row = one("SELECT id,body,sender,status FROM chat_messages WHERE id=?", (identifier,))
    elif kind == "private":
        row = one("SELECT id,body,sender FROM private_messages WHERE id=?", (identifier,))
    else:
        row = item_row(kind, identifier)
        if row:
            return {"id": identifier, "body": row["features"], "sender": row["user_id"], "status": row["visibility"]}
    return dict(row) if row else None


@bp.get("/admin/moderation")
def moderation_queue():
    require_admin()
    include_closed = request.args.get("status") == "all"
    page = integer(request.args, "page", 1, maximum=100_000)
    report_filter = "" if include_closed else "WHERE status='open'"
    reported = rows(f"SELECT * FROM reports {report_filter} ORDER BY id DESC LIMIT 51 OFFSET ?", ((page - 1) * 50,))
    pending = rows("SELECT id,sender,body,created_at FROM chat_messages WHERE status='pending' ORDER BY id LIMIT 51 OFFSET ?",
                   ((page - 1) * 50,))
    return jsonify(
        reports=[dict(row, target=target_record(row["kind"], row["target_id"])) for row in reported[:50]],
        pending=[dict(row) for row in pending[:50]],
        rules=[dict(row) for row in rows("SELECT * FROM moderation_rules ORDER BY id")],
        actions=[dict(row) for row in rows("SELECT * FROM moderation_actions ORDER BY id DESC LIMIT 51 OFFSET ?", ((page - 1) * 50,))[:50]],
        more=len(reported) > 50 or len(pending) > 50 or bool(one("SELECT 1 FROM moderation_actions LIMIT 1 OFFSET ?", (page * 50,))),
    )


@bp.post("/admin/content")
def moderate_content():
    require_admin()
    data = payload()
    kind = string(data, "kind", 7, True)
    identifier = integer(data, "target_id")
    action = string(data, "action", 12, True)
    reason = string(data, "reason", 500, True)
    if identifier is None or action not in ("approve", "hide", "restore") or kind not in ("chat", "found", "lost"):
        raise Problem("无效的审核操作。")
    with write():
        if kind == "chat":
            before = one("SELECT status FROM chat_messages WHERE id=?", (identifier,))
            if not before:
                raise Problem("找不到该消息。", 404)
            previous = before["status"]
            if (action == "approve" and previous != "pending") or (action == "restore" and previous != "hidden"):
                raise Problem("当前消息状态不支持此审核操作。", 409)
            state = "hidden" if action == "hide" else "public"
            db().execute("UPDATE chat_messages SET status=?,published_at=CASE WHEN ?='public' THEN coalesce(published_at,?) ELSE published_at END WHERE id=?",
                         (state, state, now(), identifier))
            if state != previous:
                mark_chat_update(identifier)
        else:
            name = table(kind)
            before = one(f"SELECT visibility FROM {name} WHERE id=?", (identifier,))
            if not before:
                raise Problem("找不到该启事。", 404)
            if action != "hide" and not (action == "restore" and before["visibility"] == "hidden") or before["visibility"] == "withdrawn":
                raise Problem("当前状态不支持此审核操作。", 409)
            db().execute(f"UPDATE {name} SET visibility=? WHERE id=?",
                         ("hidden" if action == "hide" else "visible", identifier))
        audit(action, kind, identifier, reason)
    return jsonify(ok=True)


@bp.post("/admin/reports/<int:identifier>")
def resolve_report(identifier):
    require_admin()
    data = payload()
    status = string(data, "status", 12, True)
    reason = string(data, "reason", 500, True)
    if status not in ("resolved", "dismissed"):
        raise Problem("无效的处理结果。")
    with write():
        result = db().execute("UPDATE reports SET status=? WHERE id=? AND status='open'", (status, identifier))
        if not result.rowcount:
            raise Problem("举报不存在或已经处理。", 409)
        audit(status, "report", identifier, reason)
    return jsonify(ok=True)


@bp.put("/admin/rules")
def put_rule():
    require_admin()
    data = payload()
    term = normalized(string(data, "term", 80, True))
    action = string(data, "action", 12, True)
    if not term or action not in ("block", "review", "exception"):
        raise Problem("无效的审核规则。")
    with write():
        db().execute("INSERT INTO moderation_rules(term,action) VALUES (?,?) ON CONFLICT(term) DO UPDATE SET action=excluded.action",
                     (term, action))
        audit(action, "rule", term, "保存词表规则")
    return jsonify(ok=True)


@bp.delete("/admin/rules/<int:identifier>")
def delete_rule(identifier):
    require_admin()
    with write():
        db().execute("DELETE FROM moderation_rules WHERE id=?", (identifier,))
        audit("delete", "rule", identifier, "删除词表规则")
    return jsonify(ok=True)


@bp.post("/admin/credit")
def penalize():
    require_admin()
    data = payload()
    number = integer(data, "number", minimum=1000, maximum=9999)
    code = string(data, "violation", 10, True)
    reason = string(data, "reason", 200, True)
    basis = string(data, "case_id", 80, True)
    actions = {"missed": (-5, "核实失约"), "fraud": (-15, "核实恶意冒领、虚假启事或刷分")}
    if number is None or code not in actions:
        raise Problem("无效的扣分记录。")
    amount, label = actions[code]
    with write():
        key = f"penalty:{basis}"
        if one("SELECT 1 FROM credit_events WHERE user_id=? AND event_key=?", (number, key)):
            raise Problem("该违规记录已处理。", 409)
        add_credit(number, amount, label + " · " + reason, key)
        audit("penalty", "user", number, f"{basis} · {label} · {reason}")
    return jsonify(ok=True)


@bp.get("/admin/maps")
def manage_maps():
    require_admin()
    return jsonify(
        areas=[dict(row) for row in rows("SELECT * FROM campus_areas ORDER BY rowid")],
        maps=[map_record(row, active_only=False) for row in rows("SELECT * FROM campus_maps ORDER BY id DESC")],
    )


@bp.post("/admin/maps")
def map_upload():
    require_admin()
    identifier = upload_map(payload(), request.files.get("file"))
    with write():
        audit("upload", "map", identifier, "登记地图版本")
    return jsonify(id=identifier), 201


@bp.patch("/admin/maps/<int:identifier>")
def map_status(identifier):
    require_admin()
    data = payload()
    state = data.get("active")
    if type(state) is not bool:
        raise Problem("请输入地图是否启用。")
    with write():
        row = one("SELECT * FROM campus_maps WHERE id=?", (identifier,))
        if not row:
            raise Problem("找不到地图版本。", 404)
        if state and not resource_file(row["filename"]).is_file():
            raise Problem("地图文件缺失。", 409)
        if state and row["kind"] == "model":
            db().execute("UPDATE campus_maps SET active=0 WHERE kind='model' AND id<>?", (identifier,))
        db().execute("UPDATE campus_maps SET active=? WHERE id=?", (int(state), identifier))
        audit("publish" if state else "disable", "map", identifier, row["title"])
    return jsonify(ok=True)


@bp.put("/admin/areas/<area_id>")
def edit_area(area_id):
    require_admin()
    save_area(area_id, payload())
    return jsonify(ok=True)


@bp.put("/admin/maps/<int:identifier>/points/<area_id>")
@bp.delete("/admin/maps/<int:identifier>/points/<area_id>")
def edit_point(identifier, area_id):
    require_admin()
    if request.method == "DELETE":
        with write():
            db().execute("DELETE FROM map_points WHERE map_id=? AND area_id=?", (identifier, area_id))
    else:
        save_point(identifier, area_id, payload())
    return jsonify(ok=True)
