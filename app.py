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
from furnace_tunnel import (
    FurnaceTunnelManager,
    TUNNEL_DOMAIN,
    validate_subdomain,
    suggest_subdomain,
    detect_simple_voice_chat,
    read_server_port,
    read_voicechat_config,
    write_voicechat_config,
)
from server_tools import (
    ADOPTIUM_SUPPORTED_MAJORS,
    JavaRuntimeManager,
    FileManagerHelper,
    analyze_server_crash,
    safe_restore_backup,
    prune_auto_backups,
    save_server_icon_dataurl,
    get_server_icon_dataurl,
    delete_server_icon,
    required_java_major_for_mc,
    is_java_compatible_with_mc,
    parse_tps_from_log_line,
    analyze_plugin_performance,
)
from firebase_relay import FirebaseRelay
from extras_manager import (
    APP_VERSION,
    SERVER_SOFTWARE_CATALOG,
    SERVER_TEMPLATES,
    get_software_profile,
    has_installed_server_core,
    prepare_server_core,
    resolve_launch_tail_args,
    get_bedrock_status,
    install_bedrock_geyser,
    remove_bedrock_geyser,
    search_modrinth_modpacks,
    install_modrinth_modpack,
    send_discord_webhook,
    is_msix_package,
    check_github_update,
    get_autostart_enabled,
    set_autostart_enabled,
    ExtrasAutomationManager,
    WindowsTrayIcon,
)

if os.name == 'nt' and not is_msix_package():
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

if sys.platform == "linux":
    LOCAL_APPDATA_SETTINGS_DIR = os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"),
        "furnace-hosting",
    )
    _linux_home = os.environ.get("FURNACE_HOME", "").strip()
    if _linux_home:
        DATA_DIR = os.path.join(_linux_home, "servers_data")
    elif getattr(sys, "frozen", False) or os.environ.get("FLATPAK_ID") or os.environ.get("APPIMAGE") or not os.access(get_base_dir(), os.W_OK):
        DATA_DIR = os.path.join(os.path.expanduser("~"), "FurnaceHosting", "servers_data")
    else:
        DATA_DIR = os.path.join(get_base_dir(), "servers_data")
elif sys.platform == "darwin":
    LOCAL_APPDATA_SETTINGS_DIR = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "FurnaceHosting")
    _mac_home = os.environ.get("FURNACE_HOME", "").strip() or os.path.join(os.path.expanduser("~"), "FurnaceHosting")
    DATA_DIR = os.path.join(_mac_home, "servers_data")
else:
    _win_local_app = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    LOCAL_APPDATA_SETTINGS_DIR = os.path.join(_win_local_app, "FurnaceHosting")
    _appdata_data_dir = os.path.join(LOCAL_APPDATA_SETTINGS_DIR, "servers_data")
    _legacy_data_dir = os.path.join(get_base_dir(), "servers_data")
    if is_msix_package():
        DATA_DIR = _appdata_data_dir
    else:
        _use_legacy = False
        if os.path.isfile(os.path.join(_legacy_data_dir, "servers.json")) and not os.path.isfile(os.path.join(_appdata_data_dir, "servers.json")):
            try:
                os.makedirs(_legacy_data_dir, exist_ok=True)
                _probe = os.path.join(_legacy_data_dir, ".fh_write_test")
                with open(_probe, "w", encoding="utf-8") as _pf:
                    _pf.write("1")
                os.remove(_probe)
                _use_legacy = True
            except Exception:
                _use_legacy = False
        DATA_DIR = _legacy_data_dir if _use_legacy else _appdata_data_dir
SERVERS_JSON = os.path.join(DATA_DIR, "servers.json")
APPDATA_SETTINGS_JSON = os.path.join(LOCAL_APPDATA_SETTINGS_DIR, "settings.json")
LOCAL_SETTINGS_JSON = os.path.join(DATA_DIR, "settings.json")

ANTIBOT_SOURCE = "FurnaceAntiBot"
ANTIBOT_REASON = "Too many connections from the same IP (Anti-Bot Protection)"
ANTIBOT_DEFAULT_MAX_PER_IP = 7

def get_server_antibot_config(server_id):
    if not server_id:
        return False, ANTIBOT_DEFAULT_MAX_PER_IP
    try:
        servers = load_json_file(SERVERS_JSON, default=[])
        for s in servers:
            if s.get("id") == server_id:
                enabled = bool(s.get("anti_bot_enabled", False))
                max_ip = int(s.get("anti_bot_max_per_ip", ANTIBOT_DEFAULT_MAX_PER_IP) or ANTIBOT_DEFAULT_MAX_PER_IP)
                return enabled, max(2, min(50, max_ip))
    except Exception:
        pass
    return False, ANTIBOT_DEFAULT_MAX_PER_IP

def add_ip_ban_to_disk(srv_folder, ip_addr, reason=ANTIBOT_REASON):
    if not srv_folder or not ip_addr:
        return
    ip_path = os.path.join(srv_folder, "banned-ips.json")
    ip_list = load_json_file(ip_path, default=[])
    if not isinstance(ip_list, list):
        ip_list = []
    if not any(isinstance(entry, dict) and str(entry.get("ip", "")).strip() == ip_addr for entry in ip_list):
        ip_list.append({
            "ip": ip_addr,
            "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S +0000"),
            "source": ANTIBOT_SOURCE,
            "expires": "forever",
            "reason": reason,
        })
        save_json_file(ip_path, ip_list)

def remove_ip_ban_from_disk(srv_folder, ip_addr):
    if not srv_folder or not ip_addr:
        return
    ip_path = os.path.join(srv_folder, "banned-ips.json")
    ip_list = load_json_file(ip_path, default=[])
    if not isinstance(ip_list, list):
        return
    filtered = [entry for entry in ip_list if not (isinstance(entry, dict) and str(entry.get("ip", "")).strip() == ip_addr)]
    if len(filtered) != len(ip_list):
        save_json_file(ip_path, filtered)

def get_system_ram_info():
    try:
        total_gb = max(4, int(round(psutil.virtual_memory().total / (1024 ** 3))))
    except Exception:
        total_gb = 16
    max_alloc = max(4, min(32, total_gb - 2 if total_gb > 6 else total_gb))
    return {"total_ram_gb": total_gb, "max_alloc_ram_gb": max_alloc}

APP_SETTINGS = {"lang": "en", "theme": "black", "minimize_to_tray": False}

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
                    tray = bool(data.get("minimize_to_tray", False))
                    APP_SETTINGS = {"lang": lang, "theme": theme, "minimize_to_tray": tray}
                    return APP_SETTINGS
            except Exception:
                pass
    APP_SETTINGS = {"lang": "en", "theme": "black", "minimize_to_tray": False}
    return APP_SETTINGS

def save_app_settings_to_disk(lang=None, theme=None, minimize_to_tray=None):
    global APP_SETTINGS
    if lang in ("en", "tr"):
        APP_SETTINGS["lang"] = lang
    if theme in ("black", "gray", "blue", "white", "oled"):
        APP_SETTINGS["theme"] = theme
    if minimize_to_tray is not None:
        APP_SETTINGS["minimize_to_tray"] = bool(minimize_to_tray)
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

    if os.name == "nt":
        ctx = ssl.create_default_context()
        if cafile:
            try:
                ctx.load_verify_locations(cafile=cafile)
            except Exception:
                pass
        return ctx

    if cafile:
        return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()

_SSL_CONTEXT = _build_ssl_context()

def _is_ssl_cert_error(err):
    reason = getattr(err, "reason", err)
    if isinstance(err, ssl.SSLError) or isinstance(reason, ssl.SSLError):
        return True
    msg = str(err)
    return ("CERTIFICATE_VERIFY_FAILED" in msg) or ("local issuer certificate" in msg)

def open_url(req, timeout=10):
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=_SSL_CONTEXT)
    except (ssl.SSLError, urllib.error.URLError) as e:
        if _is_ssl_cert_error(e):
            try:
                return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())
            except (ssl.SSLError, urllib.error.URLError) as e2:
                if _is_ssl_cert_error(e2):
                    return urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context())
                raise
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

_JSON_FILE_LOCK = threading.Lock()

def load_json_file(file_path, default=None):
    if default is None:
        default = []
    if not os.path.exists(file_path):
        return default
    for _ in range(3):
        try:
            with _JSON_FILE_LOCK:
                with open(file_path, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            time.sleep(0.03)
    return default

def save_json_file(file_path, data):
    tmp_path = None
    try:
        parent = os.path.dirname(os.path.abspath(file_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp_path = f"{file_path}.{os.getpid()}.{threading.get_ident()}.tmp"
        with _JSON_FILE_LOCK:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.flush()
            os.replace(tmp_path, file_path)
        return True
    except Exception:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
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

java_manager = JavaRuntimeManager(
    settings_dir=LOCAL_APPDATA_SETTINGS_DIR,
    data_dir=DATA_DIR,
    open_url_fn=open_url,
    msg_l_fn=msg_l,
)

def detect_java_paths(force_refresh=False):
    global _JAVA_CACHE
    if _JAVA_CACHE is not None and not force_refresh:
        return _JAVA_CACHE

    found = []
    portable_entries = {}
    try:
        for pj in java_manager.find_portable_javas():
            p = pj["path"]
            if os.path.exists(p) and p not in found:
                found.append(p)
                portable_entries[p] = pj
    except Exception:
        pass

    if os.name == 'nt':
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
        ]
        for sdir in search_dirs:
            if os.path.exists(sdir):
                for root, dirs, files in os.walk(sdir):
                    if "java.exe" in files:
                        p = os.path.join(root, "java.exe")
                        if p not in found:
                            found.append(p)
    else:
        which_java = shutil.which("java")
        if which_java and os.path.exists(which_java) and which_java not in found:
            found.append(which_java)
        if sys.platform == "darwin":
            unix_dirs = [
                "/Library/Java/JavaVirtualMachines",
                os.path.expanduser("~/Library/Java/JavaVirtualMachines"),
                "/opt/homebrew/opt",
                "/usr/local/opt",
            ]
        else:
            unix_dirs = ["/usr/lib/jvm", "/app/jre"]
            snap_dir = os.environ.get("SNAP")
            if snap_dir:
                unix_dirs.append(os.path.join(snap_dir, "usr", "lib", "jvm"))
        for sdir in unix_dirs:
            if os.path.isdir(sdir):
                for root, _dirs, files in os.walk(sdir):
                    if "java" in files and os.path.basename(root) == "bin":
                        p = os.path.join(root, "java")
                        if p not in found:
                            found.append(p)

    result = []
    for p in found:
        major, is_64bit, first_line = get_java_version_info(p)
        if p in portable_entries:
            result.append({
                "path": p,
                "name": portable_entries[p]["name"],
                "major": major or portable_entries[p].get("major", 0),
                "is_64bit": True,
                "portable": True,
            })
            continue
        # Ignore 32-bit Java installations — they crash whenever -Xmx >= 2G!
        if not is_64bit:
            continue
        result.append({
            "path": p,
            "name": f"{first_line} ({p})" if first_line else p,
            "major": major,
            "is_64bit": True,
            "portable": False,
        })

    if not result:
        sys_major, sys_64, _ = get_java_version_info("java")
        result.append({
            "path": "java",
            "name": msg_l("System Default (java)", "Sistem Varsayılanı (java)"),
            "major": sys_major if sys_64 else 0,
            "is_64bit": sys_64,
            "portable": False,
        })

    _JAVA_CACHE = result
    return result

def get_java_version_info(java_path):
    """Return (major_version: int, is_64bit: bool, first_line: str)."""
    if not java_path:
        return 0, False, ""
    low_path = str(java_path).lower()
    try:
        ver_out = silent_check_output([java_path, "-version"], stderr=subprocess.STDOUT, text=True, timeout=3)
        first_line = ver_out.splitlines()[0].strip() if ver_out else ""
        major = 0
        m = re.search(r'version "(\d+)(?:\.(\d+))?', ver_out)
        if m:
            maj = int(m.group(1))
            major = int(m.group(2)) if (maj == 1 and m.group(2)) else maj
        low_out = ver_out.lower()
        is_64bit = ("64-bit" in low_out or "amd64" in low_out or "aarch64" in low_out) and ("program files (x86)" not in low_path)
        return major, is_64bit, first_line
    except Exception:
        return 0, False, ""

def get_java_major_version(java_path):
    major, _, _ = get_java_version_info(java_path)
    return major

def is_java_64bit(java_path):
    _, is_64, _ = get_java_version_info(java_path)
    return is_64

def get_missing_java_major(version, resolved_java):
    ver_str = str(version or "").strip()
    if not resolved_java:
        return required_java_major_for_mc(ver_str)
    major, is_64, _ = get_java_version_info(resolved_java)
    if (not is_64) or (not is_java_compatible_with_mc(ver_str, major)):
        return required_java_major_for_mc(ver_str)
    return None

def resolve_java_for_version(version, requested_java_path=None):
    all_javas = detect_java_paths()
    ver_str = str(version or "").strip()
    ideal_major = required_java_major_for_mc(ver_str)

    # 1. If the user's configured Java path is 64-bit AND compatible with this MC version, keep it
    if requested_java_path and (requested_java_path == "java" or os.path.exists(requested_java_path)):
        req_maj, req_64, _ = get_java_version_info(requested_java_path)
        if req_64 and is_java_compatible_with_mc(ver_str, req_maj):
            return requested_java_path, None

    # 2. Prefer exact ideal 64-bit Java major (e.g. Java 8 for MC 1.9, Java 17 for 1.18, Java 21 for 1.21, Java 25 for 26.x)
    for j in all_javas:
        if not j.get("is_64bit", False):
            continue
        jm = j.get("major") or get_java_major_version(j["path"])
        if jm == ideal_major:
            return j["path"], msg_l(
                f"[Furnace Hosting] Minecraft {ver_str} requires 64-bit Java {ideal_major}. Auto-selected: {j['path']}",
                f"[Furnace Hosting] Minecraft {ver_str} için 64-bit Java {ideal_major} otomatik seçildi: {j['path']}"
            )

    # 3. Any other compatible 64-bit Java installed on the system/portable dir
    for j in all_javas:
        if not j.get("is_64bit", False):
            continue
        jm = j.get("major") or get_java_major_version(j["path"])
        if is_java_compatible_with_mc(ver_str, jm):
            return j["path"], msg_l(
                f"[Furnace Hosting] Auto-selected compatible 64-bit Java {jm} for Minecraft {ver_str}: {j['path']}",
                f"[Furnace Hosting] Minecraft {ver_str} ile uyumlu 64-bit Java {jm} otomatik seçildi: {j['path']}"
            )

    # 4. Not installed (or only 32-bit Java exists) -> start_real_server will auto-download 64-bit Portable Java {ideal_major}!
    return requested_java_path or "java", msg_l(
        f"[Furnace Hosting] Minecraft {ver_str} requires 64-bit Java {ideal_major}. Preparing automatic Portable Java {ideal_major} (x64) download...",
        f"[Furnace Hosting] Minecraft {ver_str} sürümü 64-bit Java {ideal_major} gerektiriyor. Taşınabilir 64-bit Java {ideal_major} otomatik indiriliyor..."
    )

_LATEST_MC_CACHE = {"version": None, "ts": 0.0}
FALLBACK_LATEST_MC = "26.4"

def get_latest_mc_version(force=False):
    now = time.time()
    if not force and _LATEST_MC_CACHE["version"] and (now - _LATEST_MC_CACHE["ts"]) < 600:
        return _LATEST_MC_CACHE["version"]
    try:
        manifest_url = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
        req = urllib.request.Request(manifest_url, headers={"User-Agent": "FurnaceHosting/1.3"})
        with open_url(req, timeout=5) as resp:
            manifest = json.loads(resp.read().decode("utf-8"))
        latest_rel = (manifest.get("latest") or {}).get("release")
        if latest_rel:
            _LATEST_MC_CACHE["version"] = str(latest_rel).strip()
            _LATEST_MC_CACHE["ts"] = now
            return _LATEST_MC_CACHE["version"]
    except Exception:
        pass
    return _LATEST_MC_CACHE["version"] or FALLBACK_LATEST_MC

def ensure_data_dirs():
    os.makedirs(LOCAL_APPDATA_SETTINGS_DIR, exist_ok=True)
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(SERVERS_JSON):
        with open(SERVERS_JSON, "w", encoding="utf-8") as f:
            json.dump([], f, indent=2, ensure_ascii=False)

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

# ==================== GÖMÜLÜ PYTHON TÜNEL YÖNETİCİSİ (FURNACEMC.XYZ) ====================
tunnel_manager = FurnaceTunnelManager(
    open_url_fn=open_url,
    msg_l_fn=msg_l,
)

atexit.register(tunnel_manager.stop_all)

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

def _create_server_backup_file(server_id, prefix="backup", keep_auto_count=None):
    srv_folder = os.path.join(DATA_DIR, server_id)
    backups_dir = os.path.join(srv_folder, "backups")
    os.makedirs(backups_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    backup_name = f"{prefix}_{timestamp}.zip"
    backup_path = os.path.join(backups_dir, backup_name)
    real_backups = os.path.realpath(backups_dir)

    with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(srv_folder):
            real_root = os.path.realpath(root)
            if real_root == real_backups or os.path.commonpath([real_backups, real_root]) == real_backups:
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if d.lower() != "backups"]
            for file in files:
                file_path = os.path.join(root, file)
                arcname = os.path.relpath(file_path, srv_folder)
                try:
                    zipf.write(file_path, arcname)
                except Exception:
                    pass

    if prefix == "auto_backup" and keep_auto_count is not None:
        prune_auto_backups(srv_folder, keep_count=keep_auto_count)

    size_mb = round(os.path.getsize(backup_path) / (1024 * 1024), 2)
    return {"success": True, "backup_name": backup_name, "size_mb": size_mb}

def _run_auto_backup_for_server(server_id, reason="schedule", keep_count=5):
    try:
        is_running = proc_manager.get_status(server_id) == "running"
        if is_running and reason == "schedule":
            proc_manager.send_cmd(server_id, "save-all")
            time.sleep(2.0)
        res = _create_server_backup_file(server_id, prefix="auto_backup", keep_auto_count=keep_count)
        if res.get("success"):
            proc_manager.add_log(
                server_id,
                msg_l(
                    f"[Furnace Hosting] 💾 Auto-backup saved: {res['backup_name']} ({res['size_mb']} MB)",
                    f"[Furnace Hosting] 💾 Otomatik yedek oluşturuldu: {res['backup_name']} ({res['size_mb']} MB)",
                ),
            )
    except Exception as e:
        proc_manager.add_log(
            server_id,
            msg_l(
                f"[Furnace Hosting] ⚠️ Auto-backup failed: {e}",
                f"[Furnace Hosting] ⚠️ Otomatik yedekleme başarısız: {e}",
            ),
        )

def _update_server_java_in_json(server_id, new_java_path):
    if not server_id or not new_java_path:
        return
    try:
        servers = load_json_file(SERVERS_JSON, default=[])
        changed = False
        for s in servers:
            if s.get("id") == server_id:
                s["java_path"] = new_java_path
                changed = True
                break
        if changed:
            save_json_file(SERVERS_JSON, servers)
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
        self.player_ips = {}
        self.ip_players = {}
        self.blocked_ip_events = {}
        self.last_crash = {}
        self._auto_backup_last = {}
        self._stop_requested = set()
        self._server_configs = {}
        self.metrics_history = {}
        self.current_tps = {}
        self.current_mspt = {}
        self._last_overload_ts = {}
        self._last_sample_ts = {}
        self._last_cpu_ts = {}
        self._last_cpu_val = {}
        self.on_event = None

    def _emit_event(self, server_id, event_type, detail=""):
        cb = self.on_event
        if callable(cb):
            try:
                cfg = self._server_configs.get(server_id) or {}
                name = cfg.get("name") or server_id
                t_info = tunnel_manager.get_server_tunnel_state(server_id, fallback_subdomain=cfg.get("subdomain"))
                addr = t_info.get("address") or ""
                cb(server_id, event_type, name, detail, addr)
            except Exception:
                pass

    def get_status(self, server_id):
        return self.status.get(server_id, "offline")

    def _has_any_active_server(self, exclude_server_id=None):
        for sid, proc in list(self.processes.items()):
            if sid == exclude_server_id:
                continue
            if proc and proc.poll() is None:
                return True
            if self.status.get(sid) in ("starting", "running"):
                return True
        return False

    def get_stats(self, server_id):
        srv_folder = os.path.join(DATA_DIR, server_id) if server_id else ""
        local_port = read_server_port(srv_folder, 25565)
        cfg = self._server_configs.get(server_id) or {}
        fallback_sub = cfg.get("subdomain")
        if not fallback_sub and server_id:
            try:
                srvs = load_json_file(SERVERS_JSON, default=[])
                found = next((x for x in srvs if x.get("id") == server_id), None)
                if found:
                    fallback_sub = found.get("subdomain")
            except Exception:
                pass
        t_state = tunnel_manager.get_server_tunnel_state(
            server_id,
            fallback_subdomain=fallback_sub,
            local_port=local_port,
        )
        t_status = t_state.get("status", "offline")
        t_addr = t_state.get("address") or ""
        t_err = t_state.get("error")
        t_port = t_state.get("port")
        t_sub = t_state.get("subdomain") or ""
        t_conns = int(t_state.get("active_connections", 0))
        vc_det = detect_simple_voice_chat(srv_folder)

        p = self.psutil_procs.get(server_id)
        if p:
            try:
                if p.is_running():
                    now_ts = time.time()
                    if (now_ts - self._last_cpu_ts.get(server_id, 0.0)) >= 0.8 or server_id not in self._last_cpu_val:
                        cpu = round(p.cpu_percent(interval=None), 1)
                        self._last_cpu_ts[server_id] = now_ts
                        self._last_cpu_val[server_id] = cpu
                    else:
                        cpu = self._last_cpu_val.get(server_id, 0.0)
                    mem = round(p.memory_info().rss / (1024 * 1024), 1)
                    st_now = self.status.get(server_id, "running")
                    tps = float(self.current_tps.get(server_id, 20.0))
                    mspt = float(self.current_mspt.get(server_id, 14.0))
                    last_ov = self._last_overload_ts.get(server_id, 0.0)
                    if st_now == "running":
                        if (now_ts - last_ov) > 18.0 and cpu < 88.0:
                            tps = min(20.0, round(tps + 0.4, 1))
                            mspt = max(8.0, round(mspt - 1.5, 1))
                        elif cpu >= 95.0 and tps > 16.0:
                            tps = max(12.0, round(tps - 0.3, 1))
                            mspt = min(85.0, round(mspt + 2.5, 1))
                        self.current_tps[server_id] = tps
                        self.current_mspt[server_id] = mspt

                    if (now_ts - self._last_sample_ts.get(server_id, 0.0)) >= 1.2:
                        self._last_sample_ts[server_id] = now_ts
                        hist = self.metrics_history.setdefault(server_id, [])
                        hist.append({
                            "ts": datetime.now().strftime("%H:%M:%S"),
                            "cpu": cpu,
                            "ram_mb": mem,
                            "tps": tps if st_now == "running" else 0.0,
                            "mspt": mspt if st_now == "running" else 0.0,
                        })
                        if len(hist) > 90:
                            self.metrics_history[server_id] = hist[-90:]

                    return {
                        "cpu": cpu,
                        "ram_mb": mem,
                        "tps": tps if st_now == "running" else 0.0,
                        "mspt": mspt if st_now == "running" else 0.0,
                        "metrics_history": self.metrics_history.get(server_id, [])[-60:],
                        "status": st_now,
                        "players": len(self.players_online.get(server_id, set())),
                        "tunnel_status": t_status,
                        "tunnel_address": t_addr or msg_l("Connecting...", "Bağlanıyor..."),
                        "tunnel_subdomain": t_sub,
                        "tunnel_port": t_port,
                        "tunnel_error": t_err,
                        "tunnel_connections": t_conns,
                        "voice_detected": bool(vc_det.get("detected")),
                        "local_port": local_port,
                        "crash_report": self.last_crash.get(server_id),
                    }
            except Exception:
                pass
        return {
            "cpu": 0.0,
            "ram_mb": 0.0,
            "tps": 0.0,
            "mspt": 0.0,
            "metrics_history": self.metrics_history.get(server_id, [])[-60:],
            "status": self.status.get(server_id, "offline"),
            "players": 0,
            "tunnel_status": t_status,
            "tunnel_address": t_addr or msg_l("Server Offline", "Sunucu Kapalı"),
            "tunnel_subdomain": t_sub,
            "tunnel_port": t_port,
            "tunnel_error": t_err,
            "tunnel_connections": t_conns,
            "voice_detected": bool(vc_det.get("detected")),
            "local_port": local_port,
            "crash_report": self.last_crash.get(server_id),
        }

    def add_log(self, server_id, line):
        if server_id not in self.logs:
            self.logs[server_id] = []
        self.logs[server_id].append(line)
        if len(self.logs[server_id]) > 2000:
            self.logs[server_id] = self.logs[server_id][-2000:]

    def get_logs(self, server_id):
        return self.logs.get(server_id, [])

    def start_real_server(self, server_id, srv_folder, software, version, java_path, ram_min, ram_max, flags_preset, server_cfg=None):
        proc = self.processes.get(server_id)
        if proc and proc.poll() is None:
            return {"success": False, "error": msg_l("Server is already running!", "Sunucu zaten çalışıyor!")}

        self.last_crash.pop(server_id, None)
        self._stop_requested.discard(server_id)
        self.metrics_history[server_id] = []
        self.current_tps[server_id] = 20.0
        self.current_mspt[server_id] = 14.0
        self._last_overload_ts[server_id] = 0.0

        # En son sürüm otomatik kontrolü (auto_latest veya version == "latest")
        if (server_cfg or {}).get("auto_latest") or str(version or "").strip().lower() in ("", "latest"):
            latest_ver = get_latest_mc_version(force=False)
            if latest_ver and latest_ver != str(version or "").strip():
                self.add_log(
                    server_id,
                    msg_l(
                        f"[Furnace Hosting] 🌟 Auto-updating to latest Minecraft release: {latest_ver}",
                        f"[Furnace Hosting] 🌟 En son Minecraft sürümüne otomatik güncelleniyor: {latest_ver}",
                    ),
                )
                version = latest_ver
                old_jar = os.path.join(srv_folder, "server.jar")
                if os.path.exists(old_jar):
                    try:
                        os.remove(old_jar)
                    except Exception:
                        pass
                try:
                    srvs = load_json_file(SERVERS_JSON, default=[])
                    for sc in srvs:
                        if sc.get("id") == server_id:
                            sc["version"] = latest_ver
                            sc["auto_latest"] = True
                            break
                    save_json_file(SERVERS_JSON, srvs)
                except Exception:
                    pass

        self._server_configs[server_id] = dict(server_cfg or {"software": software, "version": version})
        self._server_configs[server_id]["version"] = version

        create_default_properties(srv_folder, (server_cfg or {}).get("name") or "FurnaceServer")
        local_port = read_server_port(srv_folder, default_port=25565)

        # Port çakışmasını ve arkada kalmış eski java süreçlerini temizle
        free_port_if_in_use(local_port)

        # Java sürüm kontrolü (Minecraft 26.1+ Java 25, 1.20.5+/1.21+ Java 21 gerektirir)
        resolved_java, java_msg = resolve_java_for_version(version, java_path)
        if java_msg:
            self.add_log(server_id, java_msg)

        missing_java_major = get_missing_java_major(version, resolved_java)

        # Subdomain doğrulama ve dinamik tünel kaydı (/register -> asyncio relay)
        srv_name = (server_cfg or {}).get("name") or server_id
        subdomain = str((server_cfg or {}).get("subdomain") or "").strip().lower()
        if not subdomain:
            subdomain = suggest_subdomain(srv_name)
            try:
                srvs = load_json_file(SERVERS_JSON, default=[])
                for sc in srvs:
                    if sc.get("id") == server_id:
                        sc["subdomain"] = subdomain
                        break
                save_json_file(SERVERS_JSON, srvs)
            except Exception:
                pass

        tunnel_res = tunnel_manager.start_server_tunnel(
            server_id=server_id,
            subdomain=subdomain,
            local_port=local_port,
            log_callback=lambda msg: self.add_log(server_id, msg),
        )
        if not tunnel_res.get("success"):
            self.status[server_id] = "offline"
            return {
                "success": False,
                "error": tunnel_res.get("error") or msg_l("Could not start tunnel.", "Tünel başlatılamadı."),
            }

        self.status[server_id] = "starting"
        self.players_online[server_id] = set()
        self.player_ips[server_id] = {}
        self.ip_players[server_id] = {}

        eula_path = os.path.join(srv_folder, "eula.txt")
        with open(eula_path, "w", encoding="utf-8") as f:
            f.write("eula=true\n")

        create_default_properties(srv_folder, (server_cfg or {}).get("name") or "FurnaceServer")

        if missing_java_major:
            self.add_log(server_id, "==================================================")
            self.add_log(server_id, msg_l(
                f"[Furnace Hosting] ☕ Required Java {missing_java_major} was not found. Auto-downloading Portable Java {missing_java_major}...",
                f"[Furnace Hosting] ☕ Gerekli Java {missing_java_major} bulunamadı. Taşınabilir Java {missing_java_major} otomatik indiriliyor...",
            ))
            self.add_log(server_id, "==================================================")

            def _auto_install_java_and_launch():
                dl_res = java_manager.download_java(
                    missing_java_major,
                    log_cb=lambda m: self.add_log(server_id, m),
                    server_id=server_id,
                )
                if not dl_res.get("success") or not dl_res.get("path"):
                    self.status[server_id] = "crashed"
                    self.last_crash[server_id] = analyze_server_crash(
                        server_id, srv_folder, self.get_logs(server_id), server_cfg=self._server_configs.get(server_id)
                    )
                    return
                new_java_path = dl_res["path"]
                detect_java_paths(force_refresh=True)
                _update_server_java_in_json(server_id, new_java_path)
                self._prepare_jar_and_launch(
                    server_id, srv_folder, software, version, new_java_path, ram_min, ram_max, flags_preset
                )

            threading.Thread(target=_auto_install_java_and_launch, daemon=True).start()
            return {"success": True, "auto_downloading_java": missing_java_major}

        return self._prepare_jar_and_launch(
            server_id, srv_folder, software, version, resolved_java, ram_min, ram_max, flags_preset
        )

    def _prepare_jar_and_launch(self, server_id, srv_folder, software, version, java_path, ram_min, ram_max, flags_preset):
        self.add_log(server_id, "==================================================")
        self.add_log(server_id, msg_l("[Furnace Hosting] Starting Minecraft Server and Secure Tunnel...", "[Furnace Hosting] Minecraft Sunucusu ve Güvenli Tünel başlatılıyor..."))
        self.add_log(server_id, msg_l(f"[Furnace Hosting] Core: {software} | Version: {version}", f"[Furnace Hosting] Çekirdek: {software} | Sürüm: {version}"))
        self.add_log(server_id, msg_l(f"[Furnace Hosting] Java: {java_path} | Memory: {ram_min} GB - {ram_max} GB", f"[Furnace Hosting] Java: {java_path} | Bellek: {ram_min} GB - {ram_max} GB"))
        self.add_log(server_id, "==================================================")

        if not has_installed_server_core(srv_folder, software):
            def download_and_run():
                try:
                    prepare_server_core(
                        srv_folder,
                        software,
                        version,
                        java_path,
                        open_url,
                        log_cb=lambda m: self.add_log(server_id, m),
                        msg_l_fn=msg_l,
                    )
                    self.add_log(server_id, msg_l("[Furnace Hosting] Server core ready!", "[Furnace Hosting] Sunucu çekirdeği hazır!"))
                    self._launch_process(server_id, srv_folder, java_path, ram_min, ram_max, flags_preset, software=software)
                except Exception as e:
                    self.status[server_id] = "crashed"
                    self.add_log(server_id, msg_l(f"[Furnace Hosting] Download Error: {e}", f"[Furnace Hosting] İndirme Hatası: {e}"))
                    self.last_crash[server_id] = analyze_server_crash(
                        server_id, srv_folder, self.get_logs(server_id), server_cfg=self._server_configs.get(server_id)
                    )
                    self._emit_event(server_id, "crash", str(e))

            t = threading.Thread(target=download_and_run, daemon=True)
            t.start()
            return {"success": True}
        else:
            return self._launch_process(server_id, srv_folder, java_path, ram_min, ram_max, flags_preset, software=software)

    def _untrack_player(self, server_id, player_name):
        if not player_name:
            return
        self.players_online.setdefault(server_id, set()).discard(player_name)
        p_lower = player_name.lower()
        p_map = self.player_ips.setdefault(server_id, {})
        info = p_map.pop(p_lower, None)
        if info and info.get("ip"):
            ip_map = self.ip_players.setdefault(server_id, {})
            bucket = ip_map.get(info["ip"])
            if bucket:
                bucket.pop(p_lower, None)
                if not bucket:
                    ip_map.pop(info["ip"], None)

    def _track_player_login(self, server_id, srv_folder, player_name, ip_addr):
        if not player_name or not ip_addr:
            return
        clean_ip = str(ip_addr).strip().lstrip("/").strip("[]")
        if not clean_ip:
            return
        p_lower = player_name.lower()
        self.players_online.setdefault(server_id, set()).add(player_name)
        self.player_ips.setdefault(server_id, {})[p_lower] = {"name": player_name, "ip": clean_ip}
        ip_bucket = self.ip_players.setdefault(server_id, {}).setdefault(clean_ip, {})
        ip_bucket[p_lower] = player_name

        ab_enabled, max_per_ip = get_server_antibot_config(server_id)
        if ab_enabled and len(ip_bucket) > max_per_ip:
            victims = list(ip_bucket.values())
            count = len(victims)
            self.add_log(
                server_id,
                msg_l(
                    f"[Anti-Bot] IP flood detected from {clean_ip} ({count} players > limit {max_per_ip}). Kicking all players from {clean_ip} and applying IP ban!",
                    f"[Anti-Bot] {clean_ip} IP adresinden bot saldırısı algılandı ({count} oyuncu > sınır {max_per_ip}). Bu IP'deki herkes atılıyor ve IP ban uygulanıyor!",
                ),
            )
            add_ip_ban_to_disk(srv_folder, clean_ip, ANTIBOT_REASON)
            self.send_cmd(server_id, f"ban-ip {clean_ip} {ANTIBOT_REASON}")
            for pname in victims:
                self.send_cmd(server_id, f"kick {pname} {ANTIBOT_REASON}")
                self.players_online.setdefault(server_id, set()).discard(pname)
                self.player_ips.setdefault(server_id, {}).pop(pname.lower(), None)
            self.ip_players.setdefault(server_id, {}).pop(clean_ip, None)
            events = self.blocked_ip_events.setdefault(server_id, [])
            events.insert(0, {
                "time": datetime.now().strftime("%H:%M:%S"),
                "ip": clean_ip,
                "count": count,
                "limit": max_per_ip,
                "players": victims[:12],
            })
            if len(events) > 30:
                self.blocked_ip_events[server_id] = events[:30]
            self._emit_event(server_id, "antibot", f"Blocked IP {clean_ip} ({count} connections > limit {max_per_ip}).")

    def _process_log_line(self, server_id, srv_folder, clean_line):
        tps_ev = parse_tps_from_log_line(clean_line)
        if tps_ev:
            self.current_tps[server_id] = tps_ev["tps"]
            self.current_mspt[server_id] = tps_ev["mspt"]
            if tps_ev.get("overload"):
                self._last_overload_ts[server_id] = time.time()

        if "unsupportedclassversionerror" in clean_line.lower() or "class file version" in clean_line.lower():
            self.add_log(server_id, "==================================================")
            self.add_log(server_id, msg_l("[Furnace Hosting] JAVA VERSION MISMATCH: Open RAM & Performance to install the matching Java version.", "[Furnace Hosting] JAVA SÜRÜM UYUMSUZLUĞU: RAM & Performans sekmesinden uyumlu Java sürümünü indirin."))
            self.add_log(server_id, "==================================================")

        if ("Done (" in clean_line and "For help, type \"help\"" in clean_line) or ("Listening on /" in clean_line and self.status.get(server_id) != "running"):
            self.status[server_id] = "running"
            self._auto_backup_last[server_id] = time.time()
            self.add_log(server_id, "==================================================")
            self.add_log(server_id, msg_l("[Furnace Hosting] SERVER IS ONLINE!", "[Furnace Hosting] SUNUCU ÇALIŞIYOR!"))
            t_info = tunnel_manager.get_server_tunnel_state(server_id)
            addr = t_info.get("address") or msg_l("Preparing tunnel...", "Tünel hazırlanıyor...")
            self.add_log(server_id, msg_l(f"[Furnace Hosting] Public address for friends: {addr}", f"[Furnace Hosting] Arkadaşlarınla girebileceğin adres: {addr}"))
            self.add_log(server_id, "==================================================")
            self._emit_event(server_id, "start", f"Server is now online at {addr}.")

        # Track player IP on login (standard across Vanilla, Paper, Purpur, Spigot, Forge, Fabric)
        m_login = re.search(r"([A-Za-z0-9_]{1,16})\[/(\[?[0-9a-fA-F\.:]+\]?):\d+\]\s+logged in", clean_line)
        if m_login:
            try:
                self._track_player_login(server_id, srv_folder, m_login.group(1), m_login.group(2))
            except Exception:
                pass
            return

        if "joined the game" in clean_line:
            try:
                parts = clean_line.split("joined the game")[0].strip().split()
                joined_name = parts[-1]
                self.players_online.setdefault(server_id, set()).add(joined_name)
                self._emit_event(server_id, "player_join", f"{joined_name} joined the server.")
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
                    self._untrack_player(server_id, p_name)
                    self._emit_event(server_id, "player_leave", f"{p_name} left the server.")
            except Exception:
                pass

    def _launch_process(self, server_id, srv_folder, java_path, ram_min, ram_max, flags_preset, software=None):
        cmd = [java_path, f"-Xms{ram_min}G", f"-Xmx{ram_max}G"]
        java_major = get_java_major_version(java_path)
        if flags_preset == "aikar":
            cmd += [
                "-XX:+UseG1GC", "-XX:+ParallelRefProcEnabled", "-XX:MaxGCPauseMillis=200",
                "-XX:+UnlockExperimentalVMOptions", "-XX:+DisableExplicitGC", "-XX:+AlwaysPreTouch"
            ]
        elif flags_preset == "zgc":
            if java_major == 0 or java_major >= 15:
                cmd += ["-XX:+UseZGC"]
            else:
                cmd += ["-XX:+UseG1GC"]
                self.add_log(
                    server_id,
                    msg_l(
                        f"[Furnace Hosting] ZGC requires Java 15+; using G1GC for Java {java_major}.",
                        f"[Furnace Hosting] ZGC için Java 15+ gerekir; Java {java_major} için G1GC kullanılıyor.",
                    ),
                )

        sw_name = software or (self._server_configs.get(server_id) or {}).get("software", "Paper")
        cmd += resolve_launch_tail_args(srv_folder, sw_name)

        try:
            ab_enabled, ab_limit = get_server_antibot_config(server_id)
            if ab_enabled:
                self.add_log(
                    server_id,
                    msg_l(
                        f"[Anti-Bot] IP-flood protection enabled (max {ab_limit} players per IP).",
                        f"[Anti-Bot] IP bot koruması aktif (IP başına en fazla {ab_limit} oyuncu).",
                    ),
                )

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
                    self._process_log_line(server_id, srv_folder, clean_line)

                proc.stdout.close()
                code = proc.wait()
                if self.processes.get(server_id) is not proc:
                    return
                self.players_online[server_id] = set()
                self.player_ips[server_id] = {}
                self.ip_players[server_id] = {}
                was_stopped = server_id in self._stop_requested
                self._stop_requested.discard(server_id)
                active_sess = tunnel_manager.get_active_session(server_id)
                threading.Thread(
                    target=tunnel_manager.stop_server_tunnel,
                    args=(server_id, True, active_sess),
                    daemon=True,
                ).start()
                if code == 0 or was_stopped:
                    self.status[server_id] = "offline"
                    self.add_log(server_id, msg_l("[Furnace Hosting] Server stopped.", "[Furnace Hosting] Sunucu kapandı."))
                    self._emit_event(server_id, "stop", "Server stopped cleanly.")
                    try:
                        srvs = load_json_file(SERVERS_JSON, default=[])
                        scfg = next((x for x in srvs if x.get("id") == server_id), None)
                        if scfg and scfg.get("auto_backup_on_stop"):
                            keep_n = int(scfg.get("auto_backup_keep", 5) or 5)
                            threading.Thread(
                                target=_run_auto_backup_for_server,
                                args=(server_id, "stop", keep_n),
                                daemon=True,
                            ).start()
                    except Exception:
                        pass
                else:
                    self.status[server_id] = "crashed"
                    self.add_log(server_id, msg_l(f"[Furnace Hosting] Server stopped/crashed (Code: {code})", f"[Furnace Hosting] Sunucu kapandı/çöktü (Kod: {code})"))
                    self._emit_event(server_id, "crash", f"Server exited unexpectedly with code {code}.")
                    try:
                        report = analyze_server_crash(
                            server_id,
                            srv_folder,
                            self.get_logs(server_id),
                            server_cfg=self._server_configs.get(server_id),
                        )
                        self.last_crash[server_id] = report
                        if report.get("found"):
                            self.add_log(
                                server_id,
                                msg_l(
                                    f"[Crash Doctor] 🩺 Diagnosis: {report['title_en']} — {report['summary_en']}",
                                    f"[Crash Doctor] 🩺 Teşhis: {report['title_tr']} — {report['summary_tr']}",
                                ),
                            )
                    except Exception:
                        pass

            t = threading.Thread(target=reader, daemon=True)
            t.start()
            return {"success": True}
        except Exception as e:
            self.status[server_id] = "crashed"
            self.add_log(server_id, msg_l(f"[Furnace Hosting] Startup Error: {e}", f"[Furnace Hosting] Başlatma Hatası: {e}"))
            self.last_crash[server_id] = analyze_server_crash(
                server_id, srv_folder, self.get_logs(server_id), server_cfg=self._server_configs.get(server_id)
            )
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
        self._stop_requested.add(server_id)
        self.add_log(server_id, msg_l("[Furnace Hosting] Sending 'stop' command...", "[Furnace Hosting] 'stop' komutu gönderiliyor..."))
        proc = self.processes.get(server_id)
        if proc and proc.poll() is None and proc.stdin:
            try:
                proc.stdin.write("stop\n")
                proc.stdin.flush()
            except Exception:
                pass
        active_sess = tunnel_manager.get_active_session(server_id)
        threading.Thread(
            target=tunnel_manager.stop_server_tunnel,
            args=(server_id, True, active_sess),
            daemon=True,
        ).start()
        self.status[server_id] = "offline"
        return {"success": True}

    def kill(self, server_id):
        self._stop_requested.add(server_id)
        self.add_log(server_id, msg_l("[Furnace Hosting] Force terminating server process (Kill)!", "[Furnace Hosting] Sunucu süreci zorla sonlandırılıyor (Kill)!"))
        proc = self.processes.get(server_id)
        if proc and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
        active_sess = tunnel_manager.get_active_session(server_id)
        threading.Thread(
            target=tunnel_manager.stop_server_tunnel,
            args=(server_id, True, active_sess),
            daemon=True,
        ).start()
        self.status[server_id] = "offline"
        self.players_online[server_id] = set()
        self.player_ips[server_id] = {}
        self.ip_players[server_id] = {}
        return {"success": True}

proc_manager = ServerProcessManager()

def _auto_backup_scheduler_loop():
    while True:
        time.sleep(30)
        try:
            servers = load_json_file(SERVERS_JSON, default=[])
            now = time.time()
            for s in servers:
                sid = s.get("id")
                if not sid or not s.get("auto_backup_enabled"):
                    continue
                if proc_manager.get_status(sid) != "running":
                    continue
                interval_sec = max(10, int(s.get("auto_backup_interval_min", 60) or 60)) * 60
                last_ts = proc_manager._auto_backup_last.get(sid)
                if last_ts is None:
                    proc_manager._auto_backup_last[sid] = now
                    continue
                if (now - last_ts) >= interval_sec:
                    proc_manager._auto_backup_last[sid] = now
                    keep_n = int(s.get("auto_backup_keep", 5) or 5)
                    threading.Thread(
                        target=_run_auto_backup_for_server,
                        args=(sid, "schedule", keep_n),
                        daemon=True,
                    ).start()
        except Exception:
            pass

_AUTO_BACKUP_THREAD = None

def start_auto_backup_scheduler():
    global _AUTO_BACKUP_THREAD
    if _AUTO_BACKUP_THREAD is None or not _AUTO_BACKUP_THREAD.is_alive():
        _AUTO_BACKUP_THREAD = threading.Thread(target=_auto_backup_scheduler_loop, daemon=True)
        _AUTO_BACKUP_THREAD.start()

class Api:
    def __init__(self):
        ensure_data_dirs()
        load_app_settings()
        self._extras = ExtrasAutomationManager(
            settings_dir=LOCAL_APPDATA_SETTINGS_DIR,
            open_url_fn=open_url,
            msg_l_fn=msg_l,
            handlers={
                "get_status": lambda sid: proc_manager.get_status(sid),
                "get_player_count": lambda sid: len(proc_manager.players_online.get(sid, set())),
                "stop_server": self.stop_server,
                "restart_server": self.restart_server,
                "send_cmd": lambda sid, c: proc_manager.send_cmd(sid, c),
                "add_log": lambda sid, m: proc_manager.add_log(sid, m),
                "create_backup": self.create_backup,
            },
        )
        proc_manager.on_event = self._extras.notify_event
        self._tray = None
        self._window_ref = None
        self._force_quit = False
        self._relay = FirebaseRelay(
            settings_dir=LOCAL_APPDATA_SETTINGS_DIR,
            data_dir=DATA_DIR,
            open_url_fn=open_url,
            msg_l_fn=msg_l,
            handlers={
                "get_server_snapshot": self._get_relay_server_snapshot,
                "start_server": self.start_server,
                "stop_server": self.stop_server,
                "restart_server": self.restart_server,
                "kill_server": self.kill_server,
                "send_console_command": self.send_console_command,
                "get_console_logs": self.get_console_logs,
                "get_properties": self.get_properties,
                "save_properties": self.save_properties,
                "get_plugins": self.get_plugins,
                "toggle_plugin": self.toggle_plugin,
                "delete_plugin": self.delete_plugin,
                "search_plugins_store": self.search_plugins_store,
                "install_plugin_from_store": self.install_plugin_from_store,
                "get_players_data": self.get_players_data,
                "set_player_op": self.set_player_op,
                "set_player_whitelist": self.set_player_whitelist,
                "kick_player": self.kick_player,
                "ban_player": self.ban_player,
                "pardon_player": self.pardon_player,
                "get_backups": self.get_backups,
                "create_backup": self.create_backup,
                "restore_backup": self.restore_backup,
                "delete_backup": self.delete_backup,
                "get_bedrock_info": self.get_bedrock_info,
                "install_bedrock": self.install_bedrock,
                "remove_bedrock": self.remove_bedrock,
                "get_public_status_servers": self._get_public_status_snapshots,
            },
        )

    def _get_relay_server_snapshot(self, server_id):
        servers = load_json_file(SERVERS_JSON, default=[])
        srv = next((x for x in servers if x.get("id") == server_id), None)
        if not srv:
            return None
        stats = proc_manager.get_stats(server_id)
        props = self.get_properties(server_id)
        sub = srv.get("subdomain") or suggest_subdomain(srv.get("name") or server_id)
        live_addr = stats.get("tunnel_address") or ""
        if not live_addr or live_addr in ("Server Offline", "Sunucu Kapalı", "Connecting...", "Bağlanıyor..."):
            live_addr = f"{sub}.{TUNNEL_DOMAIN}"
        online_names = sorted(list(proc_manager.players_online.get(server_id, set())))
        try:
            max_p = int(props.get("max-players", "20") or 20)
        except Exception:
            max_p = 20
        raw_hist = stats.get("metrics_history") or []
        compact_hist = []
        for pt in raw_hist[-30:]:
            if isinstance(pt, dict):
                compact_hist.append({
                    "ts": str(pt.get("ts") or ""),
                    "cpu": round(float(pt.get("cpu", 0.0) or 0.0), 1),
                    "ramMb": round(float(pt.get("ram_mb", 0.0) or 0.0), 1),
                    "tps": round(float(pt.get("tps", 0.0) or 0.0), 1),
                    "mspt": round(float(pt.get("mspt", 0.0) or 0.0), 1),
                })
        prof = get_software_profile(srv.get("software") or "Paper")
        bedrock = get_bedrock_status(os.path.join(DATA_DIR, server_id), srv.get("software") or "Paper")
        return {
            "id": server_id,
            "name": srv.get("name") or server_id,
            "software": srv.get("software") or "Paper",
            "content_mode": prof["mode"],
            "primary_dir": prof["primary_dir"],
            "bedrock": bedrock,
            "version": srv.get("version") or "",
            "motd": str(props.get("motd") or ""),
            "subdomain": sub,
            "address": live_addr,
            "status": stats.get("status", "offline"),
            "tunnel_status": stats.get("tunnel_status", "offline"),
            "cpu": stats.get("cpu", 0.0),
            "ram_mb": stats.get("ram_mb", 0.0),
            "ram_max": srv.get("ram_max", 4),
            "tps": stats.get("tps", 0.0),
            "mspt": stats.get("mspt", 0.0),
            "metrics_history": compact_hist,
            "players": len(online_names),
            "max_players": max_p,
            "online_player_names": online_names,
            "console_lines": proc_manager.get_logs(server_id)[-120:],
        }

    def _get_public_status_snapshots(self):
        out = []
        servers = load_json_file(SERVERS_JSON, default=[])
        for s in (servers if isinstance(servers, list) else []):
            sid = s.get("id")
            if not sid:
                continue
            ext = self._extras.get_server_extras(sid)
            if not ext.get("public_status_enabled"):
                continue
            snap = self._get_relay_server_snapshot(sid)
            if snap and snap.get("subdomain"):
                out.append(snap)
        return out

    def get_server_shares(self, server_id):
        return {
            "success": True,
            "shares": self._relay.list_shares(server_id),
            "relay": self._relay.get_relay_status(),
        }

    def create_server_share(self, server_id, permissions=None, label=""):
        return self._relay.create_share(server_id, permissions=permissions, label=label)

    def update_server_share(self, code, permissions, label=None):
        return self._relay.update_share_permissions(code, permissions, label=label)

    def delete_server_share(self, code):
        return self._relay.delete_share(code)

    def sync_server_shares_now(self):
        self._relay.trigger_heartbeat_now()
        return {"success": True, "relay": self._relay.get_relay_status()}

    def get_app_settings(self):
        return load_app_settings()

    def save_app_settings(self, lang=None, theme=None):
        saved = save_app_settings_to_disk(lang, theme)
        return {"success": True, "settings": saved}

    # ==================== SİSTEM BİLGİSİ & GELİŞMİŞ SEÇENEKLER ====================
    def get_system_info(self):
        info = get_system_ram_info()
        info["success"] = True
        return info

    def get_advanced_settings(self, server_id):
        enabled, max_per_ip = get_server_antibot_config(server_id)
        banned_ips = []
        if server_id:
            srv_folder = os.path.join(DATA_DIR, server_id)
            raw_ips = load_json_file(os.path.join(srv_folder, "banned-ips.json"), default=[])
            if isinstance(raw_ips, list):
                banned_ips = raw_ips
        active_ip_counts = {
            ip: len(players)
            for ip, players in proc_manager.ip_players.get(server_id, {}).items()
        }
        return {
            "success": True,
            "anti_bot_enabled": enabled,
            "anti_bot_max_per_ip": max_per_ip,
            "banned_ips": banned_ips,
            "blocked_events": proc_manager.blocked_ip_events.get(server_id, [])[:20],
            "active_ip_counts": active_ip_counts,
        }

    def save_advanced_settings(self, server_id, anti_bot_enabled, anti_bot_max_per_ip=ANTIBOT_DEFAULT_MAX_PER_IP):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        try:
            servers = load_json_file(SERVERS_JSON, default=[])
            found = False
            flag = bool(anti_bot_enabled)
            limit = max(2, min(50, int(anti_bot_max_per_ip or ANTIBOT_DEFAULT_MAX_PER_IP)))
            for s in servers:
                if s.get("id") == server_id:
                    s["anti_bot_enabled"] = flag
                    s["anti_bot_max_per_ip"] = limit
                    found = True
                    break
            if not found:
                return {"success": False, "error": msg_l("Server not found", "Sunucu bulunamadı")}
            save_json_file(SERVERS_JSON, servers)
            return {"success": True, "anti_bot_enabled": flag, "anti_bot_max_per_ip": limit}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def unban_ip_address(self, server_id, ip_addr):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        clean_ip = str(ip_addr or "").strip()
        if not clean_ip:
            return {"success": False, "error": msg_l("Invalid IP address", "Geçersiz IP adresi")}
        srv_folder = os.path.join(DATA_DIR, server_id)
        if proc_manager.get_status(server_id) == "running":
            proc_manager.send_cmd(server_id, f"pardon-ip {clean_ip}")
        remove_ip_ban_from_disk(srv_folder, clean_ip)
        return {"success": True, "ip": clean_ip}

    def get_servers(self):
        try:
            servers = load_json_file(SERVERS_JSON, default=[])
            if not isinstance(servers, list):
                servers = []
            changed = False
            for s in servers:
                sid = s["id"]
                s["status"] = proc_manager.get_status(sid)
                srv_folder = os.path.join(DATA_DIR, sid)
                s["local_port"] = read_server_port(srv_folder, 25565)
                if not s.get("subdomain"):
                    s["subdomain"] = suggest_subdomain(s.get("name") or sid)
                    changed = True
                t_state = tunnel_manager.get_server_tunnel_state(
                    sid,
                    fallback_subdomain=s["subdomain"],
                    local_port=s["local_port"],
                )
                s["address"] = t_state.get("address") or f"{s['subdomain']}.{TUNNEL_DOMAIN}"
                s["tunnel_status"] = t_state.get("status", "offline")
            if changed:
                save_json_file(SERVERS_JSON, servers)
            return servers
        except Exception:
            return []

    def sync_existing_subdomains(self):
        try:
            servers = load_json_file(SERVERS_JSON, default=[])
            if isinstance(servers, list) and servers:
                self._relay.sync_local_subdomains(servers)
        except Exception:
            pass

    def check_subdomain_availability(self, subdomain, exclude_server_id=None):
        ok_sub, clean_sub, err_en, err_tr = validate_subdomain(subdomain)
        if not ok_sub:
            return {
                "success": True,
                "available": False,
                "valid": False,
                "subdomain": clean_sub,
                "error": msg_l(err_en, err_tr),
            }
        servers = load_json_file(SERVERS_JSON, default=[])
        if isinstance(servers, list):
            for s in servers:
                if exclude_server_id and s.get("id") == exclude_server_id:
                    continue
                if str(s.get("subdomain") or "").strip().lower() == clean_sub:
                    return {
                        "success": True,
                        "available": False,
                        "valid": True,
                        "reason": "local",
                        "subdomain": clean_sub,
                        "error": msg_l(
                            f"'{clean_sub}.{TUNNEL_DOMAIN}' is already used by another server on this PC.",
                            f"'{clean_sub}.{TUNNEL_DOMAIN}' bu bilgisayardaki başka bir sunucuda zaten kullanılıyor.",
                        ),
                    }
        remote = self._relay.check_subdomain(clean_sub, server_id=exclude_server_id)
        if remote.get("checked") and not remote.get("available"):
            return {
                "success": True,
                "available": False,
                "valid": True,
                "reason": "global",
                "subdomain": clean_sub,
                "error": msg_l(
                    f"'{clean_sub}.{TUNNEL_DOMAIN}' is already taken. Please choose another subdomain.",
                    f"'{clean_sub}.{TUNNEL_DOMAIN}' daha önce alınmış. Lütfen başka bir subdomain seçin.",
                ),
            }
        return {
            "success": True,
            "available": True,
            "valid": True,
            "subdomain": clean_sub,
            "address": f"{clean_sub}.{TUNNEL_DOMAIN}",
        }

    def create_server(self, name, software, version="latest", ram=4, subdomain=""):
        try:
            servers = self.get_servers()
            slug = re.sub(r'[^a-zA-Z0-9_]', '', name.lower().replace(' ', '_')) or "server"
            server_id = f"{slug}_{int(time.time())}"

            raw_sub = str(subdomain or "").strip().lower()
            if raw_sub:
                ok_sub, clean_sub, err_en, err_tr = validate_subdomain(raw_sub)
                if not ok_sub:
                    return {"success": False, "error": msg_l(err_en, err_tr)}
            else:
                clean_sub = suggest_subdomain(name)

            avail = self.check_subdomain_availability(clean_sub)
            if not avail.get("available"):
                return {"success": False, "error": avail.get("error") or msg_l("This subdomain is already taken.", "Bu subdomain daha önce alınmış.")}

            claim_res = self._relay.claim_subdomain(clean_sub, server_id)
            if not claim_res.get("success"):
                return {"success": False, "error": claim_res.get("error") or msg_l("This subdomain is already taken.", "Bu subdomain daha önce alınmış.")}

            server_folder = os.path.join(DATA_DIR, server_id)
            os.makedirs(os.path.join(server_folder, "plugins"), exist_ok=True)
            os.makedirs(os.path.join(server_folder, "backups"), exist_ok=True)
            create_default_properties(server_folder, name)

            java_list = detect_java_paths()
            default_java = java_list[0]["path"] if java_list else "java"

            req_ver = str(version or "").strip()
            auto_latest = (req_ver == "" or req_ver.lower() == "latest")
            resolved_ver = get_latest_mc_version() if auto_latest else req_ver

            ram_val = max(1, int(ram))
            new_server = {
                "id": server_id,
                "name": name,
                "software": software,
                "version": resolved_ver,
                "auto_latest": auto_latest,
                "ram_min": min(2, ram_val),
                "ram_max": ram_val,
                "java_path": default_java,
                "flags_preset": "aikar",
                "motd": f"{name} - Furnace Hosting",
                "status": "offline",
                "subdomain": clean_sub,
                "address": f"{clean_sub}.{TUNNEL_DOMAIN}",
            }
            servers.append(new_server)

            save_json_file(SERVERS_JSON, servers)

            return {"success": True, "server": new_server}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def delete_server(self, server_id):
        try:
            proc_manager.kill(server_id)
            try:
                self._relay.delete_shares_for_server(server_id)
                self._extras.delete_server_extras(server_id)
            except Exception:
                pass
            servers = self.get_servers()
            removed = next((s for s in servers if s["id"] == server_id), None)
            old_sub = (removed or {}).get("subdomain")
            servers = [s for s in servers if s["id"] != server_id]
            save_json_file(SERVERS_JSON, servers)

            if old_sub:
                threading.Thread(target=self._relay.release_subdomain, args=(old_sub, server_id), daemon=True).start()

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

    # ==================== FURNACEMC.XYZ TÜNEL & SUBDOMAIN API ====================
    def get_server_tunnel_info(self, server_id):
        servers = load_json_file(SERVERS_JSON, default=[])
        srv = next((x for x in servers if x.get("id") == server_id), None) or {}
        srv_folder = os.path.join(DATA_DIR, server_id) if server_id else ""
        local_port = read_server_port(srv_folder, 25565)
        vc_det = detect_simple_voice_chat(srv_folder)
        vc_cfg = read_voicechat_config(srv_folder)
        sub = srv.get("subdomain") or suggest_subdomain(srv.get("name") or server_id or "server")
        t_state = tunnel_manager.get_server_tunnel_state(
            server_id,
            fallback_subdomain=sub,
            local_port=local_port,
        )
        return {
            "success": True,
            "server_id": server_id,
            "domain": TUNNEL_DOMAIN,
            "subdomain": t_state.get("subdomain") or sub,
            "address": t_state.get("address") or f"{sub}.{TUNNEL_DOMAIN}",
            "port": t_state.get("port"),
            "local_port": local_port,
            "tunnel_status": t_state.get("status", "offline"),
            "tunnel_error": t_state.get("error"),
            "active_connections": t_state.get("active_connections", 0),
            "total_connections": t_state.get("total_connections", 0),
            "voice_detected": bool(vc_det.get("detected")),
            "voice_detected_file": vc_det.get("file"),
            "voice_config": vc_cfg,
        }

    def set_server_subdomain(self, server_id, subdomain):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        ok, clean_sub, err_en, err_tr = validate_subdomain(subdomain)
        if not ok:
            return {"success": False, "error": msg_l(err_en, err_tr)}

        avail = self.check_subdomain_availability(clean_sub, exclude_server_id=server_id)
        if not avail.get("available"):
            return {"success": False, "error": avail.get("error") or msg_l("This subdomain is already taken.", "Bu subdomain daha önce alınmış.")}

        servers = load_json_file(SERVERS_JSON, default=[])
        target = None
        old_sub = ""
        for s in servers:
            if s.get("id") == server_id:
                old_sub = str(s.get("subdomain") or "").strip().lower()
                target = s
                break
        if not target:
            return {"success": False, "error": msg_l("Server not found", "Sunucu bulunamadı")}

        if clean_sub != old_sub:
            claim_res = self._relay.claim_subdomain(clean_sub, server_id)
            if not claim_res.get("success"):
                return {"success": False, "error": claim_res.get("error") or msg_l("This subdomain is already taken.", "Bu subdomain daha önce alınmış.")}

        target["subdomain"] = clean_sub
        target["address"] = f"{clean_sub}.{TUNNEL_DOMAIN}"
        save_json_file(SERVERS_JSON, servers)

        if old_sub and old_sub != clean_sub:
            threading.Thread(target=self._relay.release_subdomain, args=(old_sub, server_id), daemon=True).start()

        # If server is currently running, re-register & reconnect tunnel with new subdomain
        if proc_manager.get_status(server_id) in ("starting", "running"):
            srv_folder = os.path.join(DATA_DIR, server_id)
            local_port = read_server_port(srv_folder, 25565)
            res = tunnel_manager.start_server_tunnel(
                server_id=server_id,
                subdomain=clean_sub,
                local_port=local_port,
                log_callback=lambda m: proc_manager.add_log(server_id, m),
            )
            if not res.get("success"):
                return res
            return {
                "success": True,
                "subdomain": clean_sub,
                "address": res.get("address") or f"{clean_sub}.{TUNNEL_DOMAIN}",
                "port": res.get("port"),
            }

        return {
            "success": True,
            "subdomain": clean_sub,
            "address": f"{clean_sub}.{TUNNEL_DOMAIN}",
        }

    def get_server_stats(self, server_id):
        return proc_manager.get_stats(server_id)

    def start_server(self, server_id):
        servers = load_json_file(SERVERS_JSON, default=[])
        s = next((x for x in servers if x["id"] == server_id), None)
        if not s:
            return {"success": False, "error": msg_l("Server not found", "Sunucu bulunamadı")}
        srv_folder = os.path.join(DATA_DIR, server_id)
        os.makedirs(srv_folder, exist_ok=True)
        res = proc_manager.start_real_server(
            server_id, srv_folder,
            s.get("software", "Paper / Purpur (Önerilen)"),
            s.get("version", "1.20.4"),
            s.get("java_path", "java"),
            s.get("ram_min", 2),
            s.get("ram_max", 4),
            s.get("flags_preset", "aikar"),
            server_cfg=s,
        )
        self._relay.trigger_heartbeat_now()
        return res

    def stop_server(self, server_id):
        res = proc_manager.stop(server_id)
        self._relay.trigger_heartbeat_now()
        return res

    def restart_server(self, server_id):
        proc_manager.stop(server_id)
        self._relay.trigger_heartbeat_now()
        time.sleep(2)
        return self.start_server(server_id)

    def kill_server(self, server_id):
        res = proc_manager.kill(server_id)
        self._relay.trigger_heartbeat_now()
        return res

    def get_console_logs(self, server_id):
        return proc_manager.get_logs(server_id)

    def send_console_command(self, server_id, cmd):
        res = proc_manager.send_cmd(server_id, cmd)
        self._relay.trigger_heartbeat_now()
        return res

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

    def get_latest_mc_version(self, force=False):
        return {"success": True, "version": get_latest_mc_version(force=bool(force))}

    def get_performance_analysis(self, server_id):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        srv_folder = os.path.join(DATA_DIR, server_id)
        servers = load_json_file(SERVERS_JSON, default=[])
        srv = next((x for x in servers if x.get("id") == server_id), None) or {}
        stats = proc_manager.get_stats(server_id)
        st_now = stats.get("status", "offline")
        analysis = analyze_plugin_performance(
            server_id=server_id,
            srv_folder=srv_folder,
            logs=proc_manager.get_logs(server_id),
            cpu_pct=stats.get("cpu", 0.0),
            ram_mb=stats.get("ram_mb", 0.0),
            ram_max_gb=srv.get("ram_max", 4),
            tps=stats.get("tps", 20.0) if st_now == "running" else 20.0,
            mspt=stats.get("mspt", 14.0) if st_now == "running" else 14.0,
            server_running=(st_now == "running"),
        )
        analysis["metrics_history"] = stats.get("metrics_history", [])
        return analysis

    def query_live_tps(self, server_id):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        if proc_manager.get_status(server_id) != "running":
            return {"success": False, "error": msg_l("Server is not running", "Sunucu çalışmıyor")}
        return proc_manager.send_cmd(server_id, "tps")

    def get_performance_settings(self, server_id):
        servers = self.get_servers()
        s = next((x for x in servers if x["id"] == server_id), None)
        java_paths = detect_java_paths()
        latest_ver = get_latest_mc_version()
        ram_info = get_system_ram_info()
        ver = s.get("version", latest_ver) if s else latest_ver
        req_java = required_java_major_for_mc(ver)
        if not s:
            return {
                "ram_min": 2,
                "ram_max": 4,
                "java_path": "java",
                "flags_preset": "aikar",
                "software": "Paper",
                "version": latest_ver,
                "auto_latest": True,
                "latest_mc_version": latest_ver,
                "required_java_major": req_java,
                "total_ram_gb": ram_info["total_ram_gb"],
                "max_alloc_ram_gb": ram_info["max_alloc_ram_gb"],
                "detected_java": java_paths,
            }
        return {
            "ram_min": s.get("ram_min", 2),
            "ram_max": s.get("ram_max", 4),
            "java_path": s.get("java_path", java_paths[0]["path"] if java_paths else "java"),
            "flags_preset": s.get("flags_preset", "aikar"),
            "software": s.get("software", "Paper"),
            "version": ver,
            "auto_latest": bool(s.get("auto_latest", False)),
            "latest_mc_version": latest_ver,
            "required_java_major": req_java,
            "total_ram_gb": ram_info["total_ram_gb"],
            "max_alloc_ram_gb": ram_info["max_alloc_ram_gb"],
            "detected_java": java_paths,
        }

    def save_performance_settings(self, server_id, ram_min, ram_max, java_path, flags_preset, version=None, software=None):
        try:
            servers = self.get_servers()
            saved_version = version
            saved_software = software
            for s in servers:
                if s["id"] == server_id:
                    s["ram_min"] = int(ram_min)
                    s["ram_max"] = int(ram_max)
                    s["java_path"] = java_path
                    s["flags_preset"] = flags_preset
                    core_changed = False
                    if software and str(software).strip() and str(software).strip() != s.get("software"):
                        s["software"] = str(software).strip()
                        saved_software = s["software"]
                        core_changed = True
                    if version:
                        if str(version).strip().lower() == "latest":
                            resolved = get_latest_mc_version()
                            s["auto_latest"] = True
                            saved_version = resolved
                            if resolved != s.get("version"):
                                s["version"] = resolved
                                core_changed = True
                        else:
                            s["auto_latest"] = False
                            saved_version = str(version).strip()
                            if saved_version != s.get("version"):
                                s["version"] = saved_version
                                core_changed = True
                    if core_changed:
                        for fname in ("server.jar", "quilt-server-launch.jar"):
                            fp = os.path.join(DATA_DIR, server_id, fname)
                            if os.path.exists(fp):
                                try:
                                    os.remove(fp)
                                except Exception:
                                    pass
            save_json_file(SERVERS_JSON, servers)
            return {"success": True, "version": saved_version, "software": saved_software}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def _get_server_record(self, server_id):
        servers = load_json_file(SERVERS_JSON, default=[])
        return next((x for x in (servers if isinstance(servers, list) else []) if x.get("id") == server_id), None) or {}

    def get_server_content_info(self, server_id):
        srv = self._get_server_record(server_id)
        sw = srv.get("software") or "Paper"
        prof = get_software_profile(sw)
        srv_folder = os.path.join(DATA_DIR, server_id) if server_id else ""
        return {
            "success": True,
            "software": sw,
            "profile": prof,
            "bedrock": get_bedrock_status(srv_folder, sw) if srv_folder else {"supported": False, "installed": False},
        }

    def get_plugins(self, server_id):
        srv = self._get_server_record(server_id)
        prof = get_software_profile(srv.get("software") or "Paper")
        if prof["mode"] == "mod":
            folders = ["mods"]
        elif prof["mode"] == "hybrid":
            folders = ["mods", "plugins"]
        else:
            folders = ["plugins"]
        items = []
        for folder_name in folders:
            target_dir = os.path.join(DATA_DIR, server_id, folder_name)
            os.makedirs(target_dir, exist_ok=True)
            for fname in os.listdir(target_dir):
                if fname.endswith(".jar") or fname.endswith(".jar.disabled"):
                    full = os.path.join(target_dir, fname)
                    size_mb = round(os.path.getsize(full) / (1024 * 1024), 2)
                    items.append({
                        "filename": fname,
                        "folder": folder_name,
                        "name": fname.replace(".jar.disabled", "").replace(".jar", ""),
                        "active": fname.endswith(".jar"),
                        "size_mb": size_mb,
                        "is_mod_file": folder_name == "mods",
                    })
        items.sort(key=lambda x: (x["folder"], x["name"].lower()))
        return items

    def _locate_plugin_or_mod(self, server_id, filename, folder=None):
        safe_fn = os.path.basename(str(filename or "").strip())
        if not safe_fn:
            return None
        srv = self._get_server_record(server_id)
        prof = get_software_profile(srv.get("software") or "Paper")
        search_dirs = [folder] if folder in ("mods", "plugins") else (["mods", "plugins"] if prof["mode"] in ("mod", "hybrid") else ["plugins", "mods"])
        for d in search_dirs:
            cand = os.path.join(DATA_DIR, server_id, d, safe_fn)
            if os.path.exists(cand):
                return cand
        return None

    def toggle_plugin(self, server_id, filename, folder=None):
        old_path = self._locate_plugin_or_mod(server_id, filename, folder=folder)
        if not old_path:
            return {"success": False, "error": msg_l("File not found", "Dosya bulunamadı")}
        new_path = old_path + ".disabled" if old_path.endswith(".jar") else old_path.replace(".disabled", "")
        os.rename(old_path, new_path)
        return {"success": True}

    def delete_plugin(self, server_id, filename, folder=None):
        target = self._locate_plugin_or_mod(server_id, filename, folder=folder)
        if target and os.path.exists(target):
            os.remove(target)
            return {"success": True}
        return {"success": False, "error": msg_l("File not found", "Dosya bulunamadı")}

    def search_plugins_store(self, query="", platform="all", server_id=None, content_mode=None):
        query = (query or "").strip()
        results = []
        srv = self._get_server_record(server_id) if server_id else {}
        prof = get_software_profile(srv.get("software") or "Paper")
        eff_mode = str(content_mode or "").strip().lower()
        if eff_mode not in ("mod", "plugin"):
            eff_mode = "mod" if prof["mode"] in ("mod", "hybrid") else "plugin"

        if eff_mode == "mod":
            mod_loaders = [l for l in prof["loaders"] if l in ("fabric", "forge", "neoforge", "quilt")] or ["fabric", "forge"]
            loader_facets = [f"categories:{l}" for l in mod_loaders]
            facet_str = json.dumps([["project_type:mod"], loader_facets])
            cf_class = 6
            cf_loader = prof.get("cf_loader")
        else:
            plug_loaders = [l for l in prof["loaders"] if l in ("paper", "purpur", "spigot", "bukkit", "folia", "velocity", "waterfall", "bungeecord")] or ["paper", "spigot", "purpur", "bukkit", "folia"]
            loader_facets = [f"categories:{l}" for l in plug_loaders] + ["project_type:plugin"]
            facet_str = json.dumps([loader_facets])
            cf_class = 5
            cf_loader = None

        if platform in ["all", "modrinth"]:
            try:
                if query:
                    mr_url = f"https://api.modrinth.com/v2/search?query={urllib.parse.quote(query)}&facets={urllib.parse.quote(facet_str)}&limit=16"
                else:
                    mr_url = f"https://api.modrinth.com/v2/search?facets={urllib.parse.quote(facet_str)}&index=downloads&limit=14"
                req = urllib.request.Request(mr_url, headers={"User-Agent": f"FurnaceHosting/{APP_VERSION}"})
                with open_url(req, timeout=7) as r:
                    hits = json.loads(r.read()).get("hits", [])
                    for h in hits:
                        p_name = h.get("title") or h.get("name") or "Item"
                        results.append({
                            "platform": "modrinth",
                            "content_mode": eff_mode,
                            "id": h["project_id"],
                            "slug": h.get("slug", ""),
                            "name": p_name,
                            "title": p_name,
                            "description": h.get("description", ""),
                            "icon_url": h.get("icon_url", ""),
                            "downloads": h.get("downloads", 0),
                            "author": h.get("author", ""),
                        })
            except Exception:
                pass

        if platform in ["all", "curseforge"]:
            try:
                extra = f"&modLoaderType={cf_loader}" if cf_loader else ""
                if query:
                    cf_url = f"https://api.curse.tools/v1/cf/mods/search?gameId=432&classId={cf_class}{extra}&searchFilter={urllib.parse.quote(query)}&pageSize=15"
                else:
                    cf_url = f"https://api.curse.tools/v1/cf/mods/search?gameId=432&classId={cf_class}{extra}&sortField=2&sortOrder=desc&pageSize=12"
                req = urllib.request.Request(cf_url, headers={"User-Agent": f"FurnaceHosting/{APP_VERSION}"})
                with open_url(req, timeout=7) as r:
                    data = json.loads(r.read()).get("data", [])
                    for d in data:
                        logo_url = (d.get("logo") or {}).get("url", "")
                        authors = d.get("authors") or []
                        author_name = authors[0].get("name", "") if authors else ""
                        p_name = d.get("name") or "Item"
                        results.append({
                            "platform": "curseforge",
                            "content_mode": eff_mode,
                            "id": str(d["id"]),
                            "slug": d.get("slug", ""),
                            "name": p_name,
                            "title": p_name,
                            "description": d.get("summary", ""),
                            "icon_url": logo_url,
                            "downloads": d.get("downloadCount", 0),
                            "author": author_name,
                        })
            except Exception:
                pass

        results.sort(key=lambda x: x.get("downloads", 0), reverse=True)
        return {"success": True, "content_mode": eff_mode, "software": prof["id"], "results": results}

    def _resolve_modrinth_version(self, plugin_id, server_version="1.20.4", target_loaders=None):
        loaders = list(target_loaders or ["paper", "purpur", "spigot", "bukkit", "folia"])
        loader_label = "/".join(loaders[:2]).title()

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

        try:
            params = urllib.parse.urlencode({"loaders": json.dumps(loaders), "game_versions": json.dumps([server_version])})
            url = f"https://api.modrinth.com/v2/project/{plugin_id}/version?{params}"
            req = urllib.request.Request(url, headers={"User-Agent": f"FurnaceHosting/{APP_VERSION}"})
            with open_url(req, timeout=7) as r:
                vers = json.loads(r.read())
                if vers:
                    dl_url, fn = pick_file(vers[0])
                    if dl_url:
                        return dl_url, fn, msg_l(f"Compatible with Minecraft {server_version} ({loader_label})", f"Minecraft {server_version} ({loader_label}) uyumlu")
        except Exception:
            pass

        try:
            params = urllib.parse.urlencode({"loaders": json.dumps(loaders)})
            url = f"https://api.modrinth.com/v2/project/{plugin_id}/version?{params}"
            req = urllib.request.Request(url, headers={"User-Agent": f"FurnaceHosting/{APP_VERSION}"})
            with open_url(req, timeout=7) as r:
                vers = json.loads(r.read())
                if vers:
                    parts = server_version.split(".")
                    minor_prefix = ".".join(parts[:2]) if len(parts) >= 2 else server_version
                    for v in vers:
                        gvs = v.get("game_versions", [])
                        if server_version in gvs or any(g.startswith(minor_prefix) for g in gvs):
                            dl_url, fn = pick_file(v)
                            if dl_url:
                                return dl_url, fn, msg_l(f"Compatible with Minecraft {minor_prefix}.x ({loader_label})", f"Minecraft {minor_prefix}.x ({loader_label}) uyumlu")
                    dl_url, fn = pick_file(vers[0])
                    if dl_url:
                        return dl_url, fn, msg_l(f"Latest {loader_label} release", f"En güncel {loader_label} sürümü")
        except Exception:
            pass

        try:
            url = f"https://api.modrinth.com/v2/project/{plugin_id}/version"
            req = urllib.request.Request(url, headers={"User-Agent": f"FurnaceHosting/{APP_VERSION}"})
            with open_url(req, timeout=7) as r:
                vers = json.loads(r.read())
                for v in vers:
                    v_loaders = [l.lower() for l in v.get("loaders", [])]
                    if any(bl in v_loaders for bl in loaders):
                        dl_url, fn = pick_file(v)
                        if dl_url:
                            return dl_url, fn, msg_l(f"{loader_label} release", f"{loader_label} sürümü")
                return None, None, msg_l(
                    f"No {loader_label}-compatible release was found for this project.",
                    f"Bu proje için {loader_label} uyumlu bir sürüm bulunamadı.",
                )
        except Exception as e:
            return None, None, str(e)

        return None, None, msg_l("No compatible file found.", "Uyumlu dosya bulunamadı.")

    def _resolve_curseforge_version(self, plugin_id, plugin_name="plugin", server_version="1.20.4", target_loaders=None):
        url = f"https://api.curse.tools/v1/cf/mods/{plugin_id}/files"
        req = urllib.request.Request(url, headers={"User-Agent": f"FurnaceHosting/{APP_VERSION}"})
        with open_url(req, timeout=8) as r:
            data = json.loads(r.read()).get("data", [])
            if not data:
                return None, None, msg_l("CurseForge file not found", "CurseForge dosyası bulunamadı")

        jars = [f for f in data if f.get("fileName", "").lower().endswith(".jar") and not any(x in f.get("fileName", "").lower() for x in ["-sources.jar", "-dev.jar", "-javadoc.jar"])]
        if not jars:
            jars = data

        if target_loaders:
            want_low = {l.lower() for l in target_loaders}
            loader_jars = [f for f in jars if any(str(gv).lower() in want_low for gv in f.get("gameVersions", []))]
            if loader_jars:
                jars = loader_jars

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

    def install_plugin_from_store(self, server_id, platform, plugin_id, plugin_name="plugin", content_mode=None):
        srv = self._get_server_record(server_id)
        prof = get_software_profile(srv.get("software") or "Paper")
        eff_mode = str(content_mode or "").strip().lower()
        if eff_mode not in ("mod", "plugin"):
            eff_mode = "mod" if prof["mode"] in ("mod", "hybrid") else "plugin"

        target_subdir = "mods" if eff_mode == "mod" else "plugins"
        target_dir = os.path.join(DATA_DIR, server_id, target_subdir)
        os.makedirs(target_dir, exist_ok=True)

        if eff_mode == "mod":
            target_loaders = [l for l in prof["loaders"] if l in ("fabric", "forge", "neoforge", "quilt")] or ["fabric", "forge"]
        else:
            target_loaders = [l for l in prof["loaders"] if l in ("paper", "purpur", "spigot", "bukkit", "folia", "velocity", "waterfall", "bungeecord")] or ["paper", "purpur", "spigot", "bukkit", "folia"]

        server_version = str(srv.get("version") or "1.20.4").strip()
        if not server_version or server_version.lower() == "latest":
            server_version = get_latest_mc_version()

        download_url = None
        filename = None
        compat_note = ""

        try:
            if platform == "modrinth":
                download_url, filename, compat_note = self._resolve_modrinth_version(plugin_id, server_version, target_loaders=target_loaders)
                if not download_url:
                    return {"success": False, "error": compat_note or msg_l("No compatible release found on Modrinth", "Modrinth üzerinde uyumlu sürüm bulunamadı")}
            elif platform == "curseforge":
                download_url, filename, compat_note = self._resolve_curseforge_version(plugin_id, plugin_name, server_version, target_loaders=target_loaders)
                if not download_url:
                    return {"success": False, "error": compat_note or msg_l("No compatible release found on CurseForge", "CurseForge üzerinde uyumlu sürüm bulunamadı")}

            if not download_url:
                return {"success": False, "error": msg_l("Could not resolve download link", "İndirme bağlantısı çözülemedi")}

            if not filename.endswith(".jar"):
                filename += ".jar"

            target_path = os.path.join(target_dir, os.path.basename(filename))
            req = urllib.request.Request(download_url, headers={"User-Agent": f"FurnaceHosting/{APP_VERSION}"})
            with open_url(req, timeout=60) as resp, open(target_path, "wb") as out_file:
                shutil.copyfileobj(resp, out_file)

            msg = msg_l(
                f"'{filename}' ({compat_note}) was installed into {target_subdir}/!",
                f"'{filename}' ({compat_note}) başarıyla {target_subdir}/ klasörüne kuruldu!",
            )
            return {"success": True, "filename": filename, "folder": target_subdir, "message": msg}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def install_curated_plugin(self, server_id, plugin_name, content_mode=None):
        res = self.search_plugins_store(plugin_name, platform="all", server_id=server_id, content_mode=content_mode)
        if res.get("success") and res.get("results"):
            top = res["results"][0]
            return self.install_plugin_from_store(server_id, top["platform"], top["id"], plugin_name, content_mode=res.get("content_mode"))
        return {"success": False, "error": msg_l("Item not found", "Bulunamadı")}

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
        elif sys.platform == "darwin":
            try:
                subprocess.Popen(["open", srv_folder])
            except Exception:
                pass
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
        srv = self._get_server_record(server_id)
        prof = get_software_profile(srv.get("software") or "Paper")
        subdir = "mods" if prof["mode"] == "mod" else "plugins"
        plugins_dir = os.path.join(DATA_DIR, server_id, subdir)
        os.makedirs(plugins_dir, exist_ok=True)
        if os.name == 'nt':
            os.startfile(plugins_dir)
        elif sys.platform == "darwin":
            try:
                subprocess.Popen(["open", plugins_dir])
            except Exception:
                pass
        elif sys.platform == "linux":
            try:
                _open_external_linux(plugins_dir)
            except Exception:
                pass
        return {"success": True, "path": plugins_dir}

    def create_backup(self, server_id):
        try:
            return _create_server_backup_file(server_id, prefix="backup")
        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_backups(self, server_id):
        backups_dir = os.path.join(DATA_DIR, server_id, "backups")
        os.makedirs(backups_dir, exist_ok=True)
        items = []
        for fname in os.listdir(backups_dir):
            if fname.endswith(".zip"):
                fp = os.path.join(backups_dir, fname)
                size_mb = round(os.path.getsize(fp) / (1024 * 1024), 2)
                raw_mtime = os.path.getmtime(fp)
                mtime = datetime.fromtimestamp(raw_mtime).strftime("%d.%m.%Y %H:%M")
                items.append({
                    "name": fname,
                    "size_mb": size_mb,
                    "date": mtime,
                    "_mtime": raw_mtime,
                    "is_auto": fname.startswith("auto_backup_"),
                })
        items.sort(key=lambda x: x["_mtime"], reverse=True)
        for it in items:
            it.pop("_mtime", None)
        return items

    def delete_backup(self, server_id, backup_name):
        fp = os.path.join(DATA_DIR, server_id, "backups", backup_name)
        if os.path.exists(fp):
            os.remove(fp)
            return {"success": True}
        return {"success": False, "error": msg_l("Backup not found", "Yedek bulunamadı")}

    def restore_backup(self, server_id, backup_name):
        if not server_id or not backup_name:
            return {"success": False, "error": msg_l("Invalid server or backup", "Geçersiz sunucu veya yedek")}
        srv_folder = os.path.join(DATA_DIR, server_id)
        zip_path = os.path.join(srv_folder, "backups", os.path.basename(backup_name))
        if not os.path.isfile(zip_path):
            return {"success": False, "error": msg_l("Backup file not found", "Yedek dosyası bulunamadı")}

        # Stop server safely before restoring
        proc = proc_manager.processes.get(server_id)
        if proc and proc.poll() is None:
            proc_manager.stop(server_id)
            for _ in range(12):
                if proc.poll() is not None:
                    break
                time.sleep(0.5)
            if proc.poll() is None:
                proc_manager.kill(server_id)
                time.sleep(0.5)

        res = safe_restore_backup(zip_path, srv_folder)
        if res.get("success"):
            proc_manager.add_log(
                server_id,
                msg_l(
                    f"[Furnace Hosting] ♻️ Backup restored: {backup_name} ({res.get('files_restored', 0)} files)",
                    f"[Furnace Hosting] ♻️ Yedek geri yüklendi: {backup_name} ({res.get('files_restored', 0)} dosya)",
                ),
            )
        return res

    def get_backup_settings(self, server_id):
        servers = load_json_file(SERVERS_JSON, default=[])
        srv = next((x for x in servers if x.get("id") == server_id), None) or {}
        return {
            "success": True,
            "enabled": bool(srv.get("auto_backup_enabled", False)),
            "interval_min": int(srv.get("auto_backup_interval_min", 60) or 60),
            "on_stop": bool(srv.get("auto_backup_on_stop", False)),
            "keep_count": int(srv.get("auto_backup_keep", 5) or 5),
        }

    def save_backup_settings(self, server_id, enabled, interval_min, on_stop, keep_count):
        servers = load_json_file(SERVERS_JSON, default=[])
        found = False
        iv = max(10, min(1440, int(interval_min or 60)))
        kc = max(1, min(50, int(keep_count or 5)))
        for s in servers:
            if s.get("id") == server_id:
                s["auto_backup_enabled"] = bool(enabled)
                s["auto_backup_interval_min"] = iv
                s["auto_backup_on_stop"] = bool(on_stop)
                s["auto_backup_keep"] = kc
                found = True
                break
        if not found:
            return {"success": False, "error": msg_l("Server not found", "Sunucu bulunamadı")}
        save_json_file(SERVERS_JSON, servers)
        if bool(enabled):
            proc_manager._auto_backup_last[server_id] = time.time()
        return {"success": True, "enabled": bool(enabled), "interval_min": iv, "on_stop": bool(on_stop), "keep_count": kc}

    # ==================== AUTOMATIC JAVA DOWNLOADER API ====================
    def get_java_runtimes_status(self, force_refresh=False):
        all_javas = detect_java_paths(force_refresh=bool(force_refresh))
        installed = {}
        for major in ADOPTIUM_SUPPORTED_MAJORS:
            portable_path = java_manager.get_portable_java(major)
            system_match = next(
                (j["path"] for j in all_javas if j.get("is_64bit", False) and (j.get("major") or get_java_major_version(j["path"])) == major),
                None,
            )
            installed[str(major)] = {
                "installed": bool(portable_path or system_match),
                "portable": bool(portable_path),
                "path": portable_path or system_match,
            }
        return {
            "success": True,
            "supported_majors": list(ADOPTIUM_SUPPORTED_MAJORS),
            "runtimes": installed,
            "download": java_manager.get_download_status(),
            "detected_java": all_javas,
        }

    def download_java_runtime(self, major, server_id=None):
        try:
            major_int = int(major)
        except Exception:
            return {"success": False, "error": msg_l("Invalid Java version", "Geçersiz Java sürümü")}
        if major_int not in ADOPTIUM_SUPPORTED_MAJORS:
            sup = ", ".join(str(x) for x in ADOPTIUM_SUPPORTED_MAJORS)
            return {"success": False, "error": msg_l(f"Supported Java versions: {sup}", f"Desteklenen Java sürümleri: {sup}")}
        cur = java_manager.get_download_status()
        if cur.get("active"):
            return {"success": False, "error": msg_l("A Java download is already running.", "Zaten bir Java indirmesi devam ediyor.")}

        def _worker():
            log_fn = (lambda m: proc_manager.add_log(server_id, m)) if server_id else None
            res = java_manager.download_java(major_int, log_cb=log_fn, server_id=server_id)
            if res.get("success") and res.get("path"):
                detect_java_paths(force_refresh=True)
                if server_id:
                    _update_server_java_in_json(server_id, res["path"])

        threading.Thread(target=_worker, daemon=True).start()
        return {"success": True, "started": True, "major": major_int}

    def get_java_download_status(self):
        return java_manager.get_download_status()

    # ==================== CRASH DOCTOR API ====================
    def analyze_crash(self, server_id):
        if not server_id:
            return {"found": False, "code": "no_server"}
        srv_folder = os.path.join(DATA_DIR, server_id)
        servers = load_json_file(SERVERS_JSON, default=[])
        srv = next((x for x in servers if x.get("id") == server_id), None) or {}
        logs = proc_manager.get_logs(server_id)
        if not logs:
            latest_log = os.path.join(srv_folder, "logs", "latest.log")
            if os.path.isfile(latest_log):
                try:
                    with open(latest_log, "r", encoding="utf-8", errors="replace") as f:
                        logs = f.read().splitlines()[-300:]
                except Exception:
                    logs = []
        report = analyze_server_crash(server_id, srv_folder, logs, server_cfg=srv)
        if report.get("found"):
            proc_manager.last_crash[server_id] = report
        return report

    def apply_crash_fix(self, server_id, fix_type, fix_value=""):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        srv_folder = os.path.join(DATA_DIR, server_id)
        ftype = str(fix_type or "").strip()

        if ftype == "install_java":
            major = int(fix_value or 21)
            res = self.download_java_runtime(major, server_id=server_id)
            if res.get("success"):
                proc_manager.last_crash.pop(server_id, None)
            return res

        if ftype == "disable_plugin":
            jar_name = os.path.basename(str(fix_value or "").strip())
            if not jar_name:
                return {"success": False, "error": msg_l("Plugin filename missing", "Eklenti dosya adı eksik")}
            plugins_dir = os.path.join(srv_folder, "plugins")
            target = os.path.join(plugins_dir, jar_name)
            if not os.path.isfile(target):
                return {"success": False, "error": msg_l("Plugin file not found", "Eklenti dosyası bulunamadı")}
            if jar_name.endswith(".jar"):
                os.rename(target, target + ".disabled")
            proc_manager.last_crash.pop(server_id, None)
            return {
                "success": True,
                "message": msg_l(
                    f"Plugin '{jar_name}' has been disabled. You can now start your server.",
                    f"'{jar_name}' eklentisi devre dışı bırakıldı. Artık sunucuyu başlatabilirsiniz.",
                ),
            }

        if ftype == "free_port":
            port = read_server_port(srv_folder, 25565)
            free_port_if_in_use(port)
            proc_manager.last_crash.pop(server_id, None)
            return self.start_server(server_id)

        if ftype == "redownload_jar":
            if proc_manager.get_status(server_id) in ("running", "starting"):
                proc_manager.kill(server_id)
                time.sleep(0.5)
            jar_path = os.path.join(srv_folder, "server.jar")
            if os.path.isfile(jar_path):
                try:
                    os.remove(jar_path)
                except Exception as e:
                    return {"success": False, "error": str(e)}
            proc_manager.last_crash.pop(server_id, None)
            return self.start_server(server_id)

        return {"success": False, "error": msg_l("Unsupported fix action", "Desteklenmeyen onarım işlemi")}

    # ==================== SANDBOXED FILE MANAGER API ====================
    def fm_list(self, server_id, rel_path=""):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        return FileManagerHelper.list_dir(os.path.join(DATA_DIR, server_id), rel_path)

    def fm_read(self, server_id, rel_path):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        return FileManagerHelper.read_file(os.path.join(DATA_DIR, server_id), rel_path)

    def fm_write(self, server_id, rel_path, content):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        return FileManagerHelper.write_file(os.path.join(DATA_DIR, server_id), rel_path, content)

    def fm_create(self, server_id, parent_rel, name, is_dir=False):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        return FileManagerHelper.create_item(os.path.join(DATA_DIR, server_id), parent_rel, name, is_dir=bool(is_dir))

    def fm_delete(self, server_id, rel_path):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        return FileManagerHelper.delete_item(os.path.join(DATA_DIR, server_id), rel_path)

    # ==================== SERVER ICON (server-icon.png) API ====================
    def get_server_icon(self, server_id):
        if not server_id:
            return {"success": True, "data_url": None}
        srv_folder = os.path.join(DATA_DIR, server_id)
        return {"success": True, "data_url": get_server_icon_dataurl(srv_folder)}

    def save_server_icon(self, server_id, data_url):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        srv_folder = os.path.join(DATA_DIR, server_id)
        return save_server_icon_dataurl(srv_folder, data_url)

    def delete_server_icon(self, server_id):
        if not server_id:
            return {"success": False, "error": msg_l("No server selected", "Sunucu seçilmedi")}
        srv_folder = os.path.join(DATA_DIR, server_id)
        return delete_server_icon(srv_folder)

    def get_ports_info(self, server_id=None, force=False):
        info = self.get_server_tunnel_info(server_id) if server_id else {
            "success": True,
            "domain": TUNNEL_DOMAIN,
            "subdomain": "",
            "address": "",
            "port": None,
            "local_port": 25565,
            "tunnel_status": "offline",
            "tunnel_error": None,
            "active_connections": 0,
            "voice_detected": False,
            "voice_detected_file": None,
            "voice_config": {},
        }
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
            servers = load_json_file(SERVERS_JSON, default=[])
            srv = next((x for x in servers if x.get("id") == server_id), None) or {}
            srv_folder = os.path.join(DATA_DIR, server_id)
            return write_voicechat_config(
                srv_folder,
                voice_host=voice_host,
                port=int(port),
                software=srv.get("software", ""),
            )
        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_software_catalog(self):
        return {"success": True, "softwares": SERVER_SOFTWARE_CATALOG, "templates": list(SERVER_TEMPLATES.values())}

    def get_bedrock_info(self, server_id):
        srv = self._get_server_record(server_id)
        srv_folder = os.path.join(DATA_DIR, server_id)
        st = get_bedrock_status(srv_folder, srv.get("software") or "Paper")
        st["success"] = True
        return st

    def install_bedrock(self, server_id):
        srv = self._get_server_record(server_id)
        srv_folder = os.path.join(DATA_DIR, server_id)
        return install_bedrock_geyser(srv_folder, srv.get("software") or "Paper", open_url, msg_l_fn=msg_l)

    def remove_bedrock(self, server_id):
        srv = self._get_server_record(server_id)
        srv_folder = os.path.join(DATA_DIR, server_id)
        return remove_bedrock_geyser(srv_folder, srv.get("software") or "Paper")

    def apply_server_template(self, server_id, template_id):
        tpl = SERVER_TEMPLATES.get(str(template_id or "").strip())
        if not tpl:
            return {"success": False, "error": msg_l("Template not found", "Şablon bulunamadı")}
        installed = []
        failed = []
        for item_name in tpl.get("items") or []:
            res = self.install_curated_plugin(server_id, item_name, content_mode=tpl.get("mode"))
            if res.get("success"):
                installed.append(res.get("filename") or item_name)
            else:
                failed.append(item_name)
        return {
            "success": True,
            "installed": installed,
            "failed": failed,
            "message": msg_l(
                f"Template applied! Installed {len(installed)} items.",
                f"Şablon uygulandı! {len(installed)} öğe kuruldu.",
            ),
        }

    def search_modpacks(self, query=""):
        return search_modrinth_modpacks(query, open_url)

    def install_modpack(self, server_id, project_id):
        srv_folder = os.path.join(DATA_DIR, server_id)
        res = install_modrinth_modpack(
            srv_folder,
            project_id,
            open_url,
            log_cb=lambda m: proc_manager.add_log(server_id, m),
            msg_l_fn=msg_l,
        )
        if res.get("success"):
            servers = load_json_file(SERVERS_JSON, default=[])
            changed = False
            for s in (servers if isinstance(servers, list) else []):
                if s.get("id") == server_id:
                    if res.get("detected_software"):
                        s["software"] = res["detected_software"]
                        changed = True
                    if res.get("detected_mc"):
                        s["version"] = res["detected_mc"]
                        s["auto_latest"] = False
                        changed = True
                    break
            if changed:
                save_json_file(SERVERS_JSON, servers)
                for fn in ("server.jar", "quilt-server-launch.jar"):
                    fp = os.path.join(srv_folder, fn)
                    if os.path.exists(fp):
                        try:
                            os.remove(fp)
                        except Exception:
                            pass
        return res

    def get_server_automation(self, server_id):
        cfg = self._extras.get_server_extras(server_id)
        srv = self._get_server_record(server_id)
        sub = srv.get("subdomain") or suggest_subdomain(srv.get("name") or server_id)
        cfg["public_status_url"] = f"https://furnacehosting.com/status.html?s={sub}"
        cfg["subdomain"] = sub
        cfg["success"] = True
        return cfg

    def save_discord_settings(self, server_id, enabled, webhook_url, events):
        return self._extras.save_discord_config(server_id, enabled, webhook_url, events)

    def test_discord_webhook(self, webhook_url, server_name="Furnace Hosting"):
        return send_discord_webhook(
            webhook_url,
            f"🔥 {server_name} — Test Notification",
            msg_l(
                "Discord Webhook integration is active and working properly!",
                "Discord Webhook entegrasyonu aktif ve sorunsuz çalışıyor!",
            ),
            color=0xFF6B00,
            open_url_fn=open_url,
        )

    def save_idle_shutdown(self, server_id, enabled, minutes):
        return self._extras.save_idle_shutdown(server_id, enabled, minutes)

    def add_scheduled_task(self, server_id, name, action, schedule_type="interval", interval_minutes=60, daily_time="04:00", command=""):
        return self._extras.add_scheduled_task(server_id, name, action, schedule_type, interval_minutes, daily_time, command)

    def toggle_scheduled_task(self, server_id, task_id):
        return self._extras.toggle_scheduled_task(server_id, task_id)

    def delete_scheduled_task(self, server_id, task_id):
        return self._extras.delete_scheduled_task(server_id, task_id)

    def set_public_status_enabled(self, server_id, enabled):
        res = self._extras.set_public_status_enabled(server_id, enabled)
        srv = self._get_server_record(server_id)
        sub = srv.get("subdomain") or ""
        if sub:
            if enabled:
                self._relay.trigger_heartbeat_now()
            else:
                threading.Thread(target=self._relay.clear_public_status, args=(sub,), daemon=True).start()
        res["public_status_url"] = f"https://furnacehosting.com/status.html?s={sub}"
        return res

    def get_share_audit_log(self, server_id):
        return {"success": True, "entries": self._relay.get_audit_log(server_id)}

    def clear_share_audit_log(self, server_id):
        self._relay.clear_audit_log(server_id)
        return {"success": True}

    def get_system_preferences(self):
        return {
            "success": True,
            "version": APP_VERSION,
            "minimize_to_tray": bool(APP_SETTINGS.get("minimize_to_tray", False)),
            "autostart": get_autostart_enabled(),
            "supports_tray": os.name == "nt",
            "is_msix": is_msix_package(),
        }

    def save_system_preferences(self, minimize_to_tray=None, autostart=None):
        if minimize_to_tray is not None:
            save_app_settings_to_disk(minimize_to_tray=bool(minimize_to_tray))
        if autostart is not None:
            set_autostart_enabled(bool(autostart))
        return self.get_system_preferences()

    def check_for_updates(self):
        return check_github_update(open_url)

    def minimize_to_tray_now(self):
        if os.name == "nt" and self._window_ref is not None:
            try:
                self._window_ref.hide()
                return {"success": True}
            except Exception as e:
                return {"success": False, "error": str(e)}
        return {"success": False, "error": "Tray mode is only available on Windows"}

    def quit_app_completely(self):
        self._force_quit = True
        if self._window_ref is not None:
            try:
                self._window_ref.destroy()
            except Exception:
                pass
        return {"success": True}

def main():
    if sys.platform == "linux":
        _install_linux_runtime_hooks()
    webview_data_dir = None
    if os.name == "nt":
        webview_data_dir = os.path.join(LOCAL_APPDATA_SETTINGS_DIR, "WebView2")
        os.makedirs(webview_data_dir, exist_ok=True)
        os.environ["WEBVIEW2_USER_DATA_FOLDER"] = webview_data_dir
    settings = load_app_settings()
    ensure_data_dirs()
    start_auto_backup_scheduler()
    html_path = get_resource_path("index.html")
    init_lang = settings.get("lang", "en")
    init_theme = settings.get("theme", "black")

    api = Api()
    api._relay.start()
    api._extras.start()
    threading.Thread(target=api.sync_existing_subdomains, daemon=True).start()
    atexit.register(api._relay.stop)
    atexit.register(api._extras.stop)
    window = webview.create_window(
        title="Furnace Hosting",
        url=html_path,
        width=1240,
        height=780,
        min_size=(1020, 660),
        background_color="#0d1117",
        js_api=api
    )
    api._window_ref = window

    def _tray_show():
        try:
            window.show()
        except Exception:
            pass

    def _tray_exit():
        api._force_quit = True
        try:
            window.destroy()
        except Exception:
            os._exit(0)

    if os.name == "nt":
        ico_tray = get_resource_path("icon.ico")
        if not os.path.exists(ico_tray):
            ico_tray = os.path.join(get_base_dir(), "icon.ico")
        api._tray = WindowsTrayIcon(ico_tray, "Furnace Hosting", _tray_show, _tray_exit)
        api._tray.start()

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

    def _notify_frontend_tunnel(event_name, payload):
        def _dispatch():
            try:
                js_payload = json.dumps(payload, ensure_ascii=False)
                window.evaluate_js(f"window.onTunnelStateChange && window.onTunnelStateChange({js_payload});")
            except Exception:
                pass
        threading.Thread(target=_dispatch, daemon=True).start()

    tunnel_manager.on_state_change = _notify_frontend_tunnel

    def on_loaded():
        if sys.platform == "linux":
            try:
                window.evaluate_js(_LINUX_WEBVIEW_BRIDGE_JS)
            except Exception:
                pass
        threading.Thread(target=set_win32_window_icon, daemon=True).start()

    window.events.loaded += on_loaded

    def on_closing():
        if os.name == "nt" and APP_SETTINGS.get("minimize_to_tray") and not api._force_quit:
            try:
                window.hide()
                return False
            except Exception:
                pass
        try:
            if api._tray:
                api._tray.stop()
        except Exception:
            pass
        try:
            api._extras.stop()
        except Exception:
            pass
        try:
            api._relay.stop()
        except Exception:
            pass
        tunnel_manager.stop_all()
        for sid in list(proc_manager.processes.keys()):
            srv_folder = os.path.join(DATA_DIR, sid)
            lport = read_server_port(srv_folder, 25565)
            proc_manager.kill(sid)
            free_port_if_in_use(lport)
        free_port_if_in_use(25565)

    window.events.closing += on_closing

    if os.name == "nt" and webview_data_dir:
        webview.start(storage_path=webview_data_dir)
    else:
        webview.start()

if __name__ == "__main__":
    main()
