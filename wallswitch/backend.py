"""Core wallpaper library, state management, and KDE Plasma 6 backend."""

from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse

IMAGE_EXTS = {
    ".png", ".jpg", ".jpeg", ".webp", ".avif",
    ".bmp", ".gif", ".jxl", ".tif", ".tiff",
}
VIDEO_EXTS = {
    ".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v",
}
ASCII_AUTO_VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov"}

PLUGIN_IMAGE = "org.kde.image"
PLUGIN_VIDEO = "luisbocanegra.smart.video.wallpaper.reborn"
PLUGIN_ASCII = "com.ritvik.asciiwallpaper"

# In the order of the ASCII plugin's TransitionStyle setting.
TRANSITION_STYLES = {
    "resolution": "Resolution Build-up",
    "quadtree": "Quadtree Shatter",
    "rain": "Digital Rain",
    "burn": "Burn",
    "blackhole": "Black Hole",
    "shockwave": "Shockwave",
    "flap": "Departure Board",
    "glitch": "VHS Glitch",
    "hex": "Hexagons",
    "crt": "Old TV",
}
TRANSITION_STYLE_NAMES = list(TRANSITION_STYLES)
# Names of the style that "resolution" replaced, and other words for the rest.
TRANSITION_STYLE_ALIASES = {
    "buildup": "resolution", "video": "resolution",
    "focus": "resolution", "zoom": "resolution", "uniform": "resolution",
    "shatter": "quadtree", "mixed": "quadtree",
    "matrix": "rain", "fire": "burn", "board": "flap", "vhs": "glitch",
    "hexagons": "hex", "tv": "crt",
}
# Plasma scripts read only saved values, so this must match the default in the
# ASCII plugin's main.xml. The swap to the normal plugin is timed from it.
DEFAULT_TRANSITION_DURATION = 2.4

CONFIG_DIR = Path.home() / ".config" / "wallswitch"
CONFIG_FILE = CONFIG_DIR / "config.json"
STATE_FILE = CONFIG_DIR / "state.json"
CACHE_DIR = Path.home() / ".cache" / "wallswitch"
DEFAULT_WALLPAPERS_DIR = Path.home() / "Pictures" / "Wallpapers"

QDBUS_BIN = shutil.which("qdbus6") or shutil.which("qdbus-qt6") or "qdbus6"

_CONFIG_CACHE: tuple[tuple[int, int] | None, dict] | None = None


@dataclass(frozen=True)
class WallpaperItem:
    path: Path
    set_name: str
    media_type: str  # "image" or "video"

    @property
    def name(self) -> str:
        return self.path.stem

    @property
    def filename(self) -> str:
        return self.path.name


@dataclass(frozen=True)
class LivePlasmaState:
    plugin: str
    media_path: Optional[Path]
    transition_enabled: bool = True
    transition_duration: float = DEFAULT_TRANSITION_DURATION
    transition_style: int = 0

    @property
    def is_ascii(self) -> bool:
        return self.plugin == PLUGIN_ASCII


def _natural_key(text: str):
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", text)]


def get_media_type(path: Path) -> Optional[str]:
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    return None


def path_to_uri(path: Path) -> str:
    """Convert a local filesystem path to a file:// URI safely for Qt/QML."""
    resolved = str(path.resolve())
    # Preserve clean UTF-8 paths while escaping URL-special chars that break QUrl.
    escaped = resolved.replace("%", "%25").replace("#", "%23").replace("?", "%3F")
    return "file://" + escaped


def uri_to_path(uri: str) -> Optional[Path]:
    if not uri:
        return None
    uri = uri.strip()
    if uri.startswith("file://"):
        parsed = urlparse(uri)
        raw = unquote(parsed.path)
        return Path(raw)
    return Path(uri)


def load_config() -> dict:
    global _CONFIG_CACHE
    try:
        st = CONFIG_FILE.stat()
        sig: tuple[int, int] | None = (st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        sig = None
    if _CONFIG_CACHE is not None and _CONFIG_CACHE[0] == sig:
        return _CONFIG_CACHE[1]

    defaults = {
        "wallpapers_dir": str(DEFAULT_WALLPAPERS_DIR),
        "show_osd": True,
        "show_notification": False,
    }
    if sig is not None:
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
        except Exception:
            pass
    else:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        try:
            CONFIG_FILE.write_text(json.dumps(defaults, indent=2) + "\n", encoding="utf-8")
            st = CONFIG_FILE.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except Exception:
            pass
    _CONFIG_CACHE = (sig, defaults)
    return defaults


def get_wallpapers_dir() -> Path:
    cfg = load_config()
    root = Path(os.path.expanduser(cfg.get("wallpapers_dir", str(DEFAULT_WALLPAPERS_DIR))))
    root.mkdir(parents=True, exist_ok=True)
    return root


def load_state() -> dict:
    defaults = {
        "current_set": "",
        "current_wallpaper": "",
        "ascii_mode": None,
        "last_per_set": {},
    }
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
        except Exception:
            pass
    if not isinstance(defaults.get("last_per_set"), dict):
        defaults["last_per_set"] = {}
    return defaults


def save_state(state: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def list_sets(wallpapers_dir: Optional[Path] = None) -> list[str]:
    root = wallpapers_dir or get_wallpapers_dir()
    if not root.exists():
        return []
    sets: list[str] = []
    with os.scandir(root) as it:
        for entry in it:
            if not entry.name.startswith(".") and entry.is_dir():
                sets.append(entry.name)
    return sorted(sets, key=_natural_key)


def list_wallpapers_in_set(set_name: str, wallpapers_dir: Optional[Path] = None) -> list[WallpaperItem]:
    root = wallpapers_dir or get_wallpapers_dir()
    folder = root / set_name
    if not folder.is_dir():
        return []
    items: list[WallpaperItem] = []
    with os.scandir(folder) as it:
        for entry in it:
            name = entry.name
            if name.startswith("."):
                continue
            ext = os.path.splitext(name)[1].lower()
            if ext in IMAGE_EXTS:
                mtype = "image"
            elif ext in VIDEO_EXTS:
                mtype = "video"
            else:
                continue
            if entry.is_file(follow_symlinks=True):
                items.append(WallpaperItem(path=Path(entry.path).resolve(), set_name=set_name, media_type=mtype))
    items.sort(key=lambda w: _natural_key(w.filename))
    return items


def list_all_wallpapers(wallpapers_dir: Optional[Path] = None) -> dict[str, list[WallpaperItem]]:
    root = wallpapers_dir or get_wallpapers_dir()
    result: dict[str, list[WallpaperItem]] = {}
    for s in list_sets(root):
        result[s] = list_wallpapers_in_set(s, root)
    return result


def create_set(set_name: str) -> Path:
    clean = set_name.strip().replace("/", "_").replace("\\", "_")
    if not clean or clean.startswith("."):
        raise ValueError("Invalid set name")
    folder = get_wallpapers_dir() / clean
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _run_plasma_script(script: str) -> str:
    proc = subprocess.run(
        [
            QDBUS_BIN,
            "org.kde.plasmashell",
            "/PlasmaShell",
            "org.kde.PlasmaShell.evaluateScript",
            script,
        ],
        capture_output=True,
        text=True,
        timeout=8,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"Plasma evaluateScript failed: {err}")
    return proc.stdout.strip()


def get_live_plasma_state() -> Optional[LivePlasmaState]:
    """Query the currently active Plasma desktop's wallpaper plugin & media path."""
    js = r"""
const ds = desktops();
if (ds.length > 0) {
    const d = ds[0];
    const plugin = d.wallpaperPlugin || "";
    let val = "";
    if (plugin === "com.ritvik.asciiwallpaper") {
        d.currentConfigGroup = ["Wallpaper", "com.ritvik.asciiwallpaper", "General"];
        val = String(d.readConfig("MediaFile", ""));
    } else if (plugin === "luisbocanegra.smart.video.wallpaper.reborn") {
        d.currentConfigGroup = ["Wallpaper", "luisbocanegra.smart.video.wallpaper.reborn", "General"];
        const urls = String(d.readConfig("VideoUrls", ""));
        const last = String(d.readConfig("LastVideo", ""));
        val = urls + "|||" + last;
    } else {
        d.currentConfigGroup = ["Wallpaper", plugin, "General"];
        val = String(d.readConfig("Image", ""));
    }
    d.currentConfigGroup = ["Wallpaper", "com.ritvik.asciiwallpaper", "General"];
    const trOn = String(d.readConfig("Transition", "true"));
    const trDur = String(d.readConfig("TransitionDuration", "2.4"));
    const trStyle = String(d.readConfig("TransitionStyle", "0"));
    print(JSON.stringify({ plugin: plugin, raw: val, trOn: trOn, trDur: trDur, trStyle: trStyle }));
}
"""
    try:
        out = _run_plasma_script(js)
        if not out:
            return None
        info = json.loads(out.splitlines()[-1])
        plugin = info.get("plugin", "")
        raw = info.get("raw", "")
        media_path: Optional[Path] = None
        if plugin == PLUGIN_VIDEO:
            urls_part, _, last_part = raw.partition("|||")
            chosen = ""
            if urls_part:
                try:
                    entries = json.loads(urls_part)
                    if isinstance(entries, list):
                        for entry in entries:
                            if isinstance(entry, dict) and entry.get("enabled", True) and entry.get("filename"):
                                chosen = str(entry["filename"])
                                break
                except Exception:
                    pass
            if not chosen and last_part:
                chosen = last_part
            media_path = uri_to_path(chosen)
        else:
            media_path = uri_to_path(raw)
        tr_raw = str(info.get("trOn", "true")).strip().lower()
        transition_enabled = tr_raw not in ("false", "0", "no", "off")
        try:
            transition_duration = max(0.3, min(5.0, float(info.get("trDur", DEFAULT_TRANSITION_DURATION))))
        except (TypeError, ValueError):
            transition_duration = DEFAULT_TRANSITION_DURATION
        try:
            transition_style = int(info.get("trStyle", "0"))
        except (TypeError, ValueError):
            transition_style = 0
        if not 0 <= transition_style < len(TRANSITION_STYLES):
            transition_style = 0
        return LivePlasmaState(
            plugin=plugin,
            media_path=media_path,
            transition_enabled=transition_enabled,
            transition_duration=transition_duration,
            transition_style=transition_style,
        )
    except Exception:
        return None


def show_osd(text: str, icon: str = "preferences-desktop-wallpaper") -> None:
    cfg = load_config()
    if cfg.get("show_osd", True):
        try:
            subprocess.Popen(
                [
                    QDBUS_BIN,
                    "org.kde.plasmashell",
                    "/org/kde/osdService",
                    "org.kde.osdService.showText",
                    icon,
                    text,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass
    if cfg.get("show_notification", False):
        try:
            subprocess.Popen(
                [
                    "notify-send",
                    "Wallpaper Switcher",
                    text,
                    "-i",
                    icon,
                    "-t",
                    "1800",
                    "-h",
                    "string:x-canonical-private-synchronous:wallswitch",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass


def _infer_set_for_path(path: Path) -> str:
    root = get_wallpapers_dir().resolve()
    try:
        rel = path.resolve().relative_to(root)
        if len(rel.parts) >= 2:
            return rel.parts[0]
    except ValueError:
        pass
    return ""


def _active_pending_swap(state: dict) -> Optional[dict]:
    pending = state.get("pending_swap")
    if isinstance(pending, dict) and float(pending.get("expires_at", 0)) > time.time():
        return pending
    return None


def get_effective_ascii_mode(
    state: Optional[dict] = None,
    live: Optional[LivePlasmaState] = None,
) -> bool:
    st = state if state is not None else load_state()
    pending = _active_pending_swap(st)
    if pending is not None and "target_ascii" in pending:
        return bool(pending["target_ascii"])
    cur_live = live if live is not None else get_live_plasma_state()
    if cur_live is not None:
        return cur_live.is_ascii
    return bool(st.get("ascii_mode", False))


def _build_normal_plugin_script(uri: str, mtype: str) -> tuple[str, str]:
    uri_js = json.dumps(uri)
    if mtype == "video":
        video_entry = [
            {
                "filename": uri,
                "enabled": True,
                "duration": 0,
                "customDuration": 0,
                "playbackRate": 0,
                "alternativePlaybackRate": 0,
                "loop": True,
                "dayNightPhase": 4,
            }
        ]
        video_urls_js = json.dumps(json.dumps(video_entry, separators=(",", ":")))
        js = f"""
const allDesktops = desktops();
for (let i = 0; i < allDesktops.length; i++) {{
    const d = allDesktops[i];
    const samePlugin = (d.wallpaperPlugin === {json.dumps(PLUGIN_VIDEO)});
    d.currentConfigGroup = ["Wallpaper", {json.dumps(PLUGIN_VIDEO)}, "General"];
    d.writeConfig("LastVideo", {uri_js});
    d.writeConfig("LastVideoPosition", 0);
    d.writeConfig("VideoUrls", {video_urls_js});
    if (!samePlugin) d.wallpaperPlugin = {json.dumps(PLUGIN_VIDEO)};
    if (typeof d.reloadConfig === "function") d.reloadConfig();
}}
"""
        return js, PLUGIN_VIDEO
    js = f"""
const allDesktops = desktops();
for (let i = 0; i < allDesktops.length; i++) {{
    const d = allDesktops[i];
    const samePlugin = (d.wallpaperPlugin === {json.dumps(PLUGIN_IMAGE)});
    d.currentConfigGroup = ["Wallpaper", {json.dumps(PLUGIN_IMAGE)}, "General"];
    d.writeConfig("Image", {uri_js});
    if (!samePlugin) d.wallpaperPlugin = {json.dumps(PLUGIN_IMAGE)};
    if (typeof d.reloadConfig === "function") d.reloadConfig();
}}
"""
    return js, PLUGIN_IMAGE


def _complete_deferred_swap(path_str: str, mtype: str, token: str, delay_s: float) -> None:
    """Finish switching from ASCII to Normal after the reverse dissolve finishes."""
    if delay_s > 0:
        time.sleep(delay_s)
    state = load_state()
    pending = state.get("pending_swap")
    if not isinstance(pending, dict) or str(pending.get("token", "")) != str(token):
        return
    state.pop("pending_swap", None)
    save_state(state)
    resolved = Path(path_str).resolve()
    if not resolved.exists():
        return
    js, _ = _build_normal_plugin_script(path_to_uri(resolved), mtype)
    try:
        _run_plasma_script(js)
    except Exception:
        pass


def _spawn_deferred_normal_swap(resolved: Path, mtype: str, token: str, delay_s: float) -> None:
    share_dir = str(Path.home() / ".local" / "share")
    code = (
        "import sys; "
        f"sys.path.insert(0, {share_dir!r}); "
        "from wallswitch.backend import _complete_deferred_swap; "
        f"_complete_deferred_swap({str(resolved)!r}, {mtype!r}, {token!r}, {delay_s!r})"
    )
    subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )


def _resolve_transition_from_uri(live: Optional[LivePlasmaState], target_resolved: Path) -> str:
    if live is None or live.is_ascii or not live.media_path:
        return ""
    try:
        prev = live.media_path.resolve()
    except Exception:
        return ""
    if not prev.exists() or prev == target_resolved:
        return ""
    prev_type = get_media_type(prev)
    if prev_type == "image":
        return path_to_uri(prev)
    if prev_type == "video":
        try:
            from . import thumbs
            thumb = thumbs.get_or_create_thumbnail(prev)
            if thumb and thumb.exists():
                return path_to_uri(thumb)
        except Exception:
            pass
    return ""


def apply_wallpaper(
    path: Path,
    *,
    ascii_mode: Optional[bool] = None,
    set_name: Optional[str] = None,
    osd_text: Optional[str] = None,
    osd_icon: Optional[str] = None,
    silent: bool = False,
    _live: Optional[LivePlasmaState] = None,
    _live_loaded: bool = False,
    _state: Optional[dict] = None,
) -> dict:
    """Apply an image or video wallpaper in Normal or ASCII mode across all desktops."""
    resolved = path.resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Wallpaper not found: {resolved}")

    mtype = get_media_type(resolved)
    if mtype is None:
        raise ValueError(f"Unsupported wallpaper format: {resolved.suffix}")

    state = _state if _state is not None else load_state()
    pending_before = _active_pending_swap(state)
    live = _live if _live_loaded else get_live_plasma_state()
    if ascii_mode is None:
        if pending_before is not None and "target_ascii" in pending_before:
            ascii_mode = bool(pending_before["target_ascii"])
        elif live is not None:
            ascii_mode = live.is_ascii
        else:
            ascii_mode = bool(state.get("ascii_mode", False))

    uri = path_to_uri(resolved)
    uri_js = json.dumps(uri)
    nonce = str(int(time.time() * 1000))
    deferred_swap: Optional[tuple[Path, str, str, float]] = None

    if ascii_mode:
        state.pop("pending_swap", None)
        # Use Auto (0) for extensions the plugin auto-detects, Force Video (2) for other video exts.
        media_mode = 2 if (mtype == "video" and resolved.suffix.lower() not in ASCII_AUTO_VIDEO_EXTS) else 0
        was_exiting_to_normal = (
            pending_before is not None and pending_before.get("target_ascii") is False
        )
        was_steady_ascii = (live is not None and live.is_ascii and not was_exiting_to_normal)
        transition_mode = 2 if was_steady_ascii else 1
        from_uri = "" if was_steady_ascii else _resolve_transition_from_uri(live, resolved)
        js = f"""
const allDesktops = desktops();
for (let i = 0; i < allDesktops.length; i++) {{
    const d = allDesktops[i];
    const alreadyAscii = (d.wallpaperPlugin === {json.dumps(PLUGIN_ASCII)});
    d.currentConfigGroup = ["Wallpaper", {json.dumps(PLUGIN_ASCII)}, "General"];
    d.writeConfig("MediaMode", {media_mode});
    d.writeConfig("TransitionFrom", {json.dumps(from_uri)});
    d.writeConfig("TransitionMode", {transition_mode});
    d.writeConfig("TransitionNonce", {json.dumps(nonce)});
    d.writeConfig("MediaFile", {uri_js});
    if (!alreadyAscii) d.wallpaperPlugin = {json.dumps(PLUGIN_ASCII)};
    if (typeof d.reloadConfig === "function") d.reloadConfig();
}}
"""
        plugin_used = PLUGIN_ASCII
    elif (
        live is not None
        and live.is_ascii
        and live.transition_enabled
        and pending_before is None
        and live.media_path is not None
        and live.media_path.exists()
        and live.media_path.resolve() == resolved
    ):
        # Play the reverse ASCII -> Normal dissolve inside the active ASCII plugin,
        # then seamlessly swap to the native image/video plugin once raw media is visible.
        media_mode = 2 if (mtype == "video" and resolved.suffix.lower() not in ASCII_AUTO_VIDEO_EXTS) else 0
        reverse_dur = max(0.3, live.transition_duration * 0.85)
        swap_delay = reverse_dur + 0.14
        state["pending_swap"] = {
            "token": nonce,
            "target_ascii": False,
            "target_path": str(resolved),
            "expires_at": time.time() + swap_delay + 1.5,
        }
        js = f"""
const allDesktops = desktops();
for (let i = 0; i < allDesktops.length; i++) {{
    const d = allDesktops[i];
    d.currentConfigGroup = ["Wallpaper", {json.dumps(PLUGIN_ASCII)}, "General"];
    d.writeConfig("MediaMode", {media_mode});
    d.writeConfig("TransitionFrom", "");
    d.writeConfig("TransitionMode", 3);
    d.writeConfig("TransitionNonce", {json.dumps(nonce)});
    d.writeConfig("MediaFile", {uri_js});
    if (typeof d.reloadConfig === "function") d.reloadConfig();
}}
"""
        plugin_used = PLUGIN_VIDEO if mtype == "video" else PLUGIN_IMAGE
        deferred_swap = (resolved, mtype, nonce, swap_delay)
    else:
        state.pop("pending_swap", None)
        js, plugin_used = _build_normal_plugin_script(uri, mtype)

    _run_plasma_script(js)

    inferred_set = set_name if set_name is not None else _infer_set_for_path(resolved)
    if inferred_set:
        state["current_set"] = inferred_set
        state["last_per_set"][inferred_set] = str(resolved)
    state["current_wallpaper"] = str(resolved)
    state["ascii_mode"] = bool(ascii_mode)
    save_state(state)

    if deferred_swap is not None:
        _spawn_deferred_normal_swap(*deferred_swap)

    if not silent:
        tag = " [ASCII]" if ascii_mode else (" [Video]" if mtype == "video" else "")
        prefix = f"{inferred_set} · " if inferred_set else ""
        msg = osd_text or f"{prefix}{resolved.stem}{tag}"
        icon = osd_icon or ("utilities-terminal" if ascii_mode else "preferences-desktop-wallpaper")
        show_osd(msg, icon=icon)

    return {
        "set": inferred_set,
        "wallpaper": str(resolved),
        "media_type": mtype,
        "ascii_mode": bool(ascii_mode),
        "plugin": plugin_used,
    }


def _resolve_active_set(
    state: dict,
    sets_map: dict[str, list[WallpaperItem]],
    live: Optional[LivePlasmaState] = None,
    live_loaded: bool = False,
) -> Optional[str]:
    non_empty = [s for s, items in sets_map.items() if items]
    if not non_empty:
        return None
    cur = state.get("current_set", "")
    if cur in non_empty:
        return cur
    # Try matching live wallpaper to a set
    cur_live = live if live_loaded else get_live_plasma_state()
    if cur_live and cur_live.media_path:
        inferred = _infer_set_for_path(cur_live.media_path)
        if inferred in non_empty:
            return inferred
    return non_empty[0]


def cycle_wallpaper(step: int = 1) -> dict:
    """Cycle next (+1) or previous (-1) wallpaper in the current set."""
    state = load_state()
    sets_map = list_all_wallpapers()
    live = get_live_plasma_state()
    active_set = _resolve_active_set(state, sets_map, live=live, live_loaded=True)
    if not active_set:
        show_osd("No wallpapers found in ~/Pictures/Wallpapers", icon="dialog-warning")
        raise RuntimeError("No wallpapers found in ~/Pictures/Wallpapers")

    items = sets_map[active_set]
    cur_path = state.get("current_wallpaper", "")
    if not cur_path and live and live.media_path:
        cur_path = str(live.media_path.resolve())

    idx = -1
    for i, item in enumerate(items):
        if str(item.path) == cur_path:
            idx = i
            break

    if idx == -1:
        next_idx = 0 if step >= 0 else len(items) - 1
    else:
        next_idx = (idx + step) % len(items)

    chosen = items[next_idx]
    ascii_mode = get_effective_ascii_mode(state, live=live)
    tag = " [ASCII]" if ascii_mode else (" [Video]" if chosen.media_type == "video" else "")
    osd = f"{active_set} · {chosen.name}{tag} ({next_idx + 1}/{len(items)})"
    return apply_wallpaper(
        chosen.path,
        ascii_mode=ascii_mode,
        set_name=active_set,
        osd_text=osd,
        _live=live,
        _live_loaded=True,
        _state=state,
    )


def random_wallpaper(all_sets: bool = False) -> dict:
    state = load_state()
    sets_map = list_all_wallpapers()
    live = get_live_plasma_state()
    if all_sets:
        pool = [item for items in sets_map.values() for item in items]
    else:
        active_set = _resolve_active_set(state, sets_map, live=live, live_loaded=True)
        pool = sets_map.get(active_set, []) if active_set else []

    if not pool:
        show_osd("No wallpapers available", icon="dialog-warning")
        raise RuntimeError("No wallpapers available")

    cur_path = state.get("current_wallpaper", "")
    candidates = [w for w in pool if str(w.path) != cur_path] or pool
    chosen = random.choice(candidates)
    ascii_mode = get_effective_ascii_mode(state, live=live)
    tag = " [ASCII]" if ascii_mode else (" [Video]" if chosen.media_type == "video" else "")
    osd = f"Random · {chosen.set_name} · {chosen.name}{tag}"
    return apply_wallpaper(
        chosen.path,
        ascii_mode=ascii_mode,
        set_name=chosen.set_name,
        osd_text=osd,
        _live=live,
        _live_loaded=True,
        _state=state,
    )


def switch_set(set_name: Optional[str] = None, step: int = 1) -> dict:
    """Switch to a named set or cycle to the next (+1) / previous (-1) non-empty set."""
    state = load_state()
    sets_map = list_all_wallpapers()
    non_empty = [s for s, items in sets_map.items() if items]
    if not non_empty:
        show_osd("No wallpaper sets with media found", icon="dialog-warning")
        raise RuntimeError("No wallpaper sets with media found")

    if set_name is not None:
        if set_name not in sets_map:
            raise ValueError(f"Unknown set: {set_name}")
        if not sets_map[set_name]:
            show_osd(f"Set '{set_name}' is empty — drop images/videos inside!", icon="folder-pictures")
            raise RuntimeError(f"Set '{set_name}' has no wallpapers yet")
        target_set = set_name
    else:
        cur = state.get("current_set", "")
        if cur in non_empty:
            idx = (non_empty.index(cur) + step) % len(non_empty)
            target_set = non_empty[idx]
        else:
            target_set = non_empty[0]

    items = sets_map[target_set]
    last_path = state.get("last_per_set", {}).get(target_set, "")
    chosen = items[0]
    chosen_idx = 0
    for i, item in enumerate(items):
        if str(item.path) == last_path:
            chosen = item
            chosen_idx = i
            break

    live = get_live_plasma_state()
    ascii_mode = get_effective_ascii_mode(state, live=live)
    tag = " [ASCII]" if ascii_mode else (" [Video]" if chosen.media_type == "video" else "")
    osd = f"Set: {target_set} · {chosen.name}{tag} ({chosen_idx + 1}/{len(items)})"
    return apply_wallpaper(
        chosen.path,
        ascii_mode=ascii_mode,
        set_name=target_set,
        osd_text=osd,
        osd_icon="folder-pictures",
        _live=live,
        _live_loaded=True,
        _state=state,
    )


def toggle_ascii_mode() -> dict:
    """Toggle the current wallpaper between ASCII shader mode and Normal (image/video) mode."""
    state = load_state()
    pending = _active_pending_swap(state)
    live = get_live_plasma_state()

    if pending is not None and "target_ascii" in pending:
        currently_ascii = bool(pending["target_ascii"])
    else:
        currently_ascii = live.is_ascii if live is not None else bool(state.get("ascii_mode", False))
    target_ascii = not currently_ascii

    target_path: Optional[Path] = None
    if live and live.media_path and live.media_path.exists() and get_media_type(live.media_path):
        target_path = live.media_path.resolve()
    elif state.get("current_wallpaper"):
        candidate = Path(state["current_wallpaper"])
        if candidate.exists() and get_media_type(candidate):
            target_path = candidate.resolve()

    if target_path is None:
        # Fallback to first available wallpaper in library
        sets_map = list_all_wallpapers()
        active_set = _resolve_active_set(state, sets_map, live=live, live_loaded=True)
        if active_set and sets_map[active_set]:
            target_path = sets_map[active_set][0].path

    if target_path is None:
        show_osd("No active wallpaper to toggle", icon="dialog-warning")
        raise RuntimeError("No active wallpaper found to toggle")

    mtype = get_media_type(target_path) or "image"
    set_name = _infer_set_for_path(target_path) or state.get("current_set", "")
    if target_ascii:
        osd = f"ASCII Mode ON · {target_path.stem}"
        icon = "utilities-terminal"
    else:
        kind = "Video" if mtype == "video" else "Image"
        osd = f"Normal {kind} · {target_path.stem}"
        icon = "preferences-desktop-wallpaper"

    return apply_wallpaper(
        target_path,
        ascii_mode=target_ascii,
        set_name=set_name,
        osd_text=osd,
        osd_icon=icon,
        _live=live,
        _live_loaded=True,
        _state=state,
    )


def set_transition_style(style: Optional[str] = None, *, silent: bool = False) -> dict:
    """Set the ASCII wallpaper transition style by name or number, or step to the next one."""
    if style is None or str(style).strip().lower() in ("", "toggle", "next"):
        # Perform read + step + write in a single Plasma script call.
        js = f"""
const allDesktops = desktops();
let curId = 0;
if (allDesktops.length > 0) {{
    const d0 = allDesktops[0];
    d0.currentConfigGroup = ["Wallpaper", {json.dumps(PLUGIN_ASCII)}, "General"];
    curId = parseInt(String(d0.readConfig("TransitionStyle", "0")), 10) || 0;
}}
const targetId = (curId >= 0 && curId < {len(TRANSITION_STYLES)}) ? (curId + 1) % {len(TRANSITION_STYLES)} : 0;
for (let i = 0; i < allDesktops.length; i++) {{
    const d = allDesktops[i];
    d.currentConfigGroup = ["Wallpaper", {json.dumps(PLUGIN_ASCII)}, "General"];
    d.writeConfig("TransitionStyle", targetId);
    if (d.wallpaperPlugin === {json.dumps(PLUGIN_ASCII)} && typeof d.reloadConfig === "function") {{
        d.reloadConfig();
    }}
}}
print(String(targetId));
"""
        out = _run_plasma_script(js)
        try:
            target_id = int(out.splitlines()[-1].strip()) % len(TRANSITION_STYLES)
        except Exception:
            target_id = 0
    else:
        key = str(style).strip().lower()
        if key.isdecimal() and int(key) < len(TRANSITION_STYLES):
            key = TRANSITION_STYLE_NAMES[int(key)]
        key = TRANSITION_STYLE_ALIASES.get(key, key)
        if key not in TRANSITION_STYLES:
            raise ValueError(f"Unknown transition style: {style!r} (expected {', '.join(TRANSITION_STYLES)} or next)")
        target_id = TRANSITION_STYLE_NAMES.index(key)
        js = f"""
const allDesktops = desktops();
for (let i = 0; i < allDesktops.length; i++) {{
    const d = allDesktops[i];
    d.currentConfigGroup = ["Wallpaper", {json.dumps(PLUGIN_ASCII)}, "General"];
    d.writeConfig("TransitionStyle", {target_id});
    if (d.wallpaperPlugin === {json.dumps(PLUGIN_ASCII)} && typeof d.reloadConfig === "function") {{
        d.reloadConfig();
    }}
}}
"""
        _run_plasma_script(js)

    name = TRANSITION_STYLE_NAMES[target_id]
    label = TRANSITION_STYLES[name]
    if not silent:
        show_osd(f"ASCII Transition · {label}", icon="utilities-terminal")
    return {
        "transition_style": name,
        "transition_style_id": target_id,
        "label": label,
    }


def get_status(
    *,
    _state: Optional[dict] = None,
    _live: Optional[LivePlasmaState] = None,
    _live_loaded: bool = False,
    _sets_map: Optional[dict[str, list[WallpaperItem]]] = None,
) -> dict:
    state = _state if _state is not None else load_state()
    live = _live if _live_loaded else get_live_plasma_state()
    sets_map = _sets_map if _sets_map is not None else list_all_wallpapers()
    cur_path = None
    if live and live.media_path:
        cur_path = live.media_path
    elif state.get("current_wallpaper"):
        cur_path = Path(state["current_wallpaper"])

    pending = _active_pending_swap(state)
    if pending is not None and "target_ascii" in pending:
        ascii_mode = bool(pending["target_ascii"])
    else:
        ascii_mode = live.is_ascii if live is not None else bool(state.get("ascii_mode", False))
    inferred_set = _infer_set_for_path(cur_path) if cur_path else ""
    active_set = inferred_set or state.get("current_set", "")
    style_id = live.transition_style if live is not None else 0
    return {
        "wallpapers_dir": str(get_wallpapers_dir()),
        "current_set": active_set,
        "current_wallpaper": str(cur_path) if cur_path else "",
        "media_type": get_media_type(cur_path) if cur_path else "",
        "ascii_mode": ascii_mode,
        "transition_style": TRANSITION_STYLE_NAMES[style_id],
        "transition_style_id": style_id,
        "plasma_plugin": live.plugin if live else "",
        "sets": {k: len(v) for k, v in sets_map.items()},
    }
