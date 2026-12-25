"""Build installable desktop packages for Windows (.exe) and macOS (.dmg).

Usage:
    python scripts/build_desktop.py

Requirements:
    pip install -r requirements-desktop.txt
    (Windows installer additionally uses Inno Setup 6 if available.)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
VERSION = "2.0.0"


def run(cmd: list[str], *, env: dict[str, str] | None = None) -> None:
    print("$", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True, env=env)


def find_iscc() -> str | None:
    candidates = [
        shutil.which("ISCC.exe"),
        shutil.which("iscc"),
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
    ]
    return next((c for c in candidates if c and Path(c).is_file()), None)


def main() -> int:
    system = sys.platform
    env = os.environ.copy()
    env["FB_ONEFILE"] = "1" if system == "win32" else "0"

    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "desktop.spec"], env=env)

    if system == "darwin":
        app = DIST / "FB AutoPost.app"
        if not app.exists():
            raise RuntimeError(f"macOS app bundle not found: {app}")
        # Ad-hoc sign so Gatekeeper accepts local builds without a paid certificate.
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)],
                       cwd=ROOT, check=False)
        dmg = DIST / f"FB-AutoPost-{VERSION}-macOS.dmg"
        if dmg.exists():
            dmg.unlink()
        run(["hdiutil", "create", "-volname", "FB AutoPost", "-srcfolder", str(app),
             "-ov", "-format", "UDZO", str(dmg)])
        print(f"\nmacOS package ready: {dmg}")
        return 0

    if system == "win32":
        exe = DIST / "FB AutoPost.exe"
        if not exe.exists():
            raise RuntimeError(f"Windows executable not found: {exe}")
        renamed = DIST / f"FB-AutoPost-{VERSION}-Windows.exe"
        shutil.copy2(exe, renamed)
        print(f"\nWindows portable app ready: {renamed}")

        iscc = find_iscc()
        iss = ROOT / "installer" / "windows_setup.iss"
        if iscc and iss.is_file():
            run([iscc, str(iss)])
            setup = DIST / "FBAutoPost-Setup.exe"
            if setup.is_file():
                print(f"Windows installer ready: {setup}")
        else:
            print("Inno Setup 6 not found; skipped .exe installer (portable .exe is ready).")
        return 0

    print(f"\nBuilt on {system}; no platform-specific installer step.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
