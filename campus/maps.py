import json
import re
import struct
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from flask import Blueprint, Response, current_app, jsonify, request, send_file

from .assets import check_image_space, staged, webp
from .core import Problem, active_area, data_path, db, now, one, parse_coordinate, rows, setting, string, write
from .items import TAGS

bp = Blueprint("maps", __name__)
GUIDE_URL = "https://ic.hdu.edu.cn/2026/0916/c14110a300409/page.htm"
GUIDE_FILE = "hdu-guide-2026.webp"
MODEL_FILE = "hdu-shaoxing-campus-v1.glb"
BUNDLED_MAPS = (GUIDE_FILE, MODEL_FILE)


def resource_file(filename):
    file = data_path("maps") / filename
    if not file.is_file() and filename in BUNDLED_MAPS:
        return Path(current_app.root_path) / "resources" / filename
    return file


def center():
    try:
        longitude, latitude = map(float, setting("AMAP_CENTER").split(","))
        if -180 <= longitude <= 180 and -90 <= latitude <= 90:
            return [longitude, latitude]
    except ValueError:
        pass
    return None


def catalog():
    areas = rows("SELECT * FROM campus_areas WHERE active=1 ORDER BY handoff DESC,rowid")
    maps = [map_record(row) for row in rows("SELECT * FROM campus_maps WHERE active=1 ORDER BY id DESC")]
    coords = center()
    key = setting("AMAP_KEY") if setting("AMAP_SECURITY_CODE") and coords else ""
    return {"areas": [dict(row) for row in areas], "maps": maps, "tags": TAGS,
            "amap": {"key": key, "center": coords} if key else None}


def map_record(row, active_only=True):
    data = dict(row)
    data["camera"] = json.loads(row["camera"])
    data["url"] = f"/api/maps/{row['id']}/file"
    data["source"] = GUIDE_URL if row["filename"] == GUIDE_FILE else None
    data["points"] = [dict(point) for point in rows(
        """SELECT p.* FROM map_points p JOIN campus_areas a ON p.area_id=a.id
           WHERE p.map_id=? AND (?=0 OR a.active=1) ORDER BY a.rowid""", (row["id"], active_only),
    )]
    return data


@bp.get("/maps")
def maps():
    return jsonify(catalog())


@bp.get("/maps/<int:map_id>/file")
def map_file(map_id):
    row = one("SELECT kind,filename FROM campus_maps WHERE id=? AND active=1", (map_id,))
    file = resource_file(row["filename"]) if row else None
    if not file or not file.is_file():
        raise Problem("地图资源当前不可用。", 404)
    return send_file(file, mimetype="model/gltf-binary" if row["kind"] == "model" else "image/webp")


def scene_settings(raw):
    if not raw:
        return {}
    try:
        config = json.loads(raw)
        if not isinstance(config, dict) or set(config) - {"position", "target", "north"}:
            raise ValueError()
        for key, count in (("position", 3), ("target", 3), ("north", 2)):
            if key in config:
                arr = config[key]
                if not isinstance(arr, list) or len(arr) != count or any(value is None or value == "" for value in arr):
                    raise ValueError()
                config[key] = [parse_coordinate(value, -1e7, 1e7) for value in arr]
        if config.get("position") == config.get("target") and "position" in config or config.get("north") == [0, 0]:
            raise ValueError()
        return config
    except ValueError:
        raise Problem("镜头参数须为 JSON，包含 position、target 或 north 数组。") from None


def glb_file(upload):
    content = upload.stream.read(22 * 1024**2 + 1)
    if not 20 <= len(content) <= 22 * 1024**2:
        raise Problem("GLB 必须小于或等于 22 MB。")
    magic, version, length, json_length, chunk_type = struct.unpack_from("<4sIII4s", content)
    if (magic, version, length, chunk_type) != (b"glTF", 2, len(content), b"JSON") or json_length > length - 20:
        raise Problem("请上传 GLB 2.0 文件。")
    try:
        manifest = json.loads(content[20:20 + json_length])
        if manifest["asset"]["version"] != "2.0" or not manifest.get("scenes"):
            raise ValueError()
        if any("uri" in resource for key in ("buffers", "images") for resource in manifest.get(key, [])):
            raise ValueError()
        unsupported = {"KHR_draco_mesh_compression", "KHR_texture_basisu", "EXT_meshopt_compression"}
        if unsupported.intersection(manifest.get("extensionsRequired", [])):
            raise ValueError()
    except (ValueError, KeyError, TypeError, RecursionError, AttributeError):
        raise Problem("请提供自包含的 GLB，使用内嵌缓冲区和 PNG 或 JPEG 贴图。") from None
    return content


def upload_map(data, upload):
    kind = string(data, "kind", 5, True)
    title = string(data, "title", 80, True)
    building, floor = string(data, "building", 80), string(data, "floor", 40)
    if kind not in ("plan", "model") or not upload or not upload.filename:
        raise Problem("请选取有效的平面图或 GLB 文件。")
    check_image_space()
    camera = scene_settings(string(data, "camera", 1000)) if kind == "model" else {}
    content = glb_file(upload) if kind == "model" else webp(upload, floorplan=True)
    extension = ".glb" if kind == "model" else ".webp"
    with staged(content, "maps", extension) as (filename, install):
        with write():
            map_id = db().execute("""INSERT INTO campus_maps(kind,title,building,floor,filename,camera,created_at)
                                   VALUES (?,?,?,?,?,?,?)""",
                                  (kind, title, building, floor, filename, json.dumps(camera), now())).lastrowid
            install()
    return map_id


def save_area(area_id, data):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", area_id):
        raise Problem("地点 ID 只使用小写字母、数字和连字符。")
    name = string(data, "name", 80, True)
    aliases, building, floor = string(data, "aliases", 200), string(data, "building", 80), string(data, "floor", 40)
    region = string(data, "region", 80)
    lon = parse_coordinate(data.get("longitude"), -180, 180)
    lat = parse_coordinate(data.get("latitude"), -90, 90)
    if (lon is None) != (lat is None):
        raise Problem("请同时填写经度和纬度。")
    with write():
        db().execute(
            """INSERT INTO campus_areas(id,name,aliases,building,floor,handoff,active,longitude,latitude,region)
               VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
               name=excluded.name,aliases=excluded.aliases,building=excluded.building,floor=excluded.floor,
               handoff=excluded.handoff,active=excluded.active,longitude=excluded.longitude,
               latitude=excluded.latitude,region=excluded.region""",
            (area_id, name, aliases, building, floor, int(data.get("handoff") in ("1", True)),
             int(data.get("active", True) in ("1", True)), lon, lat, region),
        )


def save_point(map_id, area_id, data):
    area = one("SELECT id FROM campus_areas WHERE id=?", (area_id,))
    map_row = one("SELECT kind FROM campus_maps WHERE id=?", (map_id,))
    if not area or not map_row:
        raise Problem("找不到地图或地点。", 404)
    plan = map_row["kind"] == "plan"
    lower, upper = (0, 1) if plan else (-1e7, 1e7)
    point = [parse_coordinate(data.get(axis), lower, upper) for axis in ("x", "y", "z")]
    node = string(data, "node", 160) if not plan else ""
    if plan:
        point[2] = None
    provided = [value is not None for value in point[:2 if plan else 3]]
    if (any(provided) and not all(provided)) or (not all(provided) and not node):
        raise Problem("请填写完整坐标，3D 地图也可使用 GLB 节点名称。")
    with write():
        db().execute(
            """INSERT INTO map_points VALUES (?,?,?,?,?,?) ON CONFLICT(map_id,area_id) DO UPDATE SET
               x=excluded.x,y=excluded.y,z=excluded.z,node=excluded.node""", (map_id, area_id, *point, node),
        )


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def amap_proxy(path):
    if not center() or not setting("AMAP_KEY") or not setting("AMAP_SECURITY_CODE"):
        raise Problem("在线地图尚未配置。", 503)
    if request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
        raise Problem("在线地图请求来源不正确。", 403)
    if not re.fullmatch(r"(?:v[1-5]/[a-zA-Z0-9/_-]+|log/[a-zA-Z0-9/_-]+)", path):
        raise Problem("无效的地图服务路径。", 404)
    if len(request.query_string) > 3000:
        raise Problem("地图请求过长。")
    upstream = "webapi.amap.com" if path == "v4/map/styles" else "restapi.amap.com"
    query = [(name, value) for name, value in request.args.items(multi=True)
             if name.lower() not in ("key", "jscode")]
    query += [("key", setting("AMAP_KEY")), ("jscode", setting("AMAP_SECURITY_CODE"))]
    outbound = Request(f"https://{upstream}/{path}?{urlencode(query)}",
                       headers={"Referer": request.url_root, "User-Agent": "CampusMap/1.0"})
    try:
        with build_opener(NoRedirect).open(outbound, timeout=8) as result:
            content = result.read(3 * 1024**2 + 1)
            mime = result.headers.get_content_type()
        if len(content) > 3 * 1024**2 or mime not in ("application/json", "text/plain", "application/javascript", "text/javascript", "application/octet-stream"):
            raise Problem("地图服务返回无效数据。", 502)
        return Response(content, mimetype=mime, headers={"Cache-Control": "no-store"})
    except (HTTPError, URLError, OSError):
        raise Problem("在线地图服务暂不可用。", 502) from None


@bp.record_once
def register_proxy(state):
    state.app.add_url_rule("/_AMapService/<path:path>", "amap_proxy", amap_proxy)
