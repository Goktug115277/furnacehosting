import base64
import os
import re
import shutil
import struct
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import zipfile
from datetime import datetime


ADOPTIUM_SUPPORTED_MAJORS = (8, 11, 17, 21, 25)

EDITABLE_EXTENSIONS = {
    ".yml", ".yaml", ".properties", ".json", ".txt", ".log",
    ".toml", ".cfg", ".conf", ".ini", ".sk", ".mcmeta",
    ".sh", ".bat", ".cmd", ".md", ".xml", ".csv", ".lang",
}


def _parse_mc_version_tuple(version):
    ver_str = str(version or "").strip()
    nums = [int(x) for x in re.findall(r"\d+", ver_str)[:3]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def required_java_major_for_mc(version):
    """Return the ideal Java major version for any Minecraft release (1.7 - 26.x)."""
    major, minor, patch = _parse_mc_version_tuple(version)
    if major >= 26:
        return 25
    if major == 1:
        if minor >= 21 or (minor == 20 and patch >= 5):
            return 21
        if minor >= 17:
            return 17
        return 8
    return 21


def is_java_compatible_with_mc(version, java_major):
    """Return True if java_major can safely run the specified Minecraft version."""
    jm = int(java_major or 0)
    if jm <= 0:
        return False
    major, minor, patch = _parse_mc_version_tuple(version)
    if major >= 26:
        return jm >= 25
    if major == 1:
        if minor >= 21 or (minor == 20 and patch >= 5):
            return jm >= 21
        if minor >= 18:
            return jm in (17, 21)
        if minor == 17:
            return jm == 17
        if minor == 16 and patch >= 5:
            return jm in (8, 11)
        # 1.7 - 1.16.4 (e.g. 1.8.9, 1.9, 1.12.2) require Java 8
        return jm == 8
    return jm >= 21


def _format_size(num_bytes):
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.2f} MB"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"


# ==================== 1. AUTOMATIC JAVA DOWNLOADER (ADOPTIUM TEMURIN) ====================
class JavaRuntimeManager:
    def __init__(self, settings_dir, data_dir, open_url_fn, msg_l_fn=None):
        self.settings_dir = settings_dir
        self.data_dir = data_dir
        self.open_url = open_url_fn
        self.msg_l = msg_l_fn or (lambda en, tr: en)
        self.runtimes_root = os.path.join(self.settings_dir, "java_runtimes")
        self.alt_runtimes_root = os.path.join(self.data_dir, "_java_runtimes")
        self._lock = threading.Lock()
        self.download_state = {
            "active": False,
            "major": None,
            "stage": "idle",  # idle | downloading | extracting | done | error
            "percent": 0,
            "mb_done": 0.0,
            "mb_total": 0.0,
            "path": None,
            "error": None,
            "server_id": None,
        }

    def _java_exe_name(self):
        return "java.exe" if os.name == "nt" else "java"

    def _find_java_binary_in_dir(self, base_dir):
        if not base_dir or not os.path.isdir(base_dir):
            return None
        exe_name = self._java_exe_name()
        direct = os.path.join(base_dir, "bin", exe_name)
        if os.path.isfile(direct):
            return direct
        for root, _dirs, files in os.walk(base_dir):
            if exe_name in files and os.path.basename(root).lower() == "bin":
                return os.path.join(root, exe_name)
        return None

    def get_portable_java(self, major):
        major_int = int(major)
        for root_dir in (self.runtimes_root, self.alt_runtimes_root):
            candidate_dir = os.path.join(root_dir, f"java-{major_int}")
            exe = self._find_java_binary_in_dir(candidate_dir)
            if exe and os.path.isfile(exe):
                return exe
        return None

    def find_portable_javas(self):
        found = []
        seen_paths = set()
        for root_dir in (self.runtimes_root, self.alt_runtimes_root):
            if not os.path.isdir(root_dir):
                continue
            try:
                entries = sorted(os.listdir(root_dir))
            except Exception:
                continue
            for entry in entries:
                m = re.match(r"^java-(\d+)$", entry)
                if not m:
                    continue
                major = int(m.group(1))
                exe = self._find_java_binary_in_dir(os.path.join(root_dir, entry))
                if exe and exe not in seen_paths:
                    seen_paths.add(exe)
                    found.append({
                        "major": major,
                        "path": exe,
                        "name": f"Temurin Java {major} (Portable) ({exe})",
                    })
        return found

    def get_adoptium_url(self, major):
        import platform
        if os.name == "nt":
            os_name = "windows"
        elif sys.platform == "darwin":
            os_name = "mac"
        else:
            os_name = "linux"
        mach = platform.machine().lower()
        arch = "aarch64" if mach in ("arm64", "aarch64") else "x64"
        return (
            f"https://api.adoptium.net/v3/binary/latest/{int(major)}/ga/"
            f"{os_name}/{arch}/jre/hotspot/normal/eclipse"
        )

    def get_download_status(self):
        with self._lock:
            return dict(self.download_state)

    def _set_state(self, **kwargs):
        with self._lock:
            self.download_state.update(kwargs)

    def _extract_archive(self, archive_path, dest_dir, is_tar_gz):
        os.makedirs(dest_dir, exist_ok=True)
        real_dest = os.path.realpath(dest_dir)
        if is_tar_gz:
            with tarfile.open(archive_path, "r:gz") as tf:
                for member in tf.getmembers():
                    member_path = os.path.realpath(os.path.join(dest_dir, member.name))
                    if os.path.commonpath([real_dest, member_path]) != real_dest:
                        raise ValueError(f"Unsafe tar member path: {member.name}")
                tf.extractall(dest_dir)
        else:
            with zipfile.ZipFile(archive_path, "r") as zf:
                for info in zf.infolist():
                    member_path = os.path.realpath(os.path.join(dest_dir, info.filename))
                    if os.path.commonpath([real_dest, member_path]) != real_dest:
                        raise ValueError(f"Unsafe zip member path: {info.filename}")
                zf.extractall(dest_dir)

    def download_java(self, major, log_cb=None, server_id=None):
        major_int = int(major)
        with self._lock:
            if self.download_state.get("active"):
                return {
                    "success": False,
                    "error": self.msg_l(
                        "Another Java download is already in progress.",
                        "Zaten devam eden bir Java indirmesi var.",
                    ),
                }
            self.download_state = {
                "active": True,
                "major": major_int,
                "stage": "downloading",
                "percent": 0,
                "mb_done": 0.0,
                "mb_total": 0.0,
                "path": None,
                "error": None,
                "server_id": server_id,
            }

        def _log(en_text, tr_text):
            if log_cb:
                try:
                    log_cb(self.msg_l(en_text, tr_text))
                except Exception:
                    pass

        is_linux = (os.name != "nt")
        ext = ".tar.gz" if is_linux else ".zip"
        url = self.get_adoptium_url(major_int)
        os.makedirs(self.runtimes_root, exist_ok=True)
        tmp_dir = tempfile.mkdtemp(prefix=f"furnace_java{major_int}_", dir=self.runtimes_root)
        archive_path = os.path.join(tmp_dir, f"temurin-{major_int}{ext}")
        extract_tmp = os.path.join(tmp_dir, "extracted")
        final_dir = os.path.join(self.runtimes_root, f"java-{major_int}")

        try:
            _log(
                f"[Furnace Hosting] Downloading Portable Java {major_int} (Eclipse Adoptium Temurin)...",
                f"[Furnace Hosting] Taşınabilir Java {major_int} indiriliyor (Eclipse Adoptium Temurin)...",
            )
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "FurnaceHosting/1.3 (JavaDownloader)"},
            )
            with self.open_url(req, timeout=60) as resp, open(archive_path, "wb") as out_f:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                last_logged_pct = -1
                while True:
                    chunk = resp.read(131072)
                    if not chunk:
                        break
                    out_f.write(chunk)
                    downloaded += len(chunk)
                    mb_done = round(downloaded / (1024 * 1024), 1)
                    mb_total = round(total / (1024 * 1024), 1) if total > 0 else 0.0
                    pct = int((downloaded / total) * 85) if total > 0 else 25
                    self._set_state(
                        stage="downloading",
                        percent=min(85, pct),
                        mb_done=mb_done,
                        mb_total=mb_total,
                    )
                    if total > 0:
                        real_pct = int((downloaded / total) * 100)
                        if real_pct >= last_logged_pct + 20:
                            last_logged_pct = real_pct
                            _log(
                                f"[Furnace Hosting] Java {major_int} download: {real_pct}% ({mb_done}/{mb_total} MB)",
                                f"[Furnace Hosting] Java {major_int} indiriliyor: %{real_pct} ({mb_done}/{mb_total} MB)",
                            )

            self._set_state(stage="extracting", percent=90)
            _log(
                f"[Furnace Hosting] Extracting Java {major_int} runtime...",
                f"[Furnace Hosting] Java {major_int} paketi çıkarılıyor...",
            )
            self._extract_archive(archive_path, extract_tmp, is_tar_gz=is_linux)

            # Locate the single extracted top-level JRE directory if present
            extracted_entries = [
                os.path.join(extract_tmp, e)
                for e in os.listdir(extract_tmp)
                if not e.startswith(".")
            ]
            source_dir = extract_tmp
            if len(extracted_entries) == 1 and os.path.isdir(extracted_entries[0]):
                source_dir = extracted_entries[0]

            if os.path.exists(final_dir):
                shutil.rmtree(final_dir, ignore_errors=True)
            shutil.move(source_dir, final_dir)

            java_exe = self._find_java_binary_in_dir(final_dir)
            if not java_exe or not os.path.isfile(java_exe):
                raise RuntimeError(f"Java binary not found after extracting Java {major_int}")

            if is_linux:
                try:
                    os.chmod(java_exe, 0o755)
                except Exception:
                    pass

            self._set_state(
                active=False,
                stage="done",
                percent=100,
                path=java_exe,
                error=None,
            )
            _log(
                f"[Furnace Hosting] Java {major_int} is ready: {java_exe}",
                f"[Furnace Hosting] Java {major_int} hazır: {java_exe}",
            )
            return {"success": True, "major": major_int, "path": java_exe}
        except Exception as e:
            err_msg = str(e)
            self._set_state(
                active=False,
                stage="error",
                error=err_msg,
            )
            _log(
                f"[Furnace Hosting] Java {major_int} download failed: {err_msg}",
                f"[Furnace Hosting] Java {major_int} indirme hatası: {err_msg}",
            )
            return {"success": False, "error": err_msg}
        finally:
            try:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            except Exception:
                pass


# ==================== 2. AUTOMATIC CRASH ANALYZER (CRASH DOCTOR) ====================
def _read_latest_crash_report(srv_folder, max_age_sec=900):
    crash_dir = os.path.join(srv_folder, "crash-reports")
    if not os.path.isdir(crash_dir):
        return None, ""
    try:
        files = [
            os.path.join(crash_dir, f)
            for f in os.listdir(crash_dir)
            if f.endswith(".txt")
        ]
        if not files:
            return None, ""
        files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        newest = files[0]
        if max_age_sec is not None and (time.time() - os.path.getmtime(newest)) > max_age_sec:
            return None, ""
        with open(newest, "r", encoding="utf-8", errors="replace") as f:
            return os.path.basename(newest), f.read(65536)
    except Exception:
        return None, ""


def _match_plugin_jar(srv_folder, plugin_hint):
    plugins_dir = os.path.join(srv_folder, "plugins")
    if not os.path.isdir(plugins_dir) or not plugin_hint:
        return None
    hint_clean = os.path.basename(plugin_hint).strip().strip("'\"`")
    jars = [f for f in os.listdir(plugins_dir) if f.endswith(".jar")]
    for j in jars:
        if j.lower() == hint_clean.lower():
            return j
    norm_hint = re.sub(r"[^a-z0-9]", "", hint_clean.lower().replace(".jar", ""))
    if len(norm_hint) >= 3:
        for j in jars:
            norm_j = re.sub(r"[^a-z0-9]", "", j.lower().replace(".jar", ""))
            if norm_hint in norm_j or norm_j.startswith(norm_hint):
                return j
    return None


def analyze_server_crash(server_id, srv_folder, logs, server_cfg=None):
    recent_logs = list(logs or [])[-300:]
    log_text = "\n".join(recent_logs)
    crash_file, crash_text = _read_latest_crash_report(srv_folder, max_age_sec=900)
    combined = (log_text + "\n" + crash_text).strip()
    lower = combined.lower()

    if not combined:
        return {
            "found": False,
            "code": "no_logs",
            "severity": "info",
            "title_en": "No Crash Detected",
            "title_tr": "Çökme Tespit Edilmedi",
            "summary_en": "There are no recent server logs or crash reports to analyze.",
            "summary_tr": "Analiz edilecek güncel sunucu logu veya çökme raporu bulunamadı.",
            "evidence": "",
            "crash_file": crash_file,
            "fix_action": None,
        }

    # 0. 32-bit Java Heap Limit Crash (-Xmx4G on 32-bit JVM)
    if (
        "exceeds the maximum representable size" in lower
        or "invalid maximum heap size" in lower
        or "could not reserve enough space for" in lower
    ):
        req_java = required_java_major_for_mc((server_cfg or {}).get("version", ""))
        ev_line = next(
            (l for l in reversed(recent_logs) if any(k in l.lower() for k in ("exceeds the maximum representable size", "invalid maximum heap size", "could not reserve enough space"))),
            "Invalid maximum heap size (32-bit JVM)",
        )
        return {
            "found": True,
            "code": "java_32bit_heap",
            "severity": "error",
            "title_en": "32-Bit Java Detected (Cannot Allocate Server RAM)",
            "title_tr": "32-Bit Java Algılandı (Yüksek RAM Ayrılamıyor)",
            "summary_en": f"A 32-bit Java installation was used, which cannot allocate 2 GB+ RAM (-Xmx4G). Install 64-bit Portable Java {req_java} below.",
            "summary_tr": f"Bilgisayardaki 32-bit Java sürümü 2 GB ve üzeri RAM (-Xmx4G) ayıramaz. Aşağıdan 64-bit Taşınabilir Java {req_java} kurun.",
            "evidence": ev_line,
            "crash_file": crash_file,
            "fix_action": {
                "type": "install_java",
                "value": str(req_java),
                "label_en": f"Install 64-Bit Java {req_java} Automatically",
                "label_tr": f"64-Bit Java {req_java}'i Otomatik İndir",
            },
        }

    # 1. Wrong Java Version / Missing Java
    m_class_ver = re.search(r"class file version (\d+)\.(\d+)", combined, re.IGNORECASE)
    is_legacy_java_mismatch = (
        "cannot be cast to class java.net.urlclassloader" in lower
        or "cannot be cast to java.net.urlclassloader" in lower
        or ("inaccessibleobjectexception" in lower and required_java_major_for_mc((server_cfg or {}).get("version", "")) == 8)
    )
    if (
        "unsupportedclassversionerror" in lower
        or m_class_ver
        or is_legacy_java_mismatch
        or "requires java 25" in lower
        or "java 25 gerektirir" in lower
        or "java 25 bulunamad" in lower
    ):
        req_major = required_java_major_for_mc((server_cfg or {}).get("version", ""))
        if is_legacy_java_mismatch:
            req_major = 8
        elif m_class_ver:
            cv = int(m_class_ver.group(1))
            if cv >= 69:
                req_major = 25
            elif cv >= 65:
                req_major = 21
            elif cv >= 61:
                req_major = 17
            elif cv >= 55:
                req_major = 11
            else:
                req_major = 8
        elif "25" in lower and ("java 25" in lower or str((server_cfg or {}).get("version", "")).startswith("26.")):
            req_major = 25

        evidence_line = next(
            (l for l in reversed(recent_logs) if "unsupportedclassversionerror" in l.lower() or "class file version" in l.lower() or "java 25" in l.lower()),
            f"Requires Java {req_major}",
        )
        return {
            "found": True,
            "code": "java_version",
            "severity": "error",
            "title_en": f"Wrong Java Version (Java {req_major} Required)",
            "title_tr": f"Uyumsuz Java Sürümü (Java {req_major} Gerekli)",
            "summary_en": f"This Minecraft version requires Java {req_major}, but your server tried to run with an older or missing Java runtime.",
            "summary_tr": f"Bu Minecraft sürümü Java {req_major} gerektiriyor ancak sunucu daha eski veya eksik bir Java ile başlatılmaya çalışıldı.",
            "evidence": evidence_line[:240],
            "crash_file": crash_file,
            "fix_action": {
                "type": "install_java",
                "value": str(req_major),
                "label_en": f"Install Java {req_major} Automatically",
                "label_tr": f"Java {req_major}'i Otomatik Kur",
            },
        }

    # 2. Out of Memory
    if (
        "java.lang.outofmemoryerror" in lower
        or "java heap space" in lower
        or "gc overhead limit exceeded" in lower
        or "cannot allocate memory" in lower
    ):
        evidence_line = next(
            (l for l in reversed(recent_logs) if "outofmemory" in l.lower() or "heap space" in l.lower() or "gc overhead" in l.lower()),
            "java.lang.OutOfMemoryError",
        )
        return {
            "found": True,
            "code": "oom",
            "severity": "error",
            "title_en": "Out of Memory (Insufficient RAM)",
            "title_tr": "Bellek Yetersiz (RAM Doldu)",
            "summary_en": "The server ran out of allocated RAM. Increase Maximum RAM in RAM & Performance (or reduce view-distance / plugins).",
            "summary_tr": "Sunucuya ayrılan RAM tamamen doldu. RAM & Performans sekmesinden Maksimum RAM değerini artırın (veya görüş mesafesini/eklentileri azaltın).",
            "evidence": evidence_line[:240],
            "crash_file": crash_file,
            "fix_action": {
                "type": "open_ram",
                "value": "",
                "label_en": "Open RAM Settings",
                "label_tr": "RAM Ayarlarını Aç",
            },
        }

    # 3. Port Already in Use
    if (
        "failed to bind to port" in lower
        or "address already in use" in lower
        or "perhaps a server is already running on that port" in lower
    ):
        evidence_line = next(
            (l for l in reversed(recent_logs) if "bind to port" in l.lower() or "already in use" in l.lower()),
            "FAILED TO BIND TO PORT",
        )
        return {
            "found": True,
            "code": "port_in_use",
            "severity": "error",
            "title_en": "Server Port Already in Use",
            "title_tr": "Sunucu Portu Zaten Kullanımda",
            "summary_en": "Another Java process or server is occupying the Minecraft port. Click below to free the port and restart cleanly.",
            "summary_tr": "Başka bir Java süreci veya sunucu bu Minecraft portunu kullanıyor. Portu temizleyip yeniden başlatmak için aşağıdaki butona tıklayın.",
            "evidence": evidence_line[:240],
            "crash_file": crash_file,
            "fix_action": {
                "type": "free_port",
                "value": "",
                "label_en": "Free Port & Restart",
                "label_tr": "Portu Temizle ve Başlat",
            },
        }

    # 4. Broken or Incompatible Plugin
    plugin_jar = None
    plugin_label = None
    plugin_evidence = ""

    m_load = re.search(r"Could not load '([^']+?\.jar)'", combined, re.IGNORECASE)
    if m_load:
        raw_p = m_load.group(1)
        plugin_jar = _match_plugin_jar(srv_folder, raw_p) or os.path.basename(raw_p)
        plugin_label = plugin_jar
        plugin_evidence = m_load.group(0)
    else:
        m_en = re.search(r"Error occurred while enabling ([A-Za-z0-9_\-]+)", combined, re.IGNORECASE)
        if m_en:
            plugin_label = m_en.group(1)
            plugin_jar = _match_plugin_jar(srv_folder, plugin_label)
            plugin_evidence = m_en.group(0)
        else:
            m_dep = re.search(r"UnknownDependencyException:\s*([^\r\n]+)", combined, re.IGNORECASE)
            if m_dep:
                plugin_evidence = m_dep.group(0)
                plugin_label = m_dep.group(1).strip()

    if plugin_label or "invalidpluginexception" in lower or "unknowndependencyexception" in lower:
        fix = None
        if plugin_jar and os.path.isfile(os.path.join(srv_folder, "plugins", plugin_jar)):
            fix = {
                "type": "disable_plugin",
                "value": plugin_jar,
                "label_en": f"Disable {plugin_jar}",
                "label_tr": f"{plugin_jar} Eklentisini Devre Dışı Bırak",
            }
        else:
            fix = {
                "type": "open_plugins",
                "value": "",
                "label_en": "Open Plugins Tab",
                "label_tr": "Eklentiler Sekmesini Aç",
            }
        target_name = plugin_jar or plugin_label or "Plugin"
        return {
            "found": True,
            "code": "plugin_error",
            "severity": "error",
            "title_en": f"Plugin Error Detected ({target_name})",
            "title_tr": f"Eklenti Hatası Tespit Edildi ({target_name})",
            "summary_en": f"The plugin '{target_name}' failed to load or crashed the server (often caused by version mismatch or missing dependency).",
            "summary_tr": f"'{target_name}' eklentisi yüklenemedi veya sunucuyu çökertti (genellikle sürüm uyumsuzluğu veya eksik bağımlılık kaynaklıdır).",
            "evidence": (plugin_evidence or target_name)[:240],
            "crash_file": crash_file,
            "fix_action": fix,
        }

    # 5. Missing Mod Dependency
    if (
        "modresolutionexception" in lower
        or "missing or unsupported mandatory dependencies" in lower
        or "incompatible mod set" in lower
        or "could not find required mod" in lower
    ):
        evidence_line = next(
            (l for l in reversed(recent_logs) if any(k in l.lower() for k in ("modresolution", "mandatory dependenc", "incompatible mod", "required mod"))),
            "Mod dependency error",
        )
        return {
            "found": True,
            "code": "mod_dependency",
            "severity": "error",
            "title_en": "Missing or Incompatible Mod Dependency",
            "title_tr": "Eksik veya Uyumsuz Mod Bağımlılığı",
            "summary_en": "One or more mods require another library mod or a different Minecraft version. Check the mods/ folder in File Manager.",
            "summary_tr": "Bir veya daha fazla mod başka bir kütüphane modu ya da farklı bir Minecraft sürümü gerektiriyor. Dosya Yöneticisinden mods/ klasörünü kontrol edin.",
            "evidence": evidence_line[:240],
            "crash_file": crash_file,
            "fix_action": {
                "type": "open_files",
                "value": "mods",
                "label_en": "Open File Manager",
                "label_tr": "Dosya Yöneticisini Aç",
            },
        }

    # 6. Corrupted World / Session Lock
    if (
        "session.lock" in lower
        or "failed to check session lock" in lower
        or "exception ticking world" in lower
        or "failed to load level.dat" in lower
        or "corrupted chunk" in lower
    ):
        evidence_line = next(
            (l for l in reversed(recent_logs) if any(k in l.lower() for k in ("session.lock", "ticking world", "level.dat", "corrupted chunk"))),
            "World corruption / session.lock error",
        )
        return {
            "found": True,
            "code": "world_corrupt",
            "severity": "error",
            "title_en": "World Corruption or Session Lock Error",
            "title_tr": "Dünya Bozulması veya Oturum Kilidi Hatası",
            "summary_en": "The world save appears locked or damaged. You can restore a working backup in Worlds & Backups.",
            "summary_tr": "Dünya kaydı kilitlenmiş veya hasar görmüş görünüyor. Dünya & Yedekleme sekmesinden çalışan bir yedeğe geri dönebilirsiniz.",
            "evidence": evidence_line[:240],
            "crash_file": crash_file,
            "fix_action": {
                "type": "open_backups",
                "value": "",
                "label_en": "Open Backups & Restore",
                "label_tr": "Yedekleri Aç ve Geri Yükle",
            },
        }

    # 7. Corrupt server.jar
    if "invalid or corrupt jarfile" in lower or "no main manifest attribute" in lower:
        return {
            "found": True,
            "code": "corrupt_jar",
            "severity": "error",
            "title_en": "Corrupted server.jar File",
            "title_tr": "Bozuk server.jar Dosyası",
            "summary_en": "The server.jar file appears incomplete or corrupted. Click below to remove it so it re-downloads cleanly on next start.",
            "summary_tr": "server.jar dosyası eksik veya bozuk görünüyor. Bir sonraki başlatmada temiz indirilmesi için aşağıdan sıfırlayabilirsiniz.",
            "evidence": "Invalid or corrupt jarfile",
            "crash_file": crash_file,
            "fix_action": {
                "type": "redownload_jar",
                "value": "",
                "label_en": "Reset server.jar & Restart",
                "label_tr": "server.jar'ı Sıfırla ve Başlat",
            },
        }

    # 8. Generic Error / Exception snippet
    err_lines = [
        l for l in recent_logs
        if any(tok in l for tok in ("ERROR]", "FATAL]", "Exception", "Caused by:", "Crash report", "çöktü", "crashed"))
    ]
    if err_lines or crash_file:
        snippet = err_lines[-1] if err_lines else f"Crash report: {crash_file}"
        return {
            "found": True,
            "code": "generic_error",
            "severity": "warning",
            "title_en": "Unexpected Server Crash",
            "title_tr": "Beklenmeyen Sunucu Çökmesi",
            "summary_en": "The server exited unexpectedly. Review the highlighted error line below or open crash-reports/ in the File Manager.",
            "summary_tr": "Sunucu beklenmedik şekilde kapandı. Aşağıdaki hata satırını inceleyin veya Dosya Yöneticisinden crash-reports/ klasörüne bakın.",
            "evidence": snippet[:240],
            "crash_file": crash_file,
            "fix_action": {
                "type": "open_files",
                "value": "crash-reports" if crash_file else "logs",
                "label_en": "Inspect Logs in File Manager",
                "label_tr": "Logları Dosya Yöneticisinde Aç",
            },
        }

    return {
        "found": False,
        "code": "healthy",
        "severity": "info",
        "title_en": "No Crash Signatures Found",
        "title_tr": "Çökme İzi Bulunamadı",
        "summary_en": "Recent console output looks healthy with no known crash errors.",
        "summary_tr": "Son konsol çıktısında bilinen bir çökme hatası tespit edilmedi.",
        "evidence": "",
        "crash_file": crash_file,
        "fix_action": None,
    }


# ==================== 3. BACKUP RESTORE & AUTO-BACKUP PRUNING ====================
def safe_restore_backup(zip_path, srv_folder):
    if not zip_path or not os.path.isfile(zip_path):
        return {"success": False, "error": "Backup file not found"}

    real_srv = os.path.realpath(srv_folder)
    real_backups = os.path.realpath(os.path.join(srv_folder, "backups"))
    real_zip = os.path.realpath(zip_path)
    if os.path.commonpath([real_backups, real_zip]) != real_backups:
        return {"success": False, "error": "Invalid backup path"}

    try:
        with zipfile.ZipFile(real_zip, "r") as zf:
            members = zf.infolist()
            valid_members = []
            top_dirs_in_zip = set()

            # Pass 1: Strict zip-slip & safety validation before modifying disk
            for info in members:
                raw_name = info.filename.replace("\\", "/")
                if raw_name.startswith("/") or re.match(r"^[A-Za-z]:", raw_name):
                    return {"success": False, "error": f"Blocked unsafe backup entry: {info.filename}"}
                norm_parts = [p for p in raw_name.split("/") if p and p != "."]
                if not norm_parts:
                    continue
                if any(p == ".." for p in norm_parts):
                    return {"success": False, "error": f"Blocked path traversal in backup: {info.filename}"}
                if norm_parts[0].lower() == "backups":
                    continue

                dest_path = os.path.realpath(os.path.join(real_srv, *norm_parts))
                if os.path.commonpath([real_srv, dest_path]) != real_srv:
                    return {"success": False, "error": f"Blocked unsafe destination: {info.filename}"}
                if dest_path == real_backups or os.path.commonpath([real_backups, dest_path]) == real_backups:
                    continue

                top_dirs_in_zip.add(norm_parts[0])
                valid_members.append((info, norm_parts, dest_path))

            # Clean existing world directories only if present in this backup zip
            for world_dir in ("world", "world_nether", "world_the_end"):
                if world_dir in top_dirs_in_zip:
                    wp = os.path.join(real_srv, world_dir)
                    if os.path.isdir(wp):
                        shutil.rmtree(wp, ignore_errors=True)

            # Pass 2: Extract validated files
            files_restored = 0
            for info, _parts, dest_path in valid_members:
                if info.is_dir():
                    os.makedirs(dest_path, exist_ok=True)
                else:
                    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                    with zf.open(info, "r") as src, open(dest_path, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    files_restored += 1

        return {"success": True, "files_restored": files_restored}
    except zipfile.BadZipFile:
        return {"success": False, "error": "Backup archive is corrupted"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def prune_auto_backups(srv_folder, keep_count=5):
    backups_dir = os.path.join(srv_folder, "backups")
    if not os.path.isdir(backups_dir):
        return 0
    keep = max(1, int(keep_count or 5))
    try:
        auto_files = [
            os.path.join(backups_dir, f)
            for f in os.listdir(backups_dir)
            if f.startswith("auto_backup_") and f.endswith(".zip")
        ]
        auto_files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        removed = 0
        for old_fp in auto_files[keep:]:
            try:
                os.remove(old_fp)
                removed += 1
            except Exception:
                pass
        return removed
    except Exception:
        return 0


# ==================== 4. SANDBOXED FILE MANAGER & INLINE CONFIG EDITOR ====================
class FileManagerHelper:
    @staticmethod
    def _safe_resolve(srv_folder, rel_path=""):
        os.makedirs(srv_folder, exist_ok=True)
        real_root = os.path.realpath(srv_folder)
        clean_rel = str(rel_path or "").replace("\\", "/").strip("/")
        if not clean_rel:
            return real_root, ""
        parts = [p for p in clean_rel.split("/") if p and p != "."]
        if any(p == ".." for p in parts):
            raise ValueError("Path traversal is not allowed")
        candidate = os.path.realpath(os.path.join(real_root, *parts))
        if os.path.commonpath([real_root, candidate]) != real_root:
            raise ValueError("Path escapes server directory")
        norm_rel = os.path.relpath(candidate, real_root).replace("\\", "/")
        if norm_rel == ".":
            norm_rel = ""
        return candidate, norm_rel

    @staticmethod
    def _is_editable_file(full_path):
        ext = os.path.splitext(full_path)[1].lower()
        if ext in EDITABLE_EXTENSIONS:
            return True
        try:
            size = os.path.getsize(full_path)
            if ext == "" and size <= 256 * 1024:
                with open(full_path, "rb") as f:
                    sample = f.read(2048)
                return b"\x00" not in sample
        except Exception:
            pass
        return False

    @classmethod
    def list_dir(cls, srv_folder, rel_path=""):
        try:
            target, norm_rel = cls._safe_resolve(srv_folder, rel_path)
            if not os.path.exists(target) or not os.path.isdir(target):
                return {"success": False, "error": "Directory not found"}

            items = []
            for entry in os.listdir(target):
                full = os.path.join(target, entry)
                is_dir = os.path.isdir(full)
                try:
                    stat = os.stat(full)
                    size = 0 if is_dir else stat.st_size
                    mtime = datetime.fromtimestamp(stat.st_mtime).strftime("%d.%m.%Y %H:%M")
                except Exception:
                    size = 0
                    mtime = "-"
                child_rel = f"{norm_rel}/{entry}" if norm_rel else entry
                items.append({
                    "name": entry,
                    "rel_path": child_rel,
                    "is_dir": is_dir,
                    "size": size,
                    "size_str": "-" if is_dir else _format_size(size),
                    "mtime": mtime,
                    "editable": (not is_dir) and cls._is_editable_file(full),
                })

            items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
            return {
                "success": True,
                "current_path": norm_rel,
                "items": items,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    @classmethod
    def read_file(cls, srv_folder, rel_path, max_bytes=2 * 1024 * 1024):
        try:
            target, norm_rel = cls._safe_resolve(srv_folder, rel_path)
            if not os.path.isfile(target):
                return {"success": False, "error": "File not found"}
            size = os.path.getsize(target)
            if size > max_bytes:
                return {"success": False, "error": f"File is too large to edit inline ({_format_size(size)} > 2 MB)"}
            with open(target, "rb") as f:
                raw = f.read()
            if b"\x00" in raw[:4096]:
                return {"success": False, "error": "Binary files cannot be edited in the text editor"}
            content = raw.decode("utf-8", errors="replace")
            return {
                "success": True,
                "rel_path": norm_rel,
                "name": os.path.basename(target),
                "size_str": _format_size(size),
                "content": content,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    @classmethod
    def write_file(cls, srv_folder, rel_path, content):
        try:
            target, norm_rel = cls._safe_resolve(srv_folder, rel_path)
            if not norm_rel:
                return {"success": False, "error": "Cannot overwrite server root directory"}
            if os.path.isdir(target):
                return {"success": False, "error": "Target path is a directory"}
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8", newline="\n") as f:
                f.write(str(content if content is not None else ""))
            return {
                "success": True,
                "rel_path": norm_rel,
                "size_str": _format_size(os.path.getsize(target)),
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    @classmethod
    def create_item(cls, srv_folder, parent_rel, name, is_dir=False):
        try:
            clean_name = str(name or "").strip()
            if not clean_name or clean_name in (".", "..") or "/" in clean_name or "\\" in clean_name:
                return {"success": False, "error": "Invalid file or folder name"}
            rel_path = f"{str(parent_rel or '').strip('/')}/{clean_name}".strip("/")
            target, norm_rel = cls._safe_resolve(srv_folder, rel_path)
            if os.path.exists(target):
                return {"success": False, "error": "An item with that name already exists"}
            if is_dir:
                os.makedirs(target, exist_ok=False)
            else:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "w", encoding="utf-8") as f:
                    f.write("")
            return {"success": True, "rel_path": norm_rel, "is_dir": bool(is_dir)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    @classmethod
    def delete_item(cls, srv_folder, rel_path):
        try:
            target, norm_rel = cls._safe_resolve(srv_folder, rel_path)
            if not norm_rel:
                return {"success": False, "error": "Cannot delete server root directory"}
            if not os.path.exists(target):
                return {"success": False, "error": "Item not found"}
            if os.path.isdir(target):
                shutil.rmtree(target)
            else:
                os.remove(target)
            return {"success": True, "rel_path": norm_rel}
        except Exception as e:
            return {"success": False, "error": str(e)}


# ==================== 5. SERVER ICON (server-icon.png) HELPERS ====================
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def save_server_icon_dataurl(srv_folder, data_url):
    if not data_url or not isinstance(data_url, str):
        return {"success": False, "error": "Missing image data"}
    if "," in data_url:
        _header, b64_part = data_url.split(",", 1)
    else:
        b64_part = data_url
    try:
        raw = base64.b64decode(b64_part, validate=True)
    except Exception:
        return {"success": False, "error": "Invalid base64 image data"}

    if len(raw) < 24 or len(raw) > 2 * 1024 * 1024:
        return {"success": False, "error": "Invalid PNG image size"}
    if not raw.startswith(PNG_SIGNATURE):
        return {"success": False, "error": "Image must be a valid PNG file"}

    # Verify IHDR chunk dimensions (Minecraft strictly requires 64x64)
    try:
        if raw[12:16] == b"IHDR":
            width, height = struct.unpack(">II", raw[16:24])
            if width != 64 or height != 64:
                return {"success": False, "error": f"Server icon must be 64x64 pixels (got {width}x{height})"}
    except Exception:
        return {"success": False, "error": "Failed to verify PNG header"}

    os.makedirs(srv_folder, exist_ok=True)
    icon_path = os.path.join(srv_folder, "server-icon.png")
    with open(icon_path, "wb") as f:
        f.write(raw)
    return {
        "success": True,
        "path": icon_path,
        "data_url": "data:image/png;base64," + base64.b64encode(raw).decode("ascii"),
    }


def get_server_icon_dataurl(srv_folder):
    icon_path = os.path.join(srv_folder, "server-icon.png")
    if not os.path.isfile(icon_path):
        return None
    try:
        with open(icon_path, "rb") as f:
            raw = f.read()
        if not raw.startswith(PNG_SIGNATURE):
            return None
        return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
    except Exception:
        return None


def delete_server_icon(srv_folder):
    icon_path = os.path.join(srv_folder, "server-icon.png")
    if os.path.isfile(icon_path):
        try:
            os.remove(icon_path)
        except Exception as e:
            return {"success": False, "error": str(e)}
    return {"success": True}


# ==================== 6. LIVE TPS PARSER & PLUGIN PERFORMANCE ANALYZER ====================
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m|§[0-9a-fk-or]", re.IGNORECASE)

# Known Minecraft plugin/mod performance profiles:
# key (substring match on lowercase plugin name or filename) -> (cpu_weight, ram_weight, cat_en, cat_tr, note_en, note_tr)
PLUGIN_PERF_PROFILES = {
    "dynmap": (9.5, 9.0, "Live Web Map", "Canlı Web Haritası", "Renders map tiles & scans chunks continuously", "Harita karolarını sürekli işler ve chunk tarar"),
    "bluemap": (9.0, 8.5, "3D Web Map", "3D Web Haritası", "3D world rendering uses heavy CPU & disk I/O", "3D dünya işleme yüksek CPU ve disk I/O kullanır"),
    "chunky": (8.5, 6.5, "Chunk Pre-Generator", "Chunk Ön-Üretici", "Heavy CPU/RAM usage during chunk generation", "Chunk üretimi sırasında yoğun CPU/RAM kullanır"),
    "mythicmobs": (7.5, 6.0, "Custom AI & Mobs", "Özel Yapay Zeka & Mob", "Custom mob AI ticks and skill loops every tick", "Her tick özel mob yapay zekası ve yetenek döngüleri çalıştırır"),
    "itemsadder": (7.0, 7.5, "Custom Assets", "Özel Eşya & Paket", "Custom items, resource packs & packet hooks", "Özel eşyalar, doku paketi ve paket dinleyicileri kullanır"),
    "oraxen": (6.5, 6.5, "Custom Assets", "Özel Eşya & Paket", "Custom item packets and block mechanics", "Özel eşya paketleri ve blok mekanikleri işler"),
    "modelengine": (7.5, 6.5, "3D Entity Models", "3D Varlık Modelleri", "Per-tick entity bone & animation packets", "Her tick varlık animasyon paketleri gönderir"),
    "citizens": (6.0, 5.0, "NPC Engine", "NPC Motoru", "NPC pathfinding and entity tick updates", "NPC yol bulma ve varlık güncellemeleri yapar"),
    "coreprotect": (5.5, 6.0, "Block Logger DB", "Blok Kayıt Veritabanı", "Logs block/chest actions to SQLite/MySQL database", "Blok/sandık hareketlerini veritabanına kaydeder"),
    "worldedit": (5.0, 7.0, "World Editing", "Dünya Düzenleme", "Spikes RAM/CPU during large region edits", "Büyük alan düzenlemelerinde anlık RAM/CPU sıçraması yapar"),
    "fastasyncworldedit": (4.0, 6.0, "Async World Edit", "Asenkron Dünya Düzenleme", "Async block edits with moderate RAM cache", "Asenkron blok işlemleri ve orta düzey RAM önbelleği"),
    "fawe": (4.0, 6.0, "Async World Edit", "Asenkron Dünya Düzenleme", "Async block edits with moderate RAM cache", "Asenkron blok işlemleri ve orta düzey RAM önbelleği"),
    "multiverse": (5.5, 7.0, "Multi-World", "Çoklu Dünya", "Keeps extra world dimensions loaded in RAM", "Ekstra dünya boyutlarını RAM'de tutar"),
    "geyser": (6.5, 6.0, "Bedrock Bridge", "Bedrock Köprüsü", "Real-time Bedrock <-> Java packet translation", "Gerçek zamanlı Bedrock <-> Java paket çevirisi yapar"),
    "floodgate": (2.0, 2.0, "Bedrock Auth", "Bedrock Kimlik", "Lightweight Bedrock authentication helper", "Hafif Bedrock kimlik doğrulama yardımcısı"),
    "protocollib": (4.5, 4.0, "Packet Library", "Paket Kütüphanesi", "Intercepts network packets for dependent plugins", "Diğer eklentiler için ağ paketlerini yakalar"),
    "viaversion": (4.5, 4.5, "Protocol Bridge", "Sürüm Köprüsü", "Translates packets for cross-version players", "Farklı sürümdeki oyuncular için paket çevirisi yapar"),
    "viabackwards": (4.0, 4.0, "Protocol Bridge", "Sürüm Köprüsü", "Backward protocol translation overhead", "Eski sürüm protokol çevirisi yükü"),
    "skript": (5.5, 4.5, "Scripting Engine", "Betik Motoru", "Performance depends on active custom scripts & loops", "Performans aktif özel skriptlere ve döngülere bağlıdır"),
    "mcmmo": (4.5, 4.0, "RPG Skills", "RPG Yetenekleri", "Tracks player stats and skill events", "Oyuncu istatistiklerini ve yetenek olaylarını takip eder"),
    "auraskills": (4.5, 4.0, "RPG Skills", "RPG Yetenekleri", "Tracks player RPG attributes and bonuses", "Oyuncu RPG özelliklerini ve bonuslarını takip eder"),
    "jobs": (4.0, 3.5, "Economy Jobs", "Ekonomi Meslekleri", "Listens to block/mob events for payouts", "Ödemeler için blok/mob olaylarını dinler"),
    "essentials": (3.5, 4.0, "Core Utilities", "Temel Araçlar", "Broad utility commands & player data files", "Geniş komut seti ve oyuncu veri dosyaları"),
    "worldguard": (4.0, 3.5, "Region Protection", "Bölge Koruması", "Checks region flags on player/block events", "Oyuncu/blok olaylarında bölge bayraklarını kontrol eder"),
    "griefprevention": (3.5, 3.5, "Claim Protection", "Arazi Koruması", "Checks claim boundaries on block events", "Blok olaylarında arazi sınırlarını kontrol eder"),
    "bentobox": (5.0, 5.0, "Skyblock Engine", "Skyblock Motoru", "Island world management and addons", "Ada dünyası yönetimi ve eklentileri"),
    "voicechat": (3.0, 3.0, "Voice Chat UDP", "Sesli Sohbet UDP", "Handles UDP voice audio packets off main tick", "UDP ses paketlerini ana tick dışında işler"),
    "luckperms": (2.5, 3.0, "Permissions", "Yetki Sistemi", "Well-optimized async permission caching", "İyi optimize edilmiş asenkron yetki önbelleği"),
    "vault": (1.0, 1.0, "Economy API", "Ekonomi API", "Ultra-lightweight bridge API", "Çok hafif köprü API eklentisi"),
    "clearlag": (2.5, 2.0, "Entity Cleaner", "Varlık Temizleyici", "Periodically sweeps ground items & entities", "Yerdeki eşyaları ve varlıkları periyodik temizler"),
    "spark": (2.0, 2.5, "Profiler", "Performans Profilleyici", "Low-overhead JVM & tick profiler", "Düşük yüklü JVM ve tick profilleyicisi"),
    "skinsrestorer": (2.5, 2.5, "Skins Manager", "Kostüm Yöneticisi", "Fetches and caches player skin textures", "Oyuncu kostüm dokularını çeker ve önbellekler"),
    "tab": (2.5, 2.0, "Tab & Scoreboard", "Tab & Skor Tablosu", "Async scoreboard and tablist updates", "Asenkron skor tablosu ve tab listesi güncellemeleri"),
    "decentholograms": (3.0, 2.5, "Holograms", "Hologramlar", "Packet-based floating text displays", "Paket tabanlı havada duran yazılar"),
    "create": (8.0, 7.5, "Tech Mod", "Mekanik Mod", "Kinetic contraptions & block entity ticks", "Kinetik mekanizmalar ve blok varlık tickleri"),
    "lithium": (1.0, 1.5, "Optimizer Mod", "Optimizasyon Modu", "Improves server tick performance", "Sunucu tick performansını iyileştirir"),
    "ferritecore": (0.8, 1.0, "RAM Optimizer", "RAM Optimizasyonu", "Reduces server memory usage", "Sunucu RAM tüketimini azaltır"),
}


def parse_tps_from_log_line(line):
    """Extract live TPS / MSPT metrics from Paper, Spigot, Purpur, Spark, or Vanilla overload logs."""
    if not line:
        return None
    clean = _ANSI_RE.sub("", str(line)).strip()

    # 1. Paper / Spigot / Purpur /tps output:
    # "TPS from last 1m, 5m, 15m: *20.0, *20.0, *20.0" or "20.0, 19.95, 19.8"
    m_tps = re.search(
        r"TPS from last 1m,\s*5m,\s*15m:\s*\*?(\d+(?:\.\d+)?)\s*,\s*\*?(\d+(?:\.\d+)?)\s*,\s*\*?(\d+(?:\.\d+)?)",
        clean,
        re.IGNORECASE,
    )
    if m_tps:
        t1 = min(20.0, max(0.0, float(m_tps.group(1))))
        mspt = round(min(500.0, 1000.0 / max(1.0, t1)), 1) if t1 < 19.9 else 15.0
        return {"tps": round(t1, 1), "mspt": mspt, "source": "tps_cmd", "overload": False}

    # 2. Vanilla / Paper overload warning:
    # "Can't keep up! Is the server overloaded? Running 2540ms or 50 ticks behind"
    m_ov = re.search(r"Running\s+(\d+)\s*ms\s+or\s+(\d+)\s+ticks?\s+behind", clean, re.IGNORECASE)
    if m_ov:
        ms_behind = int(m_ov.group(1))
        ticks_behind = max(1, int(m_ov.group(2)))
        # Server took (ticks_behind * 50 + ms_behind) ms to run ticks_behind ticks (or ~2000ms window)
        effective_mspt = round(50.0 + (ms_behind / max(ticks_behind, 20)), 1)
        est_tps = round(max(1.0, min(19.5, 1000.0 / max(50.0, effective_mspt))), 1)
        return {"tps": est_tps, "mspt": effective_mspt, "source": "overload", "overload": True}

    # 3. MSPT line (e.g. from /mspt or spark): "Tick times (5s, 10s, 1m): 12.3/15.1/22.4"
    m_mspt = re.search(r"Tick times.*?:\s*(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", clean, re.IGNORECASE)
    if m_mspt:
        avg_mspt = float(m_mspt.group(2))
        est_tps = round(min(20.0, 1000.0 / max(50.0, avg_mspt)), 1)
        return {"tps": est_tps, "mspt": round(avg_mspt, 1), "source": "mspt", "overload": avg_mspt > 50.0}

    return None


def _dir_size_bytes(path):
    total = 0
    if not path or not os.path.isdir(path):
        return 0
    for root, _dirs, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except Exception:
                pass
    return total


def _inspect_jar_metadata(jar_path, fallback_name):
    meta = {
        "name": fallback_name,
        "version": "",
        "class_count": 0,
    }
    try:
        with zipfile.ZipFile(jar_path, "r") as zf:
            names = zf.namelist()
            meta["class_count"] = sum(1 for n in names if n.endswith(".class"))
            for yml_name in ("paper-plugin.yml", "plugin.yml", "bungee.yml"):
                if yml_name in names:
                    try:
                        txt = zf.read(yml_name).decode("utf-8", errors="replace")
                        m_name = re.search(r"^\s*name\s*:\s*['\"]?([A-Za-z0-9_\-\. ]+)['\"]?", txt, re.MULTILINE)
                        m_ver = re.search(r"^\s*version\s*:\s*['\"]?([^\r\n'\"]+)['\"]?", txt, re.MULTILINE)
                        if m_name:
                            meta["name"] = m_name.group(1).strip()
                        if m_ver:
                            meta["version"] = m_ver.group(1).strip()[:32]
                        break
                    except Exception:
                        pass
            else:
                if "fabric.mod.json" in names:
                    try:
                        import json as _json
                        fmod = _json.loads(zf.read("fabric.mod.json").decode("utf-8", errors="replace"))
                        if fmod.get("name"):
                            meta["name"] = str(fmod["name"]).strip()
                        if fmod.get("version"):
                            meta["version"] = str(fmod["version"]).strip()[:32]
                    except Exception:
                        pass
    except Exception:
        pass
    return meta


def analyze_plugin_performance(server_id, srv_folder, logs, cpu_pct=0.0, ram_mb=0.0, ram_max_gb=4, tps=20.0, mspt=14.0, server_running=False):
    recent_logs = list(logs or [])[-500:]
    if len(recent_logs) < 40:
        latest_log = os.path.join(srv_folder, "logs", "latest.log")
        if os.path.isfile(latest_log):
            try:
                with open(latest_log, "r", encoding="utf-8", errors="replace") as f:
                    recent_logs = f.read().splitlines()[-500:]
            except Exception:
                pass

    scan_dirs = [
        (os.path.join(srv_folder, "plugins"), "plugin"),
        (os.path.join(srv_folder, "mods"), "mod"),
    ]

    raw_plugins = []
    for folder, kind in scan_dirs:
        if not os.path.isdir(folder):
            continue
        dir_entries = os.listdir(folder)
        subdirs_lower = {
            e.lower(): os.path.join(folder, e)
            for e in dir_entries
            if os.path.isdir(os.path.join(folder, e))
        }
        for fname in dir_entries:
            if not fname.endswith(".jar"):
                continue
            full_jar = os.path.join(folder, fname)
            if not os.path.isfile(full_jar):
                continue
            fallback_name = re.sub(r"[-_ ]+v?\d[\d\.\-a-zA-Z]*$", "", fname[:-4]) or fname[:-4]
            meta = _inspect_jar_metadata(full_jar, fallback_name)
            pname = meta["name"]
            jar_mb = round(os.path.getsize(full_jar) / (1024 * 1024), 2)

            data_folder = subdirs_lower.get(pname.lower()) or subdirs_lower.get(fallback_name.lower())
            data_mb = round(_dir_size_bytes(data_folder) / (1024 * 1024), 2) if data_folder else 0.0

            # Log signal scanning (errors, warnings, task exceptions attributed to this plugin)
            err_cnt = 0
            warn_cnt = 0
            mentions = 0
            pname_l = pname.lower()
            fname_stem_l = fallback_name.lower()
            for line in recent_logs:
                ll = line.lower()
                if (len(pname_l) >= 3 and pname_l in ll) or (len(fname_stem_l) >= 4 and fname_stem_l in ll):
                    mentions += 1
                    if any(k in ll for k in ("error]", "exception", "generated an exception", "could not pass event", "fatal]")):
                        err_cnt += 1
                    elif any(k in ll for k in ("warn]", "nag author", "took too long", "lag")):
                        warn_cnt += 1

            # Profile lookup
            matched_profile = None
            probe_str = (pname_l + " " + fname.lower()).replace("-", "").replace("_", "")
            for key, prof in PLUGIN_PERF_PROFILES.items():
                if key in probe_str:
                    matched_profile = prof
                    break

            class_count = meta["class_count"]
            if matched_profile:
                base_cpu, base_ram, cat_en, cat_tr, note_en, note_tr = matched_profile
            else:
                # Smart heuristic from jar size, class count, and data folder size
                base_cpu = min(7.0, 1.2 + (class_count / 350.0) + (jar_mb * 0.25))
                base_ram = min(7.5, 1.4 + (jar_mb * 0.65) + (data_mb * 0.04) + (class_count / 400.0))
                cat_en = "Mod" if kind == "mod" else "Plugin"
                cat_tr = "Mod" if kind == "mod" else "Eklenti"
                note_en = f"{class_count} classes, {jar_mb} MB jar" + (f", {data_mb} MB data" if data_mb > 0 else "")
                note_tr = f"{class_count} sınıf, {jar_mb} MB jar" + (f", {data_mb} MB veri" if data_mb > 0 else "")

            # Dynamic penalties from runtime log errors & large data footprint
            cpu_weight = base_cpu + (err_cnt * 2.2) + (warn_cnt * 0.5) + min(2.0, mentions * 0.03)
            ram_weight = base_ram + min(4.0, data_mb * 0.03) + (jar_mb * 0.35)

            reason_en = note_en
            reason_tr = note_tr
            if err_cnt > 0:
                reason_en = f"{err_cnt} console error(s) detected — {note_en}"
                reason_tr = f"Konsolda {err_cnt} hata tespit edildi — {note_tr}"
            elif warn_cnt >= 3:
                reason_en = f"{warn_cnt} warnings in console — {note_en}"
                reason_tr = f"Konsolda {warn_cnt} uyarı tespit edildi — {note_tr}"

            raw_plugins.append({
                "name": pname,
                "filename": fname,
                "kind": kind,
                "version": meta["version"],
                "jar_size_mb": jar_mb,
                "data_size_mb": data_mb,
                "class_count": class_count,
                "error_count": err_cnt,
                "warn_count": warn_cnt,
                "cpu_weight": cpu_weight,
                "ram_weight": ram_weight,
                "category_en": cat_en,
                "category_tr": cat_tr,
                "reason_en": reason_en,
                "reason_tr": reason_tr,
            })

    total_cpu_w = sum(p["cpu_weight"] for p in raw_plugins) or 1.0
    total_ram_w = sum(p["ram_weight"] for p in raw_plugins) or 1.0

    # Estimate how much of total server CPU/RAM belongs to plugins vs Minecraft Core
    # Even with many plugins, MC core takes at least ~45% CPU & ~55% RAM.
    plugin_cpu_pool_ratio = min(0.55, len(raw_plugins) * 0.07) if raw_plugins else 0.0
    plugin_ram_pool_ratio = min(0.45, len(raw_plugins) * 0.055) if raw_plugins else 0.0

    eff_cpu = float(cpu_pct or 0.0)
    eff_ram = float(ram_mb or 0.0)
    ram_max_mb = max(512.0, float(ram_max_gb or 4) * 1024.0)

    # When server is offline, still show relative impact % and estimated idle footprint
    ref_cpu = eff_cpu if (server_running and eff_cpu > 0.5) else min(60.0, sum(p["cpu_weight"] for p in raw_plugins) * 1.4)
    ref_ram = eff_ram if (server_running and eff_ram > 30.0) else min(ram_max_mb * 0.4, sum(p["ram_weight"] for p in raw_plugins) * 18.0 + 350.0)

    plugin_cpu_budget = ref_cpu * plugin_cpu_pool_ratio
    plugin_ram_budget = ref_ram * plugin_ram_pool_ratio

    plugins_out = []
    for p in raw_plugins:
        cpu_share = p["cpu_weight"] / total_cpu_w
        ram_share = p["ram_weight"] / total_ram_w
        est_cpu = round(plugin_cpu_budget * cpu_share, 1)
        est_ram = round(plugin_ram_budget * ram_share, 1)
        share_pct = round(((cpu_share * 0.65) + (ram_share * 0.35)) * 100.0, 1)

        if p["error_count"] >= 3 or p["cpu_weight"] >= 9.0:
            impact = "critical"
        elif p["error_count"] >= 1 or p["cpu_weight"] >= 6.5:
            impact = "high"
        elif p["cpu_weight"] >= 4.0:
            impact = "medium"
        else:
            impact = "low"

        plugins_out.append({
            "name": p["name"],
            "filename": p["filename"],
            "kind": p["kind"],
            "version": p["version"],
            "jar_size_mb": p["jar_size_mb"],
            "data_size_mb": p["data_size_mb"],
            "class_count": p["class_count"],
            "est_cpu_pct": est_cpu,
            "est_ram_mb": est_ram,
            "share_pct": share_pct,
            "error_count": p["error_count"],
            "warn_count": p["warn_count"],
            "impact": impact,
            "category_en": p["category_en"],
            "category_tr": p["category_tr"],
            "reason_en": p["reason_en"],
            "reason_tr": p["reason_tr"],
        })

    plugins_out.sort(key=lambda x: (x["error_count"] > 0, x["share_pct"], x["est_ram_mb"]), reverse=True)

    # Server Health Score (0 - 100)
    score = 100
    cur_tps = float(tps if tps is not None else 20.0)
    if server_running:
        if cur_tps < 19.5:
            score -= int((20.0 - cur_tps) * 6.5)
        if eff_cpu > 75:
            score -= int((eff_cpu - 75) * 0.8)
        ram_pct = (eff_ram / ram_max_mb) * 100.0
        if ram_pct > 80:
            score -= int((ram_pct - 80) * 1.1)
    total_plugin_errors = sum(p["error_count"] for p in plugins_out)
    score -= min(25, total_plugin_errors * 4)
    health_score = max(10, min(100, score))

    # Actionable bilingual recommendations
    recs = []
    if server_running and cur_tps < 17.5:
        recs.append({
            "severity": "error",
            "en": f"TPS dropped to {cur_tps:.1f}/20. Consider disabling heavy plugins or reducing view-distance in Server Properties.",
            "tr": f"TPS değeri {cur_tps:.1f}/20 seviyesine düştü. Ağır eklentileri devre dışı bırakmayı veya Sunucu Ayarları'ndan görüş mesafesini düşürmeyi deneyin.",
        })
    if server_running and (eff_ram / ram_max_mb) > 0.85:
        recs.append({
            "severity": "warn",
            "en": f"RAM usage is above 85% ({round(eff_ram)} MB / {round(ram_max_mb)} MB). Increase Maximum RAM (-Xmx) to prevent GC lag spikes.",
            "tr": f"RAM kullanımı %85'in üzerinde ({round(eff_ram)} MB / {round(ram_max_mb)} MB). GC takılmalarını önlemek için Maksimum RAM (-Xmx) değerini artırın.",
        })
    for p in plugins_out:
        if p["error_count"] > 0:
            recs.append({
                "severity": "error",
                "en": f"Plugin '{p['name']}' threw {p['error_count']} error(s) in console logs. Updating or disabling it can improve stability.",
                "tr": f"'{p['name']}' eklentisi konsolda {p['error_count']} hata üretti. Güncellemek veya devre dışı bırakmak kararlılığı artırır.",
            })
            break
    heavy = [p for p in plugins_out if p["impact"] in ("high", "critical")]
    if heavy:
        names = ", ".join(p["name"] for p in heavy[:3])
        recs.append({
            "severity": "warn",
            "en": f"Highest performance impact plugins detected: {names}.",
            "tr": f"En yüksek performans tüketimine sahip eklentiler tespit edildi: {names}.",
        })
    if not recs:
        recs.append({
            "severity": "info",
            "en": "Server performance looks healthy! No heavy bottlenecks or plugin errors detected.",
            "tr": "Sunucu performansı sağlıklı görünüyor! Ağır bir darboğaz veya eklenti hatası tespit edilmedi.",
        })

    return {
        "success": True,
        "server_running": bool(server_running),
        "tps": round(cur_tps, 1),
        "mspt": round(float(mspt or 14.0), 1),
        "cpu_pct": round(eff_cpu, 1),
        "ram_mb": round(eff_ram, 1),
        "ram_max_mb": round(ram_max_mb, 1),
        "health_score": health_score,
        "core_cpu_pct": round(max(0.0, ref_cpu - plugin_cpu_budget), 1),
        "core_ram_mb": round(max(0.0, ref_ram - plugin_ram_budget), 1),
        "plugin_count": len(plugins_out),
        "plugins": plugins_out,
        "recommendations": recs,
    }
