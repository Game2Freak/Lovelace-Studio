"""Limited, admin-ingress dashboard manager. No direct writes to HA storage."""
from __future__ import annotations

import base64
import binascii
import datetime as dt
import difflib
import hashlib
import itertools
import json
import os
import re
import secrets
import stat
import threading
import time
from pathlib import Path

import yaml
from yaml.events import AliasEvent
from yaml.nodes import MappingNode
from websockets.sync.client import connect

MAX_YAML = 6 * 1024 * 1024
MAX_CONFIG = 12 * 1024 * 1024
MAX_NODES = 250_000
MAX_DEPTH = 64
MAX_PREVIEWS = 4
UPLOAD_CHUNK = 48 * 1024
MAX_UPLOADS = 4
UPLOAD_TTL = 15 * 60
PREVIEW_TTL = 15 * 60
MAX_DIFF_LINES = 1200
BACKUP_LIMIT = 200
MAX_BACKUP_BYTES = 256 * 1024 * 1024
SAFE_PATH = re.compile(r"^[a-zA-Z0-9_-]{1,100}$")
SAFE_ID = re.compile(r"^[a-zA-Z0-9_-]{1,200}$")
BACKUP_ID = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{16}$")
REVISION = re.compile(r"^[0-9a-f]{64}$")
CORE_WS = "ws://supervisor/core/websocket"


class StudioError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class CoreError(StudioError):
    pass


class LimitedLoader(yaml.SafeLoader):
    """JSON-compatible, bounded YAML. Preserve YAML 1.2-like on/off and timestamps."""
    yaml_implicit_resolvers = {
        k: [(tag, regex) for tag, regex in v
            if tag not in ("tag:yaml.org,2002:bool", "tag:yaml.org,2002:timestamp", "tag:yaml.org,2002:int", "tag:yaml.org,2002:float")]
        for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }

    def __init__(self, stream):
        super().__init__(stream)
        self.nodes = 0
        self.depth = 0

    def compose_node(self, parent, index):
        if self.check_event(AliasEvent):
            raise StudioError("YAML aliases are not supported. Export a flattened dashboard.")
        event = self.peek_event()
        if getattr(event, "anchor", None) is not None:
            raise StudioError("YAML anchors are not supported. Export a flattened dashboard.")
        self.nodes += 1
        self.depth += 1
        try:
            if self.nodes > MAX_NODES or self.depth > MAX_DEPTH:
                raise StudioError("Dashboard is too complex or deeply nested.")
            return super().compose_node(parent, index)
        finally:
            self.depth -= 1

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, MappingNode):
            raise StudioError("Expected a YAML mapping.")
        result = {}
        for key_node, value_node in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                raise StudioError("YAML merge keys are not supported.")
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise StudioError(f"Mapping keys must be text (line {key_node.start_mark.line + 1}).")
            if key in result:
                raise StudioError(f"Duplicate mapping key (line {key_node.start_mark.line + 1}).")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


LimitedLoader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|false|True|False|TRUE|FALSE)$"), list("tTfF"))

# Use compatible numeric resolution instead of YAML 1.1's octal/sexagesimal rules.
LimitedLoader.add_implicit_resolver("tag:yaml.org,2002:int",
    re.compile(r"^[+-]?(?:[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+|0b[01]+)$"), list("-+0123456789"))
LimitedLoader.add_implicit_resolver("tag:yaml.org,2002:float",
    re.compile(r"^[+-]?(?:(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+|\.(?:inf|Inf|INF|nan|NaN|NAN))$"), list("-+0123456789."))
def construct_int(loader,node):
    value=loader.construct_scalar(node)
    unsigned=value.lstrip("+-")
    radix={"0o":8,"0x":16,"0b":2}.get(unsigned[:2],10)
    return int(value,radix)
LimitedLoader.add_constructor("tag:yaml.org,2002:int",construct_int)


def clean_shape(config):
    """Ensure a populated existing dashboard, with JSON types only."""
    if not isinstance(config, dict) or not isinstance(config.get("views"), list) or not config["views"]:
        raise StudioError("Import a complete dashboard with a non-empty views list. Generated or strategy-only dashboards are not supported.")
    if any(not isinstance(view, dict) for view in config["views"]):
        raise StudioError("Every dashboard view must be a mapping.")
    seen_paths = set()
    for view in config["views"]:
        if "path" in view:
            path = view["path"]
            if not isinstance(path, str) or not path.strip():
                raise StudioError("Each explicit view path must be non-empty text.")
            if path in seen_paths:
                raise StudioError("Duplicate dashboard view paths are not allowed.")
            seen_paths.add(path)
    count = 0
    def visit(x, depth=0):
        nonlocal count
        count += 1
        if count > MAX_NODES or depth > MAX_DEPTH:
            raise StudioError("Dashboard is too complex or deeply nested.")
        if isinstance(x, dict):
            for key, value in x.items():
                if not isinstance(key, str):
                    raise StudioError("Mapping keys must be text.")
                visit(value, depth+1)
        elif isinstance(x, list):
            for value in x:
                visit(value, depth+1)
        elif type(x) not in (str, bool, int, float, type(None)):
            raise StudioError("Unsupported YAML data type; use plain dashboard values.")
    visit(config)
    try:
        serialized = json.dumps(config, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
        size = len(serialized.encode("utf-8"))
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise StudioError("Dashboard contains unsupported values.") from None
    if size > MAX_CONFIG:
        raise StudioError("Dashboard configuration is too large.")
    return config


def parse_yaml(raw):
    if not isinstance(raw, str) or not raw.strip():
        raise StudioError("Choose or paste a dashboard YAML file first.")
    if len(raw.encode("utf-8", errors="replace")) > MAX_YAML:
        raise StudioError("Dashboard YAML exceeds the 6 MiB limit.")
    try:
        return clean_shape(yaml.load(raw, Loader=LimitedLoader))
    except yaml.MarkedYAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        # Don't return raw YAML excerpts or tokens from private payloads.
        raise StudioError("Invalid or unsupported YAML" + where + ". Check the file; includes and custom tags are not supported.") from None
    except (yaml.YAMLError, RecursionError, ValueError, OverflowError):
        raise StudioError("Invalid or unsupported dashboard YAML.") from None


class Dump(yaml.SafeDumper):
    yaml_implicit_resolvers = LimitedLoader.yaml_implicit_resolvers
    def ignore_aliases(self, data): return True


def as_yaml(config):
    return yaml.dump(config, Dumper=Dump, allow_unicode=True, sort_keys=False, width=110)


def digest(config):
    return hashlib.sha256(json.dumps(config, ensure_ascii=False, sort_keys=True,
        allow_nan=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def summary(config):
    return [{"title": str(v.get("title", v.get("path", f"View {i+1}")))[:140],
             "path": str(v.get("path", f"#{i+1}"))[:150]}
            for i, v in enumerate(config["views"])]


def view_changes(old, new):
    """High-level change summary for review; compare actual configuration, not formatting."""
    def indexed(config):
        return {("path", v["path"]) if "path" in v else ("index", i):
                (v, label) for i, (v, label) in enumerate(zip(config["views"], summary(config)))}
    a, b = indexed(old), indexed(new)
    added = [b[k][1] for k in b if k not in a]
    removed = [a[k][1] for k in a if k not in b]
    changed = [b[k][1] for k in b if k in a and digest(a[k][0]) != digest(b[k][0])]
    root = sorted(k for k in (old.keys() | new.keys()) - {"views"}
                  if k not in old or k not in new or digest(old[k]) != digest(new[k]))
    # Reordering only matters for the views present on both sides.
    reordered = [k for k in a if k in b] != [k for k in b if k in a]
    return {"added_count": len(added), "removed_count": len(removed),
            "changed_count": len(changed), "unchanged_count": len(b)-len(added)-len(changed),
            "added": added[:50], "removed": removed[:50], "changed": changed[:50],
            "root_count": len(root), "root_keys": [k[:150] for k in root[:50]],
            "reordered": reordered}


def diff_preview(old, new):
    # Canonical formatting of both sides avoids formatting-only changes.
    a, b = as_yaml(old).splitlines(), as_yaml(new).splitlines()
    iterator = difflib.unified_diff(a, b, fromfile="Current dashboard", tofile="Proposed dashboard", lineterm="", n=3)
    lines = list(itertools.islice(iterator, MAX_DIFF_LINES+1))
    truncated = len(lines) > MAX_DIFF_LINES
    lines = lines[:MAX_DIFF_LINES]
    out = "\n".join(lines)
    if len(out) > 160_000:
        truncated = True
        out = out[:160_000]
    return {"diff": out, "truncated": truncated, "current_lines":len(a), "proposed_lines":len(b),
            "current_views":summary(old), "proposed_views":summary(new), "changes":view_changes(old,new)}


class CoreSession:
    """Only the three Lovelace commands required by this feature."""
    def __enter__(self):
        token = os.environ.get("SUPERVISOR_TOKEN")
        if not token:
            raise CoreError("Core API is not available. Confirm the Beta app was updated and restarted.", 503)
        self.ws = None
        self.seq = 0
        try:
            self.ws = connect(CORE_WS, open_timeout=8, close_timeout=2, max_size=MAX_CONFIG+1024*1024, proxy=None)
            if self._recv().get("type") != "auth_required":
                raise CoreError("Unexpected Core authentication response.", 503)
            self.ws.send(json.dumps({"type":"auth","access_token":token}))
            if self._recv().get("type") != "auth_ok":
                raise CoreError("Core API authentication was rejected. Check the add-on permission and restart it.", 503)
            return self
        except Exception as e:
            self.__exit__(None, None, None)
            if isinstance(e, StudioError): raise
            raise CoreError("Could not connect to Home Assistant Core.", 503) from None

    def __exit__(self, *_):
        if self.ws:
            try: self.ws.close()
            except Exception: pass

    def _recv(self):
        payload = json.loads(self.ws.recv(timeout=25))
        if not isinstance(payload, dict):
            raise ValueError("Unexpected Core response")
        return payload

    def _command(self, cmd, **fields):
        if cmd not in ("lovelace/dashboards/list", "lovelace/config", "lovelace/config/save"):
            raise ValueError("Unsupported operation.")
        self.seq += 1
        try:
            self.ws.send(json.dumps({"id":self.seq,"type":cmd,**fields}, ensure_ascii=False, allow_nan=False))
            # No subscriptions; only accept the response with this request's id.
            result = self._recv()
            if result.get("id") != self.seq or result.get("type") != "result":
                raise ValueError("Unexpected Core response")
        except Exception:
            raise CoreError("Core did not return a valid response.", 503) from None
        if result.get("success") is not True:
            if cmd == "lovelace/config/save":
                raise CoreError("Home Assistant rejected the dashboard save.", 409)
            raise CoreError("Home Assistant could not read this dashboard.", 409)
        return result.get("result")

    def dashboards(self):
        raw = self._command("lovelace/dashboards/list")
        if not isinstance(raw, list):
            raise CoreError("Unexpected dashboard list from Home Assistant.", 503)
        result=[]
        for item in raw:
            if not isinstance(item, dict) or item.get("mode") != "storage":
                continue
            path, ident = item.get("url_path"), item.get("id")
            if not isinstance(path,str) or not SAFE_PATH.fullmatch(path) or not isinstance(ident,str) or not SAFE_ID.fullmatch(ident):
                continue
            result.append({"path":path,"id":ident,"title":str(item.get("title") or path)[:160]})
        return sorted(result,key=lambda x:(x["title"].casefold(),x["path"]))

    def load(self, path):
        return clean_shape(self._command("lovelace/config", url_path=path, force=True))

    def save(self, path, config):
        self._command("lovelace/config/save", url_path=path, config=config)


class DashboardManager:
    def __init__(self, backup_dir, share_dir, session_factory=CoreSession):
        self.backup_dir = Path(backup_dir)
        self.share_dir = Path(share_dir)
        self.session_factory = session_factory
        self.lock = threading.RLock()
        self.previews = {}
        self.uploads = {}

    def _target(self, session, request):
        path, ident = request.get("path"), request.get("dashboard_id")
        if not isinstance(path,str) or not SAFE_PATH.fullmatch(path) or not isinstance(ident,str) or not SAFE_ID.fullmatch(ident):
            raise StudioError("Select a storage-mode dashboard first.")
        target = next((d for d in session.dashboards() if d["path"]==path and d["id"]==ident),None)
        if not target: raise StudioError("The selected storage dashboard no longer exists. Refresh the dashboard list.",409)
        return target

    def _baseline(self, request, current):
        expected = request.get("baseline")
        if not isinstance(expected,str) or not REVISION.fullmatch(expected):
            raise StudioError("Load the current dashboard before previewing.")
        if expected != digest(current):
            raise StudioError("The live dashboard has changed since it was loaded. Reload and merge your changes before applying.",409)

    def _prune(self):
        now = time.monotonic()
        for key in list(self.previews):
            if self.previews[key]["expires"] < now: del self.previews[key]

    def _prune_uploads(self):
        now = time.monotonic()
        for key in list(self.uploads):
            if self.uploads[key]["expires"] <= now:
                del self.uploads[key]

    def _upload(self, action, request):
        """Assemble a bounded UTF-8 draft from small independent HTTP requests."""
        self._prune_uploads()
        if action == "upload-start":
            size = request.get("size")
            path, ident, baseline = (request.get(k) for k in ("path", "dashboard_id", "baseline"))
            if not isinstance(path, str) or not SAFE_PATH.fullmatch(path) or not isinstance(ident, str) or not SAFE_ID.fullmatch(ident) or not isinstance(baseline, str) or not REVISION.fullmatch(baseline):
                raise StudioError("Load the current dashboard before uploading.")
            if type(size) is not int or not 0 < size <= MAX_YAML:
                raise StudioError("Choose a non-empty YAML draft no larger than 6 MiB.", 413)
            if len(self.uploads) >= MAX_UPLOADS:
                raise StudioError("Too many unfinished uploads. Wait for an upload to finish or expire and retry.", 429)
            key = secrets.token_urlsafe(32)
            self.uploads[key] = {"target": {"path": path, "dashboard_id": ident, "baseline": baseline},
                                 "size": size, "data": bytearray(), "expires": time.monotonic() + UPLOAD_TTL}
            return {"upload_id": key, "chunk_size": UPLOAD_CHUNK}
        key = request.get("upload_id")
        if not isinstance(key, str) or key not in self.uploads:
            raise StudioError("Draft upload expired or was cancelled. Validate again.", 409)
        upload = self.uploads[key]
        if action == "upload-cancel":
            del self.uploads[key]
            return {"cancelled": True}
        if action == "upload-part":
            offset, encoded = request.get("offset"), request.get("data")
            received = len(upload["data"])
            expected = min(UPLOAD_CHUNK, upload["size"] - received)
            if type(offset) is not int or offset != received or expected <= 0:
                raise StudioError("Draft upload is out of sequence. Validate again.", 409)
            if not isinstance(encoded, str) or len(encoded) > 4 * ((UPLOAD_CHUNK + 2) // 3):
                raise StudioError("Draft upload part is too large or invalid.", 413)
            try:
                raw = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error):
                raise StudioError("Invalid draft upload encoding.") from None
            if len(raw) != expected:
                raise StudioError("Draft upload part has an unexpected length.")
            upload["data"].extend(raw)
            return {"received": len(upload["data"])}
        if action == "upload-finish":
            if len(upload["data"]) != upload["size"]:
                raise StudioError("Draft upload is incomplete. Validate again.", 409)
            del self.uploads[key]
            try:
                raw = upload["data"].decode("utf-8", errors="strict")
            except UnicodeError:
                raise StudioError("The uploaded draft is not valid UTF-8.") from None
            # Reuse normal preview, including live identity and baseline checks.
            return self._dispatch("preview", {**upload["target"], "yaml": raw})
        raise StudioError("Unknown upload action.", 404)

    def _preview(self,target,old,new,kind):
        if digest(old)==digest(new):
            return {"no_change":True,"message":"No configuration changes detected."}
        self._prune()
        if len(self.previews)>=MAX_PREVIEWS:
            del self.previews[next(iter(self.previews))]
        key=secrets.token_urlsafe(32)
        self.previews[key]={"target":target,"baseline":digest(old),"config":new,"expires":time.monotonic()+PREVIEW_TTL,"kind":kind}
        return {"preview_id":key,"path":target["path"],"title":target["title"],"operation":kind,
                **diff_preview(old,new)}

    def _safe_directory(self, path):
        path.mkdir(mode=0o700,parents=True,exist_ok=True)
        # Only use the configured directory, not redirected via a symlink.
        if path.is_symlink() or path.resolve()!=path.absolute():
            raise StudioError("Unsafe local storage folder. No files were changed.",500)
        return path

    def _write_private(self, folder, name, data):
        fd=None
        path=folder/name
        try:
            fd=os.open(path, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,"wb") as f:
                fd=None
                f.write(data); f.flush(); os.fsync(f.fileno())
            dirfd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY)
            try: os.fsync(dirfd)
            finally: os.close(dirfd)
        except OSError:
            if fd is not None: os.close(fd)
            raise StudioError("Could not safely store the local file. The dashboard was not changed.",507) from None

    def _backup(self, target, old, kind):
        folder=self._safe_directory(self.backup_dir)
        backups=[p for p in folder.glob("*.json") if p.is_file() and not p.is_symlink()]
        now=dt.datetime.now(dt.timezone.utc)
        ident=now.strftime("%Y%m%dT%H%M%SZ")+"-"+secrets.token_hex(8)
        data=json.dumps({"id":ident,"created_at":now.isoformat(),"dashboard":target,"reason":kind,"sha256":digest(old),"config":old},ensure_ascii=False,allow_nan=False).encode()
        if len(data)>=MAX_CONFIG*2+65536 or len(backups)>=BACKUP_LIMIT or sum(p.stat().st_size for p in backups)+len(data)>MAX_BACKUP_BYTES:
            raise StudioError("Backup storage limit reached. Download and remove unneeded backups using add-on backup management before applying.",507)
        self._write_private(folder,ident+".json",data)
        return ident

    def _read_backup(self,ident):
        if not isinstance(ident,str) or not BACKUP_ID.fullmatch(ident):
            raise StudioError("Invalid backup selection.")
        folder=self._safe_directory(self.backup_dir)
        path=folder/(ident+".json")
        try:
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,"rb") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode): raise ValueError
                data=f.read(MAX_CONFIG*2+65536)
            if len(data)>=MAX_CONFIG*2+65536: raise ValueError
            data=json.loads(data)
            if data.get("id")!=ident or digest(clean_shape(data["config"]))!=data["sha256"]:
                raise ValueError
            return data
        except (OSError,ValueError,TypeError,KeyError,StudioError,RecursionError):
            raise StudioError("Backup is missing, unreadable, or has failed its integrity check.",404) from None

    def _backup_for_target(self,request,target):
        b=self._read_backup(request.get("backup_id"))
        if b["dashboard"]["id"]!=target["id"] or b["dashboard"]["path"]!=target["path"]:
            raise StudioError("That backup belongs to a different dashboard.",409)
        return b

    def dispatch(self, action, request):
        with self.lock:
            return self._dispatch(action, request)

    def _dispatch(self, action, request):
        if action in ("upload-start", "upload-part", "upload-finish", "upload-cancel"):
            return self._upload(action, request)
        if action=="list":
            with self.session_factory() as c: return {"dashboards":c.dashboards()}
        if action=="apply":
            self._prune()
            key=request.get("preview_id")
            if not isinstance(key,str) or key not in self.previews:
                raise StudioError("Preview expired or already used. Preview again.",409)
            p=self.previews[key]
            t=p["target"]
            if request.get("confirm")!=t["path"] or request.get("confirmed") is not True:
                raise StudioError("Confirm the exact dashboard before applying.")
            del self.previews[key]  # one-use, including ambiguous results
            with self.session_factory() as c:
                t=self._target(c,{"path":t["path"],"dashboard_id":t["id"]})
                old=c.load(t["path"])
                if digest(old)!=p["baseline"]:
                    raise StudioError("Dashboard has changed since preview. Reload and preview again.",409)
                backup=self._backup(t,old,p["kind"])
                # Re-read after backup before writing, then verify read-back.
                if digest(c.load(t["path"]))!=p["baseline"]:
                    raise StudioError("Dashboard changed during backup. No save was sent; reload and preview again.",409)
                try:
                    c.save(t["path"],p["config"])
                    after=c.load(t["path"])
                    if digest(after)!=digest(p["config"]):
                        raise CoreError("Read-back did not match the proposed dashboard.",409)
                except Exception:
                    raise StudioError("Save could not be confirmed. Check the dashboard before retrying. Backup retained: "+backup,502) from None
                return {"message":"Dashboard saved and verified against Home Assistant.","backup_id":backup,"revision":digest(after)}
        with self.session_factory() as c:
            t=self._target(c,request)
            if action=="load":
                config=c.load(t["path"])
                return {"dashboard":t,"yaml":as_yaml(config),"baseline":digest(config),"views":summary(config)}
            if action=="share":
                config=c.load(t["path"])
                self._baseline(request,config)
                folder=self._safe_directory(self.share_dir/"lovelace-studio")
                stamp=dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
                name=f"{t['path']}-{stamp}-{secrets.token_hex(4)}.yaml"
                self._write_private(folder,name,as_yaml(config).encode())
                return {"path":f"/share/lovelace-studio/{name}"}
            if action=="preview":
                # Parse outside the Core save path; no changes before confirmation.
                new=parse_yaml(request.get("yaml"))
                old=c.load(t["path"]); self._baseline(request,old)
                return self._preview(t,old,new,"update")
            if action=="backups":
                rows=[]
                folder=self._safe_directory(self.backup_dir)
                for p in sorted(folder.glob("*.json"),reverse=True):
                    if not BACKUP_ID.fullmatch(p.stem): continue
                    try:
                        b=self._backup_for_target({"backup_id":p.stem},t)
                        rows.append({"id":b["id"],"created_at":b["created_at"],"reason":b["reason"],
                                     "views":len(b["config"]["views"])})
                    except StudioError: continue
                return {"backups":rows}
            if action=="backup-download":
                b=self._backup_for_target(request,t)
                return {"yaml":as_yaml(b["config"]),"filename":t["path"]+"-"+b["id"]+".yaml"}
            if action=="backup-delete":
                b=self._backup_for_target(request,t)
                if request.get("confirm")!=b["id"] or request.get("confirmed") is not True:
                    raise StudioError("Confirm the backup before deleting.")
                folder=self._safe_directory(self.backup_dir)
                try: (folder/(b["id"]+".json")).unlink()
                except OSError: raise StudioError("Could not delete the backup.",409) from None
                return {"message":"Backup deleted."}
            if action=="restore-preview":
                b=self._backup_for_target(request,t)
                old=c.load(t["path"]); self._baseline(request,old)
                return self._preview(t,old,b["config"],"rollback")
        raise StudioError("Unknown dashboard operation.",404)
