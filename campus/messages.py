import re
import unicodedata

from flask import Blueprint, jsonify, request

from .accounts import chat_allowed
from .core import Problem, db, integer, now, one, payload, rate, rows, string, user, write
from .items import access, ref_input, reference

bp = Blueprint("messages", __name__)
PUBLIC_PAGE = 35
PRIVATE_PAGE = 35
MENTION = re.compile(r"[@＠]([1-9][0-9]{3})(?![0-9])")
CHAT_ROWS = "SELECT m.*,u.nickname AS sender_nickname FROM chat_messages m JOIN users u ON u.number=m.sender"
PRIVATE_ROWS = "SELECT m.*,u.nickname AS sender_nickname FROM private_messages m JOIN users u ON u.number=m.sender"


def require_chat(number):
    if not chat_allowed(number):
        raise Problem("请在账号设置中绑定邮箱并设置昵称，再使用公共聊天和私信。", 403)


@bp.before_request
def require_messaging_profile():
    if request.endpoint not in {"messages.notifications", "messages.report"}:
        require_chat(user())


def normalized(body):
    return " ".join(unicodedata.normalize("NFKC", body).casefold().split())


def moderation(body):
    text = normalized(body)
    rules = rows("SELECT term,action FROM moderation_rules ORDER BY length(term) DESC")
    for rule in rules:
        if rule["action"] == "exception":
            text = text.replace(rule["term"], " ")
    hits = {rule["action"] for rule in rules if rule["action"] != "exception" and rule["term"] in text}
    if "block" in hits:
        raise Problem("消息命中公开聊天规则，请修改后再发送。", 422)
    return "pending" if "review" in hits else "public"


def mark_chat_update(message_id):
    db().execute("INSERT INTO chat_update_log(message_id) VALUES (?)", (message_id,))


def chat_record(row):
    message = dict(row)
    if row["reply_id"]:
        origin = one(CHAT_ROWS + " WHERE m.id=? AND m.status='public'", (row["reply_id"],))
        message["reply"] = {"id": row["reply_id"], "sender": origin["sender"] if origin else None,
                            "sender_nickname": origin["sender_nickname"] if origin else ""}
    message["reference"] = reference(row["ref_kind"], row["ref_id"])
    return message


@bp.get("/chat")
def chat():
    cursor = integer(request.args, "cursor", minimum=0)
    before = integer(request.args, "before")
    around = integer(request.args, "around")
    if cursor is not None:
        events = rows("SELECT * FROM chat_update_log WHERE seq>? ORDER BY seq LIMIT 100", (cursor,))
        result, removed = [], []
        for identifier in dict.fromkeys(event["message_id"] for event in events):
            record = one(CHAT_ROWS + " WHERE m.id=? AND m.status='public'", (identifier,))
            if record:
                result.append(chat_record(record))
            else:
                removed.append(identifier)
        return jsonify(messages=result, removed=removed, cursor=events[-1]["seq"] if events else cursor,
                       more=len(events) == 100)
    newest_cursor = one("SELECT coalesce(max(seq),0) FROM chat_update_log")[0]
    if around:
        target = one(CHAT_ROWS + " WHERE m.id=? AND m.status='public'", (around,))
        if not target:
            raise Problem("该消息不可查看。", 404)
        older = rows(CHAT_ROWS + " WHERE m.status='public' AND m.id<? ORDER BY m.id DESC LIMIT 16", (around,))
        newer = rows(CHAT_ROWS + " WHERE m.status='public' AND m.id>? ORDER BY m.id LIMIT 16", (around,))
        return jsonify(messages=[chat_record(row) for row in [*older[:15][::-1], target, *newer[:15]]],
                       more=len(older) > 15, newer=len(newer) > 15, cursor=newest_cursor)
    if before:
        result = rows(CHAT_ROWS + " WHERE m.status='public' AND m.id<? ORDER BY m.id DESC LIMIT ?",
                      (before, PUBLIC_PAGE + 1))
    else:
        result = rows(CHAT_ROWS + " WHERE m.status='public' ORDER BY m.id DESC LIMIT ?", (PUBLIC_PAGE + 1,))
    return jsonify(messages=[chat_record(row) for row in result[:PUBLIC_PAGE][::-1]],
                   cursor=newest_cursor, more=len(result) > PUBLIC_PAGE)


@bp.post("/chat")
def post_chat():
    number = user()
    data = payload()
    body = string(data, "body", 1200)
    reply_id = integer(data, "reply_id")
    stamp = now()
    with write():
        kind, item_id = ref_input(data)
        matching = set(int(value) for value in MENTION.findall(body))
        if len(matching) > 1:
            raise Problem("每条公开消息只能提及一个编号。")
        mention = next(iter(matching), None)
        if reply_id:
            origin = one("SELECT sender FROM chat_messages WHERE id=? AND status='public'", (reply_id,))
            if not origin:
                raise Problem("原消息已不可查看。", 404)
            if mention and mention != origin["sender"]:
                raise Problem("回复中的提及须为原消息发送者。")
            mention = origin["sender"]
        if mention and not one("SELECT 1 FROM users WHERE number=?", (mention,)):
            raise Problem("提及的编号不存在。")
        if not body and not item_id:
            raise Problem("请输入消息正文或添加一条启事引用。")
        rate(f"chat:{number}", 12, 60)
        recent = rows(
            """SELECT body,ref_kind,ref_id FROM chat_messages WHERE sender=? AND created_at>?
               ORDER BY id DESC LIMIT 30""", (number, stamp - 60),
        )
        if any(normalized(row["body"]) == normalized(body) and row["ref_id"] == item_id
               and row["ref_kind"] == kind for row in recent):
            raise Problem("刚发送过相同的消息，请稍后再试。", 429)
        state = moderation(body)
        identifier = db().execute(
            """INSERT INTO chat_messages(sender,body,mention,reply_id,ref_kind,ref_id,status,created_at,published_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (number, body, mention, reply_id, kind, item_id, state, stamp, stamp if state == "public" else None),
        ).lastrowid
        if state == "public":
            mark_chat_update(identifier)
    return jsonify(id=identifier, status=state), 201


@bp.get("/notifications")
def notifications():
    number = user()
    if not chat_allowed(number):
        return jsonify(mentions=0, mention_unread=0, private_unread=0)
    mentions = one("SELECT count(*) AS total, sum(read_at IS NULL) AS unread FROM chat_messages WHERE mention=? AND status='public'", (number,))
    unread = one(
        """SELECT count(*) FROM private_conversations c JOIN private_messages m ON m.conversation_id=c.id
           WHERE (c.first_user=? AND m.id>c.first_read AND m.sender<>?)
              OR (c.second_user=? AND m.id>c.second_read AND m.sender<>?)""", (number,) * 4,
    )[0]
    return jsonify(mentions=mentions["total"], mention_unread=mentions["unread"] or 0, private_unread=unread)


@bp.get("/mentions")
def mentions():
    number = user()
    before = integer(request.args, "before", 9_007_199_254_740_991)
    earliest = one("""SELECT id FROM chat_messages WHERE mention=? AND status='public' AND read_at IS NULL
                      ORDER BY id LIMIT 1""", (number,))
    result = rows(
        """SELECT m.id,m.body,m.sender,m.read_at,m.created_at,u.nickname AS sender_nickname
           FROM chat_messages m JOIN users u ON u.number=m.sender WHERE m.mention=? AND m.status='public' AND m.id<?
           ORDER BY m.id DESC LIMIT 41""", (number, before),
    )
    return jsonify(messages=[dict(row) for row in result[:40]], earliest=earliest["id"] if earliest else None,
                   more=len(result) > 40)


@bp.post("/mentions/<int:message_id>/read")
def read_mention(message_id):
    number = user()
    with write():
        db().execute("""UPDATE chat_messages SET read_at=coalesce(read_at,?) WHERE id=? AND mention=? AND status='public'""",
                     (now(), message_id, number))
    return jsonify(ok=True)


def participant(conversation_id, number):
    result = one("SELECT * FROM private_conversations WHERE id=? AND (first_user=? OR second_user=?)",
                 (conversation_id, number, number))
    if not result:
        raise Problem("找不到该会话。", 404)
    return result


def other_account(number, other):
    peer = one("SELECT nickname FROM users WHERE number=?", (other,))
    if number == other or not peer:
        raise Problem("找不到可私信的该编号。", 404)
    return peer["nickname"]


@bp.get("/private")
def conversations():
    number = user()
    before = integer(request.args, "before", 9_007_199_254_740_991)
    result = rows(
        """SELECT c.id,c.last_id,u.number AS other,u.nickname AS other_nickname,
                  m.body,m.created_at,
                  (SELECT count(*) FROM private_messages n WHERE n.conversation_id=c.id AND n.sender<>?
                    AND n.id>CASE WHEN c.first_user=? THEN c.first_read ELSE c.second_read END) AS unread
           FROM private_conversations c JOIN private_messages m ON m.id=c.last_id
           JOIN users u ON u.number=CASE WHEN c.first_user=? THEN c.second_user ELSE c.first_user END
           WHERE (c.first_user=? OR c.second_user=?) AND c.last_id<? ORDER BY c.last_id DESC LIMIT 41""",
        (*((number,) * 5), before),
    )
    return jsonify(conversations=[dict(row) for row in result[:40]], more=len(result) > 40)


@bp.get("/private/peer/<int:other>")
def conversation_by_user(other):
    number = user()
    nickname = other_account(number, other)
    match = one("SELECT id FROM private_conversations WHERE first_user=? AND second_user=?", sorted((number, other)))
    blocked = one("SELECT 1 FROM private_blocks WHERE blocker=? AND blocked=?", (number, other))
    return jsonify(id=match["id"] if match else None, other=other, other_nickname=nickname, blocked=bool(blocked))


@bp.get("/private/<int:conversation_id>")
def private_history(conversation_id):
    number = user()
    conversation = participant(conversation_id, number)
    other = conversation["second_user"] if conversation["first_user"] == number else conversation["first_user"]
    before = integer(request.args, "before", 9_007_199_254_740_991)
    after = integer(request.args, "after", minimum=0)
    if after is None:
        messages = rows(PRIVATE_ROWS + " WHERE m.conversation_id=? AND m.id<? ORDER BY m.id DESC LIMIT ?",
                        (conversation_id, before, PRIVATE_PAGE + 1))
        visible = messages[:PRIVATE_PAGE][::-1]
    else:
        messages = rows(PRIVATE_ROWS + " WHERE m.conversation_id=? AND m.id>? ORDER BY m.id LIMIT ?",
                        (conversation_id, after, PRIVATE_PAGE + 1))
        visible = messages[:PRIVATE_PAGE]
    blocked = one("SELECT 1 FROM private_blocks WHERE blocker=? AND blocked=?", (number, other))
    result = [dict(row, reference=reference(row["ref_kind"], row["ref_id"])) for row in visible]
    return jsonify(id=conversation_id, other=other, other_nickname=other_account(number, other), blocked=bool(blocked), messages=result,
                   more=len(messages) > PRIVATE_PAGE)


@bp.post("/private")
@bp.post("/private/<int:conversation_id>")
def send_private(conversation_id=None):
    number = user()
    data = payload()
    body = string(data, "body", 2000)
    stamp = now()
    with write():
        if conversation_id is None:
            other = integer(data, "other", minimum=1000, maximum=9999)
            other_account(number, other)
            first, second = sorted((number, other))
        else:
            conversation = participant(conversation_id, number)
            first, second = conversation["first_user"], conversation["second_user"]
            other = second if first == number else first
        if one("SELECT 1 FROM private_blocks WHERE blocker=? AND blocked=?", (other, number)):
            raise Problem("这条私信无法投递。", 403)
        if one("SELECT 1 FROM private_blocks WHERE blocker=? AND blocked=?", (number, other)):
            raise Problem("请先解除对该编号的屏蔽。", 403)
        kind, item_id = ref_input(data)
        if not body and not item_id:
            raise Problem("请输入消息正文或添加一条启事引用。")
        rate(f"private:{number}", 18, 60)
        if conversation_id is None:
            db().execute("INSERT OR IGNORE INTO private_conversations(first_user,second_user) VALUES (?,?)", (first, second))
            conversation_id = one("SELECT id FROM private_conversations WHERE first_user=? AND second_user=?", (first, second))["id"]
        identifier = db().execute(
            "INSERT INTO private_messages(conversation_id,sender,body,ref_kind,ref_id,created_at) VALUES (?,?,?,?,?,?)",
            (conversation_id, number, body, kind, item_id, stamp),
        ).lastrowid
        db().execute("UPDATE private_conversations SET last_id=? WHERE id=?", (identifier, conversation_id))
    return jsonify(id=conversation_id, message_id=identifier), 201


@bp.post("/private/<int:conversation_id>/read")
def private_read(conversation_id):
    number = user()
    message_id = integer(payload(), "through")
    if message_id is None:
        raise Problem("请选择已显示的消息。")
    with write():
        conversation = participant(conversation_id, number)
        if not one("SELECT 1 FROM private_messages WHERE id=? AND conversation_id=?", (message_id, conversation_id)):
            raise Problem("该消息不属于此会话。", 404)
        column = "first_read" if conversation["first_user"] == number else "second_read"
        db().execute(f"UPDATE private_conversations SET {column}=max({column},?) WHERE id=?",
                     (message_id, conversation_id))
    return jsonify(ok=True)


@bp.put("/private/blocks/<int:other>")
@bp.delete("/private/blocks/<int:other>")
def block_peer(other):
    number = user()
    other_account(number, other)
    with write():
        if request.method == "PUT":
            db().execute("INSERT OR IGNORE INTO private_blocks VALUES (?,?,?)", (number, other, now()))
        else:
            db().execute("DELETE FROM private_blocks WHERE blocker=? AND blocked=?", (number, other))
    return jsonify(blocked=request.method == "PUT")


@bp.post("/reports")
def report():
    number = user()
    data = payload()
    kind = string(data, "kind", 7, True)
    target = integer(data, "target_id")
    reason = string(data, "reason", 800, True)
    if kind in ("chat", "private"):
        require_chat(number)
    if target is None:
        raise Problem("缺少举报目标。")
    with write():
        if kind == "private":
            message = one("SELECT conversation_id FROM private_messages WHERE id=?", (target,))
            if not message:
                raise Problem("找不到该私信。", 404)
            participant(message["conversation_id"], number)
        elif kind == "chat":
            if not one("SELECT 1 FROM chat_messages WHERE id=? AND status='public'", (target,)):
                raise Problem("找不到该公开消息。", 404)
        elif kind in ("found", "lost"):
            post = access(kind, target, number, public_only=True)
            if post["user_id"] == number:
                raise Problem("请在我的发布中管理自己的启事。", 403)
        else:
            raise Problem("无效的举报目标。")
        rate(f"report:{number}", 15, 3600)
        result = db().execute("INSERT OR IGNORE INTO reports(reporter,kind,target_id,reason,created_at) VALUES (?,?,?,?,?)",
                              (number, kind, target, reason, now()))
        if not result.rowcount:
            raise Problem("你已举报过这条内容。", 409)
    return jsonify(ok=True), 201
