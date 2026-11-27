import re
from datetime import datetime
from math import cos, radians, sin
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, request, send_from_directory

from .assets import check_image_space, staged, webp
from .core import (
    Problem, active_area, data_path, date_value, db, integer, map_coordinates, now, one,
    payload, queue_delete, rate, read_device, rows, setting, string, table, user, write,
)

bp = Blueprint("items", __name__)
TAGS = ("证件卡片", "电子设备", "钥匙", "衣物配饰", "书籍文具", "雨具", "水杯", "包袋", "运动用品", "其他")
STATES = {
    "found": {"open": "待认领", "review": "核验中", "handoff": "待交接", "returned": "已归还"},
    "lost": {"open": "寻找中", "recovered": "已找回"},
}
CLOSED = ("returned", "recovered")
DAY = 86400
NEARBY_HAVERSINE = sin(300 / (2 * 6_371_000)) ** 2


def item_row(kind, item_id):
    return one(
        f"""SELECT p.*,a.name AS area_name,a.aliases AS area_aliases,a.region,u.credit,
                   u.nickname AS author_nickname,u.contact AS author_contact
            FROM {table(kind)} p JOIN users u ON p.user_id=u.number
            LEFT JOIN campus_areas a ON p.area_id=a.id WHERE p.id=?""", (item_id,),
    )


def visibility(record, stamp):
    if not record:
        return "expired"
    if record["visibility"] != "visible":
        return record["visibility"]
    return "expired" if record["expires_at"] <= stamp else "visible"


def available(record, number, stamp):
    state = visibility(record, stamp)
    return state == "visible" or bool(
        record and state == "expired" and record["user_id"] == number
        and stamp < record["expires_at"] + setting("GRACE_DAYS") * DAY
    )


def access(kind, item_id, number, public_only=False):
    record = item_row(kind, item_id)
    stamp = now()
    if public_only and visibility(record, stamp) != "visible":
        raise Problem("启事已过期、撤回或下架。", 404)
    if not public_only and not available(record, number, stamp):
        raise Problem("启事已过期、撤回或下架。", 404)
    return record


def card(kind, record, number, stamp, favorited=False):
    item_id = record["id"]
    state = visibility(record, stamp)
    own = record["user_id"] == number
    info = {"kind": kind, "id": item_id, "availability": state, "favorite": bool(favorited), "own": own}
    if state != "visible" and not (own and state == "expired"):
        return info
    keys = ("tag", "features", "date_start", "date_end", "time_text", "area_id", "area_name", "longitude", "latitude",
            "place", "status", "user_id", "created_at", "expires_at", "credit", "author_nickname")
    info.update({key: record[key] for key in keys})
    info["status_label"] = STATES[kind][record["status"]]
    info["image_url"] = (
        f"/api/items/{kind}/{item_id}/image?v={record['image']}" if record["image"]
        and (record["image_expires"] or 0) > stamp else None
    )
    return info


def reference(kind, item_id):
    if not kind or not item_id:
        return None
    record = one(f"SELECT tag,visibility,expires_at FROM {table(kind)} WHERE id=?", (item_id,))
    state = visibility(record, now())
    labels = {"expired": "启事已过期", "withdrawn": "启事已撤回", "hidden": "启事已下架"}
    return {"kind": kind, "id": item_id, "state": state,
            "label": record["tag"] if state == "visible" else labels[state]}


def ref_input(data):
    kind = string(data, "ref_kind", 5)
    item_id = integer(data, "ref_id")
    if not kind and item_id is None:
        return None, None
    if not kind or item_id is None:
        raise Problem("启事引用不完整。")
    access(kind, item_id, None, public_only=True)
    return kind, item_id


def terms_of(text):
    synonyms = setting("SEARCH_SYNONYMS")
    labels = {word for key, aliases in synonyms.items() for word in (key, *aliases)}
    compound = [re.escape(word) for word in sorted(labels, key=len, reverse=True) if len(word) > 1]
    splitter = re.compile("(" + "|".join(compound) + ")") if compound else None
    tokens = re.findall(r"[^\W_]+", text.casefold())
    tokens = [part for token in tokens for part in (splitter.split(token) if splitter and token not in labels else [token]) if part]
    groups = []
    for term in list(dict.fromkeys(tokens))[:12]:
        variants = {term}
        if term in synonyms:
            variants.update(synonyms[term])
        for key, aliases in synonyms.items():
            if term in aliases:
                variants.add(key)
                variants.update(aliases)
        groups.append((term, variants))
    return groups


def query_cards(kind, number, args):
    name = table(kind)
    stamp = now()
    page = integer(args, "page", 1, maximum=1_000_000)
    filters = ["p.visibility='visible'", "p.expires_at>?"]
    values = [stamp]
    mode = args.get("state", "active")
    if mode == "closed":
        filters.append("p.status IN ('returned','recovered')")
    elif mode == "active":
        filters.append("p.status NOT IN ('returned','recovered')")
    elif mode != "all":
        raise Problem("状态筛选无效。")
    for key in ("tag", "area_id"):
        value = string(args, key, 50)
        if value:
            filters.append(f"p.{key}=?")
            values.append(value)
    longitude, latitude = map_coordinates(args)
    if longitude is not None:
        latitude_radians = radians(latitude)
        latitude_cosine = cos(latitude_radians)

        def nearby(lng, lat):
            if lng is None or lat is None:
                return False
            lat = radians(lat)
            distance = sin((lat - latitude_radians) / 2) ** 2
            distance += latitude_cosine * cos(lat) * sin(radians(lng - longitude) / 2) ** 2
            return distance <= NEARBY_HAVERSINE

        db().create_function("nearby", 2, nearby, deterministic=True)
        filters.append("nearby(coalesce(p.longitude,a.longitude),coalesce(p.latitude,a.latitude))")
    place = string(args, "place", 80)
    if place:
        filters.append("instr(lower(p.place||' '||coalesce(a.name,'')||' '||coalesce(a.aliases,'')),lower(?))>0")
        values.append(place)
    start, end = date_value(args, "date_start"), date_value(args, "date_end")
    if start and end and end < start:
        raise Problem("结束日期不能早于开始日期。")
    if start:
        filters.append("p.date_end>=?")
        values.append(start)
    if end:
        filters.append("p.date_start<=?")
        values.append(end)

    groups = terms_of(string(args, "q", 100)) if kind == "lost" else []
    if groups:
        def relevance(content):
            text = content.casefold()
            score = 0
            for term, variants in groups:
                if term in text:
                    score += 3
                elif any(value in text for value in variants):
                    score += 2
                else:
                    return 0
            return score

        db().create_function("relevance", 1, relevance, deterministic=True)
    search = "relevance(p.features||' '||p.tag||' '||p.place||' '||coalesce(a.name,'')||' '||coalesce(a.aliases,'')||' '||p.time_text)" if groups else "0"
    base = f"""FROM {name} p JOIN users u ON p.user_id=u.number
               LEFT JOIN campus_areas a ON p.area_id=a.id WHERE {' AND '.join(filters)}
               {'AND ' + search + '>0' if groups else ''}"""
    total = one(f"SELECT count(*) {base}", values)[0]
    latest = args.get("sort") == "latest"
    priority = setting("CREDIT_PRIORITY")
    sorting = "" if latest else f"score DESC,(u.credit>={priority}) DESC,"
    records = rows(
        f"""SELECT p.*, a.name AS area_name, u.credit, u.nickname AS author_nickname, {search} AS score,
               EXISTS(SELECT 1 FROM favorites f WHERE f.user_id=? AND f.kind=? AND f.item_id=p.id) AS favorite
               {base} ORDER BY {sorting}p.created_at DESC,p.id DESC LIMIT 40 OFFSET ?""",
        (number, kind, *values, (page - 1) * 40),
    )
    return {"items": [card(kind, row, number, stamp, row["favorite"]) for row in records],
            "page": page, "pages": max(1, (total + 39) // 40), "total": total}


def similar(kind, record, number):
    opposite = "lost" if kind == "found" else "found"
    stamp = now()
    candidates = rows(
        f"""SELECT p.*,u.credit,a.name AS area_name,u.nickname AS author_nickname,
               (CASE WHEN p.date_start<=? AND p.date_end>=? THEN 4 ELSE 0 END
                + CASE WHEN p.area_id=? THEN 4 WHEN a.region<>'' AND a.region=? THEN 2 ELSE 0 END
                + CASE WHEN p.place<>'' AND ?<>'' AND (instr(p.place,?)>0 OR instr(?,p.place)>0) THEN 2 ELSE 0 END
                + CASE WHEN p.time_text<>'' AND ?<>'' AND
                           (instr(p.time_text,?)>0 OR instr(?,p.time_text)>0) THEN 1 ELSE 0 END) AS score,
               EXISTS(SELECT 1 FROM favorites f WHERE f.user_id=? AND f.kind=? AND f.item_id=p.id) AS favorite
               FROM {table(opposite)} p JOIN users u ON p.user_id=u.number LEFT JOIN campus_areas a ON a.id=p.area_id
               WHERE p.visibility='visible' AND p.expires_at>? AND p.tag=? AND p.status NOT IN ('returned','recovered')
               ORDER BY score DESC,p.created_at DESC,p.id DESC LIMIT 5""",
        (record["date_end"], record["date_start"], record["area_id"], record["region"],
         *([record["place"]] * 3), *([record["time_text"]] * 3), number, opposite, stamp, record["tag"]),
    )
    return [card(opposite, row, number, stamp, row["favorite"]) for row in candidates]


def details(kind, record, number):
    favorite = one("SELECT 1 FROM favorites WHERE user_id=? AND kind=? AND item_id=?", (number, kind, record["id"]))
    result = card(kind, record, number, now(), favorite)
    if result["availability"] == "visible":
        result["author_contact"] = record["author_contact"]
    if kind == "found":
        claims = rows(
            """SELECT c.*,a.name AS area_name FROM claims c LEFT JOIN campus_areas a ON c.area_id=a.id
               WHERE c.item_id=? AND (?=? OR c.claimant=?) ORDER BY c.id DESC""",
            (record["id"], number, record["user_id"], number),
        )
        result["claims"] = [dict(row, proposal=proposal_key(row)) for row in claims]
    result["similar"] = similar(kind, record, number) if result["availability"] == "visible" else []
    return result


def fields(data):
    tag = string(data, "tag", 40, True)
    if tag not in TAGS:
        raise Problem("请选择一个有效的分类。")
    start = date_value(data, "date_start")
    end = date_value(data, "date_end")
    time_text = string(data, "time_text", 100)
    if end and not start or start and end and end < start:
        raise Problem("请检查开始和结束日期。")
    if not start and not time_text:
        raise Problem("请填写大致日期或文字时间。")
    area_id = string(data, "area_id", 64) or None
    active_area(area_id)
    return (tag, string(data, "features", 1800, True), start, end or start, time_text,
            area_id, string(data, "place", 160))


@bp.get("/items/<kind>")
def listing(kind):
    return jsonify(**query_cards(kind, user(), request.args))


@bp.get("/items/<kind>/<int:item_id>")
def detail(kind, item_id):
    number = user()
    return jsonify(details(kind, access(kind, item_id, number), number))


@bp.get("/items/<kind>/<int:item_id>/image")
def image(kind, item_id):
    device = read_device()
    record = access(kind, item_id, device["user_id"] if device else None)
    if not record["image"] or record["image_expires"] <= now():
        raise Problem("图片已到期或被移除。", 404)
    return send_from_directory(data_path("images"), record["image"], mimetype="image/webp")


def save_item(kind, item_id=None):
    number = user()
    name = table(kind)
    data = payload()
    values = fields(data)
    has_pin = "longitude" in data or "latitude" in data
    coordinates = map_coordinates(data)
    if len(request.files) > 1 or len(request.files.getlist("image")) > 1:
        raise Problem("每条启事只接受一张物品图片。")
    upload = request.files.get("image")
    image_content = None
    if upload and upload.filename:
        check_image_space()
        image_content = webp(upload)
    with staged(image_content, "images", ".webp") as (filename, install):
        with write():
            stamp = now()
            rate(f"item:{number}", 25, 600)
            expire_image = stamp + setting("IMAGE_DAYS") * DAY if filename else None
            if item_id is None:
                item_id = db().execute(
                    f"""INSERT INTO {name}(tag,features,date_start,date_end,time_text,area_id,place,longitude,latitude,
                        image,image_expires,user_id,created_at,updated_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (*values, *coordinates, filename, expire_image, number, stamp, stamp, stamp + setting("ITEM_DAYS") * DAY),
                ).lastrowid
            else:
                record = access(kind, item_id, number)
                if record["user_id"] != number:
                    raise Problem("只有发布者能编辑。", 403)
                if not has_pin:
                    coordinates = record["longitude"], record["latitude"]
                if filename or data.get("remove_image") in ("1", True):
                    queue_delete(record["image"])
                else:
                    filename, expire_image = record["image"], record["image_expires"]
                db().execute(
                    f"""UPDATE {name} SET tag=?,features=?,date_start=?,date_end=?,time_text=?,area_id=?,place=?,longitude=?,latitude=?,
                        image=?,image_expires=?,updated_at=? WHERE id=?""",
                    (*values, *coordinates, filename, expire_image, stamp, item_id),
                )
            install()
    return jsonify(details(kind, item_row(kind, item_id), number)), 201 if request.method == "POST" else 200


@bp.post("/items/<kind>")
def publish(kind):
    return save_item(kind)


@bp.patch("/items/<kind>/<int:item_id>")
def edit(kind, item_id):
    return save_item(kind, item_id)


@bp.post("/items/<kind>/<int:item_id>/action")
def item_action(kind, item_id):
    number = user()
    name = table(kind)
    action = string(payload(), "action", 16, True)
    stamp = now()
    with write():
        record = access(kind, item_id, number)
        if record["user_id"] != number:
            raise Problem("只有发布者能执行此操作。", 403)
        if action == "withdraw":
            db().execute(f"UPDATE {name} SET visibility='withdrawn',updated_at=? WHERE id=?", (stamp, item_id))
        elif action == "renew" and record["status"] not in CLOSED:
            db().execute(f"UPDATE {name} SET expires_at=?,updated_at=? WHERE id=?",
                         (stamp + setting("ITEM_DAYS") * DAY, stamp, item_id))
        elif action == "close" and kind == "lost" and record["status"] == "open" and record["expires_at"] > stamp:
            db().execute("UPDATE lost_items SET status='recovered',expires_at=min(expires_at,?),updated_at=? WHERE id=?",
                         (stamp + setting("CLOSED_DAYS") * DAY, stamp, item_id))
        else:
            raise Problem("当前状态无法执行该操作。", 409)
    return jsonify(ok=True)


@bp.put("/favorites/<kind>/<int:item_id>")
@bp.delete("/favorites/<kind>/<int:item_id>")
def toggle_favorite(kind, item_id):
    number = user()
    table(kind)
    favorited = request.method == "PUT"
    with write():
        if favorited:
            access(kind, item_id, number, public_only=True)
            db().execute("INSERT OR IGNORE INTO favorites VALUES (?,?,?,?)", (number, kind, item_id, now()))
        else:
            db().execute("DELETE FROM favorites WHERE user_id=? AND kind=? AND item_id=?", (number, kind, item_id))
    return jsonify(favorite=favorited)


@bp.get("/favorites")
@bp.get("/my-items")
def personal_items():
    number = user()
    stamp = now()
    page = integer(request.args, "page", 1, maximum=1_000_000)
    favorite = request.path.endswith("/favorites")
    if favorite:
        base, args = "SELECT kind,item_id,created_at FROM favorites WHERE user_id=?", (number,)
    else:
        base = """SELECT 'found' kind,id item_id,created_at FROM found_items WHERE user_id=?
                  UNION ALL SELECT 'lost',id,created_at FROM lost_items WHERE user_id=?"""
        args = (number, number)
    results = rows(f"SELECT * FROM ({base}) ORDER BY created_at DESC,kind,item_id DESC LIMIT 41 OFFSET ?", (*args, (page - 1) * 40))
    items = []
    for row in results[:40]:
        record = item_row(row["kind"], row["item_id"])
        if record:
            items.append(card(row["kind"], record, number, stamp, favorite))
    return jsonify(items=items, page=page, more=len(results) > 40)


def add_credit(number, change, reason, key):
    previous = one("SELECT credit FROM users WHERE number=?", (number,))
    if not previous:
        raise Problem("找不到该编号。", 404)
    adjusted = max(0, min(100, previous["credit"] + change))
    inserted = db().execute(
        "INSERT OR IGNORE INTO credit_events(user_id,delta,reason,event_key,created_at) VALUES (?,?,?,?,?)",
        (number, adjusted - previous["credit"], reason, key, now()),
    )
    if inserted.rowcount:
        db().execute("UPDATE users SET credit=? WHERE number=?", (adjusted, number))


@bp.post("/items/found/<int:item_id>/claims")
def claim(item_id):
    number = user()
    evidence = string(payload(), "evidence", 800, True)
    stamp = now()
    with write():
        record = access("found", item_id, number, public_only=True)
        if number == record["user_id"] or record["status"] not in ("open", "review"):
            raise Problem("该启事当前无法申请认领。", 409)
        rate(f"claim:{number}", 10, 3600)
        if one("SELECT 1 FROM claims WHERE item_id=? AND claimant=? AND status='pending'", (item_id, number)):
            raise Problem("已有一笔待核验申请。", 409)
        db().execute("INSERT INTO claims(item_id,claimant,evidence,created_at,updated_at) VALUES (?,?,?,?,?)",
                     (item_id, number, evidence, stamp, stamp))
        db().execute("UPDATE found_items SET status='review',updated_at=? WHERE id=?", (stamp, item_id))
    return jsonify(ok=True), 201


@bp.get("/claims")
def my_claims():
    number = user()
    result = rows(
        """SELECT c.id,p.id AS item_id,p.user_id,p.tag,c.claimant,c.status FROM claims c JOIN found_items p ON p.id=c.item_id
           WHERE (p.user_id=? OR c.claimant=?) AND p.visibility='visible' AND p.expires_at>? ORDER BY c.updated_at DESC LIMIT 100""",
        (number, number, now()),
    )
    return jsonify(items=[dict(row) for row in result])


def complete_handoff(claim_row, owner, stamp):
    first, second = sorted((owner, claim_row["claimant"]))
    claim_id = claim_row["id"]
    db().execute("UPDATE claims SET status='complete',updated_at=? WHERE id=?", (stamp, claim_id))
    db().execute("UPDATE found_items SET status='returned',expires_at=min(expires_at,?),updated_at=? WHERE id=?",
                 (stamp + setting("CLOSED_DAYS") * DAY, stamp, claim_row["item_id"]))
    prior = one("SELECT 1 FROM handoff_rewards WHERE first_user=? AND second_user=? AND awarded_at>?",
                (first, second, stamp - setting("CREDIT_PAIR_DAYS") * DAY))
    if not prior:
        db().execute("INSERT INTO handoff_rewards VALUES (?,?,?,?)", (claim_id, first, second, stamp))
        for number in (first, second):
            add_credit(number, 5, "双方确认归还", f"handoff:{claim_id}")


@bp.post("/claims/<int:claim_id>/action")
def claim_action(claim_id):
    number = user()
    data = payload()
    action = string(data, "action", 20, True)
    stamp = now()
    with write():
        record = one("SELECT * FROM claims WHERE id=?", (claim_id,))
        if not record:
            raise Problem("找不到该认领记录。", 404)
        post = access("found", record["item_id"], number, public_only=True)
        owner = post["user_id"]
        claimant = record["claimant"]
        if number not in (owner, claimant):
            raise Problem("只有认领双方可以操作。", 403)
        status = record["status"]
        if status == "pending" and action in ("approve", "reject", "withdraw"):
            if (action == "withdraw" and number != claimant) or (action != "withdraw" and number != owner):
                raise Problem("当前账号无法执行此操作。", 403)
            if action == "approve":
                if post["status"] not in ("open", "review"):
                    raise Problem("已通过另一笔认领。", 409)
                db().execute("UPDATE claims SET status='approved',updated_at=? WHERE id=?", (stamp, claim_id))
                db().execute("UPDATE claims SET status='rejected',updated_at=? WHERE item_id=? AND status='pending'",
                             (stamp, record["item_id"]))
                next_state = "handoff"
            else:
                db().execute("UPDATE claims SET status=?,updated_at=? WHERE id=?",
                             ("rejected" if action == "reject" else "withdrawn", stamp, claim_id))
                pending = one("SELECT 1 FROM claims WHERE item_id=? AND status='pending'", (record["item_id"],))
                next_state = "review" if pending else "open"
            db().execute("UPDATE found_items SET status=?,updated_at=? WHERE id=?", (next_state, stamp, record["item_id"]))
        elif status == "approved" and action == "withdraw" and number == claimant and not record["owner_confirmed"]:
            db().execute("UPDATE claims SET status='withdrawn',updated_at=? WHERE id=?", (stamp, claim_id))
            db().execute("UPDATE found_items SET status='open',updated_at=? WHERE id=?", (stamp, record["item_id"]))
        elif status == "approved" and action == "propose" and not record["owner_confirmed"]:
            area_id = string(data, "area_id", 64) or None
            active_area(area_id, handoff=True)
            place = string(data, "place", 160)
            longitude, latitude = map_coordinates(data)
            if not area_id and not place and longitude is None:
                raise Problem("请填写公共交接点。")
            handoff_at = string(data, "handoff_at", 16, True)
            try:
                dt = datetime.strptime(handoff_at, "%Y-%m-%dT%H:%M").replace(tzinfo=ZoneInfo("Asia/Shanghai"))
                formatted = dt.isoformat(timespec="minutes")
            except ValueError:
                raise Problem("请选择有效的交接日期和时间。") from None
            db().execute("""UPDATE claims SET area_id=?,place=?,longitude=?,latitude=?,handoff_at=?,proposed_by=?,
                         plan_confirmed=0,updated_at=? WHERE id=?""",
                         (area_id, place, longitude, latitude, formatted, number, stamp, claim_id))
        elif status == "approved" and action == "confirm_plan" and record["proposed_by"] not in (None, number):
            if string(data, "proposal", 300, True) != proposal_key(record):
                raise Problem("交接安排已变更，请刷新后确认。", 409)
            db().execute("UPDATE claims SET plan_confirmed=1,updated_at=? WHERE id=?", (stamp, claim_id))
        elif status == "approved" and action == "return" and number == owner and record["plan_confirmed"]:
            db().execute("UPDATE claims SET owner_confirmed=1,updated_at=? WHERE id=?", (stamp, claim_id))
        elif status == "approved" and action == "receive" and number == claimant and record["owner_confirmed"]:
            complete_handoff(record, owner, stamp)
        elif status == "complete" and action == "receive" and number == claimant:
            pass
        else:
            raise Problem("认领状态已变化，当前无法执行该操作。", 409)
    return jsonify(ok=True)


def proposal_key(row):
    keys = ("proposed_by", "area_id", "place", "handoff_at", "updated_at")
    proposal = "|".join(str(row[key] or "") for key in keys)
    if row["longitude"] is not None:
        proposal += f"|{row['longitude']}|{row['latitude']}"
    return proposal
