# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the FB AutoPost desktop app (Windows + macOS).

Windows build:  FB_ONEFILE=1 pyinstaller --noconfirm --clean desktop.spec
macOS build:    pyinstaller --noconfirm --clean desktop.spec
"""
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH)  # noqa: F821 - provided by PyInstaller
ONEFILE = os.getenv("FB_ONEFILE") == "1"

datas = [
    (str(ROOT / "config.yaml"), "."),
    (str(ROOT / ".env.example"), "."),
]
fonts = ROOT / "assets" / "fonts"
if fonts.is_dir():
    datas.append((str(fonts), "assets/fonts"))
icon_file = ROOT / "assets" / "app.ico"
icns_file = ROOT / "assets" / "app.icns"
png_file = ROOT / "assets" / "app.png"
for asset in (icon_file, icns_file, png_file):
    if asset.is_file():
        datas.append((str(asset), "assets"))

for pkg in ("google.genai", "PIL", "certifi", "yaml", "dotenv", "requests"):
    try:
        datas += collect_data_files(pkg)
    except Exception:
        pass

hiddenimports = [
    "PIL._tkinter_finder",
    "google.genai",
    "google.genai.types",
    "openai",
    "anthropic",
    "requests",
    "urllib3",
    "yaml",
    "dotenv",
    "src.llm.gemini",
    "src.llm.openai_provider",
    "src.llm.anthropic_provider",
    "src.llm.ollama",
    "src.images.gemini_image",
    "src.images.openai_image",
    "src.images.pollinations",
    "src.images.manual",
    "src.images.poster",
]

excludes = [
    "pytest", "_pytest", "tkinter.test", "unittest", "doctest",
    "pydoc_data", "lib2to3", "IPython", "jupyter",
]

block_cipher = None  # noqa: F841

a = Analysis(  # noqa: F821
    [str(ROOT / "desktop_app.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)  # noqa: F821

if ONEFILE:
    exe = EXE(  # noqa: F821
        pyz, a.scripts, a.binaries, a.zipfiles, a.datas, [],
        name="FB AutoPost",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=str(icon_file) if icon_file.is_file() else None,
    )
else:
    exe = EXE(  # noqa: F821
        pyz, a.scripts, [],
        exclude_binaries=True,
        name="FB AutoPost",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=str(icon_file) if icon_file.is_file() else None,
    )
    coll = COLLECT(  # noqa: F821
        exe, a.binaries, a.zipfiles, a.datas,
        strip=False, upx=False, upx_exclude=[],
        name="FB AutoPost",
    )
    if os.sys.platform == "darwin":
        app = BUNDLE(  # noqa: F821
            coll,
            name="FB AutoPost.app",
            icon=str(icns_file) if icns_file.is_file() else None,
            bundle_identifier="com.fbautopost.desktop",
            info_plist={
                "NSHighResolutionCapable": "True",
                "CFBundleShortVersionString": "2.0.0",
                "CFBundleVersion": "2.0.0",
                "LSMinimumSystemVersion": "11.0",
            },
        )
