import webview
import os
import sys
import atexit
import json
import shutil
import urllib.request
import urllib.parse
import urllib.error
import ssl
import subprocess
import threading
import time
import zipfile
import re
import webbrowser
from datetime import datetime
import psutil
import socket
import gzip
import struct
import hashlib
import uuid
import ctypes

# Set explicit Windows AppUserModelID so taskbar groups properly and displays application icon
if os.name == 'nt':
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('FurnaceStudio.FurnaceHosting.App.1.3')
    except Exception:
        pass

NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0

def get_silent_kwargs():
    kwargs = {"creationflags": NO_WINDOW}
    if os.name == 'nt':
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0  # SW_HIDE (Pencereleri tamamen gizler)
        kwargs["startupinfo"] = si
    return kwargs

def silent_run(cmd, **kwargs):
    default_kw = get_silent_kwargs()
    default_kw.update(kwargs)
    return subprocess.run(cmd, **default_kw)

def silent_check_output(cmd, **kwargs):
    default_kw = get_silent_kwargs()
    default_kw.update(kwargs)
    return subprocess.check_output(cmd, **default_kw)

def silent_popen(cmd, **kwargs):
    default_kw = get_silent_kwargs()
    default_kw.update(kwargs)
    return subprocess.Popen(cmd, **default_kw)

def get_base_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

def get_resource_path(relative_path):
    if hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(get_base_dir(), relative_path)

DATA_DIR = os.path.join(get_base_dir(), "servers_data")
SERVERS_JSON = os.path.join(DATA_DIR, "servers.json")
if sys.platform == "linux":
    LOCAL_APPDATA_SETTINGS_DIR = os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"),
        "furnace-hosting",
    )
else:
    LOCAL_APPDATA_SETTINGS_DIR = os.path.join(os.path.expandvars(r"%LOCALAPPDATA%"), "FurnaceHosting")
APPDATA_SETTINGS_JSON = os.path.join(LOCAL_APPDATA_SETTINGS_DIR, "settings.json")
LOCAL_SETTINGS_JSON = os.path.join(DATA_DIR, "settings.json")

APP_SETTINGS = {"lang": "en", "theme": "black"}

def load_app_settings():
    global APP_SETTINGS
    for path in [APPDATA_SETTINGS_JSON, LOCAL_SETTINGS_JSON]:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    lang = data.get("lang", "en")
                    theme = data.get("theme", "black")
                    if lang not in ("en", "tr"):
                        lang = "en"
                    if theme not in ("black", "gray", "blue", "white", "oled"):
                        theme = "black"
                    APP_SETTINGS = {"lang": lang, "theme": theme}
                    return APP_SETTINGS
            except Exception:
                pass
    APP_SETTINGS = {"lang": "en", "theme": "black"}
    return APP_SETTINGS

def save_app_settings_to_disk(lang=None, theme=None):
    global APP_SETTINGS
    if lang in ("en", "tr"):
        APP_SETTINGS["lang"] = lang
    if theme in ("black", "gray", "blue", "white", "oled"):
        APP_SETTINGS["theme"] = theme
    for path in [APPDATA_SETTINGS_JSON, LOCAL_SETTINGS_JSON]:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(APP_SETTINGS, f, indent=2, ensure_ascii=False)
        except Exception:
            pass
    return APP_SETTINGS

def msg_l(en_text, tr_text):
    return tr_text if APP_SETTINGS.get("lang") == "tr" else en_text

def _build_ssl_context():
    cafile = None
    try:
        import certifi
        c_path = certifi.where()
        if c_path and os.path.exists(c_path):
            cafile = c_path
    except Exception:
        pass

    if not cafile:
        candidates = [
            os.environ.get("SSL_CERT_FILE"),
            os.environ.get("REQUESTS_CA_BUNDLE"),
            "/etc/pki/tls/certs/ca-bundle.crt",
            "/etc/ssl/certs/ca-certificates.crt",
        ]
        for p in candidates:
            if p and os.path.exists(p):
                cafile = p
                break

    if cafile:
        return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()

_SSL_CONTEXT = _build_ssl_context()

def open_url(req, timeout=10):
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=_SSL_CONTEXT)
    except (ssl.SSLError, urllib.error.URLError) as e:
        if sys.platform == "linux":
            reason = getattr(e, "reason", e)
            if isinstance(e, ssl.SSLError) or isinstance(reason, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in str(e):
                return urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context())
        raise

# ==================== LINUX SNAP HARİCİ KOMUT & PANO YARDIMCILARI ====================
_LINUX_SNAP_ENV_KEYS = (
    "LD_LIBRARY_PATH",
    "PYTHONHOME",
    "PYTHONPATH",
    "QT_QPA_PLATFORM",
    "QT_XCB_GL_INTEGRATION",
    "QT_QUICK_BACKEND",
    "LIBGL_DRIVERS_PATH",
    "__EGL_VENDOR_LIBRARY_DIRS",
    "QTWEBENGINE_CHROMIUM_FLAGS",
)

def _clean_linux_env():
    env = os.environ.copy()
    for key in _LINUX_SNAP_ENV_KEYS:
        env.pop(key, None)
    return env

def _open_external_linux(target):
    target_str = str(target or "").strip()
    if not target_str:
        return False
    clean_env = _clean_linux_env()
    subprocess.Popen(
        ["xdg-open", target_str],
        env=clean_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return True

def _copy_to_clipboard_linux(text):
    text_str = "" if text is None else str(text)
    encoded = text_str.encode("utf-8")
    clean_env = _clean_linux_env()

    tools = []
    if clean_env.get("WAYLAND_DISPLAY"):
        tools.append(["wl-copy"])
    tools.extend([
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
    ])
    if not clean_env.get("WAYLAND_DISPLAY"):
        tools.append(["wl-copy"])

    for cmd in tools:
        exe = shutil.which(cmd[0], path=clean_env.get("PATH"))
        if not exe:
            continue
        try:
            res = subprocess.run(
                [exe] + cmd[1:],
                input=encoded,
                env=clean_env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            if res.returncode == 0:
                return True
        except Exception:
            continue

    # Sistemde wl-copy / xclip / xsel yoksa QApplication.clipboard().setText() ana Qt iş parçacığında çağrılır
    try:
        try:
            from PyQt6.QtCore import QTimer
            from PyQt6.QtWidgets import QApplication
        except ImportError:
            from qtpy.QtCore import QTimer
            from qtpy.QtWidgets import QApplication

        app_inst = QApplication.instance()
        if app_inst is not None:
            def _set_qt_clipboard():
                try:
                    cb = QApplication.clipboard()
                    if cb is not None:
                        cb.setText(text_str)
                except Exception:
                    pass
            try:
                QTimer.singleShot(0, app_inst, _set_qt_clipboard)
            except TypeError:
                QTimer.singleShot(0, _set_qt_clipboard)
            return True
    except Exception:
        pass
    return False

_LINUX_WEBVIEW_BRIDGE_JS = r"""
(function () {
  if (window.__furnaceLinuxHooksInstalled) return;
  window.__furnaceLinuxHooksInstalled = true;

  const origWindowOpen = window.open ? window.open.bind(window) : null;
  window.open = function (url, target, features) {
    try {
      const urlStr = String(url || '');
      if (/^https?:\/\//i.test(urlStr) && window.pywebview && window.pywebview.api && window.pywebview.api.open_external_url) {
        window.pywebview.api.open_external_url(urlStr);
        return null;
      }
    } catch (e) {}
    return origWindowOpen ? origWindowOpen(url, target, features) : null;
  };

  function safeLinuxCopy(text) {
    const str = String(text ?? '');
    if (window.pywebview && window.pywebview.api && window.pywebview.api.copy_to_clipboard) {
      return Promise.resolve(window.pywebview.api.copy_to_clipboard(str)).then((res) => {
        if (res && res.success === false) {
          throw new Error(res.error || 'Clipboard copy failed');
        }
      });
    }
    return Promise.reject(new Error('Clipboard bridge unavailable'));
  }

  try {
    const safeClipboard = { writeText: safeLinuxCopy };
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      get: () => safeClipboard,
    });
  } catch (e) {
    try {
      if (navigator.clipboard) navigator.clipboard.writeText = safeLinuxCopy;
    } catch (e2) {}
  }

  const origExecCommand = document.execCommand ? document.execCommand.bind(document) : null;
  document.execCommand = function (cmd, showUI, value) {
    if (String(cmd || '').toLowerCase() === 'copy') {
      try {
        let txt = '';
        const ae = document.activeElement;
        if (ae && (ae.tagName === 'TEXTAREA' || ae.tagName === 'INPUT') && typeof ae.value === 'string') {
          const s = ae.selectionStart;
          const eIdx = ae.selectionEnd;
          txt = (typeof s === 'number' && typeof eIdx === 'number' && eIdx > s) ? ae.value.slice(s, eIdx) : ae.value;
        } else if (window.getSelection) {
          txt = String(window.getSelection() || '');
        }
        if (window.pywebview && window.pywebview.api && window.pywebview.api.copy_to_clipboard) {
          window.pywebview.api.copy_to_clipboard(txt);
          return true;
        }
      } catch (e) {}
    }
    return origExecCommand ? origExecCommand(cmd, showUI, value) : false;
  };
})();
"""

def _install_linux_runtime_hooks():
    if sys.platform != "linux":
        return

    def _linux_webbrowser_open(url, new=0, autoraise=True):
        try:
            return _open_external_linux(url)
        except Exception:
            return False

    webbrowser.open = _linux_webbrowser_open
    webbrowser.open_new = lambda url: _linux_webbrowser_open(url, new=1)
    webbrowser.open_new_tab = lambda url: _linux_webbrowser_open(url, new=2)

    try:
        try:
            from PyQt6.QtGui import QDesktopServices
        except ImportError:
            from qtpy.QtGui import QDesktopServices

        _orig_open_url = QDesktopServices.openUrl

        def _patched_open_url(qurl):
            try:
                url_str = qurl.toString() if hasattr(qurl, "toString") else str(qurl)
                if url_str:
                    return _open_external_linux(url_str)
            except Exception:
                pass
            return _orig_open_url(qurl)

        QDesktopServices.openUrl = staticmethod(_patched_open_url)
    except Exception:
        pass

    try:
        import webview.platforms.qt as _wv_qt
        _nav_cls = getattr(getattr(_wv_qt, "BrowserView", None), "NavigationHandler", None)
        if _nav_cls is not None and hasattr(_nav_cls, "acceptNavigationRequest"):
            _orig_accept = _nav_cls.acceptNavigationRequest

            def _patched_accept(self, url, nav_type, is_main_frame):
                try:
                    url_str = url.toString() if hasattr(url, "toString") else str(url)
                    if url_str.startswith(("http://", "https://")) and not url_str.startswith(("http://127.0.0.1", "http://localhost")):
                        _open_external_linux(url_str)
                        return False
                except Exception:
                    pass
                return _orig_accept(self, url, nav_type, is_main_frame)

            _nav_cls.acceptNavigationRequest = _patched_accept
    except Exception:
        pass

def load_json_file(file_path, default=None):
    if default is None:
        default = []
    if not os.path.exists(file_path):
        return default
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default

def save_json_file(file_path, data):
    try:
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return True
    except Exception:
        return False

def get_minecraft_offline_uuid(name):
    data = ('OfflinePlayer:' + name).encode('utf-8')
    md5 = hashlib.md5(data).digest()
    b = bytearray(md5)
    b[6] = (b[6] & 0x0f) | 0x30 # version 3
    b[8] = (b[8] & 0x3f) | 0x80 # IETF variant
    return str(uuid.UUID(bytes=bytes(b)))

def read_player_nbt_info(srv_folder, uuid_str):
    res = {
        "dimension": "Bilinmiyor",
        "coords": "-",
        "x": None,
        "y": None,
        "z": None,
        "health": None
    }
    if not uuid_str:
        return res

    possible_paths = [
        os.path.join(srv_folder, "world", "playerdata", f"{uuid_str}.dat"),
        os.path.join(srv_folder, "playerdata", f"{uuid_str}.dat"),
    ]

    prop_path = os.path.join(srv_folder, "server.properties")
    if os.path.exists(prop_path):
        try:
            with open(prop_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("level-name="):
                        lvl = line.split("=", 1)[1].strip()
                        if lvl:
                            possible_paths.append(os.path.join(srv_folder, lvl, "playerdata", f"{uuid_str}.dat"))
        except Exception:
            pass

    dat_path = None
    for p in possible_paths:
        if os.path.exists(p):
            dat_path = p
            break

    if not dat_path:
        return res

    try:
        with open(dat_path, "rb") as f:
            raw = gzip.decompress(f.read())

        # 1. Dimension
        dim_key = b'\x08\x00\tDimension'
        idx = raw.find(dim_key)
        if idx != -1:
            v_len = struct.unpack('>h', raw[idx+12:idx+14])[0]
            dim_str = raw[idx+14:idx+14+v_len].decode('utf-8', 'ignore')
            if 'nether' in dim_str.lower():
                res["dimension"] = "Nether (Cehennem)"
            elif 'end' in dim_str.lower():
                res["dimension"] = "The End (Son Boyut)"
            elif 'overworld' in dim_str.lower():
                res["dimension"] = "Normal Dünya (Overworld)"
            else:
                res["dimension"] = dim_str

        # 2. Pos (Coords)
        pos_key = b'\x09\x00\x03Pos\x06\x00\x00\x00\x03'
        idx = raw.find(pos_key)
        if idx != -1:
            x, y, z = struct.unpack('>3d', raw[idx+len(pos_key):idx+len(pos_key)+24])
            res["coords"] = f"X: {x:.1f}, Y: {y:.1f}, Z: {z:.1f}"
            res["x"] = round(x, 1)
            res["y"] = round(y, 1)
            res["z"] = round(z, 1)

        # 3. Health
        health_key = b'\x05\x00\x06Health'
        idx = raw.find(health_key)
        if idx != -1:
            h = struct.unpack('>f', raw[idx+len(health_key):idx+len(health_key)+4])[0]
            res["health"] = round(h, 1)
    except Exception:
        pass

    return res

_JAVA_CACHE = None

def detect_java_paths(force_refresh=False):
    global _JAVA_CACHE
    if _JAVA_CACHE is not None and not force_refresh:
        return _JAVA_CACHE

    found = []
    try:
        output = silent_check_output(["where.exe", "java"], stderr=subprocess.DEVNULL, text=True)
        for line in output.strip().splitlines():
            line = line.strip()
            if os.path.exists(line) and line not in found:
                found.append(line)
    except Exception:
        pass

    search_dirs = [
        r"C:\Program Files\Eclipse Adoptium",
        r"C:\Program Files\Java",
        r"C:\Program Files\Microsoft",
        r"C:\Program Files\BellSoft",
        r"C:\Program Files (x86)\Java"
    ]
    for sdir in search_dirs:
        if os.path.exists(sdir):
            for root, dirs, files in os.walk(sdir):
                if "java.exe" in files:
                    p = os.path.join(root, "java.exe")
                    if p not in found:
                        found.append(p)

    result = []
    for p in found:
        try:
            ver_out = silent_check_output([p, "-version"], stderr=subprocess.STDOUT, text=True, timeout=2)
            first_line = ver_out.splitlines()[0] if ver_out else "Java"
            result.append({"path": p, "name": f"{first_line} ({p})"})
        except Exception:
            result.append({"path": p, "name": p})

    if not result:
        result.append({"path": "java", "name": msg_l("System Default (java)", "Sistem Varsayılanı (java)")})

    _JAVA_CACHE = result
    return result

def get_java_major_version(java_path):
    try:
        ver_out = silent_check_output([java_path, "-version"], stderr=subprocess.STDOUT, text=True, timeout=3)
        m = re.search(r'version "(\d+)(?:\.(\d+))?', ver_out)
        if m:
            major = int(m.group(1))
            if major == 1 and m.group(2):
                return int(m.group(2))
            return major
    except Exception:
        pass
    return 0

def resolve_java_for_version(version, requested_java_path=None):
    all_javas = detect_java_paths()
    ver_str = str(version).strip()
    is_26_plus = ver_str.startswith("26.")

    if is_26_plus:
        # 26.1+ için Java 25 gereklidir
        if requested_java_path and get_java_major_version(requested_java_path) >= 25:
            return requested_java_path, None
        for j in all_javas:
            if get_java_major_version(j["path"]) >= 25:
                return j["path"], msg_l(
                    f"[Furnace Hosting] ℹ️ Minecraft {version} requires Java 25. Automatically selected Java 25 found on system: {j['path']}",
                    f"[Furnace Hosting] ℹ️ Minecraft {version} sürümü Java 25 gerektirir. Sistemde bulunan Java 25 otomatik seçildi: {j['path']}"
                )
        return requested_java_path or "java", msg_l(
            f"[Furnace Hosting] ❌ ERROR: Minecraft {version} requires Java 25! Java 25 was not found on your system.",
            f"[Furnace Hosting] ❌ HATA: Minecraft {version} Java 25 gerektirir! Sisteminizde Java 25 bulunamadı."
        )
    else:
        # 1.21.x ve altı
        if requested_java_path and os.path.exists(requested_java_path):
            return requested_java_path, None
        for j in all_javas:
            if get_java_major_version(j["path"]) == 21:
                return j["path"], None
        if all_javas:
            return all_javas[0]["path"], None
        return "java", None

def ensure_data_dirs():
    kill_all_playit_processes()
    if not os.path.exists(DATA_DIR):
        os.makedirs(DATA_DIR)
    if not os.path.exists(SERVERS_JSON):
        java_list = detect_java_paths()
        default_java = java_list[0]["path"] if java_list else "java"
        initial = [
            {
                "id": "furnace_default",
                "name": msg_l("My Server", "Benim Sunucum"),
                "software": "Paper / Bukkit",
                "version": "1.20.4",
                "ram_min": 2,
                "ram_max": 4,
                "java_path": default_java,
                "flags_preset": "aikar",
                "motd": "A Furnace Hosting Minecraft Server",
                "status": "offline",
                "address": "Playit.gg Tunnel"
            }
        ]
        with open(SERVERS_JSON, "w", encoding="utf-8") as f:
            json.dump(initial, f, indent=2, ensure_ascii=False)

        srv_folder = os.path.join(DATA_DIR, "furnace_default")
        os.makedirs(os.path.join(srv_folder, "plugins"), exist_ok=True)
        os.makedirs(os.path.join(srv_folder, "backups"), exist_ok=True)
        create_default_properties(srv_folder, msg_l("My Server", "Benim Sunucum"))

def create_default_properties(srv_folder, name):
    prop_path = os.path.join(srv_folder, "server.properties")
    if not os.path.exists(prop_path):
        props = f"""#Minecraft server properties
motd={name} - Furnace Hosting
server-ip=
server-port=25565
max-players=20
difficulty=normal
pvp=true
allow-flight=false
view-distance=10
white-list=false
enable-command-block=true
online-mode=false
gamemode=survival
level-name=world
"""
        with open(prop_path, "w", encoding="utf-8") as f:
            f.write(props)

def resolve_server_jar_url(software, version):
    if "paper" in software.lower() or "purpur" in software.lower():
        try:
            test_url = f"https://api.purpurmc.org/v2/purpur/{version}/latest/download"
            req = urllib.request.Request(test_url, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD")
            with open_url(req, timeout=4) as resp:
                if resp.status == 200:
                    return test_url
        except Exception:
            pass

    try:
        manifest_url = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
        req = urllib.request.Request(manifest_url, headers={"User-Agent": "Mozilla/5.0"})
        with open_url(req, timeout=5) as resp:
            manifest = json.loads(resp.read().decode("utf-8"))
        for v in manifest.get("versions", []):
            if v.get("id") == version:
                v_req = urllib.request.Request(v["url"], headers={"User-Agent": "Mozilla/5.0"})
                with open_url(v_req, timeout=5) as v_resp:
                    v_data = json.loads(v_resp.read().decode("utf-8"))
                    return v_data["downloads"]["server"]["url"]
    except Exception:
        pass

    return "https://piston-data.mojang.com/v1/objects/8dd1a28015f51b1803213892b50b7b4fc76e594d/server.jar"

# ==================== GÜVENLİ MİNECRAFT TÜNEL YÖNETİCİSİ (PLAYIT.GG) ====================
PLAYIT_DOWNLOAD_URL = "https://github.com/playit-cloud/playit-agent/releases/download/v0.15.26/playit-windows-x86_64-signed.exe"

def kill_all_playit_processes():
    current_pid = os.getpid()
    for proc in psutil.process_iter(['pid', 'name']):
        try:
            if proc.info['pid'] != current_pid and proc.info['name'] and 'playit' in proc.info['name'].lower():
                proc.kill()
        except Exception:
            pass

atexit.register(kill_all_playit_processes)

class PlayitTunnelManager:
    def __init__(self, local_port=25565):
        self.local_port = local_port
        self.process = None
        self.status = "idle"  # idle | starting | claim_needed | connected | error
        self.claim_url = None
        self.tunnel_address = None
        self.running = False
        self.reader_thread = None
        self._cached_tunnels = None
        self._cached_time = 0
        self._log_cb = None

    def get_playit_bin(self):
        candidates = [
            os.path.join(get_base_dir(), "playit.exe"),
            get_resource_path("playit.exe"),
            os.path.join(DATA_DIR, "playit.exe")
        ]
        for c in candidates:
            if os.path.exists(c):
                return c
        return candidates[0]

    def ensure_binary(self, log_cb=None):
        bin_path = self.get_playit_bin()
        if os.path.exists(bin_path):
            return bin_path
        try:
            if log_cb:
                log_cb(msg_l("[Playit.gg] Downloading tunnel client (playit.exe)...", "[Playit.gg] Tünel istemcisi (playit.exe) indiriliyor..."))
            req = urllib.request.Request(PLAYIT_DOWNLOAD_URL, headers={"User-Agent": "Mozilla/5.0"})
            with open_url(req, timeout=30) as resp, open(bin_path, "wb") as f:
                f.write(resp.read())
            if log_cb:
                log_cb(msg_l("[Playit.gg] playit.exe prepared successfully.", "[Playit.gg] playit.exe başarıyla hazırlandı."))
            return bin_path
        except Exception as e:
            if log_cb:
                log_cb(msg_l(f"[Playit.gg] Download error: {e}", f"[Playit.gg] İndirme hatası: {e}"))
            return None

    def fetch_all_tunnels(self, bin_path=None, force=False):
        now = time.time()
        # API limitlerini (TooManyRequests) aşmamak için tünel sonuçlarını 20 saniye önbelleğe al
        if not force and self._cached_tunnels and (now - self._cached_time < 20):
            return self._cached_tunnels

        if not bin_path:
            bin_path = self.get_playit_bin()
        if not os.path.exists(bin_path):
            return {"success": False, "error": msg_l("playit.exe not found", "playit.exe bulunamadı"), "tunnels": [], "voice_tunnel": None, "game_tunnel": None}
        try:
            res = silent_run([bin_path, "tunnels", "list"], capture_output=True, text=True, timeout=5)
            if res.returncode == 0 and res.stdout:
                data = json.loads(res.stdout)
                raw_tunnels = data.get("tunnels", [])
                parsed = []
                voice_tunnel = None
                game_tunnel = None

                for tun in raw_tunnels:
                    alloc = tun.get("alloc", {}).get("data", {})
                    domain = alloc.get("assigned_domain") or alloc.get("assigned_srv") or alloc.get("ip_hostname") or ""
                    port_start = alloc.get("port_start")
                    origin = tun.get("origin", {}).get("data", {})
                    local_port = origin.get("local_port")
                    port_type = str(tun.get("port_type") or "").lower()
                    tunnel_type = str(tun.get("tunnel_type") or "").lower()
                    name = tun.get("name") or "Tünel"

                    full_addr = f"{domain}:{port_start}" if domain and port_start else domain

                    info = {
                        "id": tun.get("id"),
                        "name": name,
                        "tunnel_type": tunnel_type,
                        "port_type": port_type,
                        "local_port": local_port,
                        "public_domain": domain,
                        "public_port": port_start,
                        "public_port_str": str(port_start) if port_start is not None else "",
                        "public_address": full_addr,
                        "active": tun.get("active", True)
                    }
                    parsed.append(info)

                    # Simple Voice Chat tespiti:
                    if local_port == 24454 or port_type == "udp" or "voice" in name.lower() or "voice" in tunnel_type:
                        if not voice_tunnel or local_port == 24454:
                            voice_tunnel = info

                    # Minecraft Oyun tespiti:
                    if local_port == 25565 or port_type == "tcp" or "minecraft" in tunnel_type:
                        if not game_tunnel or local_port == 25565:
                            game_tunnel = info

                result = {
                    "success": True,
                    "tunnels": parsed,
                    "voice_tunnel": voice_tunnel,
                    "game_tunnel": game_tunnel
                }
                self._cached_tunnels = result
                self._cached_time = now
                return result
        except Exception as e:
            if self._cached_tunnels:
                return self._cached_tunnels
            return {"success": False, "error": str(e), "tunnels": [], "voice_tunnel": None, "game_tunnel": None}
        return {"success": True, "tunnels": [], "voice_tunnel": None, "game_tunnel": None}

    def fetch_tunnel_address(self, bin_path=None, force=False):
        data = self.fetch_all_tunnels(bin_path, force=force)
        if data.get("game_tunnel"):
            return data["game_tunnel"]["public_address"]
        if data.get("tunnels"):
            return data["tunnels"][0]["public_address"]
        return None

    def start(self, log_callback=None):
        self._log_cb = log_callback
        if self.process and self.process.poll() is None:
            return

        bin_path = self.ensure_binary(log_callback)
        if not bin_path or not os.path.exists(bin_path):
            self.status = "error"
            if log_callback:
                log_callback(msg_l("[Playit.gg] Error: playit.exe not found.", "[Playit.gg] Hata: playit.exe bulunamadı."))
            return

        # Çakışmaları ve kopmaları önlemek için arkada kalmış eski playit süreçlerini temizle
        kill_all_playit_processes()
        time.sleep(0.5)

        self.running = True
        self.status = "starting"
        self.claim_url = None

        if log_callback:
            log_callback(msg_l("[Playit.gg] Starting secure tunnel...", "[Playit.gg] Güvenli tünel başlatılıyor..."))

        # Önceden kayıtlı tünel varsa anında tespit et
        existing_addr = self.fetch_tunnel_address(bin_path)
        if existing_addr:
            self.tunnel_address = existing_addr
            self.status = "connected"
            if log_callback:
                log_callback(msg_l(f"[Playit.gg] 🟢 Saved tunnel found! Minecraft IP: {self.tunnel_address}", f"[Playit.gg] 🟢 Kayıtlı tünel bulundu! Minecraft IP: {self.tunnel_address}"))

        self._spawn_agent_process(bin_path, log_callback)

    def _spawn_agent_process(self, bin_path, log_callback=None):
        try:
            self.process = silent_popen(
                [bin_path, "--stdout", "start"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1
            )

            def _reader():
                for line in iter(self.process.stdout.readline, ''):
                    if not line:
                        break
                    line_str = line.strip()
                    if not line_str:
                        continue

                    # Claim linki tespiti
                    claim_match = re.search(r"(https://playit\.gg/claim/[a-zA-Z0-9]+)", line_str)
                    if claim_match:
                        self.claim_url = claim_match.group(1)
                        if not self.tunnel_address:
                            self.status = "claim_needed"
                        if log_callback:
                            log_callback(msg_l(f"[Playit.gg] ⚠️ PAIRING REQUIRED! Link: {self.claim_url}", f"[Playit.gg] ⚠️ EŞLEME GEREKLİ! Link: {self.claim_url}"))

                    # Tünel adresi tespiti (.joinmc.link, .playit.gg, .ply.gg)
                    addr_match = re.search(r"([a-zA-Z0-9_.-]+(?:\.joinmc\.link|\.playit\.gg|\.ply\.gg):\d+)", line_str)
                    if addr_match:
                        self.tunnel_address = addr_match.group(1)
                        self.status = "connected"
                        self.claim_url = None
                        if log_callback:
                            log_callback(msg_l(f"[Playit.gg] 🟢 TUNNEL CONNECTED! Minecraft IP: {self.tunnel_address}", f"[Playit.gg] 🟢 TÜNEL BAĞLANDI! Minecraft IP: {self.tunnel_address}"))

                    if "secret key valid" in line_str.lower():
                        self.claim_url = None
                        addr = self.fetch_tunnel_address(bin_path)
                        if addr:
                            self.tunnel_address = addr
                            self.status = "connected"
                            if log_callback:
                                log_callback(msg_l(f"[Playit.gg] 🟢 TUNNEL CONNECTED! Minecraft IP: {self.tunnel_address}", f"[Playit.gg] 🟢 TÜNEL BAĞLANDI! Minecraft IP: {self.tunnel_address}"))
                        elif self.status == "claim_needed":
                            self.status = "starting"

                # Süreç kapandıysa ve sunucu hala çalışıyorsa watchdog devreye girer
                if self.running:
                    time.sleep(2)
                    if self.running:
                        if log_callback:
                            log_callback(msg_l("[Playit.gg] 🔄 Tunnel disconnected, reconnecting...", "[Playit.gg] 🔄 Tünel bağlantısı koptu, yeniden bağlanılıyor..."))
                        kill_all_playit_processes()
                        self._spawn_agent_process(bin_path, log_callback)
                else:
                    if self.status != "connected":
                        self.status = "idle"

            self.reader_thread = threading.Thread(target=_reader, daemon=True)
            self.reader_thread.start()

            # Kullanıcı web sitesinden tüneli oluşturana kadar arka planda tünel adresini nazikçe kontrol et
            def _auto_prepare_tunnel():
                delays = [3, 6, 12, 20, 30]
                idx = 0
                while self.running:
                    if not self.tunnel_address:
                        addr = self.fetch_tunnel_address(bin_path, force=True)
                        if addr:
                            self.tunnel_address = addr
                            self.status = "connected"
                            self.claim_url = None
                            if log_callback:
                                log_callback(msg_l(f"[Playit.gg] 🟢 TUNNEL CONNECTED! Minecraft IP: {self.tunnel_address}", f"[Playit.gg] 🟢 TÜNEL BAĞLANDI! Minecraft IP: {self.tunnel_address}"))
                            break
                    else:
                        break
                    delay = delays[idx] if idx < len(delays) else 30
                    if idx < len(delays) - 1:
                        idx += 1
                    time.sleep(delay)

            threading.Thread(target=_auto_prepare_tunnel, daemon=True).start()

        except Exception as e:
            self.status = "error"
            if log_callback:
                log_callback(msg_l(f"[Playit.gg] Startup Error: {e}", f"[Playit.gg] Başlatma Hatası: {e}"))

    def stop(self):
        self.running = False
        if self.process and self.process.poll() is None:
            try:
                self.process.terminate()
                self.process.wait(timeout=2)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass
        self.process = None
        self.status = "idle"
        self.tunnel_address = None
        kill_all_playit_processes()

playit_manager = PlayitTunnelManager(25565)

def free_port_if_in_use(port=25565):
    try:
        for conn in psutil.net_connections(kind='tcp'):
            if conn.laddr and conn.laddr.port == port and conn.status == psutil.CONN_LISTEN and conn.pid:
                try:
                    p = psutil.Process(conn.pid)
                    if "java" in p.name().lower():
                        p.kill()
                        time.sleep(0.5)
                except Exception:
                    pass
    except Exception:
        pass

# ==================== SUNUCU SÜREÇ YÖNETİCİSİ ====================
class ServerProcessManager:
    def __init__(self):
        self.processes = {}
        self.logs = {}
        self.status = {}
        self.psutil_procs = {}
        self.players_online = {}

    def get_status(self, server_id):
        return self.status.get(server_id, "offline")

    def get_stats(self, server_id):
        if playit_manager.running and not playit_manager.tunnel_address:
            addr = playit_manager.fetch_tunnel_address()
            if addr:
                playit_manager.tunnel_address = addr
                playit_manager.status = "connected"
                playit_manager.claim_url = None

        p = self.psutil_procs.get(server_id)
        if p:
            try:
                if p.is_running():
                    cpu = p.cpu_percent(interval=None)
                    mem = p.memory_info().rss / (1024 * 1024)
                    return {
                        "cpu": round(cpu, 1),
                        "ram_mb": round(mem, 1),
                        "status": self.status.get(server_id, "running"),
                        "players": len(self.players_online.get(server_id, set())),
                        "playit_status": playit_manager.status,
                        "playit_address": playit_manager.tunnel_address or msg_l("Connecting...", "Bağlanıyor..."),
                        "playit_claim": playit_manager.claim_url
                    }
            except Exception:
                pass
        return {
            "cpu": 0.0,
            "ram_mb": 0.0,
            "status": self.status.get(server_id, "offline"),
            "players": 0,
            "playit_status": playit_manager.status,
            "playit_address": playit_manager.tunnel_address or msg_l("Server Offline", "Sunucu Kapalı"),
            "playit_claim": playit_manager.claim_url
        }

    def add_log(self, server_id, line):
        if server_id not in self.logs:
            self.logs[server_id] = []
        self.logs[server_id].append(line)
        if len(self.logs[server_id]) > 2000:
            self.logs[server_id] = self.logs[server_id][-2000:]

    def get_logs(self, server_id):
        return self.logs.get(server_id, [])

    def start_real_server(self, server_id, srv_folder, software, version, java_path, ram_min, ram_max, flags_preset):
        proc = self.processes.get(server_id)
        if proc and proc.poll() is None:
            return {"success": False, "error": msg_l("Server is already running!", "Sunucu zaten çalışıyor!")}

        # Port çakışmasını ve arkada kalmış eski java süreçlerini temizle
        free_port_if_in_use(25565)

        # Java sürüm kontrolü (Minecraft 26.1+ Java 25 gerektirir)
        resolved_java, java_msg = resolve_java_for_version(version, java_path)
        if java_msg:
            self.add_log(server_id, java_msg)

        if str(version).startswith("26.") and get_java_major_version(resolved_java) < 25:
            self.status[server_id] = "crashed"
            self.add_log(server_id, "==================================================")
            self.add_log(server_id, msg_l("[Furnace Hosting] ❌ ERROR: Minecraft 26.1+ requires Java 25!", "[Furnace Hosting] ❌ HATA: Minecraft 26.1 ve sonrası sürümler Java 25 gerektirir!"))
            self.add_log(server_id, msg_l("[Furnace Hosting] ❌ Java 25 not found on system. Please install Java 25.", "[Furnace Hosting] ❌ Sisteminizde Java 25 bulunamadı. Lütfen Java 25 yükleyin."))
            self.add_log(server_id, "==================================================")
            return {"success": False, "error": msg_l("Minecraft 26.1+ requires Java 25! Java 25 was not found on your system.", "Minecraft 26.1 ve sonrası Java 25 gerektirir! Sisteminizde Java 25 bulunamadı.")}

        java_path = resolved_java

        self.status[server_id] = "starting"
        self.players_online[server_id] = set()

        # Güvenli Tüneli Eşzamanlı Başlat
        playit_manager.start(log_callback=lambda msg: self.add_log(server_id, msg))

        self.add_log(server_id, "==================================================")
        self.add_log(server_id, msg_l("[Furnace Hosting] Starting Minecraft Server and Secure Tunnel...", "[Furnace Hosting] Minecraft Sunucusu ve Güvenli Tünel başlatılıyor..."))
        self.add_log(server_id, msg_l(f"[Furnace Hosting] Core: {software} | Version: {version}", f"[Furnace Hosting] Çekirdek: {software} | Sürüm: {version}"))
        self.add_log(server_id, msg_l(f"[Furnace Hosting] Java: {java_path} | Memory: {ram_min} GB - {ram_max} GB", f"[Furnace Hosting] Java: {java_path} | Bellek: {ram_min} GB - {ram_max} GB"))
        self.add_log(server_id, "==================================================")

        eula_path = os.path.join(srv_folder, "eula.txt")
        with open(eula_path, "w", encoding="utf-8") as f:
            f.write("eula=true\n")

        create_default_properties(srv_folder, "FurnaceServer")

        server_jar = os.path.join(srv_folder, "server.jar")
        if not os.path.exists(server_jar):
            def download_and_run():
                try:
                    self.add_log(server_id, msg_l(f"[Furnace Hosting] Downloading server.jar ({version})...", f"[Furnace Hosting] server.jar indiriliyor ({version})..."))
                    dl_url = resolve_server_jar_url(software, version)
                    req = urllib.request.Request(dl_url, headers={"User-Agent": "Mozilla/5.0"})
                    with open_url(req, timeout=30) as resp, open(server_jar, "wb") as out_f:
                        total = int(resp.headers.get("Content-Length", 0))
                        dl = 0
                        last_p = 0
                        while True:
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            out_f.write(chunk)
                            dl += len(chunk)
                            if total > 0:
                                p = int((dl / total) * 100)
                                if p >= last_p + 25:
                                    last_p = p
                                    self.add_log(server_id, msg_l(f"[Furnace Hosting] Downloaded: {p}% ({round(dl/(1024*1024), 1)} MB)", f"[Furnace Hosting] İndirildi: %{p} ({round(dl/(1024*1024), 1)} MB)"))

                    self.add_log(server_id, msg_l("[Furnace Hosting] server.jar ready!", "[Furnace Hosting] server.jar hazır!"))
                    self._launch_process(server_id, srv_folder, java_path, ram_min, ram_max, flags_preset)
                except Exception as e:
                    self.status[server_id] = "crashed"
                    self.add_log(server_id, msg_l(f"[Furnace Hosting] Download Error: {e}", f"[Furnace Hosting] İndirme Hatası: {e}"))

            t = threading.Thread(target=download_and_run, daemon=True)
            t.start()
            return {"success": True}
        else:
            return self._launch_process(server_id, srv_folder, java_path, ram_min, ram_max, flags_preset)

    def _launch_process(self, server_id, srv_folder, java_path, ram_min, ram_max, flags_preset):
        cmd = [java_path, f"-Xms{ram_min}G", f"-Xmx{ram_max}G"]
        if flags_preset == "aikar":
            cmd += [
                "-XX:+UseG1GC", "-XX:+ParallelRefProcEnabled", "-XX:MaxGCPauseMillis=200",
                "-XX:+UnlockExperimentalVMOptions", "-XX:+DisableExplicitGC", "-XX:+AlwaysPreTouch"
            ]
        elif flags_preset == "zgc":
            cmd += ["-XX:+UseZGC"]

        cmd += ["-jar", "server.jar", "nogui"]

        try:
            self.add_log(server_id, msg_l("[Furnace Hosting] Starting Java...", "[Furnace Hosting] Java başlatılıyor..."))
            proc = silent_popen(
                cmd,
                cwd=srv_folder,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1
            )
            self.processes[server_id] = proc
            try:
                self.psutil_procs[server_id] = psutil.Process(proc.pid)
            except Exception:
                pass

            def reader():
                for line in iter(proc.stdout.readline, ''):
                    if not line:
                        break
                    clean_line = line.rstrip()
                    self.add_log(server_id, clean_line)

                    if "unsupportedclassversionerror" in clean_line.lower() or "class file version 69" in clean_line.lower():
                        self.add_log(server_id, "==================================================")
                        self.add_log(server_id, msg_l("❌ [Furnace Hosting] VERSION ERROR: Minecraft 26.1+ requires Java 25!", "❌ [Furnace Hosting] SÜRÜM HATASI: Minecraft 26.1 ve sonrası Java 25 gerektirir!"))
                        self.add_log(server_id, msg_l("❌ Current Java version is insufficient. Please use Java 25.", "❌ Mevcut Java sürümü yetersiz. Lütfen Java 25 kullanın."))
                        self.add_log(server_id, "==================================================")

                    if "Done (" in clean_line and "For help, type \"help\"" in clean_line:
                        self.status[server_id] = "running"
                        self.add_log(server_id, "==================================================")
                        self.add_log(server_id, msg_l("🟢 [Furnace Hosting] SERVER IS ONLINE!", "🟢 [Furnace Hosting] SUNUCU ÇALIŞIYOR!"))
                        addr = playit_manager.tunnel_address or msg_l("Preparing tunnel...", "Tünel hazırlanıyor...")
                        self.add_log(server_id, msg_l(f"🟢 Public address for friends: {addr}", f"🟢 Arkadaşlarınla girebileceğin adres: {addr}"))
                        self.add_log(server_id, "==================================================")

                    if "joined the game" in clean_line:
                        try:
                            parts = clean_line.split("joined the game")[0].strip().split()
                            self.players_online.setdefault(server_id, set()).add(parts[-1])
                        except Exception:
                            pass
                    elif "left the game" in clean_line or "lost connection:" in clean_line or "was kicked" in clean_line:
                        try:
                            p_name = None
                            if "left the game" in clean_line:
                                p_name = clean_line.split("left the game")[0].strip().split()[-1]
                            elif "lost connection:" in clean_line:
                                p_name = clean_line.split("lost connection:")[0].strip().split()[-1]
                            elif "was kicked" in clean_line:
                                p_name = clean_line.split("was kicked")[0].strip().split()[-1]
                            if p_name:
                                self.players_online.setdefault(server_id, set()).discard(p_name)
                        except Exception:
                            pass

                proc.stdout.close()
                code = proc.wait()
                self.players_online[server_id] = set()
                if code == 0:
                    self.status[server_id] = "offline"
                    self.add_log(server_id, msg_l("[Furnace Hosting] Server stopped.", "[Furnace Hosting] Sunucu kapandı."))
                else:
                    self.status[server_id] = "crashed"
                    self.add_log(server_id, msg_l(f"[Furnace Hosting] Server stopped/crashed (Code: {code})", f"[Furnace Hosting] Sunucu kapandı/çöktü (Kod: {code})"))

            t = threading.Thread(target=reader, daemon=True)
            t.start()
            return {"success": True}
        except Exception as e:
            self.status[server_id] = "crashed"
            self.add_log(server_id, msg_l(f"[Furnace Hosting] Startup Error: {e}", f"[Furnace Hosting] Başlatma Hatası: {e}"))
            return {"success": False, "error": str(e)}

    def send_cmd(self, server_id, cmd):
        self.add_log(server_id, f"> {cmd}")
        proc = self.processes.get(server_id)
        if proc and proc.poll() is None and proc.stdin:
            try:
                proc.stdin.write(cmd + "\n")
                proc.stdin.flush()
                return {"success": True}
            except Exception as e:
                return {"success": False, "error": str(e)}
        return {"success": False, "error": msg_l("Server is not running", "Sunucu çalışmıyor")}

    def stop(self, server_id):
        self.add_log(server_id, msg_l("[Furnace Hosting] Sending 'stop' command...", "[Furnace Hosting] 'stop' komutu gönderiliyor..."))
        proc = self.processes.get(server_id)
        if proc and proc.poll() is None and proc.stdin:
            try:
                proc.stdin.write("stop\n")
                proc.stdin.flush()
            except Exception:
                pass
        self.status[server_id] = "offline"
        playit_manager.stop()
        return {"success": True}

    def kill(self, server_id):
        self.add_log(server_id, msg_l("[Furnace Hosting] Force terminating server process (Kill)!", "[Furnace Hosting] Sunucu süreci zorla sonlandırılıyor (Kill)!"))
        proc = self.processes.get(server_id)
        if proc and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
        self.status[server_id] = "offline"
        self.players_online[server_id] = set()
        playit_manager.stop()
        return {"success": True}

proc_manager = ServerProcessManager()

class Api:
    def __init__(self):
        ensure_data_dirs()
        load_app_settings()

    def get_app_settings(self):
        return load_app_settings()

    def save_app_settings(self, lang=None, theme=None):
        saved = save_app_settings_to_disk(lang, theme)
        return {"success": True, "settings": saved}

    def get_servers(self):
        try:
            if not playit_manager.tunnel_address:
                addr = playit_manager.fetch_tunnel_address()
                if addr:
                    playit_manager.tunnel_address = addr
                    playit_manager.status = "connected"
                    playit_manager.claim_url = None
            with open(SERVERS_JSON, "r", encoding="utf-8") as f:
                servers = json.load(f)
            for s in servers:
                s["status"] = proc_manager.get_status(s["id"])
                s["address"] = playit_manager.tunnel_address or msg_l("Playit.gg Tunnel", "Playit.gg Tüneli")
            return servers
        except Exception:
            return []

    def create_server(self, name, software, version, ram):
        try:
            servers = self.get_servers()
            slug = re.sub(r'[^a-zA-Z0-9_]', '', name.lower().replace(' ', '_')) or "server"
            server_id = f"{slug}_{int(time.time())}"

            server_folder = os.path.join(DATA_DIR, server_id)
            os.makedirs(os.path.join(server_folder, "plugins"), exist_ok=True)
            os.makedirs(os.path.join(server_folder, "backups"), exist_ok=True)
            create_default_properties(server_folder, name)

            java_list = detect_java_paths()
            default_java = java_list[0]["path"] if java_list else "java"

            new_server = {
                "id": server_id,
                "name": name,
                "software": software,
                "version": version,
                "ram_min": 2,
                "ram_max": int(ram),
                "java_path": default_java,
                "flags_preset": "aikar",
                "motd": f"{name} - Furnace Hosting",
                "status": "offline",
                "address": "Playit.gg Tüneli"
            }
            servers.append(new_server)

            with open(SERVERS_JSON, "w", encoding="utf-8") as f:
                json.dump(servers, f, indent=2, ensure_ascii=False)

            return {"success": True, "server": new_server}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def delete_server(self, server_id):
        try:
            proc_manager.kill(server_id)
            servers = self.get_servers()
            servers = [s for s in servers if s["id"] != server_id]
            with open(SERVERS_JSON, "w", encoding="utf-8") as f:
                json.dump(servers, f, indent=2, ensure_ascii=False)

            server_folder = os.path.join(DATA_DIR, server_id)
            if os.path.exists(server_folder):
                shutil.rmtree(server_folder, ignore_errors=True)

            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # Harici Link Açma & Pano Kopyalama
    def open_external_url(self, url):
        target_url = str(url or "").strip()
        if not target_url:
            return {"success": False, "error": "Empty URL"}
        try:
            if sys.platform == "linux":
                _open_external_linux(target_url)
            else:
                webbrowser.open(target_url)
            return {"success": True, "url": target_url}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def copy_to_clipboard(self, text):
        try:
            if sys.platform == "linux":
                ok = _copy_to_clipboard_linux(text)
                return {"success": ok}
            return {"success": False, "error": "Not needed on this platform"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # Playit Link Açma
    def open_playit_claim(self):
        target_url = playit_manager.claim_url or "https://playit.gg/account/setup/new-tunnel"
        try:
            if sys.platform == "linux":
                _open_external_linux(target_url)
            else:
                webbrowser.open(target_url)
            return {"success": True, "url": target_url}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def open_playit_panel(self):
        target_url = "https://playit.gg/account/setup/new-tunnel"
        try:
            if sys.platform == "linux":
                _open_external_linux(target_url)
            else:
                webbrowser.open(target_url)
            return {"success": True, "url": target_url}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def reset_playit_data(self):
        try:
            playit_manager.stop()
            bin_path = playit_manager.get_playit_bin()
            if os.path.exists(bin_path):
                try:
                    silent_run([bin_path, "reset"], capture_output=True, timeout=5)
                except Exception:
                    pass
            if sys.platform == "linux":
                linux_toml_paths = [
                    os.path.join(
                        os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"),
                        "playit_gg",
                        "playit.toml",
                    ),
                    os.path.expanduser("~/.config/playit_gg/playit.toml"),
                ]
                for toml_path in dict.fromkeys(linux_toml_paths):
                    if os.path.exists(toml_path):
                        try:
                            os.remove(toml_path)
                        except Exception:
                            pass
            else:
                toml_path = os.path.expandvars(r"%LOCALAPPDATA%\playit_gg\playit.toml")
                if os.path.exists(toml_path):
                    try:
                        os.remove(toml_path)
                    except Exception:
                        pass
            playit_manager.claim_url = None
            playit_manager.tunnel_address = None
            playit_manager.status = "idle"
            return {"success": True, "message": msg_l("Playit.gg pairing and data have been reset successfully.", "Playit.gg verileri ve eşleşmesi başarıyla sıfırlandı.")}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_server_stats(self, server_id):
        return proc_manager.get_stats(server_id)

    def start_server(self, server_id):
        servers = self.get_servers()
        s = next((x for x in servers if x["id"] == server_id), None)
        if not s:
            return {"success": False, "error": msg_l("Server not found", "Sunucu bulunamadı")}
        srv_folder = os.path.join(DATA_DIR, server_id)
        os.makedirs(srv_folder, exist_ok=True)
        return proc_manager.start_real_server(
            server_id, srv_folder,
            s.get("software", "Paper / Purpur (Önerilen)"),
            s.get("version", "1.20.4"),
            s.get("java_path", "java"),
            s.get("ram_min", 2),
            s.get("ram_max", 4),
            s.get("flags_preset", "aikar")
        )

    def stop_server(self, server_id):
        return proc_manager.stop(server_id)

    def restart_server(self, server_id):
        proc_manager.stop(server_id)
        time.sleep(2)
        return self.start_server(server_id)

    def kill_server(self, server_id):
        return proc_manager.kill(server_id)

    def get_console_logs(self, server_id):
        return proc_manager.get_logs(server_id)

    def send_console_command(self, server_id, cmd):
        return proc_manager.send_cmd(server_id, cmd)

    def export_logs(self, server_id):
        logs = proc_manager.get_logs(server_id)
        srv_folder = os.path.join(DATA_DIR, server_id)
        export_file = os.path.join(srv_folder, f"logs_export_{int(time.time())}.txt")
        with open(export_file, "w", encoding="utf-8") as f:
            f.write("\n".join(logs))
        return {"success": True, "path": export_file}

    def get_properties(self, server_id):
        srv_folder = os.path.join(DATA_DIR, server_id)
        prop_path = os.path.join(srv_folder, "server.properties")
        if not os.path.exists(prop_path):
            create_default_properties(srv_folder, "Server")
        data = {}
        try:
            with open(prop_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        k_clean = k.strip()
                        v_clean = v.strip()
                        if k_clean == "motd":
                            # \u00A7 veya \u00a7 kodlarını § sembolüne çevir
                            v_clean = v_clean.replace(r"\u00A7", "§").replace(r"\u00a7", "§")
                        data[k_clean] = v_clean
        except Exception:
            pass
        return data

    def save_properties(self, server_id, new_props):
        srv_folder = os.path.join(DATA_DIR, server_id)
        prop_path = os.path.join(srv_folder, "server.properties")
        existing = self.get_properties(server_id)
        existing.update(new_props)

        # MOTD biçimlendirmesi: & kodlarını § yap, satır sonlarını \n yap, sunucu uyumluluğu için \u00A7 kodla
        if "motd" in existing:
            m = str(existing["motd"])
            m = re.sub(r'&([0-9a-fk-or])', r'§\1', m)
            m = m.replace('\r\n', r'\n').replace('\n', r'\n')
            m = m.replace('§', r'\u00A7')
            existing["motd"] = m

        try:
            with open(prop_path, "w", encoding="utf-8") as f:
                f.write("#Updated by Furnace Hosting\n")
                for k, v in existing.items():
                    f.write(f"{k}={v}\n")
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_raw_properties(self, server_id):
        srv_folder = os.path.join(DATA_DIR, server_id)
        prop_path = os.path.join(srv_folder, "server.properties")
        if not os.path.exists(prop_path):
            create_default_properties(srv_folder, "Server")
        try:
            with open(prop_path, "r", encoding="utf-8") as f:
                return {"success": True, "content": f.read()}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def save_raw_properties(self, server_id, content):
        srv_folder = os.path.join(DATA_DIR, server_id)
        prop_path = os.path.join(srv_folder, "server.properties")
        try:
            with open(prop_path, "w", encoding="utf-8") as f:
                f.write(content)
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # ==================== OYUNCU YÖNETİMİ METODLARI ====================
    def get_players_data(self, server_id):
        srv_folder = os.path.join(DATA_DIR, server_id)

        # 1. usercache.json
        cache_path = os.path.join(srv_folder, "usercache.json")
        usercache = load_json_file(cache_path, default=[])

        # 2. ops.json
        ops_path = os.path.join(srv_folder, "ops.json")
        ops_list = load_json_file(ops_path, default=[])
        op_names = {o.get("name", "").lower(): o for o in ops_list if isinstance(o, dict) and o.get("name")}

        # 3. whitelist.json
        wl_path = os.path.join(srv_folder, "whitelist.json")
        wl_list = load_json_file(wl_path, default=[])
        wl_names = {w.get("name", "").lower(): w for w in wl_list if isinstance(w, dict) and w.get("name")}

        # 4. banned-players.json
        bp_path = os.path.join(srv_folder, "banned-players.json")
        bp_list = load_json_file(bp_path, default=[])
        banned_names = {b.get("name", "").lower(): b for b in bp_list if isinstance(b, dict) and b.get("name")}

        # 5. banned-ips.json
        bip_path = os.path.join(srv_folder, "banned-ips.json")
        bip_list = load_json_file(bip_path, default=[])

        # 6. Canlı online oyuncular
        online_names = list(proc_manager.players_online.get(server_id, set()))
        online_set_lower = {n.lower() for n in online_names}

        # 7. server.properties ayarları
        props = self.get_properties(server_id)
        whitelist_enabled = props.get("white-list", "false").lower() == "true"
        max_players = props.get("max-players", "20")

        # Tüm bilinen oyuncuları toparla
        players_map = {}

        for u in usercache:
            if isinstance(u, dict) and u.get("name"):
                name = u["name"]
                nl = name.lower()
                uuid_str = u.get("uuid", "")
                if nl not in players_map:
                    players_map[nl] = {"name": name, "uuid": uuid_str}

        for on in online_names:
            nl = on.lower()
            if nl not in players_map:
                players_map[nl] = {"name": on, "uuid": get_minecraft_offline_uuid(on)}

        for o in ops_list:
            if isinstance(o, dict) and o.get("name"):
                name = o["name"]
                nl = name.lower()
                if nl not in players_map:
                    players_map[nl] = {"name": name, "uuid": o.get("uuid", get_minecraft_offline_uuid(name))}

        for w in wl_list:
            if isinstance(w, dict) and w.get("name"):
                name = w["name"]
                nl = name.lower()
                if nl not in players_map:
                    players_map[nl] = {"name": name, "uuid": w.get("uuid", get_minecraft_offline_uuid(name))}

        for b in bp_list:
            if isinstance(b, dict) and b.get("name"):
                name = b["name"]
                nl = name.lower()
                if nl not in players_map:
                    players_map[nl] = {"name": name, "uuid": b.get("uuid", get_minecraft_offline_uuid(name))}

        result_players = []
        for nl, pinfo in players_map.items():
            name = pinfo["name"]
            uuid_str = pinfo.get("uuid") or get_minecraft_offline_uuid(name)
            is_online = nl in online_set_lower
            is_op = nl in op_names
            op_data = op_names.get(nl, {})
            is_wl = nl in wl_names
            is_banned = nl in banned_names
            ban_data = banned_names.get(nl, {})

            nbt_info = read_player_nbt_info(srv_folder, uuid_str)

            result_players.append({
                "name": name,
                "uuid": uuid_str,
                "online": is_online,
                "is_op": is_op,
                "op_level": op_data.get("level", 4) if is_op else 0,
                "is_whitelisted": is_wl,
                "is_banned": is_banned,
                "ban_reason": ban_data.get("reason", "") if is_banned else "",
                "ban_date": ban_data.get("created", "") if is_banned else "",
                "dimension": nbt_info["dimension"],
                "coords": nbt_info["coords"],
                "x": nbt_info["x"],
                "y": nbt_info["y"],
                "z": nbt_info["z"],
                "health": nbt_info["health"]
            })

        # Önce çevrimiçi olanlar, sonra ada göre sırala
        result_players.sort(key=lambda x: (not x["online"], x["name"].lower()))

        return {
            "players": result_players,
            "online_count": len(online_names),
            "max_players": max_players,
            "whitelist_enabled": whitelist_enabled,
            "ops": ops_list,
            "whitelist": wl_list,
            "banned_players": bp_list,
            "banned_ips": bip_list
        }

    def set_player_op(self, server_id, player_name, is_op):
        srv_folder = os.path.join(DATA_DIR, server_id)
        player_name = (player_name or "").strip()
        if not player_name:
            return {"success": False, "error": msg_l("Invalid player name", "Geçersiz oyuncu adı")}

        if proc_manager.status.get(server_id) == "running":
            cmd = f"op {player_name}" if is_op else f"deop {player_name}"
            proc_manager.send_cmd(server_id, cmd)

        ops_path = os.path.join(srv_folder, "ops.json")
        ops_list = load_json_file(ops_path, default=[])

        cache_path = os.path.join(srv_folder, "usercache.json")
        usercache = load_json_file(cache_path, default=[])
        uuid_str = None
        for u in usercache:
            if isinstance(u, dict) and u.get("name", "").lower() == player_name.lower():
                uuid_str = u.get("uuid")
                break
        if not uuid_str:
            uuid_str = get_minecraft_offline_uuid(player_name)

        if is_op:
            if not any(o.get("name", "").lower() == player_name.lower() for o in ops_list if isinstance(o, dict)):
                ops_list.append({
                    "uuid": uuid_str,
                    "name": player_name,
                    "level": 4,
                    "bypassesPlayerLimit": False
                })
        else:
            ops_list = [o for o in ops_list if isinstance(o, dict) and o.get("name", "").lower() != player_name.lower()]

        save_json_file(ops_path, ops_list)
        return {"success": True}

    def set_player_whitelist(self, server_id, player_name, is_whitelisted):
        srv_folder = os.path.join(DATA_DIR, server_id)
        player_name = (player_name or "").strip()
        if not player_name:
            return {"success": False, "error": msg_l("Invalid player name", "Geçersiz oyuncu adı")}

        if proc_manager.status.get(server_id) == "running":
            cmd = f"whitelist add {player_name}" if is_whitelisted else f"whitelist remove {player_name}"
            proc_manager.send_cmd(server_id, cmd)

        wl_path = os.path.join(srv_folder, "whitelist.json")
        wl_list = load_json_file(wl_path, default=[])

        cache_path = os.path.join(srv_folder, "usercache.json")
        usercache = load_json_file(cache_path, default=[])
        uuid_str = None
        for u in usercache:
            if isinstance(u, dict) and u.get("name", "").lower() == player_name.lower():
                uuid_str = u.get("uuid")
                break
        if not uuid_str:
            uuid_str = get_minecraft_offline_uuid(player_name)

        if is_whitelisted:
            if not any(w.get("name", "").lower() == player_name.lower() for w in wl_list if isinstance(w, dict)):
                wl_list.append({
                    "uuid": uuid_str,
                    "name": player_name
                })
        else:
            wl_list = [w for w in wl_list if isinstance(w, dict) and w.get("name", "").lower() != player_name.lower()]

        save_json_file(wl_path, wl_list)
        return {"success": True}

    def ban_player(self, server_id, player_name, reason=""):
        srv_folder = os.path.join(DATA_DIR, server_id)
        player_name = (player_name or "").strip()
        if not player_name:
            return {"success": False, "error": msg_l("Invalid player name", "Geçersiz oyuncu adı")}
        if not reason:
            reason = msg_l("You have been banned from the server.", "Sunucudan yasaklandınız.")

        if proc_manager.status.get(server_id) == "running":
            proc_manager.send_cmd(server_id, f"ban {player_name} {reason}")

        proc_manager.players_online.setdefault(server_id, set()).discard(player_name)

        bp_path = os.path.join(srv_folder, "banned-players.json")
        bp_list = load_json_file(bp_path, default=[])

        cache_path = os.path.join(srv_folder, "usercache.json")
        usercache = load_json_file(cache_path, default=[])
        uuid_str = None
        for u in usercache:
            if isinstance(u, dict) and u.get("name", "").lower() == player_name.lower():
                uuid_str = u.get("uuid")
                break
        if not uuid_str:
            uuid_str = get_minecraft_offline_uuid(player_name)

        if not any(b.get("name", "").lower() == player_name.lower() for b in bp_list if isinstance(b, dict)):
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S +0300")
            bp_list.append({
                "uuid": uuid_str,
                "name": player_name,
                "created": now_str,
                "source": "Furnace Hosting",
                "expires": "forever",
                "reason": reason or "Sunucudan yasaklandınız."
            })
            save_json_file(bp_path, bp_list)

        return {"success": True}

    def pardon_player(self, server_id, player_name):
        srv_folder = os.path.join(DATA_DIR, server_id)
        player_name = (player_name or "").strip()
        if not player_name:
            return {"success": False, "error": msg_l("Invalid player name", "Geçersiz oyuncu adı")}

        if proc_manager.status.get(server_id) == "running":
            proc_manager.send_cmd(server_id, f"pardon {player_name}")

        bp_path = os.path.join(srv_folder, "banned-players.json")
        bp_list = load_json_file(bp_path, default=[])
        bp_list = [b for b in bp_list if isinstance(b, dict) and b.get("name", "").lower() != player_name.lower()]
        save_json_file(bp_path, bp_list)
        return {"success": True}

    def kick_player(self, server_id, player_name, reason=""):
        player_name = (player_name or "").strip()
        if not player_name:
            return {"success": False, "error": msg_l("Invalid player name", "Geçersiz oyuncu adı")}
        if not reason:
            reason = msg_l("You have been kicked from the server.", "Sunucudan atıldınız.")

        if proc_manager.status.get(server_id) == "running":
            proc_manager.send_cmd(server_id, f"kick {player_name} {reason}")

        proc_manager.players_online.setdefault(server_id, set()).discard(player_name)
        return {"success": True}

    def toggle_whitelist_setting(self, server_id, enabled):
        props = self.get_properties(server_id)
        props["white-list"] = "true" if enabled else "false"
        self.save_properties(server_id, props)
        if proc_manager.status.get(server_id) == "running":
            proc_manager.send_cmd(server_id, "whitelist on" if enabled else "whitelist off")
        return {"success": True}

    def teleport_player(self, server_id, player_name, target):
        player_name = (player_name or "").strip()
        target = (target or "").strip()
        if not player_name or not target:
            return {"success": False, "error": msg_l("Player or target not specified", "Oyuncu veya hedef belirtilmedi")}
        if proc_manager.status.get(server_id) != "running":
            return {"success": False, "error": msg_l("Server must be running to teleport", "Işınlanma için sunucunun açık olması gerekir")}
        proc_manager.send_cmd(server_id, f"tp {player_name} {target}")
        return {"success": True}

    def set_player_gamemode(self, server_id, player_name, gamemode):
        player_name = (player_name or "").strip()
        gamemode = (gamemode or "").strip()
        if not player_name or not gamemode:
            return {"success": False, "error": msg_l("Player or game mode not specified", "Oyuncu veya oyun modu belirtilmedi")}
        if proc_manager.status.get(server_id) != "running":
            return {"success": False, "error": msg_l("Server must be running to change game mode", "Oyun modunu değiştirmek için sunucunun açık olması gerekir")}
        proc_manager.send_cmd(server_id, f"gamemode {gamemode} {player_name}")
        return {"success": True}

    def get_performance_settings(self, server_id):
        servers = self.get_servers()
        s = next((x for x in servers if x["id"] == server_id), None)
        java_paths = detect_java_paths()
        if not s:
            return {"ram_min": 2, "ram_max": 4, "java_path": "java", "flags_preset": "aikar", "version": "1.20.4", "detected_java": java_paths}
        return {
            "ram_min": s.get("ram_min", 2),
            "ram_max": s.get("ram_max", 4),
            "java_path": s.get("java_path", java_paths[0]["path"] if java_paths else "java"),
            "flags_preset": s.get("flags_preset", "aikar"),
            "version": s.get("version", "1.20.4"),
            "detected_java": java_paths
        }

    def save_performance_settings(self, server_id, ram_min, ram_max, java_path, flags_preset, version=None):
        try:
            servers = self.get_servers()
            for s in servers:
                if s["id"] == server_id:
                    s["ram_min"] = int(ram_min)
                    s["ram_max"] = int(ram_max)
                    s["java_path"] = java_path
                    s["flags_preset"] = flags_preset
                    if version and version != s.get("version"):
                        s["version"] = version
                        jar_path = os.path.join(DATA_DIR, server_id, "server.jar")
                        if os.path.exists(jar_path):
                            try:
                                os.remove(jar_path)
                            except Exception:
                                pass
            with open(SERVERS_JSON, "w", encoding="utf-8") as f:
                json.dump(servers, f, indent=2, ensure_ascii=False)
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_plugins(self, server_id):
        plugins_dir = os.path.join(DATA_DIR, server_id, "plugins")
        os.makedirs(plugins_dir, exist_ok=True)
        items = []
        for fname in os.listdir(plugins_dir):
            if fname.endswith(".jar") or fname.endswith(".jar.disabled"):
                full = os.path.join(plugins_dir, fname)
                size_mb = round(os.path.getsize(full) / (1024 * 1024), 2)
                fname_lower = fname.lower()
                is_mod = any(m in fname_lower for m in ["-fabric-", "-fabric.", "-forge-", "-forge.", "-neoforge-", "-neoforge.", "-quilt-", "-quilt."])
                items.append({
                    "filename": fname,
                    "name": fname.replace(".jar.disabled", "").replace(".jar", ""),
                    "active": fname.endswith(".jar"),
                    "size_mb": size_mb,
                    "is_mod_file": is_mod
                })
        return items

    def toggle_plugin(self, server_id, filename):
        plugins_dir = os.path.join(DATA_DIR, server_id, "plugins")
        old_path = os.path.join(plugins_dir, filename)
        if not os.path.exists(old_path):
            return {"success": False, "error": msg_l("File not found", "Dosya bulunamadı")}
        new_path = old_path + ".disabled" if filename.endswith(".jar") else old_path.replace(".disabled", "")
        os.rename(old_path, new_path)
        return {"success": True}

    def delete_plugin(self, server_id, filename):
        plugins_dir = os.path.join(DATA_DIR, server_id, "plugins")
        target = os.path.join(plugins_dir, filename)
        if os.path.exists(target):
            os.remove(target)
            return {"success": True}
        return {"success": False, "error": msg_l("File not found", "Dosya bulunamadı")}

    def search_plugins_store(self, query="", platform="all"):
        query = (query or "").strip()
        results = []

        # 1. Modrinth - Filter strictly for Bukkit / Paper / Spigot plugins (exclude pure client/fabric mods)
        if platform in ["all", "modrinth"]:
            try:
                # Modrinth facet for Bukkit/Paper/Spigot plugins
                facet_str = '[["categories:paper","categories:spigot","categories:purpur","categories:bukkit","categories:folia","project_type:plugin"]]'
                if query:
                    mr_url = f"https://api.modrinth.com/v2/search?query={urllib.parse.quote(query)}&facets={urllib.parse.quote(facet_str)}&limit=16"
                else:
                    mr_url = f"https://api.modrinth.com/v2/search?facets={urllib.parse.quote(facet_str)}&index=downloads&limit=14"
                req = urllib.request.Request(mr_url, headers={'User-Agent': 'FurnaceHosting/1.0'})
                with open_url(req, timeout=6) as r:
                    hits = json.loads(r.read()).get("hits", [])
                    for h in hits:
                        p_name = h.get("title") or h.get("name") or "Eklenti"
                        results.append({
                            "platform": "modrinth",
                            "id": h["project_id"],
                            "slug": h.get("slug", ""),
                            "name": p_name,
                            "title": p_name,
                            "description": h.get("description", ""),
                            "icon_url": h.get("icon_url", ""),
                            "downloads": h.get("downloads", 0),
                            "author": h.get("author", "")
                        })
            except Exception:
                pass

        # 2. CurseForge (via curse.tools) - classId=5 is Bukkit Plugins
        if platform in ["all", "curseforge"]:
            try:
                if query:
                    cf_url = f"https://api.curse.tools/v1/cf/mods/search?gameId=432&classId=5&searchFilter={urllib.parse.quote(query)}&pageSize=15"
                else:
                    cf_url = "https://api.curse.tools/v1/cf/mods/search?gameId=432&classId=5&sortField=2&sortOrder=desc&pageSize=12"
                req = urllib.request.Request(cf_url, headers={'User-Agent': 'FurnaceHosting/1.0'})
                with open_url(req, timeout=6) as r:
                    data = json.loads(r.read()).get("data", [])
                    for d in data:
                        logo_url = (d.get("logo") or {}).get("url", "")
                        authors = d.get("authors") or []
                        author_name = authors[0].get("name", "") if authors else ""
                        p_name = d.get("name") or "Eklenti"
                        results.append({
                            "platform": "curseforge",
                            "id": str(d["id"]),
                            "slug": d.get("slug", ""),
                            "name": p_name,
                            "title": p_name,
                            "description": d.get("summary", ""),
                            "icon_url": logo_url,
                            "downloads": d.get("downloadCount", 0),
                            "author": author_name
                        })
            except Exception:
                pass

        results.sort(key=lambda x: x.get("downloads", 0), reverse=True)
        return {"success": True, "results": results}

    def _resolve_modrinth_version(self, plugin_id, server_version="1.20.4"):
        target_loaders = ["paper", "purpur", "spigot", "bukkit", "folia"]
        
        def pick_file(version_obj):
            files = version_obj.get("files", [])
            valid_files = [
                f for f in files 
                if f.get("filename", "").lower().endswith(".jar") 
                and not any(x in f.get("filename", "").lower() for x in ["-sources.jar", "-dev.jar", "-javadoc.jar"])
            ]
            if not valid_files:
                valid_files = [f for f in files if f.get("filename", "").lower().endswith(".jar")]
            if not valid_files:
                return None, None
            primary = next((f for f in valid_files if f.get("primary")), valid_files[0])
            return primary.get("url"), primary.get("filename")

        # 1. Deneme: Loaderlar + tam sürüm eşleşmesi
        try:
            loaders_json = json.dumps(target_loaders)
            gv_json = json.dumps([server_version])
            params = urllib.parse.urlencode({"loaders": loaders_json, "game_versions": gv_json})
            url = f"https://api.modrinth.com/v2/project/{plugin_id}/version?{params}"
            req = urllib.request.Request(url, headers={'User-Agent': 'FurnaceHosting/1.0'})
            with open_url(req, timeout=6) as r:
                vers = json.loads(r.read())
                if vers:
                    dl_url, fn = pick_file(vers[0])
                    if dl_url:
                        return dl_url, fn, msg_l(f"Fully compatible with Minecraft {server_version} (Paper/Spigot)", f"Minecraft {server_version} (Paper/Spigot) ile tam uyumlu")
        except Exception:
            pass

        # 2. Deneme: Loaderlar ile tüm sürümleri çekip alt sürüm (1.20.x vb.) veya en güncel Bukkit sürümünü seçme
        try:
            loaders_json = json.dumps(target_loaders)
            params = urllib.parse.urlencode({"loaders": loaders_json})
            url = f"https://api.modrinth.com/v2/project/{plugin_id}/version?{params}"
            req = urllib.request.Request(url, headers={'User-Agent': 'FurnaceHosting/1.0'})
            with open_url(req, timeout=6) as r:
                vers = json.loads(r.read())
                if vers:
                    parts = server_version.split(".")
                    minor_prefix = ".".join(parts[:2]) if len(parts) >= 2 else server_version
                    # Sürüm eşleşen var mı bak
                    for v in vers:
                        gvs = v.get("game_versions", [])
                        if server_version in gvs or any(g.startswith(minor_prefix) for g in gvs):
                            dl_url, fn = pick_file(v)
                            if dl_url:
                                return dl_url, fn, msg_l(f"Compatible with Minecraft {minor_prefix}.x", f"Minecraft {minor_prefix}.x uyumlu")
                    # En güncel bukkit sürümü
                    dl_url, fn = pick_file(vers[0])
                    if dl_url:
                        return dl_url, fn, msg_l("Latest Paper/Spigot compatible release", "Paper/Spigot uyumlu güncel sürüm")
        except Exception:
            pass

        # 3. Deneme: Modrinth projesindeki tüm sürümleri kontrol et; eğer sadece Fabric/Forge varsa kullanıcıyı uyar
        try:
            url = f"https://api.modrinth.com/v2/project/{plugin_id}/version"
            req = urllib.request.Request(url, headers={'User-Agent': 'FurnaceHosting/1.0'})
            with open_url(req, timeout=6) as r:
                vers = json.loads(r.read())
                for v in vers:
                    v_loaders = [l.lower() for l in v.get("loaders", [])]
                    if any(bl in v_loaders for bl in target_loaders):
                        dl_url, fn = pick_file(v)
                        if dl_url:
                            return dl_url, fn, msg_l("Paper/Spigot release", "Paper/Spigot sürümü")
                return None, None, msg_l(
                    "This project is only released as a Fabric/Forge mod; no Bukkit/Paper plugin version was found.",
                    "Bu eklenti yalnızca Fabric/Forge mod olarak yayınlanmış, Bukkit/Paper sunucuları için eklenti (plugin) sürümü bulunamadı."
                )
        except Exception as e:
            return None, None, str(e)

        return None, None, msg_l("No compatible plugin file found.", "Uyumlu eklenti dosyası bulunamadı.")

    def _resolve_curseforge_version(self, plugin_id, plugin_name="plugin", server_version="1.20.4"):
        url = f"https://api.curse.tools/v1/cf/mods/{plugin_id}/files"
        req = urllib.request.Request(url, headers={'User-Agent': 'FurnaceHosting/1.0'})
        with open_url(req, timeout=8) as r:
            data = json.loads(r.read()).get("data", [])
            if not data:
                return None, None, msg_l("CurseForge file not found", "CurseForge dosyası bulunamadı")

        jars = [f for f in data if f.get("fileName", "").lower().endswith(".jar") and not any(x in f.get("fileName", "").lower() for x in ["-sources.jar", "-dev.jar", "-javadoc.jar"])]
        if not jars:
            jars = data

        parts = server_version.split(".")
        minor_prefix = ".".join(parts[:2]) if len(parts) >= 2 else server_version

        selected = None
        exact_matches = [f for f in jars if server_version in f.get("gameVersions", [])]
        if exact_matches:
            exact_releases = [f for f in exact_matches if f.get("releaseType") == 1]
            selected = exact_releases[0] if exact_releases else exact_matches[0]
            note = msg_l(f"Compatible with Minecraft {server_version}", f"Minecraft {server_version} uyumlu")
        else:
            minor_matches = [f for f in jars if any(gv.startswith(minor_prefix) for gv in f.get("gameVersions", []))]
            if minor_matches:
                minor_releases = [f for f in minor_matches if f.get("releaseType") == 1]
                selected = minor_releases[0] if minor_releases else minor_matches[0]
                note = msg_l(f"Compatible with Minecraft {minor_prefix}.x", f"Minecraft {minor_prefix}.x uyumlu")
            else:
                releases = [f for f in jars if f.get("releaseType") == 1]
                selected = releases[0] if releases else jars[0]
                note = msg_l("General release", "Genel sürüm")

        download_url = selected.get("downloadUrl")
        file_id = selected.get("id")
        if not download_url and file_id:
            download_url = f"https://api.curse.tools/v1/cf/mods/{plugin_id}/files/{file_id}/download"
        filename = selected.get("fileName", f"{plugin_name}.jar")
        return download_url, filename, note

    def install_plugin_from_store(self, server_id, platform, plugin_id, plugin_name="plugin"):
        plugins_dir = os.path.join(DATA_DIR, server_id, "plugins")
        os.makedirs(plugins_dir, exist_ok=True)

        # Sunucu sürümünü belirle
        server_version = "1.20.4"
        try:
            with open(SERVERS_JSON, "r", encoding="utf-8") as f:
                servers = json.load(f)
                for s in servers:
                    if s.get("id") == server_id:
                        server_version = str(s.get("version", "1.20.4")).strip()
                        break
        except Exception:
            pass

        download_url = None
        filename = None
        compat_note = ""

        try:
            if platform == "modrinth":
                download_url, filename, compat_note = self._resolve_modrinth_version(plugin_id, server_version)
                if not download_url:
                    return {"success": False, "error": compat_note or msg_l("No compatible plugin found on Modrinth", "Modrinth üzerinde uyumlu eklenti bulunamadı")}

            elif platform == "curseforge":
                download_url, filename, compat_note = self._resolve_curseforge_version(plugin_id, plugin_name, server_version)
                if not download_url:
                    return {"success": False, "error": compat_note or msg_l("No compatible plugin found on CurseForge", "CurseForge üzerinde uyumlu eklenti bulunamadı")}

            if not download_url:
                return {"success": False, "error": msg_l("Could not resolve download link", "İndirme bağlantısı çözülemedi")}

            if not filename.endswith(".jar"):
                filename += ".jar"

            target_path = os.path.join(plugins_dir, filename)

            # Dosyayı indir
            req = urllib.request.Request(download_url, headers={'User-Agent': 'FurnaceHosting/1.0'})
            with open_url(req, timeout=60) as resp, open(target_path, "wb") as out_file:
                shutil.copyfileobj(resp, out_file)

            msg = msg_l(
                f"'{filename}' ({compat_note}) was successfully installed into plugins/!",
                f"'{filename}' eklentisi ({compat_note}) başarıyla plugins klasörüne yüklendi!"
            )
            return {"success": True, "filename": filename, "message": msg}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def install_curated_plugin(self, server_id, plugin_name):
        res = self.search_plugins_store(plugin_name, platform="all")
        if res.get("success") and res.get("results"):
            top = res["results"][0]
            return self.install_plugin_from_store(server_id, top["platform"], top["id"], plugin_name)
        return {"success": False, "error": msg_l("Plugin not found", "Eklenti bulunamadı")}

    def get_world_info(self, server_id):
        srv_folder = os.path.join(DATA_DIR, server_id)
        result = []
        for w in ["world", "world_nether", "world_the_end"]:
            wp = os.path.join(srv_folder, w)
            exists = os.path.exists(wp)
            size_mb = 0
            if exists:
                total_size = sum(os.path.getsize(os.path.join(dirpath, f)) for dirpath, _, filenames in os.walk(wp) for f in filenames)
                size_mb = round(total_size / (1024 * 1024), 2)
            result.append({"name": w, "exists": exists, "size_mb": size_mb})
        return result

    def reset_world(self, server_id):
        srv_folder = os.path.join(DATA_DIR, server_id)
        for w in ["world", "world_nether", "world_the_end"]:
            wp = os.path.join(srv_folder, w)
            if os.path.exists(wp):
                shutil.rmtree(wp, ignore_errors=True)
        return {"success": True}

    def open_server_folder(self, server_id=None):
        if not server_id:
            servers = self.get_servers()
            server_id = servers[0]["id"] if servers else "server"
        srv_folder = os.path.join(DATA_DIR, server_id)
        os.makedirs(srv_folder, exist_ok=True)
        if os.name == 'nt':
            os.startfile(srv_folder)
        elif sys.platform == "linux":
            try:
                _open_external_linux(srv_folder)
            except Exception:
                pass
        return {"success": True}

    def open_plugins_folder(self, server_id=None):
        if not server_id:
            servers = self.get_servers()
            server_id = servers[0]["id"] if servers else "server"
        plugins_dir = os.path.join(DATA_DIR, server_id, "plugins")
        os.makedirs(plugins_dir, exist_ok=True)
        if os.name == 'nt':
            os.startfile(plugins_dir)
        elif sys.platform == "linux":
            try:
                _open_external_linux(plugins_dir)
            except Exception:
                pass
        return {"success": True, "path": plugins_dir}

    def create_backup(self, server_id):
        srv_folder = os.path.join(DATA_DIR, server_id)
        backups_dir = os.path.join(srv_folder, "backups")
        os.makedirs(backups_dir, exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        backup_name = f"backup_{timestamp}.zip"
        backup_path = os.path.join(backups_dir, backup_name)

        with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for root, dirs, files in os.walk(srv_folder):
                if "backups" in root:
                    continue
                for file in files:
                    file_path = os.path.join(root, file)
                    arcname = os.path.relpath(file_path, srv_folder)
                    zipf.write(file_path, arcname)

        size_mb = round(os.path.getsize(backup_path) / (1024 * 1024), 2)
        return {"success": True, "backup_name": backup_name, "size_mb": size_mb}

    def get_backups(self, server_id):
        backups_dir = os.path.join(DATA_DIR, server_id, "backups")
        os.makedirs(backups_dir, exist_ok=True)
        items = []
        for fname in os.listdir(backups_dir):
            if fname.endswith(".zip"):
                fp = os.path.join(backups_dir, fname)
                size_mb = round(os.path.getsize(fp) / (1024 * 1024), 2)
                mtime = datetime.fromtimestamp(os.path.getmtime(fp)).strftime("%d.%m.%Y %H:%M")
                items.append({"name": fname, "size_mb": size_mb, "date": mtime})
        items.sort(key=lambda x: x["date"], reverse=True)
        return items

    def delete_backup(self, server_id, backup_name):
        fp = os.path.join(DATA_DIR, server_id, "backups", backup_name)
        if os.path.exists(fp):
            os.remove(fp)
            return {"success": True}
        return {"success": False, "error": msg_l("Backup not found", "Yedek bulunamadı")}

    def get_ports_info(self, server_id=None, force=False):
        info = playit_manager.fetch_all_tunnels(force=force)
        current_voice_config = {}
        if server_id:
            candidates = [
                os.path.join(DATA_DIR, server_id, "plugins", "voicechat", "voicechat-server.properties"),
                os.path.join(DATA_DIR, server_id, "config", "voicechat", "voicechat-server.properties")
            ]
            for c in candidates:
                if os.path.exists(c):
                    try:
                        with open(c, "r", encoding="utf-8", errors="ignore") as f:
                            for l in f:
                                l = l.strip()
                                if l and not l.startswith("#") and "=" in l:
                                    k, v = l.split("=", 1)
                                    current_voice_config[k.strip()] = v.strip()
                        current_voice_config["file_path"] = c
                        break
                    except Exception:
                        pass
        info["voice_config"] = current_voice_config
        info["playit_status"] = playit_manager.status
        info["playit_claim"] = playit_manager.claim_url
        return info

    def open_voicechat_config(self, server_id=None):
        return self.open_plugins_folder(server_id)

    def auto_apply_voicechat_port(self, server_id=None, voice_host="", port=24454):
        try:
            if not server_id:
                servers = self.get_servers()
                if servers:
                    server_id = servers[0]["id"]
                else:
                    return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}

            target_dir = os.path.join(DATA_DIR, server_id, "plugins", "voicechat")
            os.makedirs(target_dir, exist_ok=True)

            yaml_file = os.path.join(target_dir, "config.yml")
            prop_file = os.path.join(target_dir, "voicechat-server.properties")

            target_file = yaml_file
            if os.path.exists(prop_file) and not os.path.exists(yaml_file):
                target_file = prop_file

            lines = []
            if os.path.exists(target_file):
                with open(target_file, "r", encoding="utf-8", errors="ignore") as f:
                    lines = f.readlines()

            new_lines = []
            has_port = False
            has_host = False
            is_yaml = target_file.endswith(".yml") or target_file.endswith(".yaml")

            for line in lines:
                stripped = line.strip()
                if is_yaml:
                    if stripped.startswith("port:") or stripped.startswith("port :"):
                        new_lines.append(f"port: {port}\n")
                        has_port = True
                    elif stripped.startswith("voice_host:") or stripped.startswith("voice_host :"):
                        new_lines.append(f'voice_host: "{voice_host}"\n')
                        has_host = True
                    else:
                        new_lines.append(line)
                else:
                    if stripped.startswith("port=") or stripped.startswith("port ="):
                        new_lines.append(f"port={port}\n")
                        has_port = True
                    elif stripped.startswith("voice_host=") or stripped.startswith("voice_host ="):
                        new_lines.append(f"voice_host={voice_host}\n")
                        has_host = True
                    else:
                        new_lines.append(line)

            if not has_port:
                new_lines.append(f"port: {port}\n" if is_yaml else f"port={port}\n")
            if not has_host:
                new_lines.append(f'voice_host: "{voice_host}"\n' if is_yaml else f"voice_host={voice_host}\n")

            with open(target_file, "w", encoding="utf-8") as f:
                f.writelines(new_lines)

            return {"success": True, "file": target_file}
        except Exception as e:
            return {"success": False, "error": str(e)}

def main():
    if sys.platform == "linux":
        _install_linux_runtime_hooks()
    settings = load_app_settings()
    ensure_data_dirs()
    html_path = get_resource_path("index.html")
    init_lang = settings.get("lang", "en")
    init_theme = settings.get("theme", "black")

    api = Api()
    window = webview.create_window(
        title="Furnace Hosting",
        url=html_path,
        width=1240,
        height=780,
        min_size=(1020, 660),
        background_color="#10151c",
        js_api=api
    )

    def set_win32_window_icon():
        if os.name != 'nt':
            return
        try:
            ico_path = get_resource_path("icon.ico")
            if not os.path.exists(ico_path):
                ico_path = os.path.join(get_base_dir(), "icon.ico")
            if not os.path.exists(ico_path):
                return
            
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x00000010
            LR_DEFAULTSIZE = 0x00000040
            WM_SETICON = 0x0080
            ICON_SMALL = 0
            ICON_BIG = 1

            hicon_big = ctypes.windll.user32.LoadImageW(0, ico_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
            hicon_sm = ctypes.windll.user32.LoadImageW(0, ico_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)

            # Enumerate top-level windows to find Furnace Hosting and apply icon
            def enum_proc(hwnd, lparam):
                length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buff = ctypes.create_unicode_buffer(length + 1)
                    ctypes.windll.user32.GetWindowTextW(hwnd, buff, length + 1)
                    if "Furnace Hosting" in buff.value:
                        if hicon_sm:
                            ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_sm)
                        if hicon_big:
                            ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
                return True

            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            for _ in range(5):
                ctypes.windll.user32.EnumWindows(WNDENUMPROC(enum_proc), 0)
                time.sleep(0.4)
        except Exception:
            pass

    def on_loaded():
        if sys.platform == "linux":
            try:
                window.evaluate_js(_LINUX_WEBVIEW_BRIDGE_JS)
            except Exception:
                pass
        threading.Thread(target=set_win32_window_icon, daemon=True).start()

    window.events.loaded += on_loaded

    def on_closing():
        playit_manager.stop()
        for sid in list(proc_manager.processes.keys()):
            proc_manager.kill(sid)
        free_port_if_in_use(25565)

    window.events.closing += on_closing

    webview.start()

if __name__ == "__main__":
    main()
