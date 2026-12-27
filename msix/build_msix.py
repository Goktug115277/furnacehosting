import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from PIL import Image, ImageDraw, ImageFilter


def normalize_msix_version(raw_version):
    nums = [int(x) for x in re.findall(r"\d+", str(raw_version or ""))[:4]]
    while len(nums) < 4:
        nums.append(0)
    nums[3] = 0
    return ".".join(str(min(65535, max(0, n))) for n in nums[:4])


def detect_app_version(repo_root):
    env_ref = os.environ.get("GITHUB_REF_NAME", "").strip()
    if re.match(r"^v?\d+\.\d+", env_ref, re.I):
        return normalize_msix_version(env_ref)
    extras_path = os.path.join(repo_root, "extras_manager.py")
    if os.path.isfile(extras_path):
        txt = open(extras_path, "r", encoding="utf-8").read()
        m = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', txt)
        if m:
            return normalize_msix_version(m.group(1))
    return "1.5.0.0"


def find_logo_source(repo_root):
    candidates = [
        os.path.join(repo_root, "logo.jpg"),
        os.path.join(repo_root, "site", "logo.jpg"),
        os.path.join(repo_root, "logo.png"),
        os.path.join(repo_root, "site", "logo.png"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    raise FileNotFoundError("No project logo found (expected logo.jpg or logo.png).")


def make_rounded_square(logo_rgba, size, radius_ratio=0.18):
    ss = size * 4
    img = logo_rgba.resize((ss, ss), Image.Resampling.LANCZOS)
    mask = Image.new("L", (ss, ss), 0)
    draw = ImageDraw.Draw(mask)
    r = int(ss * radius_ratio)
    draw.rounded_rectangle([0, 0, ss - 1, ss - 1], radius=r, fill=255)
    out = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out.resize((size, size), Image.Resampling.LANCZOS)


def generate_msix_assets(logo_path, assets_dir):
    os.makedirs(assets_dir, exist_ok=True)
    logo_rgba = Image.open(logo_path).convert("RGBA")

    square_specs = [
        ("Square44x44Logo.png", 44),
        ("Square150x150Logo.png", 150),
        ("StoreLogo.png", 50),
    ]
    for filename, size in square_specs:
        icon = make_rounded_square(logo_rgba, size, 0.16)
        icon.save(os.path.join(assets_dir, filename), "PNG", optimize=True)

    w, h = 310, 150
    wide = Image.new("RGBA", (w, h), (17, 20, 26, 255))
    glow = Image.new("RGBA", (180, 180), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse([30, 30, 150, 150], fill=(255, 107, 0, 85))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=22))
    wide.alpha_composite(glow, ((w - 180) // 2, (h - 180) // 2))
    emblem = make_rounded_square(logo_rgba, 104, 0.20)
    wide.alpha_composite(emblem, ((w - 104) // 2, (h - 104) // 2))
    wide.save(os.path.join(assets_dir, "Wide310x150Logo.png"), "PNG", optimize=True)


def locate_makeappx():
    from_path = shutil.which("makeappx.exe") or shutil.which("makeappx")
    if from_path:
        return from_path
    patterns = [
        r"C:\Program Files (x86)\Windows Kits\10\bin\*\x64\makeappx.exe",
        r"C:\Program Files\Windows Kits\10\bin\*\x64\makeappx.exe",
        r"C:\Program Files (x86)\Windows Kits\10\App Certification Kit\makeappx.exe",
    ]
    found = []
    for pat in patterns:
        found.extend(glob.glob(pat))
    if not found:
        raise FileNotFoundError("makeappx.exe was not found in Windows SDK paths.")

    def _ver_key(p):
        return [int(x) for x in re.findall(r"\d+", p)]

    found.sort(key=_ver_key, reverse=True)
    return found[0]


def verify_msix_archive(msix_path):
    required = [
        "AppxManifest.xml",
        "FurnaceHosting.exe",
        "Assets/Square44x44Logo.png",
        "Assets/Square150x150Logo.png",
        "Assets/StoreLogo.png",
        "Assets/Wide310x150Logo.png",
    ]
    with zipfile.ZipFile(msix_path, "r") as zf:
        names = {n.replace("\\", "/") for n in zf.namelist()}
        missing = [req for req in required if req not in names]
        if missing:
            raise RuntimeError(f"MSIX package is missing required entries: {missing}")


def build_msix(repo_root, exe_path, output_path, version_override=None):
    manifest_src = os.path.join(repo_root, "msix", "AppxManifest.xml")
    if not os.path.isfile(manifest_src):
        raise FileNotFoundError(f"Manifest template missing: {manifest_src}")

    source_dir = None
    if os.path.isdir(exe_path):
        source_dir = exe_path
        exe_file = os.path.join(source_dir, "FurnaceHosting.exe")
        if not os.path.isfile(exe_file):
            raise FileNotFoundError(f"PyInstaller executable not found in directory: {exe_file}")
    elif os.path.isfile(exe_path):
        parent_dir = os.path.dirname(os.path.abspath(exe_path))
        if os.path.isdir(os.path.join(parent_dir, "_internal")):
            source_dir = parent_dir
    else:
        raise FileNotFoundError(f"PyInstaller executable not found: {exe_path}")

    msix_version = normalize_msix_version(version_override) if version_override else detect_app_version(repo_root)
    logo_path = find_logo_source(repo_root)
    makeappx = locate_makeappx()

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    staging_dir = tempfile.mkdtemp(prefix="furnace_msix_stage_")
    try:
        manifest_txt = open(manifest_src, "r", encoding="utf-8").read()
        manifest_txt = re.sub(
            r'(<Identity\b[^>]*\bVersion=")[^"]+(")',
            rf"\g<1>{msix_version}\g<2>",
            manifest_txt,
            count=1,
        )
        with open(os.path.join(staging_dir, "AppxManifest.xml"), "w", encoding="utf-8", newline="\n") as mf:
            mf.write(manifest_txt)

        if source_dir:
            shutil.copytree(source_dir, staging_dir, dirs_exist_ok=True)
        else:
            shutil.copy2(exe_path, os.path.join(staging_dir, "FurnaceHosting.exe"))
        for extra_file in ("icon.ico", "logo.png"):
            extra_src = os.path.join(repo_root, extra_file)
            extra_dst = os.path.join(staging_dir, extra_file)
            if os.path.isfile(extra_src) and not os.path.isfile(extra_dst):
                shutil.copy2(extra_src, extra_dst)

        generate_msix_assets(logo_path, os.path.join(staging_dir, "Assets"))

        cmd = [makeappx, "pack", "/v", "/d", staging_dir, "/p", output_path, "/o"]
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
        if proc.stdout:
            print(proc.stdout)
        if proc.stderr:
            print(proc.stderr, file=sys.stderr)
        if proc.returncode != 0:
            raise RuntimeError(f"makeappx.exe failed with exit code {proc.returncode}")

        verify_msix_archive(output_path)
        size_mb = os.path.getsize(output_path) / (1024 * 1024)
        print(f"MSIX_READY: {output_path} (version={msix_version}, size={size_mb:.2f} MB)")
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)


def main():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", default=os.path.join(repo_root, "dist", "FurnaceHosting", "FurnaceHosting.exe"))
    parser.add_argument("--out", default=os.path.join(repo_root, "installer_output", "FurnaceHosting.msix"))
    parser.add_argument("--version", default="")
    args = parser.parse_args()
    build_msix(repo_root, args.exe, args.out, args.version or None)


if __name__ == "__main__":
    main()
