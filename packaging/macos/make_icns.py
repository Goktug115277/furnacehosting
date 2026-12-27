import os
import shutil
import subprocess
import tempfile
from PIL import Image, ImageDraw


def make_rounded_icon(logo_rgba, size):
    ss = size * 2
    img = logo_rgba.resize((ss, ss), Image.Resampling.LANCZOS)
    mask = Image.new("L", (ss, ss), 0)
    draw = ImageDraw.Draw(mask)
    r = int(ss * 0.22)
    draw.rounded_rectangle([0, 0, ss - 1, ss - 1], radius=r, fill=255)
    out = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out.resize((size, size), Image.Resampling.LANCZOS)


def main():
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    logo_path = os.path.join(repo_root, "logo.png")
    out_icns = os.path.join(os.path.dirname(os.path.abspath(__file__)), "FurnaceHosting.icns")
    logo_rgba = Image.open(logo_path).convert("RGBA")

    tmp_dir = tempfile.mkdtemp(prefix="fh_iconset_")
    iconset_dir = os.path.join(tmp_dir, "FurnaceHosting.iconset")
    os.makedirs(iconset_dir, exist_ok=True)
    try:
        sizes = [
            ("icon_16x16.png", 16),
            ("icon_16x16@2x.png", 32),
            ("icon_32x32.png", 32),
            ("icon_32x32@2x.png", 64),
            ("icon_128x128.png", 128),
            ("icon_128x128@2x.png", 256),
            ("icon_256x256.png", 256),
            ("icon_256x256@2x.png", 512),
            ("icon_512x512.png", 512),
            ("icon_512x512@2x.png", 1024),
        ]
        for fname, px in sizes:
            make_rounded_icon(logo_rgba, px).save(os.path.join(iconset_dir, fname), "PNG")
        subprocess.run(["iconutil", "-c", "icns", iconset_dir, "-o", out_icns], check=True)
        print(f"ICNS_READY: {out_icns}")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
