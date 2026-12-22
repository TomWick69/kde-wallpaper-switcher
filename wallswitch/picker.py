"""Floating GTK4 + Libadwaita visual wallpaper picker with Material You theming."""

from __future__ import annotations

from collections import OrderedDict
import configparser
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

from . import backend, thumbs  # noqa: E402

APP_ID = "com.ritvik.wallswitch"
THUMB_W = 204
THUMB_H = 115
MAX_TEXTURE_CACHE = 120


def _read_kde_palette() -> dict[str, str]:
    """Read live Material You / Plasma colors from ~/.config/kdeglobals."""
    palette = {
        "bg": "#15181e",
        "bg_alt": "#1f242d",
        "fg": "#d7dce6",
        "fg_muted": "#8c93a3",
        "accent": "#9ebcf2",
        "accent_fg": "#162236",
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
            palette["bg_alt"] = parse_color(cfg.get("Colors:Window", "BackgroundAlternate", fallback="")) or palette["bg_alt"]
            palette["fg"] = parse_color(cfg.get("Colors:Window", "ForegroundNormal", fallback="")) or palette["fg"]
            palette["fg_muted"] = parse_color(cfg.get("Colors:Window", "ForegroundInactive", fallback="")) or palette["fg_muted"]
        if cfg.has_section("Colors:Selection"):
            palette["accent"] = parse_color(cfg.get("Colors:Selection", "BackgroundNormal", fallback="")) or palette["accent"]
            palette["accent_fg"] = parse_color(cfg.get("Colors:Selection", "ForegroundNormal", fallback="")) or palette["accent_fg"]
    except Exception:
        pass
    return palette


def _hex_to_rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


def _build_css(p: dict[str, str]) -> str:
    bg_glass = _hex_to_rgba(p["bg"], 0.94)
    card_bg = _hex_to_rgba(p["bg_alt"], 0.85)
    card_hover = _hex_to_rgba(p["accent"], 0.14)
    border_subtle = _hex_to_rgba(p["fg"], 0.12)
    accent_soft = _hex_to_rgba(p["accent"], 0.22)
    accent_glow = _hex_to_rgba(p["accent"], 0.55)
    return f"""
window.wallswitch-window {{
    background-color: {bg_glass};
    color: {p["fg"]};
    border-radius: 16px;
    border: 1px solid {border_subtle};
}}

.ws-root {{
    padding: 14px 16px 10px 16px;
}}

.ws-search {{
    background-color: {card_bg};
    color: {p["fg"]};
    border: 1px solid {border_subtle};
    border-radius: 10px;
    padding: 4px 10px;
    min-height: 36px;
    font-size: 13.5px;
}}

.ws-search:focus-within {{
    border-color: {p["accent"]};
    box-shadow: 0 0 0 1px {accent_glow};
}}

.ws-btn,
menubutton.ws-btn > button {{
    background-color: {card_bg};
    color: {p["fg"]};
    border: 1px solid {border_subtle};
    border-radius: 10px;
    padding: 5px 11px;
    min-height: 34px;
    font-size: 12.5px;
    font-weight: 600;
}}

.ws-btn:hover,
menubutton.ws-btn > button:hover {{
    background-color: {card_hover};
    border-color: {p["accent"]};
}}

menubutton.ws-btn {{
    background: transparent;
    border: none;
    padding: 0;
}}

.ws-ascii-toggle {{
    background-color: {card_bg};
    color: {p["fg_muted"]};
    border: 1px solid {border_subtle};
    border-radius: 10px;
    padding: 5px 12px;
    min-height: 34px;
    font-size: 12.5px;
    font-weight: 700;
}}

.ws-ascii-toggle:checked {{
    background-color: {p["accent"]};
    color: {p["accent_fg"]};
    border-color: {p["accent"]};
}}

.ws-tab {{
    background-color: {card_bg};
    color: {p["fg"]};
    border: 1px solid {border_subtle};
    border-radius: 999px;
    padding: 5px 13px;
    min-height: 30px;
    font-size: 12.5px;
    font-weight: 600;
}}

.ws-tab:hover {{
    background-color: {card_hover};
}}

.ws-tab.active-tab {{
    background-color: {p["accent"]};
    color: {p["accent_fg"]};
    border-color: {p["accent"]};
}}

.ws-filter-btn {{
    background-color: transparent;
    color: {p["fg_muted"]};
    border: 1px solid {border_subtle};
    border-radius: 8px;
    padding: 3px 9px;
    min-height: 28px;
    font-size: 11.5px;
    font-weight: 600;
}}

.ws-filter-btn.active-filter {{
    background-color: {accent_soft};
    color: {p["accent"]};
    border-color: {p["accent"]};
}}

flowboxchild.ws-card-child {{
    padding: 0;
    margin: 2px;
    border-radius: 12px;
    background: transparent;
    outline: none;
}}

flowboxchild.ws-card-child:selected {{
    background: transparent;
}}

.ws-card {{
    background-color: {card_bg};
    border: 2px solid transparent;
    border-radius: 12px;
    padding: 6px;
    transition: border-color 120ms ease, background-color 120ms ease;
}}

.ws-card:hover {{
    background-color: {card_hover};
    border-color: {accent_glow};
}}

flowboxchild.ws-card-child:selected .ws-card {{
    border-color: {p["accent"]};
    background-color: {accent_soft};
}}

.ws-card.is-active {{
    border-color: {p["accent"]};
}}

.ws-thumb-frame {{
    border-radius: 8px;
    background-color: rgba(0, 0, 0, 0.35);
    min-width: {THUMB_W}px;
    min-height: {THUMB_H}px;
}}

.ws-badge-video {{
    background-color: rgba(12, 14, 18, 0.82);
    color: #ffffff;
    border-radius: 6px;
    padding: 2px 7px;
    margin: 6px;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.5px;
}}

.ws-badge-active {{
    background-color: {p["accent"]};
    color: {p["accent_fg"]};
    border-radius: 6px;
    padding: 2px 7px;
    margin: 6px;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.4px;
}}

.ws-card-title {{
    color: {p["fg"]};
    font-size: 12px;
    font-weight: 600;
    margin-top: 5px;
}}

.ws-card-sub {{
    color: {p["fg_muted"]};
    font-size: 10.5px;
}}

.ws-footer {{
    border-top: 1px solid {border_subtle};
    padding-top: 8px;
    margin-top: 4px;
    color: {p["fg_muted"]};
    font-size: 11px;
}}

.ws-empty-title {{
    font-size: 16px;
    font-weight: 700;
    color: {p["fg"]};
}}

.ws-empty-sub {{
    font-size: 12.5px;
    color: {p["fg_muted"]};
}}
"""


class WallswitchWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title="Wallpaper Switcher")
        self.add_css_class("wallswitch-window")
        self.set_default_size(948, 590)
        self.set_resizable(True)
        self.set_decorated(False)

        self._executor: Optional[ThreadPoolExecutor] = None
        self._render_gen = 0
        self._search_timer_id: int = 0
        self._texture_cache: OrderedDict[tuple[str, int], Gdk.Texture] = OrderedDict()
        self._sets_map: dict[str, list[backend.WallpaperItem]] = {}
        self._tab_order: list[str] = []  # ["__all__", "ascii", "cars", ...]
        self._tab_buttons: dict[str, Gtk.Button] = {}
        self._filter_buttons: dict[str, Gtk.Button] = {}
        self._card_items: dict[Gtk.FlowBoxChild, backend.WallpaperItem] = {}

        self._selected_tab = "__all__"
        self._media_filter = "all"  # "all", "image", "video"
        self._search_text = ""
        self._ascii_mode = False
        self._transition_style = backend.TRANSITION_STYLE_NAMES[0]
        self._saving_transition_style = False
        self._active_wallpaper_path = ""
        self._updating_ascii_btn = False
        self._refocus_grid_after_render = False

        self._build_ui()
        self._bind_keys()
        self._load_initial_state()

    def _build_ui(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.add_css_class("ws-root")
        self.set_content(root)

        # --- Top Header Row (draggable via WindowHandle) ---
        handle = Gtk.WindowHandle()
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        handle.set_child(header)
        root.append(handle)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search wallpapers or sets…")
        self.search_entry.set_hexpand(True)
        self.search_entry.add_css_class("ws-search")
        self.search_entry.connect("search-changed", self._on_search_changed)
        self.search_entry.connect("activate", self._on_search_activate)
        header.append(self.search_entry)

        self.ascii_btn = Gtk.ToggleButton(label="ASCII: OFF")
        self.ascii_btn.add_css_class("ws-ascii-toggle")
        self.ascii_btn.set_tooltip_text("Toggle ASCII shader mode on current wallpaper (Alt+A)")
        self.ascii_btn.connect("toggled", self._on_ascii_toggled)
        header.append(self.ascii_btn)

        # Wide enough for every name, so it stays under the pointer while
        # clicking through them.
        self.fx_label = Gtk.Label(width_chars=max(map(len, backend.TRANSITION_STYLES.values())) + 4)
        self.fx_btn = Gtk.Button(child=self.fx_label)
        self.fx_btn.add_css_class("ws-btn")
        self.fx_btn.set_tooltip_text("Next ASCII transition animation style (Alt+T)")
        self.fx_btn.connect("clicked", lambda *_: self._next_transition_style())
        header.append(self.fx_btn)

        rand_btn = Gtk.Button(label="Random")
        rand_btn.add_css_class("ws-btn")
        rand_btn.set_tooltip_text("Apply random wallpaper (Ctrl+R)")
        rand_btn.connect("clicked", lambda *_: self._apply_random())
        header.append(rand_btn)

        # + New Set popover button
        new_set_btn = Gtk.MenuButton(label="+ Set")
        new_set_btn.add_css_class("ws-btn")
        new_set_btn.set_tooltip_text("Create a new wallpaper set folder")
        pop = Gtk.Popover()
        pop_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        pop_box.set_margin_top(6)
        pop_box.set_margin_bottom(6)
        pop_box.set_margin_start(6)
        pop_box.set_margin_end(6)
        self.new_set_entry = Gtk.Entry()
        self.new_set_entry.set_placeholder_text("Set name (e.g. cyberpunk)")
        self.new_set_entry.set_width_chars(20)
        create_confirm = Gtk.Button(label="Create")
        create_confirm.add_css_class("suggested-action")

        def do_create(*_):
            name = self.new_set_entry.get_text().strip()
            if not name:
                return
            try:
                backend.create_set(name)
                self.new_set_entry.set_text("")
                pop.popdown()
                self._refresh_library(select_tab=name)
            except Exception as exc:
                backend.show_osd(f"Could not create set: {exc}", icon="dialog-error")

        self.new_set_entry.connect("activate", do_create)
        create_confirm.connect("clicked", do_create)
        pop_box.append(self.new_set_entry)
        pop_box.append(create_confirm)
        pop.set_child(pop_box)
        new_set_btn.set_popover(pop)
        header.append(new_set_btn)

        open_btn = Gtk.Button(label="Folder")
        open_btn.add_css_class("ws-btn")
        open_btn.set_tooltip_text("Open current set folder in Dolphin")
        open_btn.connect("clicked", lambda *_: self._open_current_folder())
        header.append(open_btn)

        close_btn = Gtk.Button(icon_name="window-close-symbolic")
        close_btn.add_css_class("ws-btn")
        close_btn.set_tooltip_text("Close (Esc)")
        close_btn.connect("clicked", lambda *_: self.close())
        header.append(close_btn)

        # --- Set Tabs & Media Filter Row ---
        tabs_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        root.append(tabs_bar)

        tabs_scroller = Gtk.ScrolledWindow()
        tabs_scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        tabs_scroller.set_hexpand(True)
        tabs_scroller.set_vexpand(False)
        tabs_scroller.set_propagate_natural_height(True)
        self.tabs_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        tabs_scroller.set_child(self.tabs_box)
        tabs_bar.append(tabs_scroller)

        filter_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        for key, label in (("all", "All"), ("image", "Images"), ("video", "Videos")):
            btn = Gtk.Button(label=label)
            btn.add_css_class("ws-filter-btn")
            btn.connect("clicked", lambda _b, k=key: self._set_media_filter(k))
            self._filter_buttons[key] = btn
            filter_box.append(btn)
        tabs_bar.append(filter_box)

        # --- Main Content Area (Grid + Empty State Stack) ---
        self.content_stack = Gtk.Stack()
        self.content_stack.set_vexpand(True)
        self.content_stack.set_hexpand(True)
        root.append(self.content_stack)

        self.grid_scroller = Gtk.ScrolledWindow()
        self.grid_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.grid_scroller.set_vexpand(True)
        self.grid_scroller.set_hexpand(True)

        self.flowbox = Gtk.FlowBox()
        self.flowbox.set_valign(Gtk.Align.START)
        self.flowbox.set_max_children_per_line(4)
        self.flowbox.set_min_children_per_line(4)
        self.flowbox.set_homogeneous(True)
        self.flowbox.set_row_spacing(10)
        self.flowbox.set_column_spacing(10)
        self.flowbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.flowbox.set_activate_on_single_click(False)
        self.flowbox.connect("child-activated", self._on_child_activated)
        self.grid_scroller.set_child(self.flowbox)
        self.content_stack.add_named(self.grid_scroller, "grid")

        # Empty State Page
        empty_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        empty_box.set_valign(Gtk.Align.CENTER)
        empty_box.set_halign(Gtk.Align.CENTER)
        self.empty_title = Gtk.Label(label="No wallpapers yet")
        self.empty_title.add_css_class("ws-empty-title")
        self.empty_sub = Gtk.Label(label="Drop images or videos into this set folder.")
        self.empty_sub.add_css_class("ws-empty-sub")
        empty_open_btn = Gtk.Button(label="Open Set Folder in Dolphin")
        empty_open_btn.add_css_class("ws-btn")
        empty_open_btn.connect("clicked", lambda *_: self._open_current_folder())
        empty_box.append(self.empty_title)
        empty_box.append(self.empty_sub)
        empty_box.append(empty_open_btn)
        self.content_stack.add_named(empty_box, "empty")

        # --- Footer Status & Hints ---
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        footer.add_css_class("ws-footer")
        root.append(footer)

        self.status_label = Gtk.Label(label="")
        self.status_label.set_halign(Gtk.Align.START)
        self.status_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_label.set_hexpand(True)
        footer.append(self.status_label)

        hints = Gtk.Label(
            label="Enter: Apply · Space: Preview · Tab: Next Set · Alt+A: ASCII · Alt+T: FX · Ctrl+R: Random · Esc: Close"
        )
        hints.set_halign(Gtk.Align.END)
        footer.append(hints)

    def _bind_keys(self) -> None:
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

    def _on_key_pressed(self, _ctrl, keyval: int, _keycode: int, state: Gdk.ModifierType) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        alt = bool(state & Gdk.ModifierType.ALT_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)

        if keyval == Gdk.KEY_Escape:
            if self.search_entry.get_text():
                self.search_entry.set_text("")
                self.search_entry.grab_focus()
                return True
            self.close()
            return True

        if keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            if self._tab_order:
                step = -1 if (shift or keyval == Gdk.KEY_ISO_Left_Tab) else 1
                idx = self._tab_order.index(self._selected_tab) if self._selected_tab in self._tab_order else 0
                nxt = self._tab_order[(idx + step) % len(self._tab_order)]
                self._select_tab(nxt)
            return True

        if alt and keyval in (Gdk.KEY_a, Gdk.KEY_A):
            self._trigger_ascii_toggle()
            return True

        if alt and keyval in (Gdk.KEY_t, Gdk.KEY_T):
            self._next_transition_style()
            return True

        if ctrl and keyval in (Gdk.KEY_r, Gdk.KEY_R):
            self._apply_random()
            return True

        if ctrl and keyval in (Gdk.KEY_f, Gdk.KEY_F):
            self.search_entry.grab_focus()
            return True

        if ctrl and Gdk.KEY_1 <= keyval <= Gdk.KEY_9:
            pos = keyval - Gdk.KEY_1
            if pos < len(self._tab_order):
                self._select_tab(self._tab_order[pos])
            return True

        # Down arrow from search jumps cleanly to the grid.
        if keyval == Gdk.KEY_Down and self.get_focus() is not None and self.get_focus().is_ancestor(self.search_entry):
            self._focus_first_or_selected_card()
            return True

        # Space or Shift+Enter previews selected wallpaper without closing.
        if not self._is_typing_in_entry():
            if keyval == Gdk.KEY_space or (shift and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)):
                self._apply_selected_card(close_after=False)
                return True
            if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                self._apply_selected_card(close_after=True)
                return True
            if keyval == Gdk.KEY_slash:
                self.search_entry.grab_focus()
                return True

        return False

    def _is_typing_in_entry(self) -> bool:
        focus = self.get_focus()
        if focus is None:
            return False
        return focus.is_ancestor(self.search_entry) or focus.is_ancestor(self.new_set_entry)

    def _load_initial_state(self) -> None:
        sets_map = backend.list_all_wallpapers()
        status = backend.get_status(_sets_map=sets_map)
        self._ascii_mode = bool(status.get("ascii_mode", False))
        self._transition_style = status["transition_style"]
        self._active_wallpaper_path = status.get("current_wallpaper", "")
        cur_set = status.get("current_set", "")
        self._sync_ascii_button()
        self._sync_fx_button()
        self._set_media_filter("all", render=False)
        self._refresh_library(select_tab=cur_set if cur_set else "__all__", preloaded=sets_map)
        # Must return GLib.SOURCE_REMOVE (False); grab_focus() returns True which
        # would otherwise re-run on every main-loop iteration at 100% CPU forever!
        GLib.idle_add(self._focus_search_once)

    def _focus_search_once(self) -> bool:
        if self.get_visible():
            self.search_entry.grab_focus()
        return GLib.SOURCE_REMOVE

    def _sync_ascii_button(self) -> None:
        self._updating_ascii_btn = True
        try:
            self.ascii_btn.set_active(self._ascii_mode)
            self.ascii_btn.set_label("ASCII: ON" if self._ascii_mode else "ASCII: OFF")
        finally:
            self._updating_ascii_btn = False

    def _sync_fx_button(self) -> None:
        self.fx_label.set_label(f"FX: {backend.TRANSITION_STYLES[self._transition_style]}")

    def _next_transition_style(self) -> None:
        names = backend.TRANSITION_STYLE_NAMES
        self._transition_style = names[(names.index(self._transition_style) + 1) % len(names)]
        self._sync_fx_button()
        if not self._saving_transition_style:
            self._save_transition_style()

    def _save_transition_style(self) -> None:
        """Save one style at a time, so quick clicks can't be written out of order."""
        self._saving_transition_style = True
        target = self._transition_style

        def worker():
            try:
                backend.set_transition_style(target)
            except Exception as exc:
                backend.show_osd(f"Transition style switch failed: {exc}", icon="dialog-error")
            GLib.idle_add(self._after_transition_style_saved, target)

        threading.Thread(target=worker, daemon=True).start()

    def _after_transition_style_saved(self, saved: str) -> bool:
        self._saving_transition_style = False
        if self._transition_style != saved:
            self._save_transition_style()
        return GLib.SOURCE_REMOVE

    def _refresh_library(
        self,
        select_tab: Optional[str] = None,
        preloaded: Optional[dict[str, list[backend.WallpaperItem]]] = None,
    ) -> None:
        self._sets_map = preloaded if preloaded is not None else backend.list_all_wallpapers()
        total = sum(len(v) for v in self._sets_map.values())

        # Clear existing tabs
        while True:
            child = self.tabs_box.get_first_child()
            if child is None:
                break
            self.tabs_box.remove(child)
        self._tab_buttons.clear()
        self._tab_order = ["__all__"] + list(self._sets_map.keys())

        all_btn = Gtk.Button(label=f"All · {total}")
        all_btn.add_css_class("ws-tab")
        all_btn.connect("clicked", lambda *_: self._select_tab("__all__"))
        self.tabs_box.append(all_btn)
        self._tab_buttons["__all__"] = all_btn

        for sname, items in self._sets_map.items():
            btn = Gtk.Button(label=f"{sname} · {len(items)}")
            btn.add_css_class("ws-tab")
            btn.connect("clicked", lambda _b, s=sname: self._select_tab(s))
            self.tabs_box.append(btn)
            self._tab_buttons[sname] = btn

        target = select_tab if (select_tab in self._tab_buttons) else self._selected_tab
        if target not in self._tab_buttons:
            target = "__all__"
        self._select_tab(target)

    def _select_tab(self, tab_key: str) -> None:
        self._selected_tab = tab_key
        for k, btn in self._tab_buttons.items():
            if k == tab_key:
                btn.add_css_class("active-tab")
            else:
                btn.remove_css_class("active-tab")
        self._render_grid()

    def _set_media_filter(self, filter_key: str, render: bool = True) -> None:
        self._media_filter = filter_key
        for k, btn in self._filter_buttons.items():
            if k == filter_key:
                btn.add_css_class("active-filter")
            else:
                btn.remove_css_class("active-filter")
        if render:
            self._render_grid()

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self._search_text = entry.get_text().strip().lower()
        if self._search_timer_id:
            GLib.source_remove(self._search_timer_id)
            self._search_timer_id = 0
        if not self._search_text:
            self._render_grid()
        else:
            self._search_timer_id = GLib.timeout_add(60, self._flush_search_render)

    def _flush_search_render(self) -> bool:
        self._search_timer_id = 0
        self._render_grid()
        return GLib.SOURCE_REMOVE

    def _on_search_activate(self, _entry: Gtk.SearchEntry) -> None:
        first = self.flowbox.get_child_at_index(0)
        if first is not None:
            self.flowbox.select_child(first)
            self._apply_selected_card(close_after=True)

    def _focus_first_or_selected_card(self) -> None:
        sel = self.flowbox.get_selected_children()
        target = sel[0] if sel else self.flowbox.get_child_at_index(0)
        if target is not None:
            self.flowbox.select_child(target)
            target.grab_focus()

    def _filtered_items(self) -> list[backend.WallpaperItem]:
        if self._selected_tab == "__all__":
            items = [w for ws in self._sets_map.values() for w in ws]
        else:
            items = list(self._sets_map.get(self._selected_tab, []))

        if self._media_filter != "all":
            items = [w for w in items if w.media_type == self._media_filter]

        if self._search_text:
            q = self._search_text
            items = [
                w for w in items
                if q in w.filename.lower() or q in w.set_name.lower()
            ]
        return items

    def _render_grid(self) -> None:
        self._render_gen += 1
        gen = self._render_gen

        while True:
            child = self.flowbox.get_first_child()
            if child is None:
                break
            self.flowbox.remove(child)
        self._card_items.clear()

        items = self._filtered_items()
        self._update_status_label(len(items))

        if not items:
            if self._search_text:
                self.empty_title.set_label(f"No matches for '{self._search_text}'")
                self.empty_sub.set_label("Try another search term or switch sets with Tab.")
            elif self._selected_tab == "__all__":
                self.empty_title.set_label("No wallpapers found")
                self.empty_sub.set_label(f"Add images or videos inside {backend.get_wallpapers_dir()}")
            else:
                self.empty_title.set_label(f"Set '{self._selected_tab}' is empty")
                self.empty_sub.set_label(f"Drop images or videos into ~/Pictures/Wallpapers/{self._selected_tab}/")
            self.content_stack.set_visible_child_name("empty")
            return

        self.content_stack.set_visible_child_name("grid")
        active_child: Optional[Gtk.FlowBoxChild] = None

        for item in items:
            child, picture = self._make_card(item)
            self.flowbox.append(child)
            self._card_items[child] = item
            if str(item.path) == self._active_wallpaper_path:
                active_child = child
            self._load_thumb_async(item.path, picture, gen)

        target_sel = active_child or self.flowbox.get_child_at_index(0)
        if target_sel is not None:
            self.flowbox.select_child(target_sel)
            if self._refocus_grid_after_render:
                self._refocus_grid_after_render = False
                target_sel.grab_focus()

    def _make_card(self, item: backend.WallpaperItem) -> tuple[Gtk.FlowBoxChild, Gtk.Picture]:
        is_active = str(item.path) == self._active_wallpaper_path

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        card.add_css_class("ws-card")
        if is_active:
            card.add_css_class("is-active")

        overlay = Gtk.Overlay()
        overlay.add_css_class("ws-thumb-frame")
        overlay.set_overflow(Gtk.Overflow.HIDDEN)
        overlay.set_size_request(THUMB_W, THUMB_H)

        picture = Gtk.Picture()
        picture.set_content_fit(Gtk.ContentFit.COVER)
        picture.set_can_shrink(True)
        picture.set_size_request(THUMB_W, THUMB_H)
        overlay.set_child(picture)

        if is_active:
            active_badge = Gtk.Label(label="ACTIVE")
            active_badge.add_css_class("ws-badge-active")
            active_badge.set_halign(Gtk.Align.START)
            active_badge.set_valign(Gtk.Align.START)
            overlay.add_overlay(active_badge)

        if item.media_type == "video":
            vid_badge = Gtk.Label(label="▶ VIDEO")
            vid_badge.add_css_class("ws-badge-video")
            vid_badge.set_halign(Gtk.Align.END)
            vid_badge.set_valign(Gtk.Align.START)
            overlay.add_overlay(vid_badge)

        card.append(overlay)

        title = Gtk.Label(label=item.name)
        title.add_css_class("ws-card-title")
        title.set_halign(Gtk.Align.START)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_max_width_chars(24)
        card.append(title)

        sub_text = f"{item.set_name} · {item.path.suffix.lstrip('.').upper()}" if self._selected_tab == "__all__" else item.path.suffix.lstrip(".").upper()
        sub = Gtk.Label(label=sub_text)
        sub.add_css_class("ws-card-sub")
        sub.set_halign(Gtk.Align.START)
        sub.set_ellipsize(Pango.EllipsizeMode.END)
        card.append(sub)

        child = Gtk.FlowBoxChild()
        child.add_css_class("ws-card-child")
        child.set_child(card)

        # Single click selects + double click applies; also allow right-click or middle-click preview.
        click = Gtk.GestureClick()
        click.set_button(1)

        def on_pressed(_gesture, n_press: int, _x: float, _y: float):
            self.flowbox.select_child(child)
            if n_press == 2:
                self._apply_item(item, close_after=True)

        click.connect("pressed", on_pressed)
        card.add_controller(click)

        mid_click = Gtk.GestureClick()
        mid_click.set_button(2)
        mid_click.connect("pressed", lambda *_: self._apply_item(item, close_after=False))
        card.add_controller(mid_click)

        return child, picture

    def _get_executor(self) -> ThreadPoolExecutor:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 2))
        return self._executor

    def _decode_scaled_texture(self, thumb_path: str, scale: int) -> Optional[Gdk.Texture]:
        key = (thumb_path, scale)
        cached = self._texture_cache.get(key)
        if cached is not None:
            self._texture_cache.move_to_end(key)
            return cached
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                thumb_path,
                THUMB_W * scale,
                THUMB_H * scale,
                True,
            )
            tex = Gdk.Texture.new_for_pixbuf(pb)
        except Exception:
            try:
                tex = Gdk.Texture.new_from_filename(thumb_path)
            except Exception:
                return None
        self._texture_cache[key] = tex
        if len(self._texture_cache) > MAX_TEXTURE_CACHE:
            self._texture_cache.popitem(last=False)
        return tex

    def _load_thumb_async(self, path: Path, picture: Gtk.Picture, gen: int) -> None:
        scale = max(1, int(self.get_scale_factor() or 1))
        cached_path = thumbs.get_cached_thumbnail_fast(path)
        if cached_path is not None:
            key = (str(cached_path), scale)
            tex = self._texture_cache.get(key)
            if tex is not None:
                self._texture_cache.move_to_end(key)
                picture.set_paintable(tex)
                return

        def worker():
            thumb_path = cached_path or thumbs.get_or_create_thumbnail(path)
            if thumb_path is None:
                return
            thumb_str = str(thumb_path)
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    thumb_str,
                    THUMB_W * scale,
                    THUMB_H * scale,
                    True,
                )
            except Exception:
                pb = None
            GLib.idle_add(self._apply_thumb_texture, picture, thumb_str, scale, pb, gen)

        self._get_executor().submit(worker)

    def _apply_thumb_texture(
        self,
        picture: Gtk.Picture,
        thumb_path: str,
        scale: int,
        pixbuf: Optional[GdkPixbuf.Pixbuf],
        gen: int,
    ) -> bool:
        if gen != self._render_gen:
            return GLib.SOURCE_REMOVE
        try:
            key = (thumb_path, scale)
            tex = self._texture_cache.get(key)
            if tex is None:
                tex = (
                    Gdk.Texture.new_for_pixbuf(pixbuf)
                    if pixbuf is not None
                    else self._decode_scaled_texture(thumb_path, scale)
                )
                if tex is not None:
                    self._texture_cache[key] = tex
                    if len(self._texture_cache) > MAX_TEXTURE_CACHE:
                        self._texture_cache.popitem(last=False)
            if tex is not None:
                picture.set_paintable(tex)
        except Exception:
            pass
        return GLib.SOURCE_REMOVE

    def _on_child_activated(self, _flowbox: Gtk.FlowBox, child: Gtk.FlowBoxChild) -> None:
        item = self._card_items.get(child)
        if item is not None:
            self._apply_item(item, close_after=True)

    def _apply_selected_card(self, close_after: bool) -> None:
        sel = self.flowbox.get_selected_children()
        if not sel:
            return
        item = self._card_items.get(sel[0])
        if item is not None:
            self._apply_item(item, close_after=close_after)

    def _apply_item(self, item: backend.WallpaperItem, close_after: bool) -> None:
        ascii_mode = self._ascii_mode

        def worker():
            try:
                backend.apply_wallpaper(
                    item.path,
                    ascii_mode=ascii_mode,
                    set_name=item.set_name,
                )
            except Exception as exc:
                backend.show_osd(f"Wallpaper error: {exc}", icon="dialog-error")
                return
            GLib.idle_add(self._after_apply, str(item.path), close_after)

        threading.Thread(target=worker, daemon=True).start()

    def _after_apply(self, applied_path: str, close_after: bool) -> bool:
        self._active_wallpaper_path = applied_path
        if close_after:
            self.close()
        else:
            focus = self.get_focus()
            self._refocus_grid_after_render = bool(focus is not None and focus.is_ancestor(self.flowbox))
            self._render_grid()
        return False

    def _on_ascii_toggled(self, btn: Gtk.ToggleButton) -> None:
        if self._updating_ascii_btn:
            return
        self._trigger_ascii_toggle(explicit_target=btn.get_active())

    def _trigger_ascii_toggle(self, explicit_target: Optional[bool] = None) -> None:
        target = (not self._ascii_mode) if explicit_target is None else explicit_target
        self._ascii_mode = target
        self._sync_ascii_button()

        def worker():
            try:
                if self._active_wallpaper_path and Path(self._active_wallpaper_path).exists():
                    p = Path(self._active_wallpaper_path)
                    mtype = backend.get_media_type(p) or "image"
                    osd = (
                        f"ASCII Mode ON · {p.stem}"
                        if target
                        else f"Normal {'Video' if mtype == 'video' else 'Image'} · {p.stem}"
                    )
                    icon = "utilities-terminal" if target else "preferences-desktop-wallpaper"
                    res = backend.apply_wallpaper(p, ascii_mode=target, osd_text=osd, osd_icon=icon)
                else:
                    res = backend.toggle_ascii_mode()
                GLib.idle_add(self._after_ascii_toggle, res)
            except Exception as exc:
                backend.show_osd(f"ASCII toggle failed: {exc}", icon="dialog-error")

        threading.Thread(target=worker, daemon=True).start()

    def _after_ascii_toggle(self, res: dict) -> bool:
        self._ascii_mode = bool(res.get("ascii_mode", self._ascii_mode))
        self._active_wallpaper_path = res.get("wallpaper", self._active_wallpaper_path)
        self._sync_ascii_button()
        self._update_status_label(len(self._filtered_items()))
        return False

    def _apply_random(self) -> None:
        all_sets = self._selected_tab == "__all__"
        if not all_sets:
            # Make sure backend uses the currently viewed set if non-empty
            items = self._sets_map.get(self._selected_tab, [])
            if not items:
                backend.show_osd(f"Set '{self._selected_tab}' is empty", icon="dialog-warning")
                return
            st = backend.load_state()
            st["current_set"] = self._selected_tab
            backend.save_state(st)

        def worker():
            try:
                res = backend.random_wallpaper(all_sets=all_sets)
                GLib.idle_add(self._after_apply, res.get("wallpaper", ""), False)
            except Exception as exc:
                backend.show_osd(str(exc), icon="dialog-warning")

        threading.Thread(target=worker, daemon=True).start()

    def _open_current_folder(self) -> None:
        folder = backend.get_wallpapers_dir()
        if self._selected_tab != "__all__":
            candidate = folder / self._selected_tab
            if candidate.is_dir():
                folder = candidate
        subprocess.Popen(["xdg-open", str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _update_status_label(self, shown_count: int) -> None:
        set_label = "All Sets" if self._selected_tab == "__all__" else f"Set: {self._selected_tab}"
        mode_label = "ASCII" if self._ascii_mode else "Normal"
        cur_name = Path(self._active_wallpaper_path).stem if self._active_wallpaper_path else "None"
        self.status_label.set_label(f"{set_label} ({shown_count}) · Mode: {mode_label} · Active: {cur_name}")

    def cleanup(self) -> None:
        if self._search_timer_id:
            GLib.source_remove(self._search_timer_id)
            self._search_timer_id = 0
        self._render_gen += 1
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None
        self._texture_cache.clear()

    def do_close_request(self) -> bool:
        self.cleanup()
        return False


class WallswitchApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.win: Optional[WallswitchWindow] = None
        self._css_loaded = False

    def do_activate(self) -> None:
        # Toggle behavior: pressing picker hotkey while already open closes it cleanly!
        if self.win is not None:
            self.win.cleanup()
            self.win.destroy()
            self.win = None
            self.quit()
            return

        if not self._css_loaded:
            style_mgr = Adw.StyleManager.get_default()
            style_mgr.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
            gtk_settings = Gtk.Settings.get_default()
            if gtk_settings is not None:
                # Avoid GTK4's 60 FPS smooth caret-blink animation redrawing the
                # entire window continuously while idle.
                gtk_settings.set_property("gtk-cursor-blink", False)
            provider = Gtk.CssProvider()
            provider.load_from_string(_build_css(_read_kde_palette()))
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display,
                    provider,
                    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
                )
            self._css_loaded = True

        self.win = WallswitchWindow(self)
        self.win.connect("close-request", self._on_win_closed)
        self.win.present()

    def _on_win_closed(self, _win) -> bool:
        if self.win is not None:
            self.win.cleanup()
        self.win = None
        self.quit()
        return False


def run_picker() -> int:
    app = WallswitchApp()
    return app.run([sys.argv[0]])
