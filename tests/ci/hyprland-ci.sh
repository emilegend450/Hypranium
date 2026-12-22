#!/usr/bin/env bash
# Experimental headless-Hyprland smoke, run inside an Arch container by
# .github/workflows/hyprland-ci.yml. The recipe (vkms DRM card + seatd +
# AQ_DRM_DEVICES + Mesa llvmpipe) is from docs/research/headless-hyprland-ci.md;
# it proves the compositor boots and that hyprctl, windows and grim work on it.
# It does not drive Hypranium itself yet. Not run for Hypranium so far.
set -euo pipefail

CARD="${CARD:?set CARD to the vkms DRM card, e.g. /dev/dri/card0}"
UID_="${UID_:-1000}"

pacman -Syu --noconfirm --needed \
    hyprland kitty grim jq seatd mesa dbus ttf-dejavu python python-pillow

useradd -m -u "$UID_" tester
chmod 666 "$CARD"
SEATD_VTBOUND=0 seatd -u tester -l error &
for _ in $(seq 50); do [ -S /run/seatd.sock ] && break; sleep 0.1; done

su tester -c '
  set -e
  export XDG_RUNTIME_DIR=$(mktemp -d)
  export LIBSEAT_BACKEND=seatd LIBGL_ALWAYS_SOFTWARE=1 AQ_DRM_DEVICES='"$CARD"'
  Hyprland -c /src/tests/ci/hyprland.lua > "$XDG_RUNTIME_DIR/hypr.log" 2>&1 &
  sig=""
  for _ in $(seq 120); do
    sig=$(ls "$XDG_RUNTIME_DIR/hypr" 2>/dev/null | head -1)
    [ -S "$XDG_RUNTIME_DIR/hypr/$sig/.socket.sock" ] && break
    sleep 0.5
  done
  [ -n "$sig" ] || { cat "$XDG_RUNTIME_DIR/hypr.log"; exit 1; }
  export HYPRLAND_INSTANCE_SIGNATURE=$sig
  hyprctl output create headless TEST-1
  hyprctl monitors -j | jq -e ".[] | select(.name==\"TEST-1\")"
  kitty --title ci &
  sleep 2
  hyprctl clients -j | jq -e ".[] | select(.title==\"ci\")"
  grim -o TEST-1 /tmp/shot.png
  python -c "from PIL import Image; im=Image.open(\"/tmp/shot.png\"); assert im.getbbox()"
  hyprctl dispatch exit
'
