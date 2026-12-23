import base64
import json
import os
import re
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime


FIREBASE_CONFIG = {
    "apiKey": "AIzaSyAH1LXR1hf5J1PJFxYS-4twqoeaxw6iaSI",
    "authDomain": "furnace-hosting-panel.firebaseapp.com",
    "databaseURL": "https://furnace-hosting-panel-default-rtdb.europe-west1.firebasedatabase.app",
    "projectId": "furnace-hosting-panel",
    "storageBucket": "furnace-hosting-panel.firebasestorage.app",
    "messagingSenderId": "721201654521",
    "appId": "1:721201654521:web:d380fd1141797b070d9028",
}

MAX_REMOTE_FILE_BYTES = 1024 * 1024
MAX_PLUGIN_UPLOAD_BYTES = 35 * 1024 * 1024
MAX_PLUGIN_UPLOAD_CHUNKS = 80

REMOTE_ALLOWED_EXTENSIONS = {
    ".properties",
    ".yml",
    ".yaml",
    ".json",
    ".txt",
    ".sk",
    ".toml",
    ".cfg",
    ".conf",
    ".ini",
    ".log",
    ".md",
    ".csv",
    ".mcmeta",
    ".xml",
}

ACTION_PERMISSION_MAP = {
    "start": "power",
    "stop": "power",
    "restart": "power",
    "kill": "power",
    "console_cmd": "console",
    "get_console": "console",
    "get_players": "console",
    "op_player": "console",
    "deop_player": "console",
    "kick_player": "console",
    "ban_player": "console",
    "pardon_player": "console",
    "whitelist_add": "console",
    "whitelist_remove": "console",
    "list_files": "files",
    "read_file": "files",
    "write_file": "files",
    "delete_file": "files",
    "create_file": "files",
    "get_backups": ("files", "settings"),
    "create_backup": ("files", "settings"),
    "restore_backup": ("files", "settings"),
    "delete_backup": ("files", "settings"),
    "get_properties": "settings",
    "save_properties": "settings",
    "get_plugins": "settings",
    "toggle_plugin": "settings",
    "delete_plugin": "settings",
    "search_plugins": "settings",
    "install_plugin": "settings",
    "upload_plugin_chunk": "settings",
    "get_bedrock": "settings",
    "install_bedrock": "settings",
    "remove_bedrock": "settings",
}

AUDIT_READ_ONLY_ACTIONS = {
    "get_console",
    "list_files",
    "read_file",
    "get_properties",
    "get_plugins",
    "search_plugins",
    "get_players",
    "get_backups",
    "get_bedrock",
}


def normalize_permissions(perms):
    src = perms if isinstance(perms, dict) else {}
    return {
        "power": bool(src.get("power", False)),
        "console": bool(src.get("console", False)),
        "files": bool(src.get("files", False)),
        "settings": bool(src.get("settings", False)),
    }


def _format_size(num_bytes):
    size = float(max(0, int(num_bytes or 0)))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{int(num_bytes)} B"


def safe_resolve_server_path(srv_folder, rel_path=""):
    if not srv_folder:
        raise ValueError("Server directory is missing")
    os.makedirs(srv_folder, exist_ok=True)
    real_root = os.path.realpath(srv_folder)
    raw = str(rel_path or "").strip()
    if raw.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", raw):
        raise ValueError("Absolute paths are not allowed")
    clean_rel = raw.replace("\\", "/").strip("/")
    if not clean_rel:
        return real_root, ""
    parts = [p for p in clean_rel.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ValueError("Path traversal is not allowed")
    joined = os.path.join(real_root, *parts)
    candidate = os.path.realpath(joined)
    if os.path.commonpath([real_root, candidate]) != real_root:
        raise ValueError("Path escapes server directory")
    norm_rel = os.path.relpath(candidate, real_root).replace("\\", "/")
    if norm_rel == ".":
        norm_rel = ""
    return candidate, norm_rel


def _is_remote_text_allowed(file_path):
    ext = os.path.splitext(file_path)[1].lower()
    return ext in REMOTE_ALLOWED_EXTENSIONS


def remote_list_files(srv_folder, rel_path=""):
    try:
        target, norm_rel = safe_resolve_server_path(srv_folder, rel_path)
        if not os.path.isdir(target):
            return {"success": False, "error": "Directory not found"}
        items = []
        for entry in os.listdir(target):
            full = os.path.join(target, entry)
            real_entry = os.path.realpath(full)
            real_root = os.path.realpath(srv_folder)
            if os.path.commonpath([real_root, real_entry]) != real_root:
                continue
            is_dir = os.path.isdir(real_entry)
            try:
                st = os.stat(real_entry)
                size = 0 if is_dir else st.st_size
                mtime = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
            except Exception:
                size = 0
                mtime = "-"
            child_rel = f"{norm_rel}/{entry}" if norm_rel else entry
            editable = (not is_dir) and _is_remote_text_allowed(real_entry) and size <= MAX_REMOTE_FILE_BYTES
            items.append({
                "name": entry,
                "rel_path": child_rel,
                "is_dir": is_dir,
                "size": size,
                "size_str": "-" if is_dir else _format_size(size),
                "mtime": mtime,
                "editable": editable,
            })
        items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
        return {"success": True, "current_path": norm_rel, "items": items}
    except Exception as e:
        return {"success": False, "error": str(e)}


def remote_read_file(srv_folder, rel_path):
    try:
        target, norm_rel = safe_resolve_server_path(srv_folder, rel_path)
        if not norm_rel or not os.path.isfile(target):
            return {"success": False, "error": "File not found"}
        if not _is_remote_text_allowed(target):
            return {"success": False, "error": "Only text and config files can be opened remotely"}
        size = os.path.getsize(target)
        if size > MAX_REMOTE_FILE_BYTES:
            return {"success": False, "error": "File exceeds 1 MB remote editing limit"}
        with open(target, "rb") as f:
            raw = f.read(MAX_REMOTE_FILE_BYTES + 1)
        if len(raw) > MAX_REMOTE_FILE_BYTES:
            return {"success": False, "error": "File exceeds 1 MB remote editing limit"}
        if b"\x00" in raw[:4096]:
            return {"success": False, "error": "Binary files cannot be opened remotely"}
        return {
            "success": True,
            "rel_path": norm_rel,
            "name": os.path.basename(target),
            "size_str": _format_size(size),
            "content": raw.decode("utf-8", errors="replace"),
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def remote_write_file(srv_folder, rel_path, content):
    try:
        target, norm_rel = safe_resolve_server_path(srv_folder, rel_path)
        if not norm_rel:
            return {"success": False, "error": "Cannot overwrite server root directory"}
        if os.path.isdir(target):
            return {"success": False, "error": "Target path is a directory"}
        if not _is_remote_text_allowed(target):
            return {"success": False, "error": "Only text and config files can be modified remotely"}
        text_val = "" if content is None else str(content)
        encoded = text_val.encode("utf-8")
        if len(encoded) > MAX_REMOTE_FILE_BYTES:
            return {"success": False, "error": "Content exceeds 1 MB remote editing limit"}
        if b"\x00" in encoded[:4096]:
            return {"success": False, "error": "Binary content is not allowed"}
        parent_dir = os.path.dirname(target)
        real_root = os.path.realpath(srv_folder)
        if os.path.commonpath([real_root, os.path.realpath(parent_dir)]) != real_root:
            return {"success": False, "error": "Target parent escapes server directory"}
        os.makedirs(parent_dir, exist_ok=True)
        with open(target, "wb") as f:
            f.write(encoded)
        return {
            "success": True,
            "rel_path": norm_rel,
            "size_str": _format_size(len(encoded)),
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def remote_delete_file(srv_folder, rel_path):
    try:
        target, norm_rel = safe_resolve_server_path(srv_folder, rel_path)
        if not norm_rel:
            return {"success": False, "error": "Cannot delete server root directory"}
        if norm_rel.lower() == "server.jar":
            return {"success": False, "error": "Deleting server.jar remotely is blocked"}
        if not os.path.exists(target):
            return {"success": False, "error": "Path not found"}
        if os.path.isdir(target):
            return {"success": False, "error": "Deleting directories remotely is not allowed"}
        if not _is_remote_text_allowed(target):
            return {"success": False, "error": "Only text and config files can be deleted remotely"}
        if os.path.getsize(target) > MAX_REMOTE_FILE_BYTES:
            return {"success": False, "error": "File exceeds 1 MB remote limit"}
        os.remove(target)
        return {"success": True, "rel_path": norm_rel}
    except Exception as e:
        return {"success": False, "error": str(e)}


def remote_upload_plugin_chunk(srv_folder, upload_id, filename, chunk_index, total_chunks, data_b64, target_dir="plugins"):
    try:
        safe_uid = re.sub(r"[^A-Za-z0-9_-]", "", str(upload_id or ""))[:48]
        if not safe_uid:
            return {"success": False, "error": "Invalid upload id"}
        raw_name = os.path.basename(str(filename or "").replace("\\", "/").strip())
        safe_name = re.sub(r"[^A-Za-z0-9._ -]", "_", raw_name).strip(" .")
        if not safe_name or not safe_name.lower().endswith(".jar") or len(safe_name) > 120:
            return {"success": False, "error": "Only valid .jar files are allowed"}
        if ".." in safe_name or "/" in safe_name or "\\" in safe_name:
            return {"success": False, "error": "Invalid JAR filename"}
        idx = int(chunk_index)
        total = int(total_chunks)
        if total < 1 or total > MAX_PLUGIN_UPLOAD_CHUNKS or idx < 0 or idx >= total:
            return {"success": False, "error": "Invalid chunk range"}
        chunk_bytes = base64.b64decode(str(data_b64 or ""), validate=True)
        if not chunk_bytes and total > 1:
            return {"success": False, "error": "Empty chunk data"}
        if len(chunk_bytes) > 1024 * 1024:
            return {"success": False, "error": "Chunk exceeds maximum size"}
        if idx == 0 and not (chunk_bytes.startswith(b"PK\x03\x04") or chunk_bytes.startswith(b"PK\x05\x06")):
            return {"success": False, "error": "Invalid JAR archive header"}

        clean_dir = "mods" if str(target_dir or "").strip().lower() == "mods" else "plugins"
        plugins_dir, _ = safe_resolve_server_path(srv_folder, clean_dir)
        os.makedirs(plugins_dir, exist_ok=True)
        real_plugins = os.path.realpath(plugins_dir)
        part_path = os.path.realpath(os.path.join(real_plugins, f".furnace_upload_{safe_uid}.part"))
        final_path = os.path.realpath(os.path.join(real_plugins, safe_name))
        if os.path.commonpath([real_plugins, part_path]) != real_plugins:
            return {"success": False, "error": "Invalid upload target"}
        if os.path.commonpath([real_plugins, final_path]) != real_plugins:
            return {"success": False, "error": "Invalid JAR destination"}

        if idx == 0:
            if os.path.exists(part_path):
                os.remove(part_path)
            with open(part_path, "wb") as f:
                f.write(chunk_bytes)
        else:
            if not os.path.exists(part_path):
                return {"success": False, "error": "Upload session expired or missing"}
            cur_size = os.path.getsize(part_path)
            if cur_size + len(chunk_bytes) > MAX_PLUGIN_UPLOAD_BYTES:
                os.remove(part_path)
                return {"success": False, "error": "JAR exceeds 35 MB upload limit"}
            with open(part_path, "ab") as f:
                f.write(chunk_bytes)

        written_size = os.path.getsize(part_path)
        if idx == total - 1:
            if written_size > MAX_PLUGIN_UPLOAD_BYTES:
                os.remove(part_path)
                return {"success": False, "error": "JAR exceeds 35 MB upload limit"}
            os.replace(part_path, final_path)
            return {
                "success": True,
                "completed": True,
                "filename": safe_name,
                "folder": clean_dir,
                "size_str": _format_size(written_size),
            }
        return {
            "success": True,
            "completed": False,
            "chunk_index": idx,
            "total_chunks": total,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


class FirebaseRelay:
    def __init__(self, settings_dir, data_dir, open_url_fn, msg_l_fn, handlers):
        self.settings_dir = settings_dir
        self.data_dir = data_dir
        self.open_url = open_url_fn
        self.msg_l = msg_l_fn
        self.handlers = handlers or {}
        self.config = dict(FIREBASE_CONFIG)
        self.db_url = self.config["databaseURL"].rstrip("/")
        self.api_key = self.config["apiKey"]
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread = None
        self._last_heartbeat_ts = 0.0
        self._last_error = None
        self._auth = {
            "uid": None,
            "id_token": None,
            "refresh_token": None,
            "expires_at": 0.0,
        }
        self._shares = {}
        self._audit_log = []
        self._last_public_subs = set()
        self._load_state()
        self._load_audit_log()

    def _audit_path(self):
        return os.path.join(self.settings_dir, "audit_log.json")

    def _load_audit_log(self):
        with self._lock:
            p = self._audit_path()
            if os.path.isfile(p):
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, list):
                        self._audit_log = [x for x in data if isinstance(x, dict)][-250:]
                except Exception:
                    self._audit_log = []

    def _save_audit_log(self):
        with self._lock:
            rows = list(self._audit_log[-250:])
        try:
            p = self._audit_path()
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                json.dump(rows, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def _summarize_cmd_detail(self, action, payload):
        if not isinstance(payload, dict):
            return ""
        if action == "console_cmd":
            return str(payload.get("command") or "")[:120]
        if action in ("write_file", "create_file", "delete_file"):
            return str(payload.get("path") or "")[:120]
        if action in ("toggle_plugin", "delete_plugin", "upload_plugin_chunk"):
            return str(payload.get("filename") or "")[:120]
        if action == "install_plugin":
            return str(payload.get("plugin_name") or payload.get("plugin_id") or "")[:120]
        if action in ("op_player", "deop_player", "kick_player", "ban_player", "pardon_player", "whitelist_add", "whitelist_remove"):
            return str(payload.get("player") or "")[:64]
        if action in ("restore_backup", "delete_backup"):
            return str(payload.get("name") or "")[:120]
        if action == "save_properties":
            props = payload.get("properties")
            return f"{len(props)} keys" if isinstance(props, dict) else ""
        return ""

    def _record_audit(self, share_entry, action, payload, result):
        if not action or action in AUDIT_READ_ONLY_ACTIONS:
            return
        if action == "upload_plugin_chunk" and not (isinstance(result, dict) and result.get("completed")):
            return
        actor_email = ""
        actor_uid = ""
        if isinstance(payload, dict):
            actor_email = str(payload.get("actorEmail") or "").strip()[:120]
            actor_uid = str(payload.get("uid") or "").strip()[:64]
        ok = bool(result.get("success", False)) if isinstance(result, dict) else False
        err = "" if ok else str((result or {}).get("error") or "")[:160]
        entry = {
            "id": secrets.token_hex(6),
            "ts": int(time.time() * 1000),
            "time_str": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "server_id": str(share_entry.get("server_id") or ""),
            "code": str(share_entry.get("code") or ""),
            "label": str(share_entry.get("label") or ""),
            "actor_email": actor_email or (actor_uid[:10] if actor_uid else "Web Panel"),
            "actor_uid": actor_uid,
            "action": str(action),
            "detail": self._summarize_cmd_detail(action, payload),
            "success": ok,
            "error": err,
        }
        with self._lock:
            self._audit_log.append(entry)
            if len(self._audit_log) > 250:
                self._audit_log = self._audit_log[-250:]
        self._save_audit_log()

    def get_audit_log(self, server_id=None):
        with self._lock:
            items = [
                dict(x)
                for x in self._audit_log
                if not server_id or x.get("server_id") == str(server_id)
            ]
        items.reverse()
        return items[:120]

    def clear_audit_log(self, server_id=None):
        with self._lock:
            if server_id:
                self._audit_log = [x for x in self._audit_log if x.get("server_id") != str(server_id)]
            else:
                self._audit_log = []
        self._save_audit_log()

    def _state_paths(self):
        return [
            os.path.join(self.settings_dir, "firebase_shares.json"),
            os.path.join(self.data_dir, "firebase_shares.json"),
        ]

    def _load_state(self):
        with self._lock:
            for path in self._state_paths():
                if os.path.isfile(path):
                    try:
                        with open(path, "r", encoding="utf-8") as f:
                            data = json.load(f)
                        if isinstance(data, dict):
                            auth = data.get("auth")
                            if isinstance(auth, dict):
                                self._auth["uid"] = auth.get("uid")
                                self._auth["id_token"] = auth.get("id_token")
                                self._auth["refresh_token"] = auth.get("refresh_token")
                                self._auth["expires_at"] = float(auth.get("expires_at") or 0.0)
                            shares = data.get("shares")
                            if isinstance(shares, dict):
                                cleaned = {}
                                for code, entry in shares.items():
                                    if re.match(r"^[0-9]{10}$", str(code)) and isinstance(entry, dict):
                                        cleaned[str(code)] = {
                                            "code": str(code),
                                            "server_id": str(entry.get("server_id") or ""),
                                            "label": str(entry.get("label") or ""),
                                            "created_at": int(entry.get("created_at") or int(time.time() * 1000)),
                                            "enabled": bool(entry.get("enabled", True)),
                                            "permissions": normalize_permissions(entry.get("permissions")),
                                        }
                                self._shares = cleaned
                            return
                    except Exception:
                        continue

    def _save_state(self):
        with self._lock:
            payload = {
                "auth": dict(self._auth),
                "shares": dict(self._shares),
            }
        for path in self._state_paths():
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2, ensure_ascii=False)
            except Exception:
                pass

    def _http_json(self, url, method="GET", body=None, form_encoded=False, timeout=12):
        headers = {"User-Agent": "FurnaceHosting-Relay/1.4"}
        data_bytes = None
        if body is not None:
            if form_encoded:
                data_bytes = urllib.parse.urlencode(body).encode("utf-8")
                headers["Content-Type"] = "application/x-www-form-urlencoded"
            else:
                data_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
                headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
        try:
            with self.open_url(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace").strip()
                if not raw or raw == "null":
                    return 200, None
                try:
                    return resp.status, json.loads(raw)
                except Exception:
                    return resp.status, raw
        except urllib.error.HTTPError as e:
            err_raw = ""
            try:
                err_raw = e.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            try:
                err_obj = json.loads(err_raw) if err_raw else {"error": str(e)}
            except Exception:
                err_obj = {"error": err_raw or str(e)}
            return e.code, err_obj
        except Exception as e:
            return 0, {"error": str(e)}

    def _ensure_auth(self, force_refresh=False):
        now = time.time()
        with self._lock:
            uid = self._auth.get("uid")
            token = self._auth.get("id_token")
            refresh_token = self._auth.get("refresh_token")
            expires_at = float(self._auth.get("expires_at") or 0.0)
        if not force_refresh and uid and token and now < (expires_at - 120):
            return uid, token

        if refresh_token:
            code, res = self._http_json(
                f"https://securetoken.googleapis.com/v1/token?key={urllib.parse.quote(self.api_key)}",
                method="POST",
                body={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                },
                form_encoded=True,
                timeout=12,
            )
            if code == 200 and isinstance(res, dict) and res.get("id_token"):
                new_uid = res.get("user_id") or uid
                new_token = res.get("id_token")
                new_refresh = res.get("refresh_token") or refresh_token
                exp_sec = int(res.get("expires_in") or 3600)
                with self._lock:
                    self._auth = {
                        "uid": new_uid,
                        "id_token": new_token,
                        "refresh_token": new_refresh,
                        "expires_at": time.time() + exp_sec,
                    }
                    self._last_error = None
                self._save_state()
                return new_uid, new_token

        code, res = self._http_json(
            f"https://identitytoolkit.googleapis.com/v1/accounts:signUp?key={urllib.parse.quote(self.api_key)}",
            method="POST",
            body={},
            timeout=12,
        )
        if code == 200 and isinstance(res, dict) and res.get("idToken") and res.get("localId"):
            new_uid = res["localId"]
            new_token = res["idToken"]
            new_refresh = res.get("refreshToken")
            exp_sec = int(res.get("expiresIn") or 3600)
            with self._lock:
                self._auth = {
                    "uid": new_uid,
                    "id_token": new_token,
                    "refresh_token": new_refresh,
                    "expires_at": time.time() + exp_sec,
                }
                self._last_error = None
            self._save_state()
            return new_uid, new_token

        err_msg = ""
        if isinstance(res, dict):
            err_inner = res.get("error")
            if isinstance(err_inner, dict):
                err_msg = str(err_inner.get("message") or "")
            else:
                err_msg = str(err_inner or "")
        if "CONFIGURATION_NOT_FOUND" in err_msg or "ADMIN_RESTRICTED_OPERATION" in err_msg:
            self._last_error = self.msg_l(
                "Enable Anonymous & Email/Password sign-in in Firebase Console > Authentication > Sign-in method.",
                "Firebase Console > Authentication > Sign-in method bölümünden Anonymous ve Email/Password girişlerini etkinleştirin.",
            )
        else:
            self._last_error = err_msg or f"Firebase Auth HTTP {code}"
        return None, None

    def _rtdb_request(self, path, method="GET", body=None, retry_auth=True, timeout=8):
        uid, token = self._ensure_auth(force_refresh=False)
        if not uid or not token:
            return 0, {"error": self._last_error or "Firebase auth unavailable"}
        clean_path = str(path or "").strip("/")
        url = f"{self.db_url}/{clean_path}.json?auth={urllib.parse.quote(token)}"
        code, res = self._http_json(url, method=method, body=body, timeout=timeout)
        if code == 401 and retry_auth:
            uid, token = self._ensure_auth(force_refresh=True)
            if uid and token:
                url = f"{self.db_url}/{clean_path}.json?auth={urllib.parse.quote(token)}"
                code, res = self._http_json(url, method=method, body=body, timeout=timeout)
        if code == 200:
            self._last_error = None
        elif isinstance(res, dict) and res.get("error"):
            self._last_error = str(res.get("error"))
        return code, res

    def _generate_unique_code(self):
        for _ in range(8):
            candidate = str(secrets.randbelow(9_000_000_000) + 1_000_000_000)
            with self._lock:
                if candidate in self._shares:
                    continue
            status, existing = self._rtdb_request(f"shares/{candidate}/meta", method="GET")
            if status == 200 and existing is not None:
                continue
            return candidate
        return str(secrets.randbelow(9_000_000_000) + 1_000_000_000)

    def get_relay_status(self):
        with self._lock:
            return {
                "connected": bool(self._auth.get("uid")) and not self._last_error,
                "host_uid": self._auth.get("uid"),
                "project_id": self.config.get("projectId"),
                "database_url": self.db_url,
                "last_error": self._last_error,
                "active_share_count": sum(1 for s in self._shares.values() if s.get("enabled", True)),
            }

    def list_shares(self, server_id=None):
        with self._lock:
            items = []
            for entry in self._shares.values():
                if server_id and entry.get("server_id") != server_id:
                    continue
                items.append({
                    "code": entry["code"],
                    "server_id": entry["server_id"],
                    "label": entry.get("label", ""),
                    "created_at": entry.get("created_at", 0),
                    "enabled": bool(entry.get("enabled", True)),
                    "permissions": dict(entry.get("permissions") or {}),
                })
        items.sort(key=lambda x: x.get("created_at", 0), reverse=True)
        return items

    def create_share(self, server_id, permissions=None, label=""):
        if not server_id:
            return {"success": False, "error": self.msg_l("No server selected", "Sunucu seçilmedi")}
        perms = normalize_permissions(permissions)
        if not any(perms.values()):
            perms["power"] = True
            perms["console"] = True
        code = self._generate_unique_code()
        entry = {
            "code": code,
            "server_id": str(server_id),
            "label": str(label or "").strip()[:48],
            "created_at": int(time.time() * 1000),
            "enabled": True,
            "permissions": perms,
        }
        with self._lock:
            self._shares[code] = entry
        self._save_state()
        sync_ok, _ = self._publish_share_meta(entry)
        self._wake_event.set()
        return {
            "success": True,
            "share": dict(entry),
            "synced": sync_ok,
            "relay_error": self._last_error,
        }

    def update_share_permissions(self, code, permissions, label=None):
        clean_code = str(code or "").strip()
        with self._lock:
            entry = self._shares.get(clean_code)
            if not entry:
                return {"success": False, "error": self.msg_l("Share code not found", "Paylaşım kodu bulunamadı")}
            entry["permissions"] = normalize_permissions(permissions)
            if label is not None:
                entry["label"] = str(label).strip()[:48]
            updated = dict(entry)
        self._save_state()
        sync_ok, _ = self._publish_share_meta(updated)
        self._wake_event.set()
        return {
            "success": True,
            "share": updated,
            "synced": sync_ok,
            "relay_error": self._last_error,
        }

    def delete_share(self, code):
        clean_code = str(code or "").strip()
        with self._lock:
            entry = self._shares.pop(clean_code, None)
        if not entry:
            return {"success": False, "error": self.msg_l("Share code not found", "Paylaşım kodu bulunamadı")}
        self._save_state()
        self._rtdb_request(f"shares/{clean_code}", method="DELETE")
        self._wake_event.set()
        return {"success": True, "code": clean_code}

    def delete_shares_for_server(self, server_id):
        if not server_id:
            return
        with self._lock:
            codes = [c for c, s in self._shares.items() if s.get("server_id") == server_id]
        for code in codes:
            self.delete_share(code)

    def _build_meta_payload(self, share_entry, host_uid):
        server_id = share_entry["server_id"]
        perms = normalize_permissions(share_entry.get("permissions"))
        get_snapshot = self.handlers.get("get_server_snapshot")
        snap = get_snapshot(server_id) if callable(get_snapshot) else None
        if not snap:
            return None
        console_lines = []
        if perms.get("console"):
            raw_logs = snap.get("console_lines") or []
            console_lines = [str(line)[:500] for line in raw_logs[-120:]]
        return {
            "hostUid": host_uid,
            "hostOffline": False,
            "code": share_entry["code"],
            "label": share_entry.get("label", ""),
            "serverId": server_id,
            "serverName": snap.get("name", "Minecraft Server"),
            "software": snap.get("software", "Paper"),
            "contentMode": snap.get("content_mode", "plugin"),
            "primaryDir": snap.get("primary_dir", "plugins"),
            "bedrock": snap.get("bedrock") or {"supported": False, "installed": False},
            "version": snap.get("version", ""),
            "motd": str(snap.get("motd") or "")[:160],
            "subdomain": snap.get("subdomain", ""),
            "address": snap.get("address", ""),
            "status": snap.get("status", "offline"),
            "tunnelStatus": snap.get("tunnel_status", "offline"),
            "cpu": round(float(snap.get("cpu", 0.0) or 0.0), 1),
            "ramMb": round(float(snap.get("ram_mb", 0.0) or 0.0), 1),
            "ramMaxGb": int(snap.get("ram_max", 4) or 4),
            "tps": round(float(snap.get("tps", 0.0) or 0.0), 1),
            "mspt": round(float(snap.get("mspt", 0.0) or 0.0), 1),
            "metricsHistory": list(snap.get("metrics_history") or [])[-30:],
            "playersOnline": int(snap.get("players", 0) or 0),
            "maxPlayers": int(snap.get("max_players", 20) or 20),
            "onlinePlayerNames": list(snap.get("online_player_names") or [])[:50],
            "permissions": perms,
            "consoleLines": console_lines,
            "lastHeartbeat": {".sv": "timestamp"},
        }

    def _publish_share_meta(self, share_entry):
        uid, token = self._ensure_auth(force_refresh=False)
        if not uid or not token:
            return False, "offline"
        payload = self._build_meta_payload(share_entry, uid)
        if payload is None:
            return False, "offline"
        status, _ = self._rtdb_request(f"shares/{share_entry['code']}/meta", method="PUT", body=payload)
        return status == 200, str(payload.get("status") or "offline")

    def _publish_public_statuses(self, offline=False):
        fn = self.handlers.get("get_public_status_servers")
        snaps = fn() if callable(fn) else []
        if not isinstance(snaps, list):
            snaps = []
        if offline:
            with self._lock:
                uid = self._auth.get("uid")
            if not uid:
                return False
            for snap in snaps:
                sub = str(snap.get("subdomain") or "").strip().lower()
                if not re.fullmatch(r"[a-z0-9-]{2,20}", sub):
                    continue
                try:
                    patch_body = {
                        "hostUid": uid,
                        "hostOffline": True,
                        "status": "offline",
                        "playersOnline": 0,
                        "lastHeartbeat": {".sv": "timestamp"},
                    }
                    self._rtdb_request(
                        f"publicStatus/{sub}",
                        method="PATCH",
                        body=patch_body,
                        retry_auth=False,
                        timeout=3,
                    )
                except Exception:
                    pass
            return False

        if not snaps:
            return False
        uid, token = self._ensure_auth(force_refresh=False)
        if not uid or not token:
            return False
        running_seen = False
        cur_subs = set()
        for snap in snaps:
            sub = str(snap.get("subdomain") or "").strip().lower()
            if not re.fullmatch(r"[a-z0-9-]{2,20}", sub):
                continue
            cur_subs.add(sub)
            st = str(snap.get("status") or "offline")
            if st in ("running", "starting"):
                running_seen = True
            body = {
                "hostUid": uid,
                "hostOffline": False,
                "subdomain": sub,
                "address": snap.get("address") or f"{sub}.furnacemc.xyz",
                "serverName": snap.get("name", "Minecraft Server"),
                "software": snap.get("software", "Paper"),
                "version": snap.get("version", ""),
                "motd": str(snap.get("motd") or "")[:160],
                "status": st,
                "playersOnline": int(snap.get("players", 0) or 0),
                "maxPlayers": int(snap.get("max_players", 20) or 20),
                "lastHeartbeat": {".sv": "timestamp"},
            }
            self._rtdb_request(f"publicStatus/{sub}", method="PUT", body=body, timeout=6)
        with self._lock:
            self._last_public_subs = cur_subs
        return running_seen

    def clear_public_status(self, subdomain):
        clean_sub = str(subdomain or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9-]{2,20}", clean_sub):
            return False
        uid, _ = self._ensure_auth(force_refresh=False)
        if not uid:
            return False
        st, _ = self._rtdb_request(f"publicStatus/{clean_sub}", method="DELETE", timeout=5)
        with self._lock:
            self._last_public_subs.discard(clean_sub)
        return st == 200

    def _publish_offline_state(self):
        with self._lock:
            active_shares = [dict(s) for s in self._shares.values() if s.get("enabled", True)]
            uid = self._auth.get("uid")
        if uid:
            for share in active_shares:
                try:
                    patch_body = {
                        "hostUid": uid,
                        "hostOffline": True,
                        "status": "offline",
                        "tunnelStatus": "offline",
                        "cpu": 0.0,
                        "ramMb": 0.0,
                        "tps": 0.0,
                        "mspt": 0.0,
                        "playersOnline": 0,
                        "onlinePlayerNames": [],
                        "lastHeartbeat": {".sv": "timestamp"},
                    }
                    self._rtdb_request(
                        f"shares/{share['code']}/meta",
                        method="PATCH",
                        body=patch_body,
                        retry_auth=False,
                        timeout=3,
                    )
                except Exception:
                    pass
            try:
                self._publish_public_statuses(offline=True)
            except Exception:
                pass

    def execute_remote_command(self, code, cmd_payload):
        clean_code = str(code or "").strip()
        with self._lock:
            share_entry = dict(self._shares.get(clean_code) or {})
        if not share_entry:
            return {"success": False, "error": "Share code is invalid or revoked"}

        if not isinstance(cmd_payload, dict):
            return {"success": False, "error": "Invalid command payload"}

        action = str(cmd_payload.get("action") or "").strip().lower()
        required_perm = ACTION_PERMISSION_MAP.get(action)
        if not required_perm:
            return {"success": False, "error": f"Unknown command action: {action}"}

        perms = normalize_permissions(share_entry.get("permissions"))
        if isinstance(required_perm, (tuple, list)):
            has_perm = any(perms.get(p, False) for p in required_perm)
            perm_label = " or ".join(required_perm)
        else:
            has_perm = perms.get(required_perm, False)
            perm_label = str(required_perm)
        if not has_perm:
            return {
                "success": False,
                "error": f"Permission denied: this share code does not have '{perm_label}' permission",
            }

        server_id = share_entry["server_id"]
        srv_folder = os.path.join(self.data_dir, server_id)
        if not os.path.isdir(srv_folder):
            return {"success": False, "error": "Target server folder does not exist"}

        if action == "start":
            fn = self.handlers.get("start_server")
            return fn(server_id) if callable(fn) else {"success": False, "error": "Handler unavailable"}
        if action == "stop":
            fn = self.handlers.get("stop_server")
            return fn(server_id) if callable(fn) else {"success": False, "error": "Handler unavailable"}
        if action == "restart":
            fn = self.handlers.get("restart_server")
            return fn(server_id) if callable(fn) else {"success": False, "error": "Handler unavailable"}
        if action == "kill":
            fn = self.handlers.get("kill_server")
            return fn(server_id) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "console_cmd":
            raw_cmd = str(cmd_payload.get("command") or "").strip()
            if not raw_cmd:
                return {"success": False, "error": "Empty console command"}
            if len(raw_cmd) > 512:
                return {"success": False, "error": "Command is too long"}
            fn = self.handlers.get("send_console_command")
            return fn(server_id, raw_cmd) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "get_console":
            fn = self.handlers.get("get_console_logs")
            lines = fn(server_id) if callable(fn) else []
            return {"success": True, "lines": [str(x)[:500] for x in (lines or [])[-150:]]}

        if action == "get_players":
            fn = self.handlers.get("get_players_data")
            data = fn(server_id) if callable(fn) else {}
            if isinstance(data, dict):
                out = dict(data)
                out["success"] = True
                return out
            return {"success": False, "error": "Handler unavailable"}

        if action in ("op_player", "deop_player", "whitelist_add", "whitelist_remove", "kick_player", "ban_player", "pardon_player"):
            player = str(cmd_payload.get("player") or "").strip()[:32]
            if not player or not re.fullmatch(r"[A-Za-z0-9_.\-]{1,32}", player):
                return {"success": False, "error": "Invalid player name"}
            reason = str(cmd_payload.get("reason") or "").strip()[:160]
            if action == "op_player":
                fn = self.handlers.get("set_player_op")
                return fn(server_id, player, True) if callable(fn) else {"success": False, "error": "Handler unavailable"}
            if action == "deop_player":
                fn = self.handlers.get("set_player_op")
                return fn(server_id, player, False) if callable(fn) else {"success": False, "error": "Handler unavailable"}
            if action == "whitelist_add":
                fn = self.handlers.get("set_player_whitelist")
                return fn(server_id, player, True) if callable(fn) else {"success": False, "error": "Handler unavailable"}
            if action == "whitelist_remove":
                fn = self.handlers.get("set_player_whitelist")
                return fn(server_id, player, False) if callable(fn) else {"success": False, "error": "Handler unavailable"}
            if action == "kick_player":
                fn = self.handlers.get("kick_player")
                return fn(server_id, player, reason) if callable(fn) else {"success": False, "error": "Handler unavailable"}
            if action == "ban_player":
                fn = self.handlers.get("ban_player")
                return fn(server_id, player, reason) if callable(fn) else {"success": False, "error": "Handler unavailable"}
            if action == "pardon_player":
                fn = self.handlers.get("pardon_player")
                return fn(server_id, player) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "get_backups":
            fn = self.handlers.get("get_backups")
            items = fn(server_id) if callable(fn) else []
            return {"success": True, "backups": items}

        if action == "create_backup":
            fn = self.handlers.get("create_backup")
            return fn(server_id) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "restore_backup":
            bname = os.path.basename(str(cmd_payload.get("name") or "").strip())
            if not bname or not bname.lower().endswith(".zip"):
                return {"success": False, "error": "Invalid backup filename"}
            fn = self.handlers.get("restore_backup")
            return fn(server_id, bname) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "delete_backup":
            bname = os.path.basename(str(cmd_payload.get("name") or "").strip())
            if not bname or not bname.lower().endswith(".zip"):
                return {"success": False, "error": "Invalid backup filename"}
            fn = self.handlers.get("delete_backup")
            return fn(server_id, bname) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "get_bedrock":
            fn = self.handlers.get("get_bedrock_info")
            return fn(server_id) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "install_bedrock":
            fn = self.handlers.get("install_bedrock")
            return fn(server_id) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "remove_bedrock":
            fn = self.handlers.get("remove_bedrock")
            return fn(server_id) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "list_files":
            return remote_list_files(srv_folder, cmd_payload.get("path", ""))

        if action == "read_file":
            return remote_read_file(srv_folder, cmd_payload.get("path", ""))

        if action == "write_file":
            return remote_write_file(srv_folder, cmd_payload.get("path", ""), cmd_payload.get("content", ""))

        if action == "create_file":
            return remote_write_file(srv_folder, cmd_payload.get("path", ""), cmd_payload.get("content", ""))

        if action == "delete_file":
            return remote_delete_file(srv_folder, cmd_payload.get("path", ""))

        if action == "get_properties":
            fn = self.handlers.get("get_properties")
            props = fn(server_id) if callable(fn) else {}
            return {"success": True, "properties": props}

        if action == "save_properties":
            new_props = cmd_payload.get("properties")
            if not isinstance(new_props, dict):
                return {"success": False, "error": "Invalid properties payload"}
            fn = self.handlers.get("save_properties")
            return fn(server_id, new_props) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "get_plugins":
            fn = self.handlers.get("get_plugins")
            items = fn(server_id) if callable(fn) else []
            return {"success": True, "plugins": items}

        if action == "toggle_plugin":
            fname = os.path.basename(str(cmd_payload.get("filename") or "").strip())
            folder = str(cmd_payload.get("folder") or "").strip().lower() or None
            if folder not in ("mods", "plugins"):
                folder = None
            if not fname:
                return {"success": False, "error": "Filename required"}
            fn = self.handlers.get("toggle_plugin")
            return fn(server_id, fname, folder=folder) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "delete_plugin":
            fname = os.path.basename(str(cmd_payload.get("filename") or "").strip())
            folder = str(cmd_payload.get("folder") or "").strip().lower() or None
            if folder not in ("mods", "plugins"):
                folder = None
            if not fname:
                return {"success": False, "error": "Filename required"}
            fn = self.handlers.get("delete_plugin")
            return fn(server_id, fname, folder=folder) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "search_plugins":
            query = str(cmd_payload.get("query") or "").strip()[:80]
            platform = str(cmd_payload.get("platform") or "all").strip().lower()
            content_mode = str(cmd_payload.get("content_mode") or "").strip().lower() or None
            if platform not in ("all", "modrinth", "curseforge"):
                platform = "all"
            if content_mode not in ("mod", "plugin"):
                content_mode = None
            fn = self.handlers.get("search_plugins_store")
            return fn(query, platform, server_id=server_id, content_mode=content_mode) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "install_plugin":
            platform = str(cmd_payload.get("platform") or "").strip().lower()
            plugin_id = str(cmd_payload.get("plugin_id") or "").strip()[:80]
            plugin_name = str(cmd_payload.get("plugin_name") or "plugin").strip()[:80]
            content_mode = str(cmd_payload.get("content_mode") or "").strip().lower() or None
            if content_mode not in ("mod", "plugin"):
                content_mode = None
            if platform not in ("modrinth", "curseforge") or not plugin_id:
                return {"success": False, "error": "Invalid store parameters"}
            fn = self.handlers.get("install_plugin_from_store")
            return fn(server_id, platform, plugin_id, plugin_name, content_mode=content_mode) if callable(fn) else {"success": False, "error": "Handler unavailable"}

        if action == "upload_plugin_chunk":
            return remote_upload_plugin_chunk(
                srv_folder,
                cmd_payload.get("upload_id"),
                cmd_payload.get("filename"),
                cmd_payload.get("chunk_index", 0),
                cmd_payload.get("total_chunks", 1),
                cmd_payload.get("data_b64", ""),
                target_dir=cmd_payload.get("target_dir", "plugins"),
            )

        return {"success": False, "error": "Unsupported command"}

    def _poll_commands_for_share(self, share_entry):
        code = share_entry["code"]
        status, cmds = self._rtdb_request(f"shares/{code}/commands", method="GET")
        if status != 200 or not isinstance(cmds, dict):
            return False, False
        any_handled = False
        need_meta_sync = False
        ordered_cmds = sorted(
            cmds.items(),
            key=lambda kv: int((kv[1] or {}).get("createdAt", 0)) if isinstance(kv[1], dict) else 0,
        )
        for cmd_id, payload in ordered_cmds:
            safe_id = re.sub(r"[^A-Za-z0-9_-]", "", str(cmd_id))
            if not safe_id:
                continue
            try:
                result = self.execute_remote_command(code, payload)
            except Exception as e:
                result = {"success": False, "error": str(e)}
            if not isinstance(result, dict):
                result = {"success": True, "data": result}
            result["cmdId"] = safe_id
            result["handledAt"] = int(time.time() * 1000)
            self._rtdb_request(f"shares/{code}/responses/{safe_id}", method="PUT", body=result)
            self._rtdb_request(f"shares/{code}/commands/{safe_id}", method="DELETE")
            any_handled = True
            act = str((payload or {}).get("action") or "").lower() if isinstance(payload, dict) else ""
            try:
                self._record_audit(share_entry, act, payload, result)
            except Exception:
                pass
            if act != "upload_plugin_chunk" or result.get("completed"):
                need_meta_sync = True
        return any_handled, need_meta_sync

    def _prune_old_responses(self, code):
        status, resps = self._rtdb_request(f"shares/{code}/responses", method="GET")
        if status != 200 or not isinstance(resps, dict) or len(resps) <= 25:
            return
        ordered = sorted(
            resps.items(),
            key=lambda kv: int((kv[1] or {}).get("handledAt", 0)) if isinstance(kv[1], dict) else 0,
        )
        for old_id, _ in ordered[:-20]:
            safe_id = re.sub(r"[^A-Za-z0-9_-]", "", str(old_id))
            if safe_id:
                self._rtdb_request(f"shares/{code}/responses/{safe_id}", method="DELETE")

    def trigger_heartbeat_now(self):
        self._last_heartbeat_ts = 0.0
        self._wake_event.set()

    def _run_loop(self):
        prune_counter = 0
        any_running = False
        burst_ticks = 0
        while not self._stop_event.is_set():
            try:
                with self._lock:
                    active_shares = [dict(s) for s in self._shares.values() if s.get("enabled", True)]

                pub_fn = self.handlers.get("get_public_status_servers")
                has_public = bool(callable(pub_fn) and pub_fn())

                if not active_shares and not has_public:
                    self._wake_event.wait(timeout=3.0)
                    self._wake_event.clear()
                    continue

                now = time.time()
                hb_interval = 2.5 if any_running else 5.0
                need_heartbeat = (now - self._last_heartbeat_ts) >= hb_interval
                if need_heartbeat:
                    self._last_heartbeat_ts = now
                    running_seen = False
                    for share in active_shares:
                        if self._stop_event.is_set():
                            break
                        _, srv_st = self._publish_share_meta(share)
                        if srv_st in ("running", "starting"):
                            running_seen = True
                    if has_public and not self._stop_event.is_set():
                        if self._publish_public_statuses(offline=False):
                            running_seen = True
                    any_running = running_seen
                    prune_counter += 1
                    if prune_counter >= 20:
                        prune_counter = 0
                        for share in active_shares:
                            if self._stop_event.is_set():
                                break
                            self._prune_old_responses(share["code"])

                any_cmd = False
                need_meta_sync = False
                for share in active_shares:
                    if self._stop_event.is_set():
                        break
                    handled, sync_now = self._poll_commands_for_share(share)
                    if handled:
                        any_cmd = True
                    if sync_now:
                        need_meta_sync = True

                if any_cmd:
                    burst_ticks = 6
                    if need_meta_sync:
                        time.sleep(0.3)
                        running_seen = False
                        for share in active_shares:
                            if self._stop_event.is_set():
                                break
                            _, srv_st = self._publish_share_meta(share)
                            if srv_st in ("running", "starting"):
                                running_seen = True
                        any_running = running_seen
                        self._last_heartbeat_ts = time.time()

                wait_s = 0.25 if burst_ticks > 0 else 1.2
                if burst_ticks > 0:
                    burst_ticks -= 1
                self._wake_event.wait(timeout=wait_s)
                self._wake_event.clear()
            except Exception as e:
                self._last_error = str(e)
                self._wake_event.wait(timeout=3.0)
                self._wake_event.clear()

    def check_subdomain(self, subdomain, server_id=None):
        clean_sub = str(subdomain or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9-]{2,20}", clean_sub):
            return {"checked": True, "available": False, "owned_by_self": False}
        uid, _ = self._ensure_auth(force_refresh=False)
        if not uid:
            return {"checked": False, "available": True, "owned_by_self": False}
        status, existing = self._rtdb_request(f"subdomains/{clean_sub}", method="GET", timeout=5)
        if status != 200:
            return {"checked": False, "available": True, "owned_by_self": False}
        if existing is None:
            return {"checked": True, "available": True, "owned_by_self": False}
        if isinstance(existing, dict):
            owner_uid = existing.get("hostUid")
            owner_sid = existing.get("serverId")
            if owner_uid == uid and server_id and owner_sid == str(server_id):
                return {"checked": True, "available": True, "owned_by_self": True}
            return {"checked": True, "available": False, "owned_by_self": (owner_uid == uid)}
        return {"checked": True, "available": False, "owned_by_self": False}

    def claim_subdomain(self, subdomain, server_id):
        clean_sub = str(subdomain or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9-]{2,20}", clean_sub):
            return {"success": False, "taken": False, "error": "Invalid subdomain"}
        uid, _ = self._ensure_auth(force_refresh=False)
        if not uid:
            return {"success": True, "claimed": False}
        chk = self.check_subdomain(clean_sub, server_id=server_id)
        if chk.get("checked") and not chk.get("available"):
            return {
                "success": False,
                "taken": True,
                "error": self.msg_l(
                    f"'{clean_sub}.furnacemc.xyz' is already taken. Please choose another subdomain.",
                    f"'{clean_sub}.furnacemc.xyz' daha önce alınmış. Lütfen başka bir subdomain seçin.",
                ),
            }
        body = {
            "hostUid": uid,
            "serverId": str(server_id),
            "claimedAt": {".sv": "timestamp"},
        }
        status, _ = self._rtdb_request(f"subdomains/{clean_sub}", method="PUT", body=body, timeout=6)
        if status == 200:
            return {"success": True, "claimed": True}
        if status in (401, 403):
            return {
                "success": False,
                "taken": True,
                "error": self.msg_l(
                    f"'{clean_sub}.furnacemc.xyz' is already taken. Please choose another subdomain.",
                    f"'{clean_sub}.furnacemc.xyz' daha önce alınmış. Lütfen başka bir subdomain seçin.",
                ),
            }
        return {"success": True, "claimed": False}

    def release_subdomain(self, subdomain, server_id=None):
        clean_sub = str(subdomain or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9-]{2,20}", clean_sub):
            return False
        uid, _ = self._ensure_auth(force_refresh=False)
        if not uid:
            return False
        status, existing = self._rtdb_request(f"subdomains/{clean_sub}", method="GET", timeout=5)
        if status != 200 or not isinstance(existing, dict):
            return False
        if existing.get("hostUid") != uid:
            return False
        if server_id and existing.get("serverId") not in (None, "", str(server_id)):
            return False
        del_status, _ = self._rtdb_request(f"subdomains/{clean_sub}", method="DELETE", timeout=5)
        return del_status == 200

    def sync_local_subdomains(self, servers_list):
        if not isinstance(servers_list, list):
            return
        uid, _ = self._ensure_auth(force_refresh=False)
        if not uid:
            return
        for srv in servers_list:
            if not isinstance(srv, dict):
                continue
            sid = srv.get("id")
            sub = str(srv.get("subdomain") or "").strip().lower()
            if not sid or not re.fullmatch(r"[a-z0-9-]{2,20}", sub):
                continue
            try:
                status, existing = self._rtdb_request(f"subdomains/{sub}", method="GET", timeout=5)
                if status == 200 and existing is None:
                    self._rtdb_request(
                        f"subdomains/{sub}",
                        method="PUT",
                        body={"hostUid": uid, "serverId": str(sid), "claimedAt": {".sv": "timestamp"}},
                        timeout=5,
                    )
            except Exception:
                pass

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="FirebaseRelayLoop", daemon=True)
            self._thread.start()

    def stop(self):
        was_stopped = self._stop_event.is_set()
        self._stop_event.set()
        self._wake_event.set()
        if not was_stopped:
            self._publish_offline_state()
