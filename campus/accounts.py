import hmac
import re
import secrets
import smtplib
import ssl
import sqlite3
from email.message import EmailMessage

from flask import Blueprint, current_app, jsonify, session

from .core import (
    Problem, account_response, client_key, csrf, db, digest, new_account,
    new_device, new_recovery, now, one, payload, rate, read_device, rows,
    service_enabled, setting, string, user, write,
)

bp = Blueprint("accounts", __name__)


def profile(number):
    record = dict(one("SELECT number,email,credit,nickname,contact FROM users WHERE number=?", (number,)))
    record["email_enabled"] = bool(setting("SMTP_HOST") and setting("SMTP_FROM"))
    record["chat_allowed"] = can_chat(record)
    return record


def can_chat(record):
    return not setting("REQUIRE_CHAT_PROFILE") or bool(record["email"] and record["nickname"])


def chat_allowed(number):
    if not setting("REQUIRE_CHAT_PROFILE"):
        return True
    return can_chat(one("SELECT email,nickname FROM users WHERE number=?", (number,)))


@bp.get("/bootstrap")
def bootstrap():
    from .admin import configured
    from .maps import catalog
    response = {"csrf": csrf(), "admin_enabled": configured()}
    if not service_enabled():
        return jsonify(**response, account=None, email_enabled=False, maintenance=True)
    device = read_device()
    return jsonify(
        **response, account=profile(device["user_id"]) if device else None,
        email_enabled=bool(setting("SMTP_HOST") and setting("SMTP_FROM")), **catalog(),
    )


@bp.post("/visitor")
def visitor():
    device = read_device()
    if device:
        return jsonify(account=profile(device["user_id"]))
    with write():
        rate(f"visitor:{client_key()}", 45, 3600)
        number, recovery = new_account()
        cookie = new_device(number)
    return account_response({"account": profile(number), "recovery": recovery}, cookie)


@bp.get("/account")
def account():
    number = user()
    events = rows("SELECT delta,reason,created_at FROM credit_events WHERE user_id=? ORDER BY id DESC LIMIT 100", (number,))
    return jsonify(account=profile(number), credit_events=[dict(row) for row in events])


@bp.post("/account/logout")
def logout():
    with write():
        device = read_device()
        if device:
            db().execute("DELETE FROM user_devices WHERE id=?", (device["id"],))
            number = device["user_id"]
            if one("""SELECT 1 FROM users WHERE number=? AND reclaimable_guest=1
                      AND NOT EXISTS (SELECT 1 FROM user_devices WHERE user_id=?)""", (number, number)):
                db().execute("DELETE FROM email_challenges WHERE user_id=?", (number,))
                try:
                    db().execute("DELETE FROM users WHERE number=?", (number,))
                except sqlite3.IntegrityError as error:
                    # Remaining references retain the account without blocking device logout.
                    if error.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY:
                        raise
    session.pop("pending_switch", None)
    response = jsonify(ok=True)
    response.delete_cookie("campus_device", httponly=True, secure=setting("SECURE_COOKIE"), samesite="Lax")
    return response


@bp.patch("/account/profile")
def update_profile():
    number = user()
    data = payload()
    changes = {}
    for key, limit in (("nickname", 24), ("contact", 160)):
        if key in data:
            value = string(data, key, limit)
            if any(ord(char) < 32 or 127 <= ord(char) <= 159 or char in "\u2028\u2029" for char in value):
                raise Problem("昵称和联系方式请填写单行文字。")
            changes[key] = value
    if not changes:
        raise Problem("请选择要修改的资料。")
    fields = ",".join(f"{key}=?" for key in changes)
    with write():
        db().execute(f"UPDATE users SET {fields} WHERE number=?", (*changes.values(), number))
    return jsonify(account=profile(number))


@bp.post("/account/recovery")
def rotate_recovery():
    number = user()
    with write():
        rate(f"rotate:{number}", 5, 3600)
        code = new_recovery(number)
    return jsonify(recovery=code)


def replace_browser(number):
    device = read_device()
    if device:
        db().execute("DELETE FROM user_devices WHERE id=?", (device["id"],))
    return new_device(number)


@bp.post("/recover")
def recover():
    code = string(payload(), "code", 45, True).replace("-", "").lower()
    if not re.fullmatch(r"[a-f0-9]{32}", code):
        raise Problem("恢复码格式无效。")
    with write():
        rate(f"recover:{client_key()}", 10, 600)
        result = one("SELECT number FROM users WHERE recovery_hash=?", (digest("recovery", code),))
        if result:
            number = result["number"]
            db().execute("DELETE FROM user_devices WHERE user_id=?", (number,))
            cookie = replace_browser(number)
            recovery = new_recovery(number)
    if not result:
        raise Problem("恢复码无效或已经使用。", 400)
    session.pop("pending_switch", None)
    return account_response({"account": profile(number), "recovery": recovery}, cookie)


def challenge_fields(data):
    email = string(data, "email", 254, True).lower()
    if not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+", email):
        raise Problem("请输入有效邮箱。")
    purpose = string(data, "purpose", 5, True)
    if purpose not in ("bind", "login"):
        raise Problem("验证码用途无效。")
    device = read_device() if purpose == "bind" else None
    if purpose == "bind" and not device:
        raise Problem("请先进入现有账号。", 401)
    binding = device["id"] if device else csrf()
    number = device["user_id"] if device else None
    return email, purpose, binding, number


def deliver(email, code, purpose):
    message = EmailMessage()
    message["From"] = setting("SMTP_FROM")
    message["To"] = email
    message["Subject"] = "校园失物招领验证码"
    action = "绑定邮箱" if purpose == "bind" else "登录"
    message.set_content(f"您的{action}验证码为 {code}，{setting('OTP_MINUTES')} 分钟内有效。请勿转发。")
    mode = setting("SMTP_MODE")
    context = ssl.create_default_context()
    host, port = setting("SMTP_HOST"), setting("SMTP_PORT")
    if mode == "tls":
        transport = smtplib.SMTP_SSL(host, port, timeout=10, context=context)
    else:
        transport = smtplib.SMTP(host, port, timeout=10)
    with transport as smtp:
        if mode == "starttls":
            smtp.starttls(context=context)
        elif mode not in ("tls", "plain"):
            raise RuntimeError("Invalid SMTP_MODE")
        if setting("SMTP_USER"):
            smtp.login(setting("SMTP_USER"), setting("SMTP_PASSWORD"))
        smtp.send_message(message)


@bp.post("/email/send")
def send_code():
    email, purpose, binding, number = challenge_fields(payload())
    if not setting("SMTP_HOST") or not setting("SMTP_FROM"):
        raise Problem("服务器尚未配置邮件发送。", 503)
    code = f"{secrets.randbelow(1_000_000):06d}"
    stamp = now()
    bucket = digest("email-rate", email)
    with write():
        rate(f"otp-send-ip:{client_key()}", 15, 600)
        rate(f"otp-send-short:{bucket}", 1, 60)
        rate(f"otp-send-long:{bucket}", 6, 3600)
        db().execute(
            "UPDATE email_challenges SET consumed_at=? WHERE email=? AND purpose=? AND binding=? AND consumed_at IS NULL",
            (stamp, email, purpose, binding),
        )
        challenge = db().execute(
            """INSERT INTO email_challenges(email,purpose,user_id,binding,code_hash,created_at,expires_at)
               VALUES (?,?,?,?,?,?,?)""",
            (email, purpose, number, binding, digest(f"email:{purpose}:{binding}:{email}", code),
             stamp, stamp + setting("OTP_MINUTES") * 60),
        ).lastrowid
    try:
        deliver(email, code, purpose)
    except (smtplib.SMTPException, OSError) as error:
        with write():
            db().execute("UPDATE email_challenges SET consumed_at=? WHERE id=?", (now(), challenge))
        current_app.logger.warning("SMTP delivery failed (%s)", type(error).__name__)
        raise Problem("验证码暂时无法投递，请稍后重试。", 502) from None
    return jsonify(ok=True)


@bp.post("/email/verify")
def verify_code():
    data = payload()
    email, purpose, binding, number = challenge_fields(data)
    code = string(data, "code", 6, True)
    if not re.fullmatch(r"[0-9]{6}", code):
        raise Problem("请输入六位验证码。")
    cookie = recovery = switch = None
    valid = False
    stamp = now()
    with write():
        rate(f"otp-check-ip:{client_key()}", 35, 600)
        rate(f"otp-check-email:{digest('email-rate', email)}", 12, 600)
        record = one(
            """SELECT * FROM email_challenges WHERE email=? AND purpose=? AND binding=? AND user_id IS ?
               ORDER BY id DESC LIMIT 1""",
            (email, purpose, binding, number),
        )
        if record and record["consumed_at"] is None and record["expires_at"] > stamp and record["attempts"] < 5:
            valid = hmac.compare_digest(record["code_hash"], digest(f"email:{purpose}:{binding}:{email}", code))
            db().execute(
                "UPDATE email_challenges SET attempts=attempts+1,consumed_at=? WHERE id=?",
                (stamp if valid else None, record["id"]),
            )
        if valid:
            existing = one("SELECT number FROM users WHERE email=?", (email,))
            if purpose == "bind":
                if existing and existing["number"] != number:
                    switch = existing["number"]
                else:
                    db().execute("UPDATE users SET email=? WHERE number=?", (email, number))
            else:
                if existing:
                    number = existing["number"]
                else:
                    number, recovery = new_account(email)
                cookie = replace_browser(number)
    if not valid:
        raise Problem("验证码错误、已使用或已过期。")
    if switch:
        session["pending_switch"] = [switch, number, email, stamp + 300]
        return jsonify(switch_to=switch)
    session.pop("pending_switch", None)
    return account_response({"account": profile(number), "recovery": recovery}, cookie)


@bp.post("/email/switch")
def switch_account():
    number = user()
    proof = session.pop("pending_switch", None)
    if not proof or proof[1] != number or proof[3] <= now():
        raise Problem("切换确认已失效，请重新验证邮箱。")
    with write():
        record = one("SELECT number FROM users WHERE number=? AND email=?", (proof[0], proof[2]))
        if not record:
            raise Problem("该绑定已变更，请重新验证邮箱。")
        cookie = replace_browser(proof[0])
    return account_response({"account": profile(proof[0])}, cookie)
