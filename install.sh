#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

bin_dir="$HOME/.local/bin"
share_dir="$HOME/.local/share/wallswitch"
apps_dir="$HOME/.local/share/applications"
kga_dir="$HOME/.local/share/kglobalaccel"
bin_path="$bin_dir/wallswitch"

# Compile the skewed-card QSB shader if missing or outdated
qsb="${QSB:-$(command -v qsb6 || command -v qsb || echo /usr/lib/qt6/bin/qsb)}"
if [[ ! -s wallswitch/slice_card.frag.qsb || wallswitch/slice_card.frag -nt wallswitch/slice_card.frag.qsb ]]; then
    if command -v "$qsb" >/dev/null 2>&1; then
        qsb_flags=(--qt6)
        if command -v spirv-opt >/dev/null 2>&1; then
            qsb_flags+=(-O)
        fi
        "$qsb" "${qsb_flags[@]}" -o wallswitch/slice_card.frag.qsb wallswitch/slice_card.frag
        echo "Compiled wallswitch/slice_card.frag.qsb"
    elif [[ ! -s wallswitch/slice_card.frag.qsb ]]; then
        echo "Install qt6-shadertools or set QSB to compile wallswitch/slice_card.frag." >&2
        exit 1
    fi
fi

mkdir -p "$bin_dir" "$share_dir" "$apps_dir" "$kga_dir"

install -m 755 bin/wallswitch "$bin_path"

# Copy Python package, QML, and shader files (excluding __pycache__)
rm -rf "$share_dir/__pycache__"
for f in wallswitch/__init__.py wallswitch/backend.py wallswitch/overlay.py \
         wallswitch/picker.py wallswitch/thumbs.py wallswitch/OmarchyCarousel.qml \
         wallswitch/slice_card.frag wallswitch/slice_card.frag.qsb; do
    install -m 644 "$f" "$share_dir/$(basename "$f")"
done

# Install desktop entry with resolved executable path
sed "s|@WALLSWITCH_BIN@|$bin_path|g" desktop/com.ritvik.wallswitch.desktop > "$apps_dir/com.ritvik.wallswitch.desktop"
cp "$apps_dir/com.ritvik.wallswitch.desktop" "$kga_dir/com.ritvik.wallswitch.desktop"

if command -v kbuildsycoca6 >/dev/null 2>&1; then
    kbuildsycoca6 --noincremental >/dev/null 2>&1 || true
fi

echo "Installed wallswitch to $bin_path and $share_dir"
echo "Make sure $bin_dir is on your PATH, and place wallpaper set folders under ~/Pictures/Wallpapers/."
