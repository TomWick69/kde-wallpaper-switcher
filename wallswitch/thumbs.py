"""Cached thumbnail generation for image and video wallpapers."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from .backend import CACHE_DIR, get_media_type

THUMB_DIR = CACHE_DIR / "thumbs"
# Omarchy carousel caps expanded cards at 768x475; 960x540 stays crisp even at
# 1.25x HiDPI while cutting JPEG decode time, disk size, and RAM by ~44%.
THUMB_SIZE = (960, 540)
FFMPEG_BIN = shutil.which("ffmpeg")
_THUMB_DIR_READY = False


def _ensure_thumb_dir() -> None:
    global _THUMB_DIR_READY
    if not _THUMB_DIR_READY:
        THUMB_DIR.mkdir(parents=True, exist_ok=True)
        _THUMB_DIR_READY = True


def _thumb_cache_path(media_path: Path) -> Path:
    _ensure_thumb_dir()
    stat = media_path.stat()
    key = f"{media_path}|{stat.st_mtime_ns}|{stat.st_size}|{THUMB_SIZE[0]}x{THUMB_SIZE[1]}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    return THUMB_DIR / f"{digest}.jpg"


def get_cached_thumbnail_fast(media_path: Path) -> Optional[Path]:
    """Return an existing cached thumbnail path without importing Pillow or spawning ffmpeg."""
    try:
        resolved = media_path if media_path.is_absolute() and not media_path.is_symlink() else media_path.resolve()
        target = _thumb_cache_path(resolved)
        if target.exists() and target.stat().st_size > 0:
            return target
    except Exception:
        pass
    return None


def get_or_create_thumbnail(media_path: Path) -> Optional[Path]:
    """Return path to cached JPEG thumbnail, generating it if missing."""
    try:
        resolved = media_path.resolve()
        if not resolved.exists():
            return None
        target = _thumb_cache_path(resolved)
        if target.exists() and target.stat().st_size > 0:
            return target

        mtype = get_media_type(resolved)
        tmp = target.with_suffix(f".{os.getpid()}.tmp.jpg")
        if mtype == "image":
            # Lazy-import Pillow only on cache misses so warm runs stay tiny and fast.
            from PIL import Image, ImageOps

            with Image.open(resolved) as img:
                img = ImageOps.exif_transpose(img)
                if img.mode != "RGB":
                    img = img.convert("RGB")
                fitted = ImageOps.fit(img, THUMB_SIZE, method=Image.Resampling.LANCZOS)
                fitted.save(tmp, format="JPEG", quality=85, optimize=True)
            os.replace(tmp, target)
            return target

        if mtype == "video" and FFMPEG_BIN:
            # Scale & center-crop directly inside ffmpeg so we never write a 4K temp frame
            # or invoke Pillow for video thumbnails.
            w, h = THUMB_SIZE
            vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
            for ts in ("00:00:01", "00:00:00"):
                proc = subprocess.run(
                    [
                        FFMPEG_BIN,
                        "-y",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-ss",
                        ts,
                        "-i",
                        str(resolved),
                        "-frames:v",
                        "1",
                        "-vf",
                        vf,
                        "-q:v",
                        "4",
                        str(tmp),
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                    check=False,
                )
                if proc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
                    os.replace(tmp, target)
                    return target
                tmp.unlink(missing_ok=True)
    except Exception:
        return None
    return None
