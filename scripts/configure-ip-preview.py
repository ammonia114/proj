#!/usr/bin/env python3
"""Configure credentials interactively on the IP preview host."""

import fcntl
import getpass
import json
import os
import re
import smtplib
import ssl
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen


PROJECT = Path(__file__).resolve().parent.parent
CONFIG = PROJECT / ".env"
COMPOSE = ["bash", str(PROJECT / "ip-preview-compose.sh")]


def compose(*args, **options):
    return subprocess.run([*COMPOSE, *args], cwd=PROJECT, check=True, **options)


def write_config(content, metadata):
    descriptor, location = tempfile.mkstemp(dir=PROJECT, prefix=".env.preview-")
    pending = Path(location)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fchown(stream.fileno(), metadata.st_uid, metadata.st_gid)
            os.fchmod(stream.fileno(), stat.S_IMODE(metadata.st_mode))
            os.fsync(stream.fileno())
        pending.replace(CONFIG)
    finally:
        pending.unlink(missing_ok=True)


def apply(settings, check):
    with (PROJECT / ".deploy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        metadata = CONFIG.stat()
        original = CONFIG.read_bytes()
        names = b"|".join(name.encode() for name in settings)
        pattern = re.compile(rb"(?m)^[ \t]*(?:export[ \t]+)?(?:" + names + rb")[ \t]*=[^\n]*(?:\n|$)")
        updated = pattern.sub(b"", original)
        if updated and not updated.endswith(b"\n"):
            updated += b"\n"
        updated += "".join(f"{name}='{value}'\n" for name, value in settings.items()).encode()
        restart = ("up", "-d", "--no-deps", "--no-build", "--force-recreate", "--wait", "--wait-timeout", "55", "app")
        write_config(updated, metadata)
        try:
            compose(*restart)
            check()
        except BaseException:
            write_config(original, metadata)
            compose(*restart)
            print("已恢复原有配置。", file=sys.stderr)
            raise


def json_get(path):
    context = ssl.create_default_context(cafile=str(PROJECT / "local-root-ca.crt"))
    with urlopen("https://127.0.0.1:18443" + path, timeout=10, context=context) as response:
        return json.load(response)


def configure_mail():
    mail = input("163 发信地址（完整的 @163.com 地址）: ").strip()
    if not re.fullmatch(r"[A-Za-z0-9._+-]+@163\.com", mail, flags=re.I):
        raise SystemExit("请输入有效的 @163.com 邮箱地址。")
    password = getpass.getpass("163 SMTP 客户端授权码（输入时不显示）: ").strip()
    if not 8 <= len(password) <= 100 or not password.isascii() or not password.isalnum():
        raise SystemExit("请输入网易邮箱生成的客户端授权码。")
    try:
        with smtplib.SMTP_SSL("smtp.163.com", 465, timeout=12, context=ssl.create_default_context()) as mailer:
            mailer.login(mail, password)
    except smtplib.SMTPResponseException as error:
        raise SystemExit(f"163 SMTP 认证失败（响应 {error.smtp_code}）。请核对邮箱和客户端授权码。") from None
    except (OSError, smtplib.SMTPException):
        raise SystemExit("未能连接 163 SMTP 服务，请稍后重试。") from None

    def check():
        if not json_get("/api/bootstrap").get("email_enabled"):
            raise RuntimeError("网站邮箱登录未启用")

    apply({"SMTP_HOST": "smtp.163.com", "SMTP_PORT": "465", "SMTP_MODE": "tls",
           "SMTP_USER": mail, "SMTP_PASSWORD": password, "SMTP_FROM": mail}, check)
    print("163 SMTP 认证通过，网站已启用邮箱验证码。")
    if input("向此邮箱发送一封本站验证码进行测试？[y/N] ").strip().lower() == "y":
        code = (
            "import sys; from wsgi import app; client=app.test_client(); "
            "csrf=client.get('/api/bootstrap').json['csrf']; "
            "result=client.post('/api/email/send',headers={'X-CSRF-Token':csrf},"
            "json={'email':sys.stdin.read().strip(),'purpose':'login'}); "
            "print('验证码请求状态:',result.status_code); sys.exit(0 if result.status_code==200 else 1)"
        )
        compose("exec", "-T", "app", "python", "-c", code, input=mail, text=True)
        print("请在 163 邮箱查看验证码邮件。")


def configure_admin():
    username = input("管理后台用户名: ").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,40}", username):
        raise SystemExit("用户名须为 3–40 个字母、数字、点、下划线或短横线。")
    password = getpass.getpass("后台密码（至少 8 个字符，输入时不显示）: ")
    if len(password) < 8 or password != getpass.getpass("再次输入后台密码: "):
        raise SystemExit("密码长度不足或两次输入不一致。")
    code = "import sys; from werkzeug.security import generate_password_hash; print(generate_password_hash(sys.stdin.read(), method='scrypt'))"
    password_hash = compose("exec", "-T", "app", "python", "-c", code,
                            input=password, text=True, capture_output=True).stdout.strip()
    if not re.fullmatch(r"scrypt:\d+:\d+:\d+\$[A-Za-z0-9]+\$[0-9a-f]+", password_hash):
        raise RuntimeError("后台密码哈希生成失败")
    apply({"ADMIN_USER": username, "ADMIN_PASSWORD_HASH": password_hash}, lambda: json_get("/healthz"))
    print("已启用管理后台登录。")


if __name__ == "__main__":
    if os.geteuid() or not sys.stdin.isatty() or not CONFIG.is_file() or not Path(COMPOSE[1]).is_file():
        raise SystemExit("请在预览服务器的终端中用 sudo 执行本脚本。")
    if sys.argv[1:] == ["smtp"]:
        configure_mail()
    elif sys.argv[1:] == ["admin"]:
        configure_admin()
    else:
        raise SystemExit("请选择 smtp 或 admin。")
