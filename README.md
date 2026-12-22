# KDE Wallpaper Switcher (`wallswitch`)

An Omarchy-style wallpaper & set switcher for **KDE Plasma 6** (Wayland), built with compatibility for [ascii-wallpaper-engine](https://github.com/TomWick69/ascii-wallpaper-engine), native KDE image wallpapers, and [Smart Video Wallpaper Reborn](https://github.com/luisbocanegra/plasma-smart-video-wallpaper-reborn).

## Features

- **Full-screen skewed slice carousel** (`OmarchyCarousel.qml` via Qt 6 Quick + `org.kde.layershell` + custom QSB shader) for browsing wallpaper sets and wallpapers with live search filtering and KDE Material You palette integration.
- **Floating GTK4 + Libadwaita grid manager** (`wallswitch grid`) for managing sets and picking images/videos visually.
- **Seamless ASCII Wallpaper Engine integration** — toggle between normal image/video mode and `com.ritvik.asciiwallpaper` with smooth forward/reverse transitions, and step through its ten transition styles (`resolution`, `quadtree`, `rain`, `burn`, `blackhole`, `shockwave`, `flap`, `glitch`, `hex`, `crt`).
- **Image & video support** — supports PNG, JPG, WebP, AVIF, JXL, GIF, MP4, WebM, MKV, MOV, and more, with cached thumbnail generation via Pillow and FFmpeg.
- **CLI & Plasma global shortcuts** — quick cycling, random selection, set switching, and Plasma OSD feedback.

## Requirements (Arch Linux / Plasma 6)

- **Core & Carousel**: `plasma-workspace`, `qt6-declarative`, `qt6-shadertools`, `layer-shell-qt`, `python`, `python-pillow`, `ffmpeg`
- **Grid Manager** (optional, for `wallswitch grid`): `gtk4`, `libadwaita`, `python-gobject`
- **Optional wallpaper plugins**:
  - [ascii-wallpaper-engine](https://github.com/TomWick69/ascii-wallpaper-engine) (`com.ritvik.asciiwallpaper`) for ASCII shader mode
  - `luisbocanegra.smart.video.wallpaper.reborn` for normal video wallpapers

## Install

```sh
git clone https://github.com/TomWick69/kde-wallpaper-switcher.git
cd kde-wallpaper-switcher
./install.sh
```

This installs:
- `~/.local/bin/wallswitch`
- `~/.local/share/wallswitch/` (Python modules, QML overlay, and compiled QSB shader)
- `~/.local/share/applications/com.ritvik.wallswitch.desktop` (and `kglobalaccel` shortcuts)

Organize your wallpapers into subfolders (sets) under `~/Pictures/Wallpapers/` (configurable in `~/.config/wallswitch/config.json`).

## Usage

```sh
wallswitch sets                 # Open/toggle the Set Switcher carousel
wallswitch wallpapers           # Open/toggle the Wallpaper Switcher for the current set
wallswitch grid                 # Open the GTK4/Libadwaita grid manager
wallswitch next | prev          # Cycle wallpapers in the current set
wallswitch random [--all]       # Pick a random wallpaper
wallswitch next-set | prev-set  # Cycle wallpaper sets
wallswitch set <name>           # Switch to a specific set
wallswitch toggle-ascii         # Toggle ASCII shader mode <-> normal image/video mode
wallswitch transition-style     # Step to the next ASCII transition style, or set one by name (e.g. burn)
wallswitch apply <path> [--ascii | --normal]
wallswitch new-set <name>       # Create a new wallpaper set folder
wallswitch status | list        # Inspect current state and available sets
```

## Default Shortcuts

Registered via `com.ritvik.wallswitch.desktop` (configurable in **System Settings → Keyboard → Shortcuts → Wallpaper Switcher**):

| Action | Default Shortcut |
| --- | --- |
| Set Switcher Carousel | `Meta+Ctrl+Shift+Space`, `Meta+Ctrl+T` |
| Wallpaper Switcher (Current Set) | `Meta+Ctrl+Space`, `Meta+Ctrl+W` |
| Next Wallpaper | `Meta+Alt+Space` |
| Previous Wallpaper | `Meta+Shift+W` |
| Toggle ASCII Mode | `Meta+Alt+A` |

### Carousel Controls

- `Left` / `Right` or `Tab` / `Shift+Tab`: navigate items
- `Down` / `Up`: enter selected set / return to sets view
- `Enter`: apply selection (`Space` previews without closing)
- Type to filter, `Backspace` to edit filter, `Esc` to close
- `Alt+A`: toggle ASCII mode
- `Alt+T`: next ASCII transition style
- `Ctrl+O`: open the current wallpaper folder

## Configuration

`~/.config/wallswitch/config.json` is created automatically on first run:

```json
{
  "wallpapers_dir": "~/Pictures/Wallpapers",
  "show_osd": true,
  "show_notification": false
}
```
