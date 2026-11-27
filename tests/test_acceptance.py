import io
import json
import struct
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from werkzeug.security import generate_password_hash

from campus import create_app
from campus.core import db, migrate, new_device, now, one, write
from campus.items import DAY, proposal_key


PASSWORD = "acceptance fixture only"
PASSWORD_HASH = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")
DETAILS = {"tag": "雨具", "features": "深蓝色折叠伞", "date_start": "2026-11-18",
           "date_end": "2026-11-20", "time_text": "周二下午", "area_id": "zhengxin"}


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.app = create_app({
            "TESTING": True, "SECRET_KEY": "fixture-key-for-acceptance-tests", "DATA_DIR": self.root / "data",
            "BACKUP_DIR": self.root / "backup", "IMAGE_MIN_FREE_BYTES": 0, "ADMIN_USER": "tester",
            "ADMIN_PASSWORD_HASH": PASSWORD_HASH, "SMTP_HOST": "smtp.invalid", "SMTP_FROM": "test@example.invalid",
        })
        with self.app.app_context():
            migrate()

    def call(self, browser, path, method="GET", *, status=200, upload=None, **data):
        headers = {}
        if method != "GET":
            headers["X-CSRF-Token"] = browser.get("/api/bootstrap").json["csrf"]
        args = {"data": dict(data, **upload)} if upload else {"json": data} if method != "GET" else {}
        with browser.open("/api" + path, method=method, headers=headers, **args) as response:
            self.assertEqual(response.status_code, status, response.get_data(as_text=True)[:350] if response.is_json else path)
            return response.json if response.is_json else response.data

    def visitor(self):
        client = self.app.test_client()
        result = self.call(client, "/visitor", "POST")
        return client, result["account"]["number"], result["recovery"]

    def admin(self):
        operator = self.app.test_client()
        self.call(operator, "/admin/login", "POST", username="tester", password=PASSWORD)
        return operator

    def test_sessions_parallel_recovery_and_csrf(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.visitor(), range(4)))
        self.assertEqual(len({number for _, number, _ in results}), 4)
        browser, number, recovery = results[0]
        cookie = browser.get_cookie("campus_device").value
        self.assertRegex(cookie, r"^[a-z0-9]{16}\.[A-Za-z0-9_-]{43}$")
        self.assertEqual(self.call(browser, "/visitor", "POST")["account"]["number"], number)
        self.assertEqual(browser.post("/api/visitor").status_code, 403)
        replacement = self.app.test_client()
        restored = self.call(replacement, "/recover", "POST", code=recovery)
        self.assertEqual(restored["account"]["number"], number)
        self.assertNotEqual(restored["recovery"], recovery)
        self.call(browser, "/account", status=401)
        self.call(replacement, "/recover", "POST", status=400, code=recovery)

    def test_unused_guest_logout_releases_number_and_invalidates_credentials(self):
        visitor, number, code = self.visitor()
        self.assertEqual(self.call(visitor, "/visitor", "POST")["account"]["number"], number)
        stale_device = self.app.test_client()
        stale_device.set_cookie("campus_device", visitor.get_cookie("campus_device").value)
        with self.app.app_context(), write():
            stamp = now()
            db().executemany("INSERT INTO users(number,created_at) VALUES (?,?)",
                             ((candidate, stamp) for candidate in range(1000, 10000) if candidate != number))
        self.call(visitor, "/account/logout", "POST")
        self.assertIsNone(visitor.get_cookie("campus_device"))
        self.call(stale_device, "/account", status=401)
        self.call(stale_device, "/recover", "POST", status=400, code=code)
        _, replacement, _ = self.visitor()
        self.assertEqual(replacement, number)
        self.call(stale_device, "/account", status=401)

    def test_guest_logout_preserves_prior_activity_and_legacy_accounts(self):
        profile, profile_number, profile_code = self.visitor()
        self.call(profile, "/account/profile", "PATCH", nickname="曾经设置")
        self.call(profile, "/account/profile", "PATCH", nickname="")
        poster, poster_number, poster_code = self.visitor()
        post = self.call(poster, "/items/lost", "POST", status=201, **DETAILS)
        saver, saver_number, saver_code = self.visitor()
        favorite = f"/favorites/lost/{post['id']}"
        self.call(saver, favorite, "PUT")
        self.call(saver, favorite, "DELETE")
        with self.app.app_context(), write():
            db().execute("DELETE FROM lost_items WHERE id=?", (post["id"],))
            occupied = {row[0] for row in db().execute("SELECT number FROM users")}
            legacy_number = next(n for n in range(1000, 10000) if n not in occupied)
            db().execute("INSERT INTO users(number,created_at) VALUES (?,?)", (legacy_number, now()))
            cookie = new_device(legacy_number)
        legacy = self.app.test_client()
        legacy.set_cookie("campus_device", cookie)
        self.call(legacy, "/account/logout", "POST")
        with self.app.app_context():
            self.assertIsNotNone(one("SELECT 1 FROM users WHERE number=?", (legacy_number,)))
        for browser, number, code in ((profile, profile_number, profile_code), (poster, poster_number, poster_code),
                                      (saver, saver_number, saver_code)):
            self.call(browser, "/account/logout", "POST")
            result = self.call(browser, "/recover", "POST", code=code)
            self.assertEqual(result["account"]["number"], number)

    def test_admin_service_posts_and_logout(self):
        visitor, number, recovery = self.visitor()
        operator = self.admin()
        item = self.call(visitor, "/items/found", "POST", status=201, **DETAILS)
        item_path = f"/items/found/{item['id']}"
        self.call(visitor, "/admin/posts", status=401)
        self.call(visitor, "/admin/service", "PATCH", status=401, enabled=False, reason="未经授权")
        data = self.call(operator, "/admin/posts?kind=found&q=折叠伞")
        self.assertEqual([(row["id"], row["visibility"]) for row in data["posts"]], [(item["id"], "visible")])
        self.call(operator, "/admin/content", "POST", kind="found", target_id=item["id"], action="hide", reason="处理举报")
        self.call(visitor, item_path, status=404)
        self.assertEqual(self.call(operator, "/admin/posts?visibility=hidden")["posts"][0]["id"], item["id"])
        self.call(operator, "/admin/content", "POST", kind="found", target_id=item["id"], action="restore", reason="完成复核")

        self.call(operator, "/admin/service", "PATCH", enabled=False, reason="维护")
        self.assertTrue(self.call(visitor, "/bootstrap")["maintenance"])
        self.assertTrue(self.call(visitor, item_path, status=503)["maintenance"])
        self.call(visitor, "/visitor", "POST", status=503)
        self.assertEqual(visitor.get("/healthz").status_code, 200)
        self.assertEqual(visitor.get("/map-frame").status_code, 503)
        self.assertTrue(self.call(operator, "/admin/session")["authenticated"])
        self.assertFalse(self.call(operator, "/admin/service")["enabled"])
        self.assertEqual(self.call(operator, "/admin/posts")["posts"][0]["id"], item["id"])

        copied_cookie = self.app.test_client()
        copied_cookie.set_cookie("campus_web", operator.get_cookie("campus_web").value)
        self.call(operator, "/admin/logout", "POST")
        self.call(operator, "/admin/service", status=401)
        self.call(copied_cookie, "/admin/service", status=401)
        operator = self.admin()
        self.call(operator, "/admin/service", "PATCH", enabled=True, reason="维护完成")
        self.call(visitor, item_path)

        copied_cookie.set_cookie("campus_device", visitor.get_cookie("campus_device").value)
        self.call(visitor, "/account/logout", "POST")
        self.assertIsNone(visitor.get_cookie("campus_device"))
        self.call(copied_cookie, "/account", status=401)
        self.assertEqual(self.call(visitor, "/recover", "POST", code=recovery)["account"]["number"], number)

    def test_email_bind_login_and_existing_number(self):
        browser, number, _ = self.visitor()
        guest, other, _ = self.visitor()
        email = "student@example.invalid"

        def expect_challenge(client, purpose):
            with patch("campus.accounts.deliver") as deliver:
                self.call(client, "/email/send", "POST", email=email, purpose=purpose)
                code = deliver.call_args.args[1]
            with self.app.app_context(), write():
                db().execute("DELETE FROM rate_events")
            return code

        code = expect_challenge(browser, "bind")
        self.call(browser, "/email/verify", "POST", status=400, email=email, purpose="login", code=code)
        bad_code = str((int(code) + 1) % 1_000_000).zfill(6)
        self.call(browser, "/email/verify", "POST", status=400, email=email, purpose="bind", code=bad_code)
        bound = self.call(browser, "/email/verify", "POST", email=email, purpose="bind", code=code)
        self.assertEqual(bound["account"]["number"], number)
        self.call(browser, "/email/verify", "POST", status=400, email=email, purpose="bind", code=code)
        fresh = self.app.test_client()
        self.assertIsNone(self.call(fresh, "/bootstrap")["account"])
        login = expect_challenge(fresh, "login")
        self.assertEqual(self.call(fresh, "/email/verify", "POST", email=email, purpose="login", code=login)["account"]["number"], number)
        self.assertEqual(self.call(browser, "/account")["account"]["number"], number)
        bind_again = expect_challenge(guest, "bind")
        result = self.call(guest, "/email/verify", "POST", email=email, purpose="bind", code=bind_again)
        self.assertEqual(result["switch_to"], number)
        self.assertEqual(self.call(guest, "/account")["account"]["number"], other)
        self.assertEqual(self.call(guest, "/email/switch", "POST")["account"]["number"], number)
        self.call(guest, "/email/switch", "POST", status=400)

    def test_publication_filter_pagination_matching_and_moderation(self):
        owner, owner_number, _ = self.visitor()
        viewer, viewer_number, _ = self.visitor()
        admin = self.admin()
        image = io.BytesIO()
        Image.new("RGB", (1300, 800), "#224468").save(image, "PNG")
        image.seek(0)
        found = self.call(owner, "/items/found", "POST", status=201, upload={"image": (image, "test.png")}, **DETAILS)
        lost = self.call(viewer, "/items/lost", "POST", status=201, **DETAILS)
        self.assertEqual(lost["similar"][0]["id"], found["id"])
        found_url = f"/items/found/{found['id']}"
        self.assertLessEqual(len(self.call(viewer, found_url + "/image")), 300_000)
        self.call(viewer, f"/favorites/found/{found['id']}", "PUT")
        self.assertEqual(self.call(viewer, "/favorites")["items"][0]["id"], found["id"])
        self.assertEqual(self.call(viewer, "/items/lost?q=蓝色+雨伞&area_id=zhengxin&date_start=2026-11-19&date_end=2026-11-21")["total"], 1)
        self.assertEqual(self.call(viewer, "/items/lost?q=蓝色雨伞")["total"], 1)
        self.assertEqual(self.call(viewer, "/items/lost?date_start=2026-11-21")["total"], 0)
        with self.app.app_context(), write():
            stamp = now()
            db().execute("UPDATE users SET credit=80 WHERE number=?", (owner_number,))
            db().executemany("""INSERT INTO found_items(user_id,tag,features,created_at,updated_at,expires_at)
                              VALUES (?,'雨具','分页验收',?,?,?)""",
                             [(viewer_number, stamp + 1, stamp, stamp + DAY)] * 40)
        page1 = self.call(viewer, "/items/found?tag=雨具&page=1")
        page2 = self.call(viewer, "/items/found?tag=雨具&page=2")
        self.assertEqual((len(page1["items"]), len(page2["items"]), page1["total"]), (40, 1, 41))
        self.assertEqual(page1["items"][0]["id"], found["id"])
        self.assertNotEqual(self.call(viewer, "/items/found?sort=latest")["items"][0]["id"], found["id"])
        message = self.call(viewer, "/chat", "POST", status=201, body="启事线索", ref_kind="found", ref_id=found["id"])
        self.call(admin, "/admin/content", "POST", kind="found", target_id=found["id"], action="hide", reason="验收")
        self.call(viewer, found_url, status=404)
        self.call(owner, found_url + "/image", status=404)
        self.assertEqual(self.call(viewer, f"/chat?around={message['id']}")["messages"][0]["reference"]["state"], "hidden")
        self.call(admin, "/admin/content", "POST", kind="found", target_id=found["id"], action="restore", reason="验收")
        self.call(viewer, found_url)
        self.app.config["IMAGE_MIN_FREE_BYTES"] = 10**18
        self.call(owner, "/items/found", "POST", status=507, upload={"image": (io.BytesIO(b"x"), "x.png")}, **DETAILS)
        self.call(owner, "/items/found", "POST", status=201, **DETAILS)

    def test_chats_mentions_and_private_permissions(self):
        sender, sender_number, _ = self.visitor()
        receiver, receiver_number, _ = self.visitor()
        stranger, _, _ = self.visitor()
        admin = self.admin()
        public = self.call(receiver, "/chat")
        self.call(admin, "/admin/rules", "PUT", term="待审核", action="review")
        pending = self.call(sender, "/chat", "POST", status=201, body=f"@{receiver_number} 待审核")
        self.assertEqual(pending["status"], "pending")
        self.assertEqual(self.call(receiver, "/notifications")["mention_unread"], 0)
        self.call(admin, "/admin/content", "POST", kind="chat", target_id=pending["id"], action="approve", reason="核验通过")
        incremental = self.call(receiver, f"/chat?cursor={public['cursor']}")
        self.assertEqual(incremental["messages"][0]["id"], pending["id"])
        self.assertEqual(self.call(receiver, "/mentions")["earliest"], pending["id"])
        self.call(receiver, f"/mentions/{pending['id']}/read", "POST")
        self.assertEqual(self.call(receiver, "/notifications")["mention_unread"], 0)
        reply = self.call(receiver, "/chat", "POST", status=201, body=f"@{sender_number} 收到", reply_id=pending["id"])
        around = self.call(sender, f"/chat?around={reply['id']}")
        self.assertEqual(around["messages"][-1]["reply"]["id"], pending["id"])
        private = self.call(sender, "/private", "POST", status=201, body="仅验收双方可见", other=receiver_number)
        path = f"/private/{private['id']}"
        self.assertEqual(self.call(receiver, "/private")["conversations"][0]["unread"], 1)
        self.assertEqual(self.call(receiver, path)["messages"][0]["id"], private["message_id"])
        self.call(stranger, path, status=404)
        self.call(stranger, path, "POST", status=404, body="第三人")
        self.call(stranger, path + "/read", "POST", status=404, through=private["message_id"])
        self.call(receiver, path + "/read", "POST", through=private["message_id"])
        self.assertEqual(self.call(receiver, "/notifications")["private_unread"], 0)
        unreported = self.call(sender, path, "POST", status=201, body="另一条未举报的消息")
        self.call(receiver, f"/private/blocks/{sender_number}", "PUT")
        self.call(sender, path, "POST", status=403, body="无法投递")
        self.call(receiver, "/reports", "POST", status=201, kind="private", target_id=private["message_id"], reason="验收")
        self.call(stranger, "/reports", "POST", status=404, kind="private", target_id=unreported["message_id"], reason="无权")
        records = self.call(admin, "/admin/moderation")["reports"]
        self.assertEqual([record["target"]["body"] for record in records], ["仅验收双方可见"])
        self.call(admin, path, status=401)

    def test_pin_publication_edit_and_nearby_filter(self):
        browser, _, _ = self.visitor()
        viewer, _, _ = self.visitor()
        details = {**DETAILS, "area_id": ""}
        pin = {"longitude": 120.663459, "latitude": 29.999082}
        for kind in ("lost", "found"):
            path = f"/items/{kind}"
            self.call(browser, path, "POST", status=400, **details, longitude=pin["longitude"])
            self.call(browser, path, "POST", status=400, **details, longitude="NaN", latitude=pin["latitude"])
            self.call(browser, path, "POST", status=400, **details, longitude=181, latitude=pin["latitude"])
            item = self.call(browser, path, "POST", status=201, **details, **pin)
            far_pin = {**pin, "latitude": pin["latitude"] + 0.01}
            self.call(browser, path, "POST", status=201, **details, **far_pin)
            self.call(browser, path, "POST", status=201, **DETAILS)
            self.assertIsNone(item["area_id"])
            item_path = f"{path}/{item['id']}"
            result = self.call(viewer, item_path)
            self.assertEqual({key: result[key] for key in pin}, pin)
            query = f"{path}?longitude={pin['longitude']}&latitude={pin['latitude'] + 0.001}"
            self.assertEqual([row["id"] for row in self.call(viewer, query)["items"]], [item["id"]])
            updated = self.call(browser, item_path, "PATCH", **details)
            self.assertEqual({key: updated[key] for key in pin}, pin)
            self.call(browser, item_path, "PATCH", **details, longitude="", latitude="")
            self.assertEqual(self.call(viewer, query)["total"], 0)

    def test_claim_handoff_credit_and_expiration_cleanup(self):
        owner, owner_number, _ = self.visitor()
        first, first_number, _ = self.visitor()
        second, _, _ = self.visitor()
        found = self.call(owner, "/items/found", "POST", status=201, **DETAILS)
        path = f"/items/found/{found['id']}"
        self.call(first, path + "/claims", "POST", status=201, evidence="私有凭据一")
        self.call(second, path + "/claims", "POST", status=201, evidence="私有凭据二")
        one_claim = self.call(first, path)["claims"]
        self.assertEqual([row["evidence"] for row in one_claim], ["私有凭据一"])
        two_claims = self.call(owner, path)["claims"]
        self.assertEqual(len(two_claims), 2)
        chosen = f"/claims/{one_claim[0]['id']}/action"
        self.call(second, chosen, "POST", status=403, action="propose")
        self.call(owner, chosen, "POST", action="approve")
        self.call(owner, f"/claims/{two_claims[0]['id']}/action", "POST", status=409, action="approve")
        self.call(owner, chosen, "POST", action="propose", handoff_at="2026-11-22T18:00", area_id="west-gate")
        self.call(owner, chosen, "POST", status=409, action="return")
        old_plan = self.call(first, path)["claims"][0]["proposal"]
        self.call(owner, chosen, "POST", action="propose", handoff_at="2026-11-22T18:00", longitude=120.66, latitude=30)
        claim = self.call(first, path)["claims"][0]
        self.assertIsNone(claim["area_id"])
        self.assertEqual((claim["longitude"], claim["latitude"]), (120.66, 30))
        plan = claim["proposal"]
        self.assertEqual(plan, proposal_key(claim))
        self.call(first, chosen, "POST", status=409, action="confirm_plan", proposal=old_plan)
        self.call(first, chosen, "POST", status=409, action="confirm_plan", proposal="old")
        self.call(first, chosen, "POST", action="confirm_plan", proposal=plan)
        self.call(owner, chosen, "POST", action="return")
        self.call(first, chosen, "POST", action="receive")
        self.call(first, chosen, "POST", action="receive")
        self.assertEqual(self.call(owner, "/account")["account"]["credit"], 65)
        self.assertEqual(self.call(first, "/account")["account"]["credit"], 65)
        self.assertEqual(self.call(second, "/account")["account"]["credit"], 60)
        self.assertEqual(self.call(first, path)["status"], "returned")
        self.call(first, f"/favorites/found/{found['id']}", "PUT")
        message = self.call(first, "/chat", "POST", status=201, body="到期测试", ref_kind="found", ref_id=found["id"])
        with self.app.app_context(), write():
            db().execute("UPDATE found_items SET expires_at=? WHERE id=?", (now() - 1, found["id"]))
        self.call(first, path, status=404)
        self.assertEqual(self.call(first, "/favorites")["items"][0]["availability"], "expired")
        self.assertEqual(self.call(owner, path)["availability"], "expired")
        with self.app.app_context(), write():
            db().execute("UPDATE found_items SET expires_at=? WHERE id=?", (now() - DAY * 8, found["id"]))
        runner = self.app.test_cli_runner()
        for _ in range(2):
            result = runner.invoke(args=["cleanup"])
            self.assertEqual(result.exit_code, 0, repr(result.exception))
        self.assertFalse(self.call(first, "/favorites")["items"])
        self.assertEqual(self.call(first, f"/chat?around={message['id']}")["messages"][0]["reference"]["state"], "expired")
        with self.app.app_context():
            self.assertIsNone(one("SELECT id FROM claims WHERE item_id=?", (found["id"],)))
            self.assertEqual(one("SELECT count(*) FROM credit_events WHERE user_id IN (?,?)", (owner_number,first_number))[0], 2)

    def test_public_profile_and_optional_chat_requirements(self):
        owner, owner_number, _ = self.visitor()
        peer, peer_number, _ = self.visitor()
        self.call(owner, "/account/profile", "PATCH", nickname="正心同学", contact="QQ 123456")
        self.call(peer, "/account/profile", "PATCH", nickname="创智同学")
        found = self.call(owner, "/items/found", "POST", status=201, **DETAILS)
        path = f"/items/found/{found['id']}"
        detail = self.call(peer, path)
        self.assertEqual((detail["author_nickname"], detail["author_contact"]), ("正心同学", "QQ 123456"))
        card = self.call(peer, "/items/found")["items"][0]
        self.assertEqual(card["author_nickname"], "正心同学")
        self.assertNotIn("author_contact", card)
        self.call(owner, "/account/profile", "PATCH", contact="")
        self.assertEqual(self.call(peer, path)["author_contact"], "")
        public = self.call(owner, "/chat", "POST", status=201, body="昵称验收")
        around = self.call(peer, f"/chat?around={public['id']}")
        self.assertEqual(around["messages"][0]["sender_nickname"], "正心同学")
        sent = self.call(owner, "/private", "POST", status=201, body="私信验收", other=peer_number)
        conversation = f"/private/{sent['id']}"
        history = self.call(peer, conversation)
        self.assertEqual(history["messages"][0]["sender_nickname"], "正心同学")
        self.assertEqual(self.call(owner, "/private")["conversations"][0]["other_nickname"], "创智同学")
        self.app.config["REQUIRE_CHAT_PROFILE"] = True
        self.assertFalse(self.call(owner, "/account")["account"]["chat_allowed"])
        self.call(owner, "/chat", status=403)
        self.call(owner, "/chat", "POST", status=403, body="资料不齐")
        self.call(peer, conversation, status=403)
        self.call(peer, conversation, "POST", status=403, body="资料不齐")
        self.call(peer, path)
        with self.app.app_context(), write():
            db().execute("UPDATE users SET email='checked@example.invalid' WHERE number=?", (owner_number,))
        self.assertTrue(self.call(owner, "/account")["account"]["chat_allowed"])
        self.call(owner, "/chat", "POST", status=201, body="资料齐备")
        self.call(owner, conversation)
        self.call(owner, "/account/profile", "PATCH", nickname="")
        self.call(owner, conversation, status=403)

    def test_item_report_reaches_admin_and_prevents_duplicates(self):
        owner, _, _ = self.visitor()
        viewer, _, _ = self.visitor()
        admin = self.admin()
        for kind in ("found", "lost"):
            item = self.call(owner, f"/items/{kind}", "POST", status=201, **DETAILS)
            report = {"kind":kind, "target_id":item["id"], "reason":"虚假或误导信息 · 验收说明"}
            self.app.config["REQUIRE_CHAT_PROFILE"] = True
            self.call(owner, "/reports", "POST", status=403, **report)
            self.call(viewer, "/reports", "POST", status=201, **report)
            self.call(viewer, "/reports", "POST", status=409, **report)
            record = self.call(admin, "/admin/moderation")["reports"][0]
            self.assertEqual((record["kind"], record["target_id"], record["reason"]),
                             (kind, item["id"], report["reason"]))
            self.call(admin, "/admin/content", "POST", kind=kind, target_id=item["id"], action="hide", reason="审核验收")
            token = admin.get("/api/admin/session").json["csrf"]
            resolved = admin.post(f"/api/admin/reports/{record['id']}", headers={"X-CSRF-Token":token},
                                  json={"status":"resolved", "reason":"审核已完成"})
            self.assertEqual(resolved.status_code, 200)
            self.call(viewer, f"/items/{kind}/{item['id']}", status=404)
            self.assertFalse(self.call(admin, "/admin/moderation")["reports"])

    def test_maps_backup_and_restore(self):
        owner, number, _ = self.visitor()
        admin = self.admin()
        catalog = self.call(owner, "/maps")
        plan_map = next(entry for entry in catalog["maps"] if entry["kind"] == "plan")
        self.assertTrue(plan_map["points"])
        self.assertGreater(len(self.call(owner, plan_map["url"].removeprefix("/api"))), 2000)
        builtin = next(entry for entry in catalog["maps"] if entry["kind"] == "model")
        model_path = builtin["url"].removeprefix("/api")
        payload = self.call(owner, model_path)
        _, _, _, json_length, _ = struct.unpack_from("<4sIII4s", payload)
        document = json.loads(payload[20:20 + json_length])
        anchors = {node["name"]: node["extras"]["label_anchor"] for node in document["nodes"]
                   if "label_anchor" in node.get("extras", {})}
        self.assertEqual({point["node"]: [point["x"], point["y"], point["z"]] for point in builtin["points"]}, anchors)
        self.assertEqual(len(builtin["points"]), 25)
        plan_ids = {point["area_id"] for point in plan_map["points"]}
        self.assertEqual({point["area_id"] for point in builtin["points"]}, plan_ids)
        west = next(node for node in document["nodes"] if node["name"] == "WestGate")
        self.assertEqual(builtin["camera"]["position"], west["translation"])
        self.assertEqual(builtin["camera"]["target"], west["extras"]["orbit_target"])
        self.assertEqual(builtin["camera"]["north"], [-1, 0])
        plan = io.BytesIO()
        Image.new("RGB", (300, 210), "white").save(plan, "PNG")
        plan.seek(0)
        new = self.call(admin, "/admin/maps", "POST", status=201, kind="plan", title="测试楼层", floor="2F",
                        upload={"file": (plan, "floor.png")})["id"]
        self.call(admin, f"/admin/maps/{new}/points/zhengxin", "PUT", x=.3, y=.6)
        self.call(admin, f"/admin/maps/{new}", "PATCH", active=True)
        hit = [item for item in self.call(owner, "/maps")["maps"] if item["id"] == new][0]
        self.assertEqual(hit["points"][0]["area_id"], "zhengxin")

        schema = json.dumps({"asset":{"version":"2.0"},"scenes":[{"nodes":[]}]}).encode()
        schema += b" " * (-len(schema) % 4)
        blob = struct.pack("<4sIII4s", b"glTF", 2, 20+len(schema), len(schema), b"JSON") + schema
        model = self.call(admin, "/admin/maps", "POST", status=201, kind="model", title="载入测试资源",
                          upload={"file": (io.BytesIO(blob), "sample.glb")})["id"]
        self.call(admin, f"/admin/maps/{model}/points/zhengxin", "PUT", node="Zhengxin")
        self.call(admin, f"/admin/maps/{model}", "PATCH", active=True)
        self.assertEqual(self.call(owner, f"/maps/{model}/file"), blob)
        self.call(owner, model_path, status=404)
        photo = io.BytesIO()
        Image.new("RGB", (20, 20), "blue").save(photo, "PNG")
        photo.seek(0)
        post = self.call(owner, "/items/lost", "POST", status=201, upload={"image": (photo, "item.png")}, **DETAILS)
        config = self.root / "env"
        config.write_text("FIXTURE=1\n", encoding="utf-8")
        runner = self.app.test_cli_runner()
        backup = runner.invoke(args=["backup", "--config", str(config)])
        self.assertEqual(backup.exit_code, 0, repr(backup.exception))
        snapshot = backup.output.strip()
        self.assertRegex(snapshot, r"^\d{8}T\d{6}Z-[a-f0-9]{8}$")
        again = runner.invoke(args=["backup", "--config", str(config)])
        self.assertEqual(again.exit_code, 0, repr(again.exception))
        self.assertEqual(len(list((self.root / "backup/blobs").iterdir())), 5)
        self.call(owner, f"/items/lost/{post['id']}/action", "POST", action="withdraw")
        self.call(owner, f"/items/lost/{post['id']}", status=404)
        restored = runner.invoke(args=["restore", snapshot, "--offline"])
        self.assertEqual(restored.exit_code, 0, repr(restored.exception))
        self.assertEqual(self.call(owner, "/account")["account"]["number"], number)
        self.call(owner, f"/items/lost/{post['id']}/image")
        self.call(admin, f"/admin/maps/{builtin['id']}", "PATCH", active=True)
        self.assertEqual(self.call(owner, model_path), payload)


if __name__ == "__main__":
    unittest.main()
