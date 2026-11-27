import json
import os
import sqlite3
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import core


def create_app(overrides=None):
    app = Flask(__name__)
    production = os.getenv("APP_ENV") == "production"
    app.config.update(
        SECRET_KEY=os.getenv("SECRET_KEY") or (None if production else "campus-local-development-only"),
        DATA_DIR=Path(os.getenv("DATA_DIR", "data")).resolve(),
        BACKUP_DIR=Path(os.getenv("BACKUP_DIR", "backups")).resolve(),
        SECURE_COOKIE=production,
        SESSION_COOKIE_NAME="campus_web",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=production,
        MAX_CONTENT_LENGTH=25 * 1024 * 1024,
        ITEM_DAYS=core.positive_env("ITEM_DAYS", 30),
        GRACE_DAYS=core.positive_env("GRACE_DAYS", 7),
        CLOSED_DAYS=core.positive_env("CLOSED_DAYS", 7),
        IMAGE_DAYS=core.positive_env("IMAGE_DAYS", 30),
        IMAGE_MIN_FREE_BYTES=core.positive_env("IMAGE_MIN_FREE_BYTES", 5 * 1024**3, 0),
        OTP_MINUTES=core.positive_env("OTP_MINUTES", 10),
        CREDIT_PAIR_DAYS=core.positive_env("CREDIT_PAIR_DAYS", 30),
        CREDIT_PRIORITY=core.positive_env("CREDIT_PRIORITY", 80),
        BACKUP_DAYS=core.positive_env("BACKUP_DAYS", 7),
        BACKUP_MAX_BYTES=core.positive_env("BACKUP_MAX_BYTES", 2 * 1024**3),
        SMTP_HOST=os.getenv("SMTP_HOST", ""),
        SMTP_PORT=core.positive_env("SMTP_PORT", 587),
        SMTP_MODE=os.getenv("SMTP_MODE", "starttls"),
        SMTP_USER=os.getenv("SMTP_USER", ""),
        SMTP_PASSWORD=os.getenv("SMTP_PASSWORD", ""),
        SMTP_FROM=os.getenv("SMTP_FROM", ""),
        REQUIRE_CHAT_PROFILE=os.getenv("REQUIRE_CHAT_PROFILE", "0") == "1",
        ADMIN_USER=os.getenv("ADMIN_USER", ""),
        ADMIN_PASSWORD_HASH=os.getenv("ADMIN_PASSWORD_HASH", ""),
        AMAP_KEY=os.getenv("AMAP_KEY", ""),
        AMAP_SECURITY_CODE=os.getenv("AMAP_SECURITY_CODE", ""),
        AMAP_CENTER=os.getenv("AMAP_CENTER", ""),
        SEARCH_SYNONYMS=json.loads(os.getenv("SEARCH_SYNONYMS", '{"雨伞":["伞","折叠伞"],"校园卡":["一卡通","学生卡"],"无线耳机":["蓝牙耳机","耳机"],"充电宝":["移动电源"]}')),
    )
    if overrides:
        app.config.update(overrides)
    if production and len(app.config["SECRET_KEY"] or "") < 32:
        raise RuntimeError("Production requires a SECRET_KEY of at least 32 characters")
    if os.getenv("TRUST_CADDY_PROXY") == "1":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    app.teardown_appcontext(core.close_db)

    from . import accounts, admin, items, maps, messages, operations
    for module in (accounts, items, messages, maps, admin):
        app.register_blueprint(module.bp, url_prefix="/api")
    operations.register(app)

    @app.get("/")
    @app.get("/admin")
    def index():
        return render_template("index.html", admin=request.path == "/admin")

    @app.get("/map-frame")
    def map_frame():
        return render_template("amap-frame.html")

    @app.get("/healthz")
    def health():
        expected = sorted(path.name for path in (Path(app.root_path).parent / "migrations").glob("*.sql"))
        applied = [row[0] for row in core.rows("SELECT version FROM schema_versions ORDER BY version")]
        if not expected or applied != expected:
            return jsonify(ok=False), 503
        return jsonify(ok=True)

    @app.before_request
    def check_csrf():
        if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
            core.require_csrf()

    @app.before_request
    def check_public_service():
        endpoint = request.endpoint or ""
        if endpoint.startswith("admin.") or endpoint in {"accounts.bootstrap", "accounts.logout"}:
            return
        if (request.path.startswith("/api/") or endpoint in {"map_frame", "amap_proxy"}) and not core.service_enabled():
            response = jsonify(error="站点正在维护，请稍后再试。", maintenance=True)
            response.headers["Retry-After"] = "60"
            response.headers["Cache-Control"] = "no-store"
            return response, 503

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline' blob: https://*.amap.com https://*.autonavi.com; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://*.amap.com https://*.autonavi.com; "
            "connect-src 'self' blob: https://*.amap.com https://*.autonavi.com; "
            "worker-src 'self' blob:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
        )
        if request.endpoint == "map_frame":
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
            response.headers["Content-Security-Policy"] = (
                "sandbox allow-scripts; default-src 'none'; "
                "script-src 'self' 'unsafe-eval' blob: https://*.amap.com https://*.autonavi.com; "
                "style-src 'unsafe-inline'; img-src data: blob: https://*.amap.com https://*.autonavi.com; "
                "connect-src 'self' blob: https://*.amap.com https://*.autonavi.com; "
                "frame-src 'self' blob:; worker-src blob:; base-uri 'none'; frame-ancestors 'self'"
            )
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(core.Problem)
    def bad_request(error):
        return jsonify(error=error.message), error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        messages = {400: "请求数据无效。", 404: "找不到该内容。", 405: "此操作不可用。", 413: "上传文件超出请求大小限制。"}
        return jsonify(error=messages.get(error.code, "请求无法完成。")), error.code

    @app.errorhandler(sqlite3.OperationalError)
    def storage_error(error):
        app.logger.error("SQLite operation failed: %s", error)
        return jsonify(error="存储暂不可用，请稍后重试。"), 503

    return app
