import os
import re
from PyInstaller.utils.hooks import collect_data_files

ROOT = os.path.abspath(os.path.join(SPECPATH, '..', '..'))
ICNS_PATH = os.path.join(SPECPATH, 'FurnaceHosting.icns')

app_ver = '1.5.1'
extras_file = os.path.join(ROOT, 'extras_manager.py')
if os.path.isfile(extras_file):
    m = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', open(extras_file, 'r', encoding='utf-8').read())
    if m:
        app_ver = m.group(1)

datas = [
    (os.path.join(ROOT, 'index.html'), '.'),
    (os.path.join(ROOT, 'logo.png'), '.'),
    (os.path.join(ROOT, 'icon.ico'), '.'),
]
datas += collect_data_files('certifi')

a = Analysis(
    [os.path.join(ROOT, 'app.py')],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=[
        'webview.platforms.cocoa',
        'objc',
        'Cocoa',
        'Foundation',
        'WebKit',
        'AppKit',
        'certifi',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='FurnaceHosting',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=ICNS_PATH if os.path.isfile(ICNS_PATH) else None,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='FurnaceHosting',
)

app = BUNDLE(
    coll,
    name='Furnace Hosting.app',
    icon=ICNS_PATH if os.path.isfile(ICNS_PATH) else None,
    bundle_identifier='com.trovix.furnacehosting',
    info_plist={
        'CFBundleName': 'Furnace Hosting',
        'CFBundleDisplayName': 'Furnace Hosting',
        'CFBundleShortVersionString': app_ver,
        'CFBundleVersion': app_ver,
        'NSHighResolutionCapable': True,
        'LSMinimumSystemVersion': '12.0',
        'NSAppTransportSecurity': {'NSAllowsArbitraryLoads': True},
    },
)
