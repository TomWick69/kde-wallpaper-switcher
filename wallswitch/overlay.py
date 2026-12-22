"""Omarchy Quattro-style full-screen skewed slice carousel controller (Qt6 QML LayerShell)."""

from __future__ import annotations

import configparser
import json
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Optional

from . import backend, thumbs

QML_PATH = Path(__file__).resolve().parent / "OmarchyCarousel.qml"
PAYLOAD_FILE = backend.CACHE_DIR / "payload.json"
LOCK_FILE = backend.CACHE_DIR / "overlay.json"


def _read_kde_palette() -> dict[str, str]:
    palette = {
        "bg": "#14171d",
        "fg": "#e8ecf5",
        "fg_muted": "#9aa3b5",
        "accent": "#b1c4ea",
        "accent_fg": "#172033",
    }
    kdeglobals = Path.home() / ".config" / "kdeglobals"
    if not kdeglobals.exists():
        return palette

    def parse_color(raw: str) -> Optional[str]:
        raw = raw.strip()
        if not raw:
            return None
        if raw.startswith("#") and len(raw) in (7, 9):
            return raw[:7]
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) >= 3 and all(p.isdigit() for p in parts[:3]):
            r, g, b = (max(0, min(255, int(p))) for p in parts[:3])
            return f"#{r:02x}{g:02x}{b:02x}"
        return None

    try:
        cfg = configparser.ConfigParser(strict=False, interpolation=None)
        cfg.read(kdeglobals, encoding="utf-8")
        if cfg.has_section("Colors:Window"):
            palette["bg"] = parse_color(cfg.get("Colors:Window", "BackgroundNormal", fallback="")) or palette["bg"]
            palette["fg"] = parse_color(cfg.get("Colors:Window", "ForegroundNormal", fallback="")) or palette["fg"]
            palette["fg_muted"] = parse_color(cfg.get("Colors:Window", "ForegroundInactive", fallback="")) or palette["fg_muted"]
        if cfg.has_section("Colors:Selection"):
            palette["accent"] = parse_color(cfg.get("Colors:Selection", "BackgroundNormal", fallback="")) or palette["accent"]
            palette["accent_fg"] = parse_color(cfg.get("Colors:Selection", "ForegroundNormal", fallback="")) or palette["accent_fg"]
    except Exception:
        pass
    return palette


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        cmdline = Path(f"/proc/{pid}/cmdline").read_text(errors="ignore")
        return "qml6" in cmdline or "wallswitch" in cmdline
    except Exception:
        return False


def _stop_existing_overlay(requested_mode: str) -> bool:
    """If an overlay is running, stop it. Return True if same mode (toggle-close)."""
    if not LOCK_FILE.exists():
        return False
    try:
        info = json.loads(LOCK_FILE.read_text(encoding="utf-8"))
        qml_pid = int(info.get("qml_pid", 0))
        ctrl_pid = int(info.get("ctrl_pid", 0))
        running_mode = str(info.get("mode", ""))
    except Exception:
        LOCK_FILE.unlink(missing_ok=True)
        return False

    was_alive = _pid_alive(qml_pid) or _pid_alive(ctrl_pid)
    for pid in (qml_pid, ctrl_pid):
        if pid > 0 and pid != os.getpid() and _pid_alive(pid):
            try:
                os.kill(pid, signal.SIGTERM)
            except Exception:
                pass

    if was_alive:
        # Wait briefly for old overlay to release layer-shell surface
        for _ in range(20):
            if not _pid_alive(qml_pid):
                break
            time.sleep(0.025)
    LOCK_FILE.unlink(missing_ok=True)
    return was_alive and (running_mode == requested_mode)


def _build_payload(mode: str) -> dict:
    state = backend.load_state()
    sets_map = backend.list_all_wallpapers()
    status = backend.get_status(_state=state, _sets_map=sets_map)

    # Check warm disk cache in-thread first; only spawn worker threads for misses.
    all_items = [w for items in sets_map.values() for w in items]
    thumb_map: dict[Path, Optional[Path]] = {}
    missing: list[Path] = []
    for w in all_items:
        cached = thumbs.get_cached_thumbnail_fast(w.path)
        if cached is not None:
            thumb_map[w.path] = cached
        else:
            missing.append(w.path)

    if missing:
        from concurrent.futures import ThreadPoolExecutor

        workers = min(4, len(missing), os.cpu_count() or 2)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {p: pool.submit(thumbs.get_or_create_thumbnail, p) for p in missing}
            for p, fut in futs.items():
                try:
                    thumb_map[p] = fut.result()
                except Exception:
                    thumb_map[p] = None

    last_per_set = state.get("last_per_set", {})
    sets_payload = []
    wallpapers_by_set: dict[str, list[dict]] = {}

    for set_name, items in sets_map.items():
        wp_entries = []
        for w in items:
            tpath = thumb_map.get(w.path)
            turl = backend.path_to_uri(tpath) if tpath else (backend.path_to_uri(w.path) if w.media_type == "image" else "")
            wp_entries.append(
                {
                    "title": w.name,
                    "filename": w.filename,
                    "filePath": str(w.path),
                    "thumbUrl": turl,
                    "mediaType": w.media_type,
                    "setName": set_name,
                }
            )
        wallpapers_by_set[set_name] = wp_entries

        # Choose representative preview for the Set card (remembered last wallpaper or first)
        preview_entry = None
        if wp_entries:
            last_path = last_per_set.get(set_name, "")
            for e in wp_entries:
                if e["filePath"] == last_path:
                    preview_entry = e
                    break
            if preview_entry is None:
                preview_entry = wp_entries[0]

        sets_payload.append(
            {
                "name": set_name,
                "title": set_name,
                "count": len(wp_entries),
                "isEmpty": len(wp_entries) == 0,
                "thumbUrl": preview_entry["thumbUrl"] if preview_entry else "",
                "mediaType": preview_entry["mediaType"] if preview_entry else "",
                "filePath": preview_entry["filePath"] if preview_entry else "",
            }
        )

    current_set = status.get("current_set", "")
    if not current_set:
        for s in sets_payload:
            if not s["isEmpty"]:
                current_set = s["name"]
                break

    return {
        "mode": mode,
        "currentSet": current_set,
        "currentWallpaper": status.get("current_wallpaper", ""),
        "asciiMode": bool(status.get("ascii_mode", False)),
        "transitionStyle": status.get("transition_style_id", 0),
        "transitionStyles": [{"name": k, "label": v} for k, v in backend.TRANSITION_STYLES.items()],
        "palette": _read_kde_palette(),
        "sets": sets_payload,
        "wallpapersBySet": wallpapers_by_set,
    }


def _handle_command(cmd: dict) -> None:
    action = cmd.get("action", "")
    try:
        if action == "select_set":
            set_name = str(cmd.get("set", ""))
            if set_name:
                backend.switch_set(set_name=set_name)
        elif action == "apply_wallpaper":
            path = Path(str(cmd.get("path", "")))
            set_name = cmd.get("set")
            if path.exists():
                backend.apply_wallpaper(path, set_name=set_name)
        elif action == "preview_wallpaper":
            path = Path(str(cmd.get("path", "")))
            set_name = cmd.get("set")
            if path.exists():
                backend.apply_wallpaper(path, set_name=set_name, silent=True)
        elif action == "toggle_ascii":
            backend.toggle_ascii_mode()
        elif action == "set_transition_style":
            backend.set_transition_style(cmd.get("style"))
        elif action == "open_folder":
            set_name = str(cmd.get("set", ""))
            folder = backend.get_wallpapers_dir()
            if set_name and (folder / set_name).is_dir():
                folder = folder / set_name
            subprocess.Popen(
                ["xdg-open", str(folder)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    except Exception as exc:
        backend.show_osd(f"Wallpaper error: {exc}", icon="dialog-error")


def run_overlay(mode: str = "sets") -> int:
    """Launch or toggle the Omarchy-style full-screen skewed slice carousel."""
    if mode not in ("sets", "wallpapers"):
        mode = "sets"

    backend.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if _stop_existing_overlay(mode):
        return 0

    payload = _build_payload(mode)
    tmp_payload = PAYLOAD_FILE.with_suffix(".tmp.json")
    tmp_payload.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(tmp_payload, PAYLOAD_FILE)

    env = os.environ.copy()
    env.pop("JOURNAL_STREAM", None)
    env["QML_XHR_ALLOW_FILE_READ"] = "1"
    env["QT_FORCE_STDERR_LOGGING"] = "1"
    env["QT_LOGGING_TO_CONSOLE"] = "1"
    env["QT_LOGGING_RULES"] = "qml.debug=true"

    proc = subprocess.Popen(
        ["qml6", str(QML_PATH)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        env=env,
    )

    LOCK_FILE.write_text(
        json.dumps({"qml_pid": proc.pid, "ctrl_pid": os.getpid(), "mode": mode}),
        encoding="utf-8",
    )

    def _cleanup(*_):
        if proc.poll() is None:
            proc.terminate()

    signal.signal(signal.SIGTERM, _cleanup)
    signal.signal(signal.SIGINT, _cleanup)

    try:
        assert proc.stderr is not None
        for line in proc.stderr:
            idx = line.find("WS_CMD:")
            if idx != -1:
                raw_json = line[idx + len("WS_CMD:"):].strip()
                try:
                    cmd = json.loads(raw_json)
                    if isinstance(cmd, dict):
                        _handle_command(cmd)
                except Exception:
                    pass
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except Exception:
                proc.kill()
        # Remove lock only if it still belongs to us
        try:
            if LOCK_FILE.exists():
                cur = json.loads(LOCK_FILE.read_text(encoding="utf-8"))
                if int(cur.get("ctrl_pid", 0)) == os.getpid():
                    LOCK_FILE.unlink(missing_ok=True)
        except Exception:
            pass

    return 0
