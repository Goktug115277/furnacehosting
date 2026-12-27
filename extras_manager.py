import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime


APP_VERSION = "1.5.1"
GITHUB_LATEST_RELEASE_API = "https://api.github.com/repos/Goktug115277/furnacehosting/releases/latest"
GITHUB_RELEASES_PAGE = "https://github.com/Goktug115277/furnacehosting/releases/latest"

SERVER_SOFTWARE_CATALOG = [
    {"id": "Paper", "group": "plugins", "mode": "plugin", "primary_dir": "plugins", "loaders": ["paper", "purpur", "spigot", "bukkit", "folia"], "cf_class": 5, "cf_loader": None, "is_proxy": False, "supports_geyser": True},
    {"id": "Purpur", "group": "plugins", "mode": "plugin", "primary_dir": "plugins", "loaders": ["purpur", "paper", "spigot", "bukkit", "folia"], "cf_class": 5, "cf_loader": None, "is_proxy": False, "supports_geyser": True},
    {"id": "Folia", "group": "plugins", "mode": "plugin", "primary_dir": "plugins", "loaders": ["folia", "paper", "purpur"], "cf_class": 5, "cf_loader": None, "is_proxy": False, "supports_geyser": True},
    {"id": "Pufferfish", "group": "plugins", "mode": "plugin", "primary_dir": "plugins", "loaders": ["paper", "purpur", "spigot", "bukkit"], "cf_class": 5, "cf_loader": None, "is_proxy": False, "supports_geyser": True},
    {"id": "Spigot", "group": "plugins", "mode": "plugin", "primary_dir": "plugins", "loaders": ["spigot", "bukkit", "paper"], "cf_class": 5, "cf_loader": None, "is_proxy": False, "supports_geyser": True},
    {"id": "Vanilla", "group": "vanilla", "mode": "vanilla", "primary_dir": "plugins", "loaders": ["paper", "spigot", "bukkit"], "cf_class": 5, "cf_loader": None, "is_proxy": False, "supports_geyser": False},
    {"id": "Fabric", "group": "mods", "mode": "mod", "primary_dir": "mods", "loaders": ["fabric"], "cf_class": 6, "cf_loader": 4, "is_proxy": False, "supports_geyser": True},
    {"id": "Forge", "group": "mods", "mode": "mod", "primary_dir": "mods", "loaders": ["forge"], "cf_class": 6, "cf_loader": 1, "is_proxy": False, "supports_geyser": False},
    {"id": "NeoForge", "group": "mods", "mode": "mod", "primary_dir": "mods", "loaders": ["neoforge", "forge"], "cf_class": 6, "cf_loader": 6, "is_proxy": False, "supports_geyser": False},
    {"id": "Quilt", "group": "mods", "mode": "mod", "primary_dir": "mods", "loaders": ["quilt", "fabric"], "cf_class": 6, "cf_loader": 5, "is_proxy": False, "supports_geyser": False},
    {"id": "Mohist", "group": "hybrid", "mode": "hybrid", "primary_dir": "mods", "loaders": ["forge", "paper", "spigot", "bukkit"], "cf_class": 6, "cf_loader": 1, "is_proxy": False, "supports_geyser": True},
    {"id": "Arclight", "group": "hybrid", "mode": "hybrid", "primary_dir": "mods", "loaders": ["forge", "neoforge", "fabric", "paper", "spigot", "bukkit"], "cf_class": 6, "cf_loader": 1, "is_proxy": False, "supports_geyser": True},
    {"id": "Velocity", "group": "proxy", "mode": "plugin", "primary_dir": "plugins", "loaders": ["velocity"], "cf_class": 5, "cf_loader": None, "is_proxy": True, "supports_geyser": True},
    {"id": "Waterfall", "group": "proxy", "mode": "plugin", "primary_dir": "plugins", "loaders": ["waterfall", "bungeecord"], "cf_class": 5, "cf_loader": None, "is_proxy": True, "supports_geyser": True},
]

SERVER_TEMPLATES = {
    "survival_smp": {
        "id": "survival_smp",
        "name_en": "Survival SMP Starter",
        "name_tr": "Hazır Survival SMP Paketi",
        "desc_en": "Paper server with EssentialsX, LuckPerms, Vault, ViaVersion, SkinsRestorer & Chunky",
        "desc_tr": "Paper sunucusu + EssentialsX, LuckPerms, Vault, ViaVersion, SkinsRestorer ve Chunky otomatik kurulu",
        "software": "Paper",
        "mode": "plugin",
        "items": ["EssentialsX", "LuckPerms", "Vault", "ViaVersion", "SkinsRestorer", "Chunky"],
    },
    "performance_pack": {
        "id": "performance_pack",
        "name_en": "Lag-Free Performance Pack",
        "name_tr": "Lagsız Performans Paketi",
        "desc_en": "Purpur server with Spark profiler & Chunky world pregenerator",
        "desc_tr": "Purpur sunucusu + Spark performans profilleyici ve Chunky harita ön-yükleyici",
        "software": "Purpur",
        "mode": "plugin",
        "items": ["spark", "Chunky", "ViaVersion"],
    },
    "fabric_starter": {
        "id": "fabric_starter",
        "name_en": "Modded Fabric Starter",
        "name_tr": "Modlu Fabric Başlangıç Paketi",
        "desc_en": "Fabric server with Fabric API, Lithium, FerriteCore & Simple Voice Chat",
        "desc_tr": "Fabric sunucusu + Fabric API, Lithium, FerriteCore ve Simple Voice Chat otomatik kurulu",
        "software": "Fabric",
        "mode": "mod",
        "items": ["Fabric API", "Lithium", "FerriteCore", "Simple Voice Chat"],
    },
}


def get_software_profile(software):
    low = str(software or "").strip().lower()
    if "neoforge" in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "NeoForge"))
    if "forge" in low and "mohist" not in low and "arclight" not in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Forge"))
    if "fabric" in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Fabric"))
    if "quilt" in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Quilt"))
    if "mohist" in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Mohist"))
    if "arclight" in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Arclight"))
    if "folia" in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Folia"))
    if "pufferfish" in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Pufferfish"))
    if "purpur" in low and "paper" not in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Purpur"))
    if "spigot" in low and "paper" not in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Spigot"))
    if "velocity" in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Velocity"))
    if "waterfall" in low or "bungee" in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Waterfall"))
    if "vanilla" in low:
        return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Vanilla"))
    return dict(next(x for x in SERVER_SOFTWARE_CATALOG if x["id"] == "Paper"))


def _http_get_json(url, open_url_fn, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": f"FurnaceHosting/{APP_VERSION}"})
    with open_url_fn(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _download_file(url, dest_path, open_url_fn, log_cb=None, msg_l_fn=None, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": f"FurnaceHosting/{APP_VERSION}"})
    msg_l = msg_l_fn or (lambda en, tr: en)
    with open_url_fn(req, timeout=timeout) as resp, open(dest_path, "wb") as out_f:
        total = int(resp.headers.get("Content-Length") or 0)
        dl = 0
        last_p = 0
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            out_f.write(chunk)
            dl += len(chunk)
            if total > 0 and log_cb:
                p = int((dl / total) * 100)
                if p >= last_p + 25:
                    last_p = p
                    log_cb(msg_l(
                        f"[Furnace Hosting] Downloaded: {p}% ({round(dl / (1024 * 1024), 1)} MB)",
                        f"[Furnace Hosting] İndirildi: %{p} ({round(dl / (1024 * 1024), 1)} MB)",
                    ))


def _resolve_papermc_project_url(project, version, open_url_fn):
    try:
        if project in ("velocity", "waterfall") or not version:
            proj_data = _http_get_json(f"https://api.papermc.io/v2/projects/{project}", open_url_fn, timeout=6)
            versions = proj_data.get("versions") or []
            if not versions:
                return None
            target_ver = versions[-1]
        else:
            target_ver = version
        builds_data = _http_get_json(
            f"https://api.papermc.io/v2/projects/{project}/versions/{urllib.parse.quote(target_ver)}/builds",
            open_url_fn,
            timeout=6,
        )
        builds = builds_data.get("builds") or []
        if not builds:
            return None
        latest = builds[-1]
        build_num = latest.get("build")
        app_dl = (latest.get("downloads") or {}).get("application") or {}
        fname = app_dl.get("name")
        if build_num and fname:
            return f"https://api.papermc.io/v2/projects/{project}/versions/{urllib.parse.quote(target_ver)}/builds/{build_num}/downloads/{urllib.parse.quote(fname)}"
    except Exception:
        pass
    return None


def _resolve_purpur_url(version, open_url_fn):
    try:
        test_url = f"https://api.purpurmc.org/v2/purpur/{urllib.parse.quote(version)}/latest/download"
        req = urllib.request.Request(test_url, headers={"User-Agent": f"FurnaceHosting/{APP_VERSION}"}, method="HEAD")
        with open_url_fn(req, timeout=5) as resp:
            if resp.status == 200:
                return test_url
    except Exception:
        pass
    return None


def _resolve_fabric_launcher_url(version, open_url_fn):
    try:
        loaders = _http_get_json(
            f"https://meta.fabricmc.net/v2/versions/loader/{urllib.parse.quote(version)}",
            open_url_fn,
            timeout=6,
        )
        installers = _http_get_json("https://meta.fabricmc.net/v2/versions/installer", open_url_fn, timeout=6)
        if not loaders or not installers:
            return None
        loader_obj = next((x for x in loaders if (x.get("loader") or {}).get("stable")), loaders[0])
        loader_ver = (loader_obj.get("loader") or {}).get("version")
        inst_obj = next((x for x in installers if x.get("stable")), installers[0])
        inst_ver = inst_obj.get("version")
        if loader_ver and inst_ver:
            return f"https://meta.fabricmc.net/v2/versions/loader/{urllib.parse.quote(version)}/{urllib.parse.quote(loader_ver)}/{urllib.parse.quote(inst_ver)}/server/jar"
    except Exception:
        pass
    return None


def _resolve_mohist_url(version, open_url_fn):
    try:
        data = _http_get_json(
            f"https://mohistmc.com/api/v2/projects/mohist/{urllib.parse.quote(version)}/builds",
            open_url_fn,
            timeout=6,
        )
        builds = data.get("builds") or []
        if builds:
            url = builds[-1].get("url")
            if url:
                return url
    except Exception:
        pass
    return None


def _resolve_arclight_url(version, open_url_fn):
    try:
        releases = _http_get_json(
            "https://api.github.com/repos/IzzelAliz/Arclight/releases?per_page=15",
            open_url_fn,
            timeout=7,
        )
        for rel in releases:
            for asset in rel.get("assets") or []:
                name = str(asset.get("name") or "").lower()
                if name.endswith(".jar") and version.lower() in name and "sources" not in name:
                    return asset.get("browser_download_url")
    except Exception:
        pass
    return None


def _resolve_pufferfish_url(version, open_url_fn):
    parts = version.split(".")
    minor = ".".join(parts[:2]) if len(parts) >= 2 else version
    try:
        data = _http_get_json(
            f"https://ci.pufferfish.host/job/Pufferfish-{urllib.parse.quote(minor)}/lastSuccessfulBuild/api/json",
            open_url_fn,
            timeout=6,
        )
        for art in data.get("artifacts") or []:
            rel = str(art.get("relativePath") or "")
            if rel.endswith(".jar"):
                return f"https://ci.pufferfish.host/job/Pufferfish-{urllib.parse.quote(minor)}/lastSuccessfulBuild/artifact/{rel}"
    except Exception:
        pass
    return None


def _resolve_spigot_url(version, open_url_fn):
    try:
        test_url = f"https://download.getbukkit.org/spigot/spigot-{urllib.parse.quote(version)}.jar"
        req = urllib.request.Request(test_url, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD")
        with open_url_fn(req, timeout=5) as resp:
            if resp.status == 200:
                return test_url
    except Exception:
        pass
    return None


def _resolve_vanilla_url(version, open_url_fn):
    try:
        manifest = _http_get_json("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json", open_url_fn, timeout=6)
        for v in manifest.get("versions") or []:
            if v.get("id") == version:
                v_data = _http_get_json(v["url"], open_url_fn, timeout=6)
                return ((v_data.get("downloads") or {}).get("server") or {}).get("url")
    except Exception:
        pass
    return "https://piston-data.mojang.com/v1/objects/8dd1a28015f51b1803213892b50b7b4fc76e594d/server.jar"


def _install_forge_server(srv_folder, version, java_path, open_url_fn, log_cb=None, msg_l_fn=None):
    msg_l = msg_l_fn or (lambda en, tr: en)
    promos = _http_get_json("https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json", open_url_fn, timeout=8)
    promo_map = promos.get("promos") or {}
    forge_ver = promo_map.get(f"{version}-recommended") or promo_map.get(f"{version}-latest")
    if not forge_ver:
        raise ValueError(msg_l(f"No Forge build found for Minecraft {version}", f"Minecraft {version} için Forge sürümü bulunamadı"))
    full_ver = f"{version}-{forge_ver}"
    inst_url = f"https://maven.minecraftforge.net/net/minecraftforge/forge/{full_ver}/forge-{full_ver}-installer.jar"
    inst_path = os.path.join(srv_folder, f"forge-{full_ver}-installer.jar")
    if log_cb:
        log_cb(msg_l(f"[Furnace Hosting] Downloading Forge {full_ver} installer...", f"[Furnace Hosting] Forge {full_ver} kurucusu indiriliyor..."))
    _download_file(inst_url, inst_path, open_url_fn, log_cb=log_cb, msg_l_fn=msg_l_fn, timeout=90)
    if log_cb:
        log_cb(msg_l("[Furnace Hosting] Running Forge server installer (may take 30-60s)...", "[Furnace Hosting] Forge sunucu kurulumu çalıştırılıyor (30-60 sn sürebilir)..."))
    c_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(
        [java_path, "-jar", inst_path, "--installServer"],
        cwd=srv_folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=240,
        creationflags=c_flags,
    )
    try:
        os.remove(inst_path)
    except Exception:
        pass
    if proc.returncode != 0:
        raise RuntimeError(msg_l("Forge installer failed", "Forge kurulumu başarısız oldu") + ": " + (proc.stdout or "")[-300:])


def _install_neoforge_server(srv_folder, version, java_path, open_url_fn, log_cb=None, msg_l_fn=None):
    msg_l = msg_l_fn or (lambda en, tr: en)
    data = _http_get_json("https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge", open_url_fn, timeout=8)
    versions = data.get("versions") or []
    parts = version.split(".")
    if len(parts) >= 2 and parts[0] == "1":
        minor = parts[1]
        patch = parts[2] if len(parts) >= 3 else "0"
        prefix = f"{minor}.{patch}."
        prefix_minor = f"{minor}."
    else:
        prefix = f"{version}."
        prefix_minor = version
    matches = [v for v in versions if str(v).startswith(prefix)]
    if not matches:
        matches = [v for v in versions if str(v).startswith(prefix_minor)]
    if not matches:
        raise ValueError(msg_l(f"No NeoForge build found for Minecraft {version}", f"Minecraft {version} için NeoForge sürümü bulunamadı"))
    nf_ver = matches[-1]
    inst_url = f"https://maven.neoforged.net/releases/net/neoforged/neoforge/{nf_ver}/neoforge-{nf_ver}-installer.jar"
    inst_path = os.path.join(srv_folder, f"neoforge-{nf_ver}-installer.jar")
    if log_cb:
        log_cb(msg_l(f"[Furnace Hosting] Downloading NeoForge {nf_ver} installer...", f"[Furnace Hosting] NeoForge {nf_ver} kurucusu indiriliyor..."))
    _download_file(inst_url, inst_path, open_url_fn, log_cb=log_cb, msg_l_fn=msg_l_fn, timeout=90)
    if log_cb:
        log_cb(msg_l("[Furnace Hosting] Running NeoForge server installer...", "[Furnace Hosting] NeoForge sunucu kurulumu çalıştırılıyor..."))
    c_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(
        [java_path, "-jar", inst_path, "--installServer"],
        cwd=srv_folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=240,
        creationflags=c_flags,
    )
    try:
        os.remove(inst_path)
    except Exception:
        pass
    if proc.returncode != 0:
        raise RuntimeError(msg_l("NeoForge installer failed", "NeoForge kurulumu başarısız oldu") + ": " + (proc.stdout or "")[-300:])


def _install_quilt_server(srv_folder, version, java_path, open_url_fn, log_cb=None, msg_l_fn=None):
    msg_l = msg_l_fn or (lambda en, tr: en)
    installers = _http_get_json("https://meta.quiltmc.org/v3/versions/installer", open_url_fn, timeout=6)
    if not installers:
        raise ValueError("Quilt installer list unavailable")
    inst_url = installers[0].get("url")
    if not inst_url:
        raise ValueError("Quilt installer URL unavailable")
    inst_path = os.path.join(srv_folder, "quilt-installer.jar")
    if log_cb:
        log_cb(msg_l("[Furnace Hosting] Downloading Quilt server installer...", "[Furnace Hosting] Quilt sunucu kurucusu indiriliyor..."))
    _download_file(inst_url, inst_path, open_url_fn, log_cb=log_cb, msg_l_fn=msg_l_fn, timeout=60)
    c_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(
        [java_path, "-jar", inst_path, "install", "server", version, "--download-server", f"--install-dir={srv_folder}"],
        cwd=srv_folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=180,
        creationflags=c_flags,
    )
    try:
        os.remove(inst_path)
    except Exception:
        pass
    if proc.returncode != 0:
        raise RuntimeError(msg_l("Quilt installer failed", "Quilt kurulumu başarısız oldu") + ": " + (proc.stdout or "")[-300:])


def has_installed_server_core(srv_folder, software):
    prof = get_software_profile(software)
    sid = prof["id"]
    if sid in ("Forge", "NeoForge"):
        args_name = "win_args.txt" if os.name == "nt" else "unix_args.txt"
        if glob.glob(os.path.join(srv_folder, "libraries", "net", "minecraftforge", "forge", "*", args_name)):
            return True
        if glob.glob(os.path.join(srv_folder, "libraries", "net", "neoforged", "neoforge", "*", args_name)):
            return True
        if glob.glob(os.path.join(srv_folder, "forge-*.jar")):
            return True
    if sid == "Quilt" and os.path.isfile(os.path.join(srv_folder, "quilt-server-launch.jar")):
        return True
    return os.path.isfile(os.path.join(srv_folder, "server.jar"))


def resolve_launch_tail_args(srv_folder, software):
    prof = get_software_profile(software)
    sid = prof["id"]
    if sid in ("Forge", "NeoForge"):
        args_name = "win_args.txt" if os.name == "nt" else "unix_args.txt"
        nf_args = glob.glob(os.path.join(srv_folder, "libraries", "net", "neoforged", "neoforge", "*", args_name))
        if nf_args:
            rel = os.path.relpath(sorted(nf_args)[-1], srv_folder)
            return [f"@{rel}", "nogui"]
        fg_args = glob.glob(os.path.join(srv_folder, "libraries", "net", "minecraftforge", "forge", "*", args_name))
        if fg_args:
            rel = os.path.relpath(sorted(fg_args)[-1], srv_folder)
            return [f"@{rel}", "nogui"]
        legacy_jars = [p for p in glob.glob(os.path.join(srv_folder, "forge-*.jar")) if "installer" not in os.path.basename(p).lower()]
        if legacy_jars:
            return ["-jar", os.path.basename(sorted(legacy_jars)[-1]), "nogui"]
    if sid == "Quilt" and os.path.isfile(os.path.join(srv_folder, "quilt-server-launch.jar")):
        return ["-jar", "quilt-server-launch.jar", "nogui"]
    if prof.get("is_proxy"):
        return ["-jar", "server.jar"]
    return ["-jar", "server.jar", "nogui"]


def prepare_server_core(srv_folder, software, version, java_path, open_url_fn, log_cb=None, msg_l_fn=None):
    prof = get_software_profile(software)
    sid = prof["id"]
    msg_l = msg_l_fn or (lambda en, tr: en)
    os.makedirs(srv_folder, exist_ok=True)
    if prof["mode"] in ("mod", "hybrid"):
        os.makedirs(os.path.join(srv_folder, "mods"), exist_ok=True)
    if prof["mode"] in ("plugin", "hybrid"):
        os.makedirs(os.path.join(srv_folder, "plugins"), exist_ok=True)

    if sid == "Forge":
        _install_forge_server(srv_folder, version, java_path, open_url_fn, log_cb=log_cb, msg_l_fn=msg_l_fn)
        return
    if sid == "NeoForge":
        _install_neoforge_server(srv_folder, version, java_path, open_url_fn, log_cb=log_cb, msg_l_fn=msg_l_fn)
        return
    if sid == "Quilt":
        _install_quilt_server(srv_folder, version, java_path, open_url_fn, log_cb=log_cb, msg_l_fn=msg_l_fn)
        return

    dl_url = None
    if sid == "Paper":
        dl_url = _resolve_papermc_project_url("paper", version, open_url_fn) or _resolve_purpur_url(version, open_url_fn)
    elif sid == "Purpur":
        dl_url = _resolve_purpur_url(version, open_url_fn) or _resolve_papermc_project_url("paper", version, open_url_fn)
    elif sid == "Folia":
        dl_url = _resolve_papermc_project_url("folia", version, open_url_fn) or _resolve_papermc_project_url("paper", version, open_url_fn)
    elif sid == "Pufferfish":
        dl_url = _resolve_pufferfish_url(version, open_url_fn) or _resolve_papermc_project_url("paper", version, open_url_fn)
    elif sid == "Spigot":
        dl_url = _resolve_spigot_url(version, open_url_fn) or _resolve_papermc_project_url("paper", version, open_url_fn)
    elif sid == "Fabric":
        dl_url = _resolve_fabric_launcher_url(version, open_url_fn)
    elif sid == "Mohist":
        dl_url = _resolve_mohist_url(version, open_url_fn)
    elif sid == "Arclight":
        dl_url = _resolve_arclight_url(version, open_url_fn)
    elif sid == "Velocity":
        dl_url = _resolve_papermc_project_url("velocity", version, open_url_fn)
    elif sid == "Waterfall":
        dl_url = _resolve_papermc_project_url("waterfall", version, open_url_fn)
    elif sid == "Vanilla":
        dl_url = _resolve_vanilla_url(version, open_url_fn)

    if not dl_url:
        if sid in ("Fabric", "Mohist", "Arclight", "Velocity", "Waterfall"):
            raise ValueError(msg_l(
                f"No compatible {sid} build found for Minecraft {version}.",
                f"Minecraft {version} için uyumlu {sid} sürümü bulunamadı.",
            ))
        dl_url = _resolve_vanilla_url(version, open_url_fn)

    if log_cb:
        log_cb(msg_l(
            f"[Furnace Hosting] Downloading {sid} ({version}) server core...",
            f"[Furnace Hosting] {sid} ({version}) sunucu çekirdeği indiriliyor...",
        ))
    server_jar = os.path.join(srv_folder, "server.jar")
    _download_file(dl_url, server_jar, open_url_fn, log_cb=log_cb, msg_l_fn=msg_l_fn, timeout=90)


def get_bedrock_status(srv_folder, software):
    prof = get_software_profile(software)
    target_dir = os.path.join(srv_folder, "mods" if prof["id"] == "Fabric" else "plugins")
    geyser = False
    floodgate = False
    if os.path.isdir(target_dir):
        for fn in os.listdir(target_dir):
            fl = fn.lower()
            if fl.endswith(".jar") and "geyser" in fl:
                geyser = True
            if fl.endswith(".jar") and "floodgate" in fl:
                floodgate = True
    return {
        "supported": bool(prof.get("supports_geyser")),
        "installed": geyser and floodgate,
        "geyser": geyser,
        "floodgate": floodgate,
        "target_dir": "mods" if prof["id"] == "Fabric" else "plugins",
    }


def install_bedrock_geyser(srv_folder, software, open_url_fn, msg_l_fn=None):
    msg_l = msg_l_fn or (lambda en, tr: en)
    prof = get_software_profile(software)
    if not prof.get("supports_geyser"):
        return {
            "success": False,
            "error": msg_l(
                f"GeyserMC Bedrock support is available on Paper, Purpur, Spigot, Folia, Fabric, Velocity, and Waterfall (not {prof['id']}).",
                f"GeyserMC Bedrock desteği Paper, Purpur, Spigot, Folia, Fabric, Velocity ve Waterfall üzerinde desteklenir ({prof['id']} desteklemez).",
            ),
        }
    sid = prof["id"]
    if sid == "Fabric":
        dl_key = "fabric"
        target_dir = os.path.join(srv_folder, "mods")
        g_name = "Geyser-Fabric.jar"
        f_name = "floodgate-fabric.jar"
    elif sid == "Velocity":
        dl_key = "velocity"
        target_dir = os.path.join(srv_folder, "plugins")
        g_name = "Geyser-Velocity.jar"
        f_name = "floodgate-velocity.jar"
    elif sid == "Waterfall":
        dl_key = "bungeecord"
        target_dir = os.path.join(srv_folder, "plugins")
        g_name = "Geyser-BungeeCord.jar"
        f_name = "floodgate-bungee.jar"
    else:
        dl_key = "spigot"
        target_dir = os.path.join(srv_folder, "plugins")
        g_name = "Geyser-Spigot.jar"
        f_name = "floodgate-spigot.jar"

    os.makedirs(target_dir, exist_ok=True)
    try:
        g_url = f"https://download.geysermc.org/v2/projects/geyser/versions/latest/builds/latest/downloads/{dl_key}"
        f_url = f"https://download.geysermc.org/v2/projects/floodgate/versions/latest/builds/latest/downloads/{dl_key}"
        _download_file(g_url, os.path.join(target_dir, g_name), open_url_fn, timeout=60)
        try:
            _download_file(f_url, os.path.join(target_dir, f_name), open_url_fn, timeout=60)
        except Exception:
            pass
        return {
            "success": True,
            "message": msg_l(
                f"GeyserMC & Floodgate installed into {os.path.basename(target_dir)}/! Bedrock players can join on UDP port 19132 after restart.",
                f"GeyserMC & Floodgate {os.path.basename(target_dir)}/ klasörüne kuruldu! Yeniden başlatınca mobil/Bedrock oyuncuları katılabilir.",
            ),
            "status": get_bedrock_status(srv_folder, software),
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def remove_bedrock_geyser(srv_folder, software):
    prof = get_software_profile(software)
    target_dir = os.path.join(srv_folder, "mods" if prof["id"] == "Fabric" else "plugins")
    removed = []
    if os.path.isdir(target_dir):
        for fn in list(os.listdir(target_dir)):
            fl = fn.lower()
            if (fl.endswith(".jar") or fl.endswith(".jar.disabled")) and ("geyser" in fl or "floodgate" in fl):
                try:
                    os.remove(os.path.join(target_dir, fn))
                    removed.append(fn)
                except Exception:
                    pass
    return {"success": True, "removed": removed, "status": get_bedrock_status(srv_folder, software)}


def search_modrinth_modpacks(query, open_url_fn):
    q = str(query or "").strip()
    facets = '[["project_type:modpack"]]'
    if q:
        url = f"https://api.modrinth.com/v2/search?query={urllib.parse.quote(q)}&facets={urllib.parse.quote(facets)}&limit=16"
    else:
        url = f"https://api.modrinth.com/v2/search?facets={urllib.parse.quote(facets)}&index=downloads&limit=14"
    try:
        data = _http_get_json(url, open_url_fn, timeout=8)
        items = []
        for h in data.get("hits") or []:
            items.append({
                "id": h.get("project_id"),
                "slug": h.get("slug", ""),
                "title": h.get("title") or h.get("slug") or "Modpack",
                "description": h.get("description", ""),
                "icon_url": h.get("icon_url", ""),
                "downloads": h.get("downloads", 0),
                "author": h.get("author", ""),
                "versions": (h.get("versions") or [])[-3:],
                "categories": h.get("categories") or [],
            })
        return {"success": True, "results": items}
    except Exception as e:
        return {"success": False, "error": str(e), "results": []}


def install_modrinth_modpack(srv_folder, project_id, open_url_fn, log_cb=None, msg_l_fn=None):
    msg_l = msg_l_fn or (lambda en, tr: en)
    try:
        vers = _http_get_json(
            f"https://api.modrinth.com/v2/project/{urllib.parse.quote(str(project_id))}/version",
            open_url_fn,
            timeout=8,
        )
        if not vers:
            return {"success": False, "error": msg_l("No modpack release found.", "Modpaketi sürümü bulunamadı.")}
        chosen = vers[0]
        files = chosen.get("files") or []
        mrpack = next((f for f in files if str(f.get("filename") or "").lower().endswith(".mrpack")), None)
        if not mrpack or not mrpack.get("url"):
            return {"success": False, "error": msg_l("No .mrpack file available for this modpack.", "Bu modpaketi için .mrpack dosyası bulunamadı.")}

        tmp_dir = tempfile.mkdtemp(prefix="fh_mrpack_")
        try:
            mrpack_path = os.path.join(tmp_dir, "pack.mrpack")
            if log_cb:
                log_cb(msg_l("[Modpack] Downloading .mrpack archive...", "[Modpaketi] .mrpack arşivi indiriliyor..."))
            _download_file(mrpack["url"], mrpack_path, open_url_fn, timeout=90)

            real_srv = os.path.realpath(srv_folder)
            os.makedirs(os.path.join(real_srv, "mods"), exist_ok=True)
            detected_mc = None
            detected_software = None
            downloaded_count = 0

            with zipfile.ZipFile(mrpack_path, "r") as zf:
                index_data = json.loads(zf.read("modrinth.index.json").decode("utf-8"))
                deps = index_data.get("dependencies") or {}
                detected_mc = deps.get("minecraft")
                if "neoforge" in deps:
                    detected_software = "NeoForge"
                elif "forge" in deps:
                    detected_software = "Forge"
                elif "quilt-loader" in deps:
                    detected_software = "Quilt"
                elif "fabric-loader" in deps:
                    detected_software = "Fabric"

                pack_files = index_data.get("files") or []
                for entry in pack_files:
                    env = entry.get("env") or {}
                    if str(env.get("server") or "").lower() == "unsupported":
                        continue
                    rel_path = str(entry.get("path") or "").replace("\\", "/").lstrip("/")
                    if not rel_path or ".." in rel_path.split("/"):
                        continue
                    dl_urls = entry.get("downloads") or []
                    if not dl_urls:
                        continue
                    dest = os.path.realpath(os.path.join(real_srv, rel_path))
                    if os.path.commonpath([real_srv, dest]) != real_srv:
                        continue
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    try:
                        _download_file(dl_urls[0], dest, open_url_fn, timeout=45)
                        downloaded_count += 1
                    except Exception:
                        pass

                for member in zf.namelist():
                    norm = member.replace("\\", "/")
                    prefix = None
                    if norm.startswith("overrides/"):
                        prefix = "overrides/"
                    elif norm.startswith("server-overrides/"):
                        prefix = "server-overrides/"
                    if not prefix or norm.endswith("/"):
                        continue
                    rel = norm[len(prefix):].lstrip("/")
                    if not rel or ".." in rel.split("/"):
                        continue
                    dest = os.path.realpath(os.path.join(real_srv, rel))
                    if os.path.commonpath([real_srv, dest]) != real_srv:
                        continue
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    with zf.open(member) as src, open(dest, "wb") as dst:
                        shutil.copyfileobj(src, dst)

            return {
                "success": True,
                "downloaded_count": downloaded_count,
                "detected_mc": detected_mc,
                "detected_software": detected_software,
                "message": msg_l(
                    f"Modpack installed ({downloaded_count} server mods/files). Core updated to {detected_software or 'Fabric'} {detected_mc or ''}.",
                    f"Modpaketi kuruldu ({downloaded_count} sunucu modu/dosyası). Çekirdek {detected_software or 'Fabric'} {detected_mc or ''} olarak ayarlandı.",
                ),
            }
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    except Exception as e:
        return {"success": False, "error": str(e)}


def send_discord_webhook(webhook_url, title, description, color=0xFF6B00, fields=None, open_url_fn=None):
    url = str(webhook_url or "").strip()
    if not (url.startswith("https://discord.com/api/webhooks/") or url.startswith("https://discordapp.com/api/webhooks/")):
        return {"success": False, "error": "Invalid Discord webhook URL"}
    embed = {
        "title": str(title)[:240],
        "description": str(description)[:1800],
        "color": int(color),
        "footer": {"text": "Furnace Hosting"},
        "timestamp": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if fields:
        embed["fields"] = fields[:8]
    payload = json.dumps({"username": "Furnace Hosting", "embeds": [embed]}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "User-Agent": f"FurnaceHosting/{APP_VERSION}",
        },
        method="POST",
    )
    opener = open_url_fn or urllib.request.urlopen
    try:
        with opener(req, timeout=8) as resp:
            return {"success": resp.status in (200, 204)}
    except Exception as e:
        return {"success": False, "error": str(e)}


def _parse_semver(tag):
    nums = [int(x) for x in re.findall(r"\d+", str(tag or ""))[:3]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def is_msix_package():
    if os.name != "nt":
        return False
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.GetCurrentPackageFullName.argtypes = [ctypes.POINTER(ctypes.c_uint32), ctypes.c_wchar_p]
        k32.GetCurrentPackageFullName.restype = ctypes.c_long
        length = ctypes.c_uint32(0)
        rc = k32.GetCurrentPackageFullName(ctypes.byref(length), None)
        if rc == 122 and length.value > 0:
            buf = ctypes.create_unicode_buffer(length.value)
            rc2 = k32.GetCurrentPackageFullName(ctypes.byref(length), buf)
            if rc2 == 0 and "furnacehosting" in (buf.value or "").lower():
                return True
    except Exception:
        pass
    try:
        if getattr(sys, "frozen", False):
            exe_path = os.path.abspath(sys.executable or "").lower()
            if "\\windowsapps\\" in exe_path:
                return True
    except Exception:
        pass
    return False


def check_github_update(open_url_fn):
    if is_msix_package():
        return {
            "success": True,
            "has_update": False,
            "update_available": False,
            "managed_by_store": True,
            "msix": True,
            "current_version": APP_VERSION,
            "current": APP_VERSION,
        }
    try:
        data = _http_get_json(GITHUB_LATEST_RELEASE_API, open_url_fn, timeout=6)
        tag = str(data.get("tag_name") or "").strip()
        if not tag:
            return {"success": True, "has_update": False, "current_version": APP_VERSION}
        has_new = _parse_semver(tag) > _parse_semver(APP_VERSION)
        dl_url = data.get("html_url") or GITHUB_RELEASES_PAGE
        for asset in data.get("assets") or []:
            aname = str(asset.get("name") or "").lower()
            if os.name == "nt" and aname.endswith(".exe"):
                dl_url = asset.get("browser_download_url") or dl_url
                break
            if sys.platform == "darwin" and aname.endswith(".dmg"):
                dl_url = asset.get("browser_download_url") or dl_url
                break
            if sys.platform == "linux":
                if os.environ.get("FLATPAK_ID") and aname.endswith(".flatpak"):
                    dl_url = asset.get("browser_download_url") or dl_url
                    break
                if os.environ.get("APPIMAGE") and aname.endswith(".appimage"):
                    dl_url = asset.get("browser_download_url") or dl_url
                    break
                if os.environ.get("SNAP") and aname.endswith(".snap"):
                    dl_url = asset.get("browser_download_url") or dl_url
                    break
                if not (os.environ.get("FLATPAK_ID") or os.environ.get("APPIMAGE") or os.environ.get("SNAP")) and aname.endswith(".deb"):
                    dl_url = asset.get("browser_download_url") or dl_url
                    break
        return {
            "success": True,
            "has_update": has_new,
            "update_available": has_new,
            "current_version": APP_VERSION,
            "current": APP_VERSION,
            "latest_version": tag,
            "latest": tag.lstrip("vV"),
            "release_name": data.get("name") or tag,
            "notes": str(data.get("body") or "")[:400],
            "download_url": dl_url,
            "release_url": data.get("html_url") or GITHUB_RELEASES_PAGE,
            "url": dl_url or data.get("html_url") or GITHUB_RELEASES_PAGE,
        }
    except Exception as e:
        return {"success": False, "has_update": False, "current_version": APP_VERSION, "error": str(e)}


def get_autostart_enabled():
    try:
        if os.name == "nt":
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ)
            try:
                val, _ = winreg.QueryValueEx(key, "FurnaceHosting")
                return bool(val)
            except FileNotFoundError:
                return False
            finally:
                winreg.CloseKey(key)
        elif sys.platform == "darwin":
            plist_path = os.path.expanduser("~/Library/LaunchAgents/com.trovix.furnacehosting.plist")
            return os.path.isfile(plist_path)
        else:
            desktop_path = os.path.expanduser("~/.config/autostart/furnace-hosting.desktop")
            return os.path.isfile(desktop_path)
    except Exception:
        return False


def set_autostart_enabled(enabled):
    try:
        if os.name == "nt":
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
            try:
                if enabled:
                    if getattr(sys, "frozen", False):
                        cmd = f'"{sys.executable}"'
                    else:
                        cmd = f'"{sys.executable}" "{os.path.abspath(sys.argv[0])}"'
                    winreg.SetValueEx(key, "FurnaceHosting", 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(key, "FurnaceHosting")
                    except FileNotFoundError:
                        pass
            finally:
                winreg.CloseKey(key)
            return {"success": True, "enabled": bool(enabled)}
        elif sys.platform == "darwin":
            agents_dir = os.path.expanduser("~/Library/LaunchAgents")
            plist_path = os.path.join(agents_dir, "com.trovix.furnacehosting.plist")
            if enabled:
                os.makedirs(agents_dir, exist_ok=True)
                args_xml = (
                    f"<string>{sys.executable}</string>"
                    if getattr(sys, "frozen", False)
                    else f"<string>{sys.executable}</string><string>{os.path.abspath(sys.argv[0])}</string>"
                )
                plist_body = (
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                    '<plist version="1.0"><dict>'
                    '<key>Label</key><string>com.trovix.furnacehosting</string>'
                    f'<key>ProgramArguments</key><array>{args_xml}</array>'
                    '<key>RunAtLoad</key><true/>'
                    '</dict></plist>\n'
                )
                with open(plist_path, "w", encoding="utf-8") as f:
                    f.write(plist_body)
            else:
                if os.path.isfile(plist_path):
                    os.remove(plist_path)
            return {"success": True, "enabled": bool(enabled)}
        else:
            auto_dir = os.path.expanduser("~/.config/autostart")
            desktop_path = os.path.join(auto_dir, "furnace-hosting.desktop")
            if enabled:
                os.makedirs(auto_dir, exist_ok=True)
                if os.environ.get("APPIMAGE"):
                    exec_cmd = f'"{os.environ["APPIMAGE"]}"'
                elif os.environ.get("FLATPAK_ID"):
                    exec_cmd = f'flatpak run {os.environ["FLATPAK_ID"]}'
                elif os.environ.get("SNAP"):
                    exec_cmd = "furnace-hosting"
                elif getattr(sys, "frozen", False):
                    exec_cmd = f'"{sys.executable}"'
                else:
                    exec_cmd = f'"{sys.executable}" "{os.path.abspath(sys.argv[0])}"'
                content = (
                    "[Desktop Entry]\n"
                    "Type=Application\n"
                    "Name=Furnace Hosting\n"
                    f"Exec={exec_cmd}\n"
                    "X-GNOME-Autostart-enabled=true\n"
                )
                with open(desktop_path, "w", encoding="utf-8") as f:
                    f.write(content)
            else:
                if os.path.isfile(desktop_path):
                    os.remove(desktop_path)
            return {"success": True, "enabled": bool(enabled)}
    except Exception as e:
        return {"success": False, "error": str(e)}


class ExtrasAutomationManager:
    def __init__(self, settings_dir, open_url_fn, msg_l_fn, handlers):
        self.settings_dir = settings_dir
        self.state_path = os.path.join(settings_dir, "server_extras.json")
        self.open_url = open_url_fn
        self.msg_l = msg_l_fn
        self.handlers = handlers or {}
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = None
        self._empty_since = {}
        self._data = self._load()

    def _default_server_cfg(self):
        return {
            "discord": {
                "enabled": False,
                "webhook_url": "",
                "events": {
                    "start": True,
                    "stop": True,
                    "crash": True,
                    "players": True,
                    "antibot": True,
                },
            },
            "idle_shutdown": {
                "enabled": False,
                "minutes": 15,
            },
            "tasks": [],
            "public_status_enabled": False,
        }

    def _load(self):
        try:
            if os.path.isfile(self.state_path):
                with open(self.state_path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                    if isinstance(d, dict):
                        return d
        except Exception:
            pass
        return {}

    def _save(self):
        try:
            os.makedirs(self.settings_dir, exist_ok=True)
            tmp = f"{self.state_path}.tmp"
            with self._lock:
                snapshot = dict(self._data)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, indent=2, ensure_ascii=False)
                f.flush()
            os.replace(tmp, self.state_path)
        except Exception:
            pass

    def get_server_extras(self, server_id):
        with self._lock:
            raw = self._data.get(str(server_id))
            cfg = self._default_server_cfg()
            if isinstance(raw, dict):
                if isinstance(raw.get("discord"), dict):
                    cfg["discord"]["enabled"] = bool(raw["discord"].get("enabled", False))
                    cfg["discord"]["webhook_url"] = str(raw["discord"].get("webhook_url") or "")
                    ev = raw["discord"].get("events") or {}
                    for k in cfg["discord"]["events"]:
                        cfg["discord"]["events"][k] = bool(ev.get(k, True))
                if isinstance(raw.get("idle_shutdown"), dict):
                    cfg["idle_shutdown"]["enabled"] = bool(raw["idle_shutdown"].get("enabled", False))
                    cfg["idle_shutdown"]["minutes"] = max(2, min(360, int(raw["idle_shutdown"].get("minutes", 15) or 15)))
                if isinstance(raw.get("tasks"), list):
                    cfg["tasks"] = list(raw["tasks"])
                cfg["public_status_enabled"] = bool(raw.get("public_status_enabled", False))
            return cfg

    def save_discord_config(self, server_id, enabled, webhook_url, events):
        url = str(webhook_url or "").strip()
        if bool(enabled) or url:
            if url and not (
                url.startswith("https://discord.com/api/webhooks/")
                or url.startswith("https://discordapp.com/api/webhooks/")
                or url.startswith("https://ptb.discord.com/api/webhooks/")
                or url.startswith("https://canary.discord.com/api/webhooks/")
            ):
                return {
                    "success": False,
                    "error": self.msg_l(
                        "Invalid Discord Webhook URL (must start with https://discord.com/api/webhooks/)",
                        "Geçersiz Discord Webhook URL (https://discord.com/api/webhooks/ ile başlamalıdır)",
                    ),
                }
        cfg = self.get_server_extras(server_id)
        cfg["discord"]["enabled"] = bool(enabled)
        cfg["discord"]["webhook_url"] = url
        alias_map = {
            "on_start": "start",
            "on_stop": "stop",
            "on_crash": "crash",
            "on_player": "players",
            "on_antibot": "antibot",
        }
        if isinstance(events, dict):
            for k in cfg["discord"]["events"]:
                if k in events:
                    cfg["discord"]["events"][k] = bool(events[k])
            for ak, tk in alias_map.items():
                if ak in events:
                    cfg["discord"]["events"][tk] = bool(events[ak])
        with self._lock:
            self._data[str(server_id)] = cfg
        self._save()
        return {"success": True, "config": cfg["discord"]}

    def save_idle_shutdown(self, server_id, enabled, minutes):
        cfg = self.get_server_extras(server_id)
        cfg["idle_shutdown"]["enabled"] = bool(enabled)
        cfg["idle_shutdown"]["minutes"] = max(2, min(360, int(minutes or 15)))
        with self._lock:
            self._data[str(server_id)] = cfg
        self._save()
        return {"success": True, "idle_shutdown": cfg["idle_shutdown"]}

    def set_public_status_enabled(self, server_id, enabled):
        cfg = self.get_server_extras(server_id)
        cfg["public_status_enabled"] = bool(enabled)
        with self._lock:
            self._data[str(server_id)] = cfg
        self._save()
        return {"success": True, "public_status_enabled": cfg["public_status_enabled"]}

    def add_scheduled_task(self, server_id, name, action, schedule_type="interval", interval_minutes=60, daily_time="04:00", command=""):
        act = str(action or "backup").strip().lower()
        if act not in ("backup", "restart", "command"):
            return {"success": False, "error": "Invalid task action"}
        stype = str(schedule_type or "interval").strip().lower()
        if stype not in ("interval", "daily"):
            stype = "interval"
        task = {
            "id": f"task_{int(time.time() * 1000)}",
            "name": str(name or act.title()).strip()[:60],
            "action": act,
            "command": str(command or "").strip()[:240],
            "schedule_type": stype,
            "interval_minutes": max(5, min(1440, int(interval_minutes or 60))),
            "daily_time": str(daily_time or "04:00").strip()[:5],
            "enabled": True,
            "last_run": 0,
            "last_daily_date": "",
        }
        cfg = self.get_server_extras(server_id)
        cfg["tasks"].append(task)
        with self._lock:
            self._data[str(server_id)] = cfg
        self._save()
        return {"success": True, "task": task, "tasks": cfg["tasks"]}

    def toggle_scheduled_task(self, server_id, task_id):
        cfg = self.get_server_extras(server_id)
        for t in cfg["tasks"]:
            if t.get("id") == task_id:
                t["enabled"] = not bool(t.get("enabled", True))
                break
        with self._lock:
            self._data[str(server_id)] = cfg
        self._save()
        return {"success": True, "tasks": cfg["tasks"]}

    def delete_scheduled_task(self, server_id, task_id):
        cfg = self.get_server_extras(server_id)
        cfg["tasks"] = [t for t in cfg["tasks"] if t.get("id") != task_id]
        with self._lock:
            self._data[str(server_id)] = cfg
        self._save()
        return {"success": True, "tasks": cfg["tasks"]}

    def delete_server_extras(self, server_id):
        with self._lock:
            self._data.pop(str(server_id), None)
        self._save()

    def notify_event(self, server_id, event_type, server_name, detail="", address=""):
        cfg = self.get_server_extras(server_id)
        disc = cfg["discord"]
        if not disc.get("enabled") or not disc.get("webhook_url"):
            return
        ev_map = disc.get("events") or {}
        if event_type in ("player_join", "player_leave") and not ev_map.get("players", True):
            return
        if event_type in ("start", "stop", "crash", "antibot") and not ev_map.get(event_type, True):
            return

        color_map = {
            "start": 0x2EA043,
            "stop": 0x6B7280,
            "crash": 0xEF4444,
            "player_join": 0x3B82F6,
            "player_leave": 0x94A3B8,
            "antibot": 0xF59E0B,
            "backup": 0x8B5CF6,
        }
        title_map = {
            "start": f"🟢 {server_name} — Online",
            "stop": f"🔴 {server_name} — Stopped",
            "crash": f"💥 {server_name} — Server Crashed",
            "player_join": f"👋 {server_name} — Player Joined",
            "player_leave": f"🚪 {server_name} — Player Left",
            "antibot": f"🛡️ {server_name} — Anti-Bot Triggered",
            "backup": f"💾 {server_name} — Backup Completed",
        }
        fields = []
        if address:
            fields.append({"name": "Address", "value": f"`{address}`", "inline": True})
        title = title_map.get(event_type, f"Furnace Hosting — {server_name}")
        color = color_map.get(event_type, 0xFF6B00)
        threading.Thread(
            target=send_discord_webhook,
            args=(disc["webhook_url"], title, detail or title, color, fields, self.open_url),
            daemon=True,
        ).start()

    def _run_task(self, server_id, task):
        act = task.get("action")
        log_fn = self.handlers.get("add_log")
        if callable(log_fn):
            log_fn(server_id, self.msg_l(
                f"[Scheduler] Running task '{task.get('name')}' ({act})...",
                f"[Zamanlayıcı] '{task.get('name')}' görevi çalıştırılıyor ({act})...",
            ))
        if act == "backup":
            fn = self.handlers.get("create_backup")
            if callable(fn):
                fn(server_id)
        elif act == "restart":
            send_cmd = self.handlers.get("send_cmd")
            if callable(send_cmd):
                send_cmd(server_id, "say [Furnace Hosting] Scheduled server restart in 10 seconds!")
            time.sleep(10)
            fn = self.handlers.get("restart_server")
            if callable(fn):
                fn(server_id)
        elif act == "command":
            cmd = str(task.get("command") or "").strip()
            send_cmd = self.handlers.get("send_cmd")
            if cmd and callable(send_cmd):
                send_cmd(server_id, cmd)

    def _loop(self):
        while not self._stop_event.is_set():
            try:
                get_status = self.handlers.get("get_status")
                get_players = self.handlers.get("get_player_count")
                stop_fn = self.handlers.get("stop_server")
                send_cmd = self.handlers.get("send_cmd")
                log_fn = self.handlers.get("add_log")

                with self._lock:
                    server_ids = list(self._data.keys())

                now = time.time()
                now_dt = datetime.now()
                hhmm = now_dt.strftime("%H:%M")
                today = now_dt.strftime("%Y-%m-%d")

                for sid in server_ids:
                    if self._stop_event.is_set():
                        break
                    cfg = self.get_server_extras(sid)
                    st = get_status(sid) if callable(get_status) else "offline"
                    if st != "running":
                        self._empty_since.pop(sid, None)
                        continue

                    idle_cfg = cfg["idle_shutdown"]
                    if idle_cfg.get("enabled"):
                        p_cnt = get_players(sid) if callable(get_players) else 0
                        if p_cnt > 0:
                            self._empty_since.pop(sid, None)
                        else:
                            first_empty = self._empty_since.setdefault(sid, now)
                            if (now - first_empty) >= int(idle_cfg.get("minutes", 15)) * 60:
                                self._empty_since.pop(sid, None)
                                if callable(log_fn):
                                    log_fn(sid, self.msg_l(
                                        f"[Auto-Shutdown] No players online for {idle_cfg['minutes']} min. Saving and stopping server...",
                                        f"[Otomatik Kapatma] {idle_cfg['minutes']} dakikadır oyuncu yok. Kaydedilip sunucu kapatılıyor...",
                                    ))
                                if callable(send_cmd):
                                    send_cmd(sid, "save-all")
                                time.sleep(2)
                                if callable(stop_fn):
                                    stop_fn(sid)
                                continue
                    else:
                        self._empty_since.pop(sid, None)

                    dirty = False
                    for t in cfg["tasks"]:
                        if not t.get("enabled", True):
                            continue
                        due = False
                        if t.get("schedule_type") == "daily":
                            if t.get("daily_time") == hhmm and t.get("last_daily_date") != today:
                                due = True
                                t["last_daily_date"] = today
                                t["last_run"] = int(now)
                                dirty = True
                        else:
                            last_r = float(t.get("last_run") or 0)
                            if last_r == 0:
                                t["last_run"] = int(now)
                                dirty = True
                            elif (now - last_r) >= int(t.get("interval_minutes", 60)) * 60:
                                due = True
                                t["last_run"] = int(now)
                                dirty = True
                        if due:
                            threading.Thread(target=self._run_task, args=(sid, dict(t)), daemon=True).start()
                    if dirty:
                        with self._lock:
                            self._data[sid] = cfg
                        self._save()
            except Exception:
                pass
            self._stop_event.wait(timeout=20.0)

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="ExtrasAutomation", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()


class WindowsTrayIcon:
    def __init__(self, icon_path, tooltip, on_show, on_exit):
        self.icon_path = icon_path
        self.tooltip = tooltip
        self.on_show = on_show
        self.on_exit = on_exit
        self._thread = None
        self._hwnd = None
        self._running = False

    def start(self):
        if os.name != "nt" or self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, name="FurnaceTray", daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if os.name == "nt" and self._hwnd:
            try:
                import ctypes
                from ctypes import wintypes
                pm = ctypes.windll.user32.PostMessageW
                pm.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                pm.restype = wintypes.BOOL
                pm(self._hwnd, 0x0010, 0, 0)
            except Exception:
                pass

    def _run(self):
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32
            kernel32 = ctypes.windll.kernel32
            LRESULT = ctypes.c_ssize_t

            WM_DESTROY = 0x0002
            WM_COMMAND = 0x0111
            WM_USER = 0x0400
            WM_TRAY = WM_USER + 20
            WM_LBUTTONUP = 0x0202
            WM_LBUTTONDBLCLK = 0x0203
            WM_RBUTTONUP = 0x0205
            NIM_ADD = 0x00000000
            NIM_DELETE = 0x00000002
            NIF_MESSAGE = 0x00000001
            NIF_ICON = 0x00000002
            NIF_TIP = 0x00000004
            MF_STRING = 0x00000000
            TPM_LEFTALIGN = 0x0000
            TPM_BOTTOMALIGN = 0x0020
            ID_SHOW = 1001
            ID_EXIT = 1002

            WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

            class WNDCLASSW(ctypes.Structure):
                _fields_ = [
                    ("style", wintypes.UINT),
                    ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HINSTANCE),
                    ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HICON),
                    ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR),
                    ("lpszClassName", wintypes.LPCWSTR),
                ]

            class NOTIFYICONDATAW(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("hWnd", wintypes.HWND),
                    ("uID", wintypes.UINT),
                    ("uFlags", wintypes.UINT),
                    ("uCallbackMessage", wintypes.UINT),
                    ("hIcon", wintypes.HICON),
                    ("szTip", wintypes.WCHAR * 128),
                ]

            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE
            user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.DefWindowProcW.restype = LRESULT
            user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
            user32.RegisterClassW.restype = wintypes.ATOM
            user32.CreateWindowExW.argtypes = [
                wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
            ]
            user32.CreateWindowExW.restype = wintypes.HWND
            user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
            user32.LoadIconW.restype = wintypes.HICON
            user32.CreatePopupMenu.argtypes = []
            user32.CreatePopupMenu.restype = wintypes.HMENU
            user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
            user32.AppendMenuW.restype = wintypes.BOOL
            user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
            user32.GetCursorPos.restype = wintypes.BOOL
            user32.SetForegroundWindow.argtypes = [wintypes.HWND]
            user32.SetForegroundWindow.restype = wintypes.BOOL
            user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.LPVOID]
            user32.TrackPopupMenu.restype = wintypes.BOOL
            user32.DestroyMenu.argtypes = [wintypes.HMENU]
            user32.DestroyMenu.restype = wintypes.BOOL
            user32.DestroyWindow.argtypes = [wintypes.HWND]
            user32.DestroyWindow.restype = wintypes.BOOL
            user32.PostQuitMessage.argtypes = [ctypes.c_int]
            user32.PostQuitMessage.restype = None
            user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
            user32.GetMessageW.restype = wintypes.BOOL
            user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.TranslateMessage.restype = wintypes.BOOL
            user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.DispatchMessageW.restype = LRESULT
            shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
            shell32.Shell_NotifyIconW.restype = wintypes.BOOL

            def wnd_proc(hwnd, msg, wparam, lparam):
                try:
                    if msg == WM_TRAY:
                        if lparam in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                            if callable(self.on_show):
                                threading.Thread(target=self.on_show, daemon=True).start()
                        elif lparam == WM_RBUTTONUP:
                            menu = user32.CreatePopupMenu()
                            user32.AppendMenuW(menu, MF_STRING, ID_SHOW, "Open Furnace Hosting")
                            user32.AppendMenuW(menu, MF_STRING, ID_EXIT, "Exit Completely")
                            pt = wintypes.POINT()
                            user32.GetCursorPos(ctypes.byref(pt))
                            user32.SetForegroundWindow(hwnd)
                            user32.TrackPopupMenu(menu, TPM_LEFTALIGN | TPM_BOTTOMALIGN, pt.x, pt.y, 0, hwnd, None)
                            user32.DestroyMenu(menu)
                        return 0
                    if msg == WM_COMMAND:
                        cmd_id = int(wparam) & 0xFFFF
                        if cmd_id == ID_SHOW and callable(self.on_show):
                            threading.Thread(target=self.on_show, daemon=True).start()
                        elif cmd_id == ID_EXIT and callable(self.on_exit):
                            threading.Thread(target=self.on_exit, daemon=True).start()
                        return 0
                    if msg == WM_DESTROY:
                        user32.PostQuitMessage(0)
                        return 0
                    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
                except Exception:
                    return 0

            proc_ref = WNDPROC(wnd_proc)
            hinst = kernel32.GetModuleHandleW(None)
            cls_name = f"FurnaceTrayCls_{os.getpid()}"
            wc = WNDCLASSW()
            wc.lpfnWndProc = proc_ref
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassW(ctypes.byref(wc))

            hwnd = user32.CreateWindowExW(0, cls_name, cls_name, 0, 0, 0, 0, 0, None, None, hinst, None)
            self._hwnd = hwnd
            if not hwnd:
                return

            hicon = None
            if self.icon_path and os.path.isfile(self.icon_path):
                hicon = user32.LoadImageW(None, self.icon_path, 1, 16, 16, 0x00000010)
            if not hicon:
                hicon = user32.LoadIconW(None, ctypes.cast(32512, wintypes.LPCWSTR))

            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = hwnd
            nid.uID = 1
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = WM_TRAY
            nid.hIcon = hicon
            nid.szTip = str(self.tooltip)[:120]
            shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

            msg_struct = wintypes.MSG()
            while self._running and user32.GetMessageW(ctypes.byref(msg_struct), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg_struct))
                user32.DispatchMessageW(ctypes.byref(msg_struct))

            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            user32.DestroyWindow(hwnd)
        except Exception:
            pass
