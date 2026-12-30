"""Lovelace Studio local, ingress-only discovery and dashboard manager."""
import base64
import binascii
import datetime
import io
import json
import os
import re
import secrets
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import yaml
from dashboard_manager import DashboardManager, StudioError

VERSION = "0.3.1"
ROOT = Path("/homeassistant")
SHARE = Path("/share")
MANAGER = DashboardManager(Path("/data/lovelace-studio-backups"), SHARE)
ASSETS = Path(__file__).resolve().parent
CSRF = secrets.token_urlsafe(32)
INGRESS_IP = "172.30.32.2"
MAX_BODY = 48 * 1024 * 1024
MAX_IMAGE = 5 * 1024 * 1024
MAX_IMAGES = 48
MAX_FILE = 20 * 1024 * 1024
SECRET = re.compile(r"password|passwd|secret|token|api.?key|credential|authorization|cookie|private.?key|access.?key|client.?secret", re.I)
PRIVATE_URL = re.compile(r"https?://|rtsp://|!secret|Bearer |-----BEGIN |eyJ[A-Za-z0-9_-]+\.", re.I)
SAFE_NAME = re.compile(r"^[a-zA-Z0-9_.-]{1,100}$")
SAFE_PATH = re.compile(r"^[a-zA-Z0-9_-]{1,100}$")
FIELDS = {
    "core.entity_registry": ("entities", {"entity_id","name","original_name","platform","device_id","area_id","disabled_by","hidden_by","icon","device_class","original_device_class","unit_of_measurement"}),
    "core.device_registry": ("devices", {"id","name","name_by_user","area_id","manufacturer","model","disabled_by"}),
    "core.area_registry": ("areas", {"id","name","floor_id","icon"}),
    "core.floor_registry": ("floors", {"floor_id","name","level","icon"}),
}
BASE_NAMES = ["lovelace","lovelace_dashboards","lovelace_resources",*FIELDS]

def clean(value):
    if isinstance(value, dict):
        return {str(k): "[REDACTED]" if SECRET.search(str(k)) else clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, str) and PRIVATE_URL.search(value):
        return "[REDACTED: review original locally]"
    return value

def read_allowed(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Not a regular file")
    if not path.resolve().is_relative_to(ROOT.resolve()) or path.stat().st_size > MAX_FILE:
        raise ValueError("Outside configuration folder or too large")
    return path.read_text(encoding="utf-8")

class ThemeLoader(yaml.SafeLoader):
    pass

def redact_tag(loader, suffix, node):
    return "[REDACTED: YAML tag not resolved]"

ThemeLoader.add_multi_constructor("!", redact_tag)

def collect():
    result, errors = {}, []
    store = ROOT / ".storage"
    names = set(BASE_NAMES)
    names.update(p.name for p in store.glob("lovelace.*") if SAFE_NAME.fullmatch(p.name))
    for name in sorted(names):
        path = store / name
        if not path.is_file():
            continue
        try:
            data = json.loads(read_allowed(path))
            if name in FIELDS:
                key, fields = FIELDS[name]
                data = {key: [{k:v for k,v in x.items() if k in fields} for x in data["data"][key]]}
            result[name + ".json"] = clean(data)
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            errors.append(name)
    themes = []
    # Only dedicated theme files; never resolve includes or read secrets.yaml.
    theme_dir = ROOT / "themes"
    for p in sorted(theme_dir.rglob("*.yaml"))[:100]:
        if p.name.lower() in {"secrets.yaml", "configuration.yaml"}:
            continue
        name = str(p.relative_to(theme_dir))
        if p.is_symlink():
            continue
        try:
            data = yaml.load(read_allowed(p), Loader=ThemeLoader)
            # JSON round-trip enforces simple serializable values and detects alias cycles.
            content = clean(json.loads(json.dumps(data, default=str)))
            result["themes/" + name + ".json"] = content
            themes.append(name)
        except (OSError, ValueError, TypeError, yaml.YAMLError, RecursionError):
            errors.append("themes/" + name)
    version = "unknown"
    try:
        version = read_allowed(ROOT / ".HA_VERSION").strip()
    except (OSError, ValueError):
        pass
    result["inventory.json"] = {
        "studio_version": VERSION, "version": version,
        "frontend_components": sorted(p.name for p in (ROOT / "www/community").glob("*") if p.is_dir() and not p.is_symlink()),
        "theme_files": themes, "unreadable": errors,
        "limitations": "Storage dashboards and dedicated theme files only. Includes are never resolved. Redaction is best effort. Live state metadata is optional and user-supplied. Review all files, photos and metadata before sharing.",
    }
    return result

def capture_plan(data):
    items = data.get("lovelace_dashboards.json", {}).get("data", {}).get("items", [])
    dashboards = {"lovelace": "Overview"}
    for item in items:
        path = item.get("url_path", "")
        if isinstance(path, str) and SAFE_PATH.fullmatch(path):
            dashboards[path] = str(item.get("title", path))
    pages = []
    for filename, obj in data.items():
        if filename == "lovelace.json":
            dash = "lovelace"
        elif filename.startswith("lovelace.") and filename.endswith(".json"):
            dash = filename[len("lovelace."):-len(".json")]
        else:
            continue
        if dash not in dashboards or not SAFE_PATH.fullmatch(dash):
            continue
        cfg = obj.get("data", {}).get("config", {})
        for i, view in enumerate(cfg.get("views", [])):
            if not isinstance(view, dict) or view.get("subview"):
                continue
            segment = str(view.get("path", i))
            if not SAFE_PATH.fullmatch(segment):
                continue
            title = str(view.get("title", segment))
            pages.append({"path": "/" + dash + "/" + segment, "title": title,
                          "sensitive": bool(re.search(r"camera|security|people|person|map|location", title+" "+segment, re.I))})
    return {"version": VERSION, "pages": pages[:100]}

def normalize_metadata(raw):
    if not isinstance(raw, list) or len(raw) > 10000:
        raise ValueError("Live metadata must be a JSON list of up to 10,000 items.")
    allowed = {"entity_id","device_class","unit_of_measurement","supported_features","state","hvac_modes","hvac_action","current_temperature","temperature","min_temp","max_temp","target_temp_step","supported_color_modes","battery_level"}
    result = []
    for item in raw:
        if not isinstance(item, dict) or not re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", str(item.get("entity_id",""))):
            raise ValueError("Each metadata item needs a valid entity_id.")
        row = {k:v for k,v in item.items() if k in allowed}
        result.append(clean(row))
    return result

def make_zip(data, request):
    images = request.get("images", [])
    if not isinstance(images, list) or len(images)>MAX_IMAGES:
        raise ValueError(f"Select at most {MAX_IMAGES} screenshots.")
    metadata = request.get("metadata")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in data.items():
            archive.writestr(name, json.dumps(value, ensure_ascii=False, indent=2))
        if metadata is not None:
            archive.writestr("live_metadata.json", json.dumps(normalize_metadata(metadata), ensure_ascii=False, indent=2))
        for index, item in enumerate(images, 1):
            if not isinstance(item, dict):
                raise ValueError("Invalid screenshot item.")
            name = re.sub(r"[^a-zA-Z0-9_.-]", "-", str(item.get("name","screenshot"))).strip(".-")[:70] or "screenshot"
            name = re.sub(r"\.(jpg|jpeg|png|webp|heic)$", "", name, flags=re.I)
            try:
                raw = base64.b64decode(item.get("data",""), validate=True)
            except (ValueError, TypeError, binascii.Error):
                raise ValueError("Invalid screenshot encoding.") from None
            if not (4 < len(raw) <= MAX_IMAGE and raw.startswith(b"\xff\xd8") and raw.endswith(b"\xff\xd9")):
                raise ValueError("Screenshot must be a converted JPEG under 5 MB.")
            archive.writestr(f"screenshots/{index:02d}-{name}.jpg", raw)
        archive.writestr("capture-plan.json", json.dumps(capture_plan(data), indent=2))
        archive.writestr("REVIEW.txt", "Review all files before sharing. Screenshots may show people, addresses, cameras, location, and other private information. Redaction is best effort. Never publish these exports to a public repository.\n")
    return output.getvalue()

def save_local(content):
    folder = SHARE / "lovelace-studio"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or not folder.resolve().is_relative_to(SHARE.resolve()):
        raise OSError("Unsafe export folder")
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    name = f"lovelace-export-{stamp}-{secrets.token_hex(3)}.zip"
    fd = os.open(folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as output:
        output.write(content)
    return f"/share/lovelace-studio/{name}"

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        # Avoid logging query strings, filenames or payloads.
        pass
    def permitted(self):
        if self.client_address[0] != INGRESS_IP:
            self.send_error(403)
            return False
        return True
    def reply(self, body, content_type, status=200, attachment=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'")
        if attachment: self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def json_reply(self, obj, status=200, attachment=None):
        self.reply(json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8", status, attachment)
    def do_GET(self):
        if not self.permitted(): return
        path = urlsplit(self.path).path
        try:
            if path == "/":
                body = (ASSETS / "index.html").read_text().replace("__CSRF__", CSRF).encode()
                self.reply(body,"text/html; charset=utf-8")
            elif path == "/manager.js":
                self.reply((ASSETS / "manager.js").read_bytes(), "text/javascript; charset=utf-8")
            elif path == "/api/status":
                data = collect()
                self.json_reply({"inventory": data["inventory.json"], "pages": capture_plan(data)["pages"],
                    "entities":len(data.get("core.entity_registry.json",{}).get("entities",[])),
                    "devices":len(data.get("core.device_registry.json",{}).get("devices",[])),
                    "areas":len(data.get("core.area_registry.json",{}).get("areas",[]))})
            elif path == "/api/configuration-export":
                self.reply(make_zip(collect(), {}), "application/zip", attachment="lovelace-studio-configuration.zip")
            elif path == "/capture-plan.json":
                self.json_reply(capture_plan(collect()), attachment="capture-plan.json")
            elif path == "/capture.py":
                self.reply((ASSETS / "capture.py").read_bytes(), "application/octet-stream", attachment="capture.py")
            else:
                self.send_error(404)
        except Exception:
            self.json_reply({"error":"Could not read the requested data. Check the add-on configuration."},500)
    def read_request_body(self, max_body=MAX_BODY):
        """Accept either fixed-length or ingress-streamed HTTP request bodies."""
        self.connection.settimeout(45)
        encodings = self.headers.get_all("Transfer-Encoding", [])
        lengths = self.headers.get_all("Content-Length", [])
        if encodings:
            if lengths or len(encodings) != 1 or encodings[0].strip().lower() != "chunked":
                raise ValueError("Unsupported or ambiguous request framing.")
            body = bytearray()
            # Every chunk must be terminated by CRLF; bound header and body sizes.
            while True:
                line = self.rfile.readline(129)
                if len(line) > 128 or not line.endswith(b"\r\n"):
                    raise ValueError("Malformed or incomplete streamed export.")
                token = line[:-2].split(b";", 1)[0]
                if not re.fullmatch(rb"[0-9a-fA-F]{1,16}", token):
                    raise ValueError("Invalid streamed export chunk.")
                size = int(token, 16)
                if size == 0:
                    # Consume bounded optional trailer headers.
                    total = 0
                    for _ in range(33):
                        trailer = self.rfile.readline(1025)
                        total += len(trailer)
                        if trailer == b"\r\n":
                            if not body:
                                raise ValueError("Export request body was empty.")
                            return bytes(body)
                        if total > 8192 or len(trailer) > 1024 or not trailer.endswith(b"\r\n"):
                            raise ValueError("Invalid streamed export trailer.")
                    raise ValueError("Too many streamed export trailers.")
                if size > max_body - len(body):
                    raise ValueError("Export exceeds the size limit. Remove some screenshots and retry.")
                data = self.rfile.read(size)
                if len(data) != size or self.rfile.read(2) != b"\r\n":
                    raise ValueError("Incomplete streamed export. Try again.")
                body.extend(data)
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,12}", lengths[0].strip()):
            raise ValueError("The gateway supplied no usable request length. Try configuration-only download, or refresh and retry.")
        size = int(lengths[0])
        if size == 0:
            raise ValueError("Export request body was empty.")
        if size > max_body:
            raise ValueError("Export exceeds the size limit. Remove some screenshots and retry.")
        body = self.rfile.read(size)
        if len(body) != size:
            raise ValueError("Incomplete export body. Try again.")
        return body

    def do_POST(self):
        if not self.permitted(): return
        if self.headers.get("X-Studio-CSRF") != CSRF:
            self.json_reply({"error":"Refresh Lovelace Studio and try again."},403)
            return
        path = urlsplit(self.path).path
        manager_actions = {"list","load","share","preview","apply","backups","backup-download","backup-delete","restore-preview","upload-start","upload-part","upload-finish","upload-cancel"}
        manager_prefix = "/api/dashboard/"
        manager_action = path[len(manager_prefix):] if path.startswith(manager_prefix) else None
        if path not in ("/api/export","/api/save") and manager_action not in manager_actions:
            self.send_error(404)
            return
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Expected JSON.")
            max_body = (96 * 1024 if manager_action and manager_action.startswith("upload-") else
                        16 * 1024 * 1024 if manager_action else MAX_BODY)
            request = json.loads(self.read_request_body(max_body))
            if not isinstance(request, dict):
                raise ValueError("Expected a request object.")
            if manager_action:
                self.json_reply(MANAGER.dispatch(manager_action, request))
                return
            content = make_zip(collect(), request)
            if path == "/api/save":
                self.json_reply({"path":save_local(content)})
            else:
                self.reply(content, "application/zip", attachment="lovelace-studio-export.zip")
        except StudioError as exc:
            self.json_reply({"error":str(exc)}, exc.status)
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            self.json_reply({"error":"Invalid dashboard request." if manager_action else str(exc)[:200]},400)
        except Exception:
            self.json_reply({"error":"Dashboard operation failed. Check the add-on and Home Assistant; do not assume a save succeeded." if manager_action else "Export failed. Try fewer screenshots or confirm /share is available."},500)

if __name__ == "__main__":
    print(f"Lovelace Studio {VERSION} listening on port 8099 (ingress only)", flush=True)
    ThreadingHTTPServer(("0.0.0.0",8099), Handler).serve_forever()
