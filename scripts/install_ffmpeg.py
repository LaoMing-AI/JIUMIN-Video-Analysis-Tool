"""Auto-provision ffmpeg / ffprobe into ./ffmpeg_bin/.

Source: BtbN/ffmpeg-builds (GPL static builds, GitHub Releases).
The releases/latest alias URL always resolves to the current build.

This script is invoked by install-win.bat / install-shell.sh when ffmpeg is not
already present in either ./ffmpeg_bin/ or system PATH.
"""
from __future__ import annotations

import os
import platform
import shutil
import sys
import tarfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
BIN_DIR = BASE_DIR / "ffmpeg_bin"

# BtbN ships 64-bit GPL static builds for Windows, Linux, macOS.
# 32-bit platforms and other arches must fall back to system package manager.
SOURCES: dict[tuple[str, str], str] = {
    ("Windows", "64bit"): "https://github.com/BtbN/ffmpeg-builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
    ("Linux",   "64bit"): "https://github.com/BtbN/ffmpeg-builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz",
    ("Darwin",  "64bit"): "https://github.com/BtbN/ffmpeg-builds/releases/download/latest/ffmpeg-master-latest-osx64-gpl.zip",
}

# System-package-manager fallback instructions (shown if download fails
# OR if the platform isn't in SOURCES).
MANUAL_INSTALL_HINTS = {
    "Windows": "  Windows:  winget install Gyan.FFmpeg    OR    choco install ffmpeg",
    "Darwin":  "  macOS:    brew install ffmpeg",
    "Linux":   "  Linux:    apt install ffmpeg    /    dnf install ffmpeg    /    pacman -S ffmpeg",
}


def log(msg: str) -> None:
    print(f"[install_ffmpeg] {msg}", flush=True)


# ─────────────────────────── detection ───────────────────────────

def already_bundled() -> tuple[Path, Path] | None:
    """Return (ffmpeg, ffprobe) paths if ffmpeg_bin/ has both, else None."""
    if sys.platform == "win32":
        ff, fp = BIN_DIR / "ffmpeg.exe", BIN_DIR / "ffprobe.exe"
    else:
        ff, fp = BIN_DIR / "ffmpeg", BIN_DIR / "ffprobe"
    if ff.is_file() and fp.is_file():
        return ff, fp
    return None


def system_installed() -> tuple[Path, Path] | None:
    ff = shutil.which("ffmpeg")
    fp = shutil.which("ffprobe")
    if ff and fp:
        return Path(ff), Path(fp)
    return None


def pick_source() -> str | None:
    system = platform.system()
    arch = platform.machine().lower()
    if arch in ("amd64", "x86_64", "aarch64", "arm64"):
        arch_key = "64bit"
    elif arch in ("i386", "i686", "x86"):
        arch_key = "32bit"
    else:
        arch_key = arch
    return SOURCES.get((system, arch_key))


# ─────────────────────────── download / extract ───────────────────────────

def download(url: str, dest: Path) -> None:
    log(f"Downloading {url}")
    log("This may take 1-3 minutes (~80-130 MB)...")
    req = urllib.request.Request(url, headers={"User-Agent": "jiumin-install/1.0"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        total = int(resp.headers.get("Content-Length", 0))
        downloaded = 0
        chunk = 256 * 1024
        with open(dest, "wb") as f:
            while True:
                buf = resp.read(chunk)
                if not buf:
                    break
                f.write(buf)
                downloaded += len(buf)
                if total:
                    mb_done = downloaded / 1024 / 1024
                    mb_total = total / 1024 / 1024
                    pct = downloaded * 100 // total
                    print(f"\r  {mb_done:.1f} / {mb_total:.1f} MB ({pct}%)", end="", flush=True)
    print(flush=True)


def extract(archive: Path, dest_dir: Path) -> None:
    log(f"Extracting {archive.name} ...")
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            z.extractall(dest_dir)
    elif archive.suffixes[-2:] == [".tar", ".xz"] or archive.name.endswith(".txz"):
        with tarfile.open(archive, "r:xz") as t:
            t.extractall(dest_dir)
    else:
        raise RuntimeError(f"unknown archive format: {archive.name}")


def locate_binaries(root: Path) -> tuple[Path | None, Path | None]:
    """Walk extracted tree and find ffmpeg + ffprobe anywhere inside.

    BtbN's archive layout is `<archive-name>/bin/ffmpeg(.exe)` and
    `<archive-name>/bin/ffprobe(.exe)`. We don't assume that exact path,
    we just find files matching the names anywhere in the extracted tree.
    """
    ff = fp = None
    is_win = sys.platform == "win32"
    want_ff = "ffmpeg.exe" if is_win else "ffmpeg"
    want_fp = "ffprobe.exe" if is_win else "ffprobe"

    # Two separate rglob passes — one pattern won't catch both binaries
    for p in root.rglob("ffmpeg*"):
        if ff is None and p.is_file() and p.name == want_ff:
            ff = p
    for p in root.rglob("ffprobe*"):
        if fp is None and p.is_file() and p.name == want_fp:
            fp = p
    return ff, fp


# ─────────────────────────── main ───────────────────────────

def print_manual_hint() -> None:
    log("Please install ffmpeg manually:")
    hint = MANUAL_INSTALL_HINTS.get(platform.system(), "  See https://ffmpeg.org/download.html")
    log(hint)


def main() -> int:
    log(f"Platform: {platform.system()} {platform.machine()} ({platform.architecture()[0]})")

    found = already_bundled()
    if found:
        log(f"OK   ./ffmpeg_bin/ already has ffmpeg & ffprobe")
        return 0

    found = system_installed()
    if found:
        log(f"OK   ffmpeg found in system PATH: {found[0]}")
        return 0

    src = pick_source()
    if not src:
        log("No prebuilt binary available for your platform.")
        print_manual_hint()
        return 1

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    tmp_dir = BASE_DIR / ".tmp_ffmpeg_dl"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True)

    archive_name = "ffmpeg.zip" if src.endswith(".zip") else "ffmpeg.tar.xz"
    archive = tmp_dir / archive_name

    try:
        download(src, archive)
        extract(archive, tmp_dir)

        ff, fp = locate_binaries(tmp_dir)
        if not ff or not fp:
            log("ERROR: downloaded archive but ffmpeg/ffprobe binaries not found inside.")
            print_manual_hint()
            return 1

        log(f"Installing {ff.name} -> {BIN_DIR}")
        shutil.copy2(ff, BIN_DIR / ff.name)
        shutil.copy2(fp, BIN_DIR / fp.name)

        if sys.platform != "win32":
            os.chmod(BIN_DIR / ff.name, 0o755)
            os.chmod(BIN_DIR / fp.name, 0o755)

        log(f"OK   ffmpeg & ffprobe installed in {BIN_DIR}")
        return 0
    except (urllib.error.URLError, TimeoutError, OSError, zipfile.BadZipFile, tarfile.TarError) as e:
        log(f"ERROR: download/install failed: {e}")
        print_manual_hint()
        return 1
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())