import asyncio
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request


TUNNEL_DOMAIN = "furnacemc.xyz"
TUNNEL_API_BASE = "http://furnacemc.xyz:8081"
TUNNEL_RELAY_HOST = "furnacemc.xyz"
TUNNEL_RELAY_PORT = 7000
TUNNEL_TOKEN = "115277"
CHUNK_SIZE = 65536

_SUBDOMAIN_RE = re.compile(r"^[a-z0-9-]{2,20}$")


def validate_subdomain(raw_subdomain):
    """Validate subdomain: lowercase letters, digits, hyphen; 2-20 chars."""
    sub = str(raw_subdomain or "").strip().lower()
    if not sub:
        return False, sub, "Subdomain is required.", "Subdomain alanı zorunludur."
    if len(sub) < 2 or len(sub) > 20:
        return (
            False,
            sub,
            "Subdomain must be between 2 and 20 characters.",
            "Subdomain 2 ile 20 karakter arasında olmalıdır.",
        )
    if not _SUBDOMAIN_RE.fullmatch(sub):
        return (
            False,
            sub,
            "Subdomain can only contain lowercase letters (a-z), numbers (0-9), and hyphens (-).",
            "Subdomain yalnızca küçük harf (a-z), rakam (0-9) ve tire (-) içerebilir.",
        )
    if sub.startswith("-") or sub.endswith("-"):
        return (
            False,
            sub,
            "Subdomain cannot start or end with a hyphen (-).",
            "Subdomain tire (-) ile başlayamaz veya bitemez.",
        )
    return True, sub, "", ""


def suggest_subdomain(server_name):
    """Build a valid 2-20 character default subdomain slug from a server name."""
    raw = str(server_name or "").strip().lower()
    # Transliterate common Turkish characters to ASCII
    tr_map = str.maketrans("çğıöşü", "cgiosu")
    raw = raw.translate(tr_map)
    slug = re.sub(r"[^a-z0-9-]+", "-", raw)
    slug = re.sub(r"-{2,}", "-", slug).strip("-")
    if len(slug) > 20:
        slug = slug[:20].rstrip("-")
    if len(slug) < 2:
        slug = f"srv-{int(time.time()) % 10000}"
    return slug


def read_server_port(srv_folder, default_port=25565):
    prop_path = os.path.join(srv_folder, "server.properties") if srv_folder else ""
    if prop_path and os.path.isfile(prop_path):
        try:
            with open(prop_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    s = line.strip()
                    if s.startswith("server-port="):
                        val = int(s.split("=", 1)[1].strip())
                        if 1 <= val <= 65535:
                            return val
        except Exception:
            pass
    return default_port


def detect_simple_voice_chat(srv_folder):
    result = {"detected": False, "kind": None, "file": None}
    if not srv_folder or not os.path.isdir(srv_folder):
        return result
    for sub, kind in (("plugins", "plugin"), ("mods", "mod")):
        d = os.path.join(srv_folder, sub)
        if not os.path.isdir(d):
            continue
        try:
            for fn in os.listdir(d):
                fl = fn.lower()
                if fl.endswith(".jar") and ("voicechat" in fl or "simplevoicechat" in fl or "simple-voice-chat" in fl):
                    return {"detected": True, "kind": kind, "file": fn}
        except Exception:
            pass
    return result


def _voicechat_config_candidates(srv_folder):
    return [
        os.path.join(srv_folder, "plugins", "voicechat", "voicechat-server.properties"),
        os.path.join(srv_folder, "config", "voicechat", "voicechat-server.properties"),
        os.path.join(srv_folder, "plugins", "voicechat", "config.yml"),
    ]


def read_voicechat_config(srv_folder):
    out = {"path": None, "port": None, "voice_host": None}
    if not srv_folder:
        return out
    for fp in _voicechat_config_candidates(srv_folder):
        if os.path.isfile(fp):
            out["path"] = fp
            try:
                with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        s = line.strip()
                        if not s or s.startswith("#"):
                            continue
                        if s.startswith("port=") or s.startswith("port:"):
                            sep = "=" if "=" in s else ":"
                            out["port"] = s.split(sep, 1)[1].strip()
                        elif s.startswith("voice_host=") or s.startswith("voice_host:"):
                            sep = "=" if "=" in s else ":"
                            out["voice_host"] = s.split(sep, 1)[1].strip().strip("'\"")
            except Exception:
                pass
            break
    return out


def write_voicechat_config(srv_folder, voice_host="", port=24454, software=""):
    if not srv_folder:
        return {"success": False, "error": "Invalid server folder"}
    is_modded = any(k in str(software or "").lower() for k in ("fabric", "forge", "neoforge"))
    existing = next((p for p in _voicechat_config_candidates(srv_folder) if os.path.isfile(p)), None)
    if existing:
        cfg_path = existing
    elif is_modded:
        cfg_path = os.path.join(srv_folder, "config", "voicechat", "voicechat-server.properties")
    else:
        cfg_path = os.path.join(srv_folder, "plugins", "voicechat", "voicechat-server.properties")

    os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
    is_yml = cfg_path.endswith(".yml")
    sep = ": " if is_yml else "="

    lines = []
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.read().splitlines()
        except Exception:
            lines = []

    has_port = False
    has_host = False
    new_lines = []
    for line in lines:
        s = line.strip()
        if s.startswith("port=") or s.startswith("port:"):
            new_lines.append(f"port{sep}{int(port)}")
            has_port = True
        elif s.startswith("voice_host=") or s.startswith("voice_host:"):
            new_lines.append(f"voice_host{sep}{voice_host}")
            has_host = True
        else:
            new_lines.append(line)

    if not has_port:
        new_lines.append(f"port{sep}{int(port)}")
    if not has_host:
        new_lines.append(f"voice_host{sep}{voice_host}")

    with open(cfg_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(new_lines) + "\n")
    return {"success": True, "path": cfg_path, "port": int(port), "voice_host": voice_host}


def _set_tcp_nodelay(writer):
    try:
        sock = writer.get_extra_info("socket")
        if sock is not None:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            if os.name == "nt" and hasattr(socket, "SIO_KEEPALIVE_VALS"):
                sock.ioctl(socket.SIO_KEEPALIVE_VALS, (1, 25000, 10000))
            else:
                if hasattr(socket, "TCP_KEEPIDLE"):
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 25)
                if hasattr(socket, "TCP_KEEPINTVL"):
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10)
                if hasattr(socket, "TCP_KEEPCNT"):
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
    except Exception:
        pass


class _ServerTunnelSession:
    """Runs one pure-Python asyncio reverse-TCP tunnel session on a dedicated daemon thread."""

    def __init__(
        self,
        server_id,
        subdomain,
        api_port,
        address,
        local_port,
        relay_host,
        relay_port,
        token,
        log_cb=None,
        state_cb=None,
        msg_l_fn=None,
        reregister_fn=None,
    ):
        self.server_id = server_id
        self.subdomain = subdomain
        self.api_port = int(api_port)
        self.address = address
        self.local_port = int(local_port)
        self.relay_host = relay_host
        self.relay_port = int(relay_port)
        self.token = token
        self.log_cb = log_cb
        self.state_cb = state_cb
        self.msg_l = msg_l_fn or (lambda en, tr: en)
        self.reregister_fn = reregister_fn
        self._has_logged_connected = False
        self._rapid_drops = 0

        self.status = "starting"  # starting | connected | error | offline
        self.error_message = None
        self.active_connections = 0
        self.total_connections = 0

        self._stop_flag = threading.Event()
        self._loop = None
        self._stop_async_event = None
        self._control_writer = None
        self._data_tasks = set()
        self._thread = None

    def _log(self, en_text, tr_text):
        if self.log_cb:
            try:
                self.log_cb(self.msg_l(en_text, tr_text))
            except Exception:
                pass

    def _emit_state(self, event_name):
        if self.state_cb:
            try:
                self.state_cb(
                    event_name,
                    {
                        "event": event_name,
                        "server_id": self.server_id,
                        "subdomain": self.subdomain,
                        "port": self.api_port,
                        "address": self.address,
                        "local_port": self.local_port,
                        "status": self.status,
                        "error": self.error_message,
                        "active_connections": self.active_connections,
                    },
                )
            except Exception:
                pass

    def start(self):
        self._thread = threading.Thread(target=self._run_thread, daemon=True, name=f"FurnaceTunnel-{self.server_id}")
        self._thread.start()

    def _run_thread(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._stop_async_event = asyncio.Event()
        try:
            loop.run_until_complete(self._control_loop())
        except Exception as e:
            if not self._stop_flag.is_set():
                self.status = "error"
                self.error_message = str(e)
                self._log(
                    f"[Furnace Tunnel] Connection error: {e}",
                    f"[Furnace Tüneli] Bağlantı hatası: {e}",
                )
                self._emit_state("tunnel_error")
        finally:
            try:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:
                pass
            try:
                loop.close()
            except Exception:
                pass
            self._loop = None
            if self._stop_flag.is_set():
                self.status = "offline"

    async def _pipe(self, reader, writer):
        try:
            while not self._stop_flag.is_set():
                chunk = await reader.read(CHUNK_SIZE)
                if not chunk:
                    break
                writer.write(chunk)
                await writer.drain()
        except (asyncio.CancelledError, ConnectionResetError, BrokenPipeError, OSError):
            pass
        finally:
            try:
                if not writer.is_closing():
                    if writer.can_write_eof():
                        try:
                            writer.write_eof()
                        except Exception:
                            pass
                    writer.close()
            except Exception:
                pass

    async def _handle_data_connection(self, conn_id):
        relay_reader = relay_writer = None
        local_reader = local_writer = None
        self.active_connections += 1
        self.total_connections += 1
        try:
            relay_reader, relay_writer = await asyncio.wait_for(
                asyncio.open_connection(self.relay_host, self.relay_port),
                timeout=12.0,
            )
            _set_tcp_nodelay(relay_writer)
            relay_writer.write(f"DATA {self.token} {conn_id}\n".encode("utf-8"))
            await relay_writer.drain()

            local_reader, local_writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", self.local_port),
                timeout=8.0,
            )
            _set_tcp_nodelay(local_writer)

            t1 = asyncio.create_task(self._pipe(relay_reader, local_writer))
            t2 = asyncio.create_task(self._pipe(local_reader, relay_writer))
            await asyncio.gather(t1, t2, return_exceptions=True)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass
        finally:
            self.active_connections = max(0, self.active_connections - 1)
            for w in (relay_writer, local_writer):
                if w is not None:
                    try:
                        w.close()
                        await w.wait_closed()
                    except Exception:
                        pass

    async def _control_loop(self):
        backoff = 1.5
        need_reregister = False
        while not self._stop_flag.is_set():
            reader = writer = None
            connected_at = None
            got_relay_err = False
            try:
                if need_reregister and self.reregister_fn:
                    need_reregister = False
                    loop = asyncio.get_running_loop()
                    reg = await loop.run_in_executor(None, self.reregister_fn, self.subdomain)
                    if reg and reg.get("success") and reg.get("port"):
                        self.api_port = int(reg["port"])
                        self.address = reg.get("address") or self.address

                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(self.relay_host, self.relay_port),
                    timeout=12.0,
                )
                self._control_writer = writer
                _set_tcp_nodelay(writer)

                reg_line = f"REGISTER {self.token} {self.api_port}\n"
                writer.write(reg_line.encode("utf-8"))
                await writer.drain()

                connected_at = time.monotonic()
                prev_status = self.status
                self.status = "connected"
                self.error_message = None
                if not self._has_logged_connected or (prev_status != "connected" and self._rapid_drops == 0):
                    self._has_logged_connected = True
                    self._log(
                        f"[Furnace Tunnel] Connected! Public address: {self.address} -> 127.0.0.1:{self.local_port}",
                        f"[Furnace Tüneli] Bağlandı! Genel adres: {self.address} -> 127.0.0.1:{self.local_port}",
                    )
                self._emit_state("tunnel_ready")

                while not self._stop_flag.is_set():
                    read_task = asyncio.create_task(reader.readline())
                    stop_task = asyncio.create_task(self._stop_async_event.wait())
                    done, pending = await asyncio.wait(
                        {read_task, stop_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for p in pending:
                        p.cancel()

                    if stop_task in done:
                        break

                    raw_line = read_task.result()
                    if not raw_line:
                        break

                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue

                    if line.startswith("NEW "):
                        parts = line.split()
                        if len(parts) >= 2:
                            conn_id = parts[1]
                            task = asyncio.create_task(self._handle_data_connection(conn_id))
                            self._data_tasks.add(task)
                            task.add_done_callback(self._data_tasks.discard)
                    elif line.upper() == "PING":
                        try:
                            writer.write(b"PONG\n")
                            await writer.drain()
                        except Exception:
                            break
                    elif line.upper().startswith("ERR"):
                        got_relay_err = True
                        self.status = "error"
                        self.error_message = line
                        self._log(
                            f"[Furnace Tunnel] Relay error: {line}",
                            f"[Furnace Tüneli] Röle hatası: {line}",
                        )
                        self._emit_state("tunnel_error")
                        break

            except asyncio.CancelledError:
                break
            except Exception as e:
                if not self._stop_flag.is_set():
                    self.status = "error"
                    self.error_message = str(e)
                    if self._rapid_drops == 0:
                        self._log(
                            f"[Furnace Tunnel] Relay connection lost ({e}). Reconnecting...",
                            f"[Furnace Tüneli] Tünel bağlantısı kesildi ({e}). Yeniden bağlanılıyor...",
                        )
                    self._emit_state("tunnel_error")
            finally:
                if writer is not None:
                    try:
                        writer.close()
                        await writer.wait_closed()
                    except Exception:
                        pass
                self._control_writer = None

            if self._stop_flag.is_set():
                break

            uptime = (time.monotonic() - connected_at) if connected_at is not None else 0.0
            if uptime >= 15.0 and not got_relay_err:
                backoff = 1.5
                self._rapid_drops = 0
                need_reregister = True
            else:
                self._rapid_drops += 1
                need_reregister = True
                if self._rapid_drops == 2:
                    self._log(
                        f"[Furnace Tunnel] Tunnel connection dropped quickly; refreshing registration and retrying in {backoff:.0f}s...",
                        f"[Furnace Tüneli] Tünel bağlantısı hemen kapandı; kayıt yenilenip {backoff:.0f} sn sonra tekrar deneniyor...",
                    )
                backoff = min(15.0, backoff * 1.8)

            try:
                await asyncio.wait_for(self._stop_async_event.wait(), timeout=backoff)
                break
            except asyncio.TimeoutError:
                pass

        for t in list(self._data_tasks):
            t.cancel()
        if self._data_tasks:
            await asyncio.gather(*list(self._data_tasks), return_exceptions=True)
        self._data_tasks.clear()

    def stop(self, timeout=3.0):
        self._stop_flag.set()
        loop = self._loop
        if loop is not None and not loop.is_closed():
            def _wake():
                if self._stop_async_event is not None:
                    self._stop_async_event.set()
                if self._control_writer is not None:
                    try:
                        self._control_writer.close()
                    except Exception:
                        pass
                for t in list(self._data_tasks):
                    t.cancel()

            try:
                loop.call_soon_threadsafe(_wake)
            except Exception:
                pass
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=timeout)
        self.status = "offline"


class FurnaceTunnelManager:
    """Manages dynamic subdomain registration (/register, /unregister) and embedded asyncio TCP tunnels."""

    def __init__(
        self,
        api_base=TUNNEL_API_BASE,
        relay_host=TUNNEL_RELAY_HOST,
        relay_port=TUNNEL_RELAY_PORT,
        token=TUNNEL_TOKEN,
        domain=TUNNEL_DOMAIN,
        open_url_fn=None,
        msg_l_fn=None,
    ):
        self.api_base = str(api_base).rstrip("/")
        self.relay_host = relay_host
        self.relay_port = int(relay_port)
        self.token = str(token)
        self.domain = domain
        self.open_url = open_url_fn or urllib.request.urlopen
        self.msg_l = msg_l_fn or (lambda en, tr: en)
        self.on_state_change = None

        self._lock = threading.Lock()
        self._op_lock = threading.RLock()
        self._sessions = {}
        self._last_info = {}

    def _post_json(self, path, payload, timeout=10):
        url = f"{self.api_base}{path}"
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "FurnaceHosting/1.3",
            },
            method="POST",
        )
        try:
            with self.open_url(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                data = json.loads(raw) if raw.strip() else {}
                return True, resp.status, data, None
        except urllib.error.HTTPError as he:
            err_body = ""
            try:
                err_body = he.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            parsed = {}
            try:
                parsed = json.loads(err_body) if err_body.strip() else {}
            except Exception:
                pass
            err_msg = parsed.get("error") or parsed.get("message") or err_body.strip() or f"HTTP {he.code}"
            return False, he.code, parsed, err_msg
        except Exception as e:
            return False, 0, {}, str(e)

    def register_subdomain(self, subdomain):
        ok, clean_sub, err_en, err_tr = validate_subdomain(subdomain)
        if not ok:
            return {"success": False, "error": self.msg_l(err_en, err_tr)}

        success, status_code, data, err_msg = self._post_json(
            "/register",
            {"subdomain": clean_sub, "token": self.token},
            timeout=10,
        )
        if not success:
            friendly = self._friendly_api_error(status_code, err_msg, clean_sub)
            return {"success": False, "error": friendly, "raw_error": err_msg, "status_code": status_code}

        port = data.get("port")
        address = data.get("address") or f"{clean_sub}.{self.domain}"
        if not port:
            err_api = data.get("error") or data.get("message") or self.msg_l(
                "Tunnel API did not return a valid port.",
                "Tünel API geçerli bir port döndürmedi.",
            )
            return {"success": False, "error": str(err_api)}

        return {
            "success": True,
            "subdomain": clean_sub,
            "port": int(port),
            "address": str(address).strip(),
        }

    def unregister_subdomain(self, subdomain):
        if not subdomain:
            return {"success": True}
        clean_sub = str(subdomain).strip().lower()
        success, _code, _data, err_msg = self._post_json(
            "/unregister",
            {"subdomain": clean_sub, "token": self.token},
            timeout=5,
        )
        return {"success": success, "error": err_msg}

    def _friendly_api_error(self, status_code, raw_err, subdomain):
        low = str(raw_err or "").lower()
        if "in use" in low or "already" in low or "taken" in low or status_code == 409:
            return self.msg_l(
                f"Subdomain '{subdomain}.{self.domain}' is already in use. Please choose another subdomain.",
                f"'{subdomain}.{self.domain}' subdomaini şu anda kullanımda. Lütfen başka bir subdomain seçin.",
            )
        if "no port" in low or "full" in low or "exhausted" in low or status_code == 503:
            return self.msg_l(
                "No free tunnel ports are currently available on furnacemc.xyz. Please try again shortly.",
                "furnacemc.xyz üzerinde şu anda boş tünel portu kalmadı. Lütfen biraz sonra tekrar deneyin.",
            )
        if "invalid" in low or status_code == 400:
            return self.msg_l(
                f"Invalid subdomain '{subdomain}'. Use 2-20 lowercase letters, numbers, or hyphens.",
                f"Geçersiz subdomain '{subdomain}'. 2-20 karakter arasında küçük harf, rakam veya tire kullanın.",
            )
        if status_code in (401, 403):
            return self.msg_l(
                "Tunnel authentication failed (invalid token).",
                "Tünel kimlik doğrulaması başarısız (geçersiz token).",
            )
        if status_code == 0:
            return self.msg_l(
                f"Could not reach tunnel server ({self.api_base}): {raw_err}",
                f"Tünel sunucusuna ulaşılamadı ({self.api_base}): {raw_err}",
            )
        return self.msg_l(
            f"Tunnel registration failed ({status_code}): {raw_err}",
            f"Tünel kaydı başarısız ({status_code}): {raw_err}",
        )

    def start_server_tunnel(self, server_id, subdomain, local_port=25565, log_callback=None):
        with self._op_lock:
            return self._start_server_tunnel_locked(server_id, subdomain, local_port, log_callback)

    def _start_server_tunnel_locked(self, server_id, subdomain, local_port=25565, log_callback=None):
        self.stop_server_tunnel(server_id, unregister=True)

        ok, clean_sub, err_en, err_tr = validate_subdomain(subdomain)
        if not ok:
            err_text = self.msg_l(err_en, err_tr)
            with self._lock:
                self._last_info[server_id] = {
                    "status": "error",
                    "subdomain": clean_sub,
                    "address": None,
                    "port": None,
                    "local_port": int(local_port),
                    "error": err_text,
                }
            return {"success": False, "error": err_text}

        with self._lock:
            self._last_info[server_id] = {
                "status": "starting",
                "subdomain": clean_sub,
                "address": f"{clean_sub}.{self.domain}",
                "port": None,
                "local_port": int(local_port),
                "error": None,
            }

        if log_callback:
            try:
                log_callback(
                    self.msg_l(
                        f"[Furnace Tunnel] Registering {clean_sub}.{self.domain}...",
                        f"[Furnace Tüneli] {clean_sub}.{self.domain} kaydediliyor...",
                    )
                )
            except Exception:
                pass

        reg = self.register_subdomain(clean_sub)
        if not reg.get("success"):
            err_text = reg.get("error") or self.msg_l("Tunnel registration failed", "Tünel kaydı başarısız")
            with self._lock:
                self._last_info[server_id] = {
                    "status": "error",
                    "subdomain": clean_sub,
                    "address": None,
                    "port": None,
                    "local_port": int(local_port),
                    "error": err_text,
                }
            if log_callback:
                try:
                    log_callback(f"[Furnace Tunnel] ❌ {err_text}")
                except Exception:
                    pass
            if self.on_state_change:
                try:
                    self.on_state_change(
                        "tunnel_error",
                        {
                            "event": "tunnel_error",
                            "server_id": server_id,
                            "subdomain": clean_sub,
                            "status": "error",
                            "error": err_text,
                        },
                    )
                except Exception:
                    pass
            return {"success": False, "error": err_text}

        api_port = reg["port"]
        address = reg["address"]

        def _on_session_state(ev_name, payload):
            with self._lock:
                self._last_info[server_id] = {
                    "status": payload.get("status", "connected"),
                    "subdomain": clean_sub,
                    "address": address,
                    "port": api_port,
                    "local_port": int(local_port),
                    "error": payload.get("error"),
                    "active_connections": payload.get("active_connections", 0),
                }
            if self.on_state_change:
                try:
                    self.on_state_change(ev_name, payload)
                except Exception:
                    pass

        session = _ServerTunnelSession(
            server_id=server_id,
            subdomain=clean_sub,
            api_port=api_port,
            address=address,
            local_port=local_port,
            relay_host=self.relay_host,
            relay_port=self.relay_port,
            token=self.token,
            log_cb=log_callback,
            state_cb=_on_session_state,
            msg_l_fn=self.msg_l,
            reregister_fn=self.register_subdomain,
        )

        with self._lock:
            self._sessions[server_id] = session
            self._last_info[server_id] = {
                "status": "starting",
                "subdomain": clean_sub,
                "address": address,
                "port": api_port,
                "local_port": int(local_port),
                "error": None,
                "active_connections": 0,
            }

        session.start()
        return {
            "success": True,
            "subdomain": clean_sub,
            "port": api_port,
            "address": address,
        }

    def get_active_session(self, server_id):
        with self._lock:
            return self._sessions.get(server_id)

    def stop_server_tunnel(self, server_id, unregister=True, expected_session=None):
        with self._op_lock:
            session = None
            with self._lock:
                cur = self._sessions.get(server_id)
                if expected_session is not None and cur is not expected_session:
                    return {"success": True, "skipped": True}
                session = self._sessions.pop(server_id, None)
                prev_info = self._last_info.get(server_id)
                if prev_info:
                    prev_info["status"] = "offline"
                    prev_info["active_connections"] = 0

            if session is not None:
                try:
                    session.stop(timeout=3.0)
                except Exception:
                    pass
                if unregister and session.subdomain:
                    try:
                        self.unregister_subdomain(session.subdomain)
                    except Exception:
                        pass
                if self.on_state_change:
                    try:
                        self.on_state_change(
                            "tunnel_stopped",
                            {
                                "event": "tunnel_stopped",
                                "server_id": server_id,
                                "subdomain": session.subdomain,
                                "status": "offline",
                            },
                        )
                    except Exception:
                        pass
            return {"success": True}

    def stop_all(self):
        with self._lock:
            sids = list(self._sessions.keys())
        for sid in sids:
            self.stop_server_tunnel(sid, unregister=True)

    def get_server_tunnel_state(self, server_id, fallback_subdomain=None, local_port=25565):
        with self._lock:
            session = self._sessions.get(server_id)
            info = dict(self._last_info.get(server_id) or {})

        if session is not None:
            return {
                "status": session.status,
                "subdomain": session.subdomain,
                "address": session.address,
                "port": session.api_port,
                "local_port": session.local_port,
                "error": session.error_message,
                "active_connections": session.active_connections,
                "total_connections": session.total_connections,
            }

        sub = info.get("subdomain") or fallback_subdomain or ""
        addr = info.get("address") or (f"{sub}.{self.domain}" if sub else "")
        return {
            "status": info.get("status", "offline"),
            "subdomain": sub,
            "address": addr,
            "port": info.get("port"),
            "local_port": info.get("local_port") or int(local_port),
            "error": info.get("error"),
            "active_connections": 0,
            "total_connections": 0,
        }
