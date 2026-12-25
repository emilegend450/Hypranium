# Waybar modules

Two small modules read Hypranium's runtime files: an **activity indicator**
(hidden when idle, `● ULTRA` while an agent works on the live desktop) and a
**kill switch** (visible while the server runs, click to stop it).

## Activity indicator

`hypranium-status.sh` reads `$XDG_RUNTIME_DIR/hypranium/state.json`, which the
MCP server writes while it works on the live desktop: hidden when idle, a dot
and `ULTRA` while **observing** (blue), **controlling** (orange) or **waiting**
on you (amber). A nested agent desktop writes nothing - the human isn't
looking at it.

Copy the script and make it executable:

```sh
mkdir -p ~/.config/waybar/scripts
cp hypranium-status.sh hypranium-beacon.sh ~/.config/waybar/scripts/
chmod +x ~/.config/waybar/scripts/hypranium-status.sh ~/.config/waybar/scripts/hypranium-beacon.sh
```

Add the module to your Waybar config (needs `jq`):

```jsonc
"custom/hypranium": {
    "exec": "~/.config/waybar/scripts/hypranium-status.sh",
    "return-type": "json",
    "interval": 1,
    "on-click": "hypranium stop"
}
```

Style each state with your theme's colors (or these defaults):

```css
#custom-hypranium.observing   { color: #89b4fa; }  /* blue */
#custom-hypranium.controlling { color: #fab387; }  /* orange */
#custom-hypranium.waiting     { color: #f9e2af; }  /* amber */
```

## Kill switch

`hypranium-beacon.sh` reads `$XDG_RUNTIME_DIR/hypranium/beacon.json` (the
server's beacon): invisible when idle, a robot while the MCP server or a
`hypranium replay --execute` is running. Click = kill switch.

```jsonc
"custom/hypranium-beacon": {
    "exec": "~/.config/waybar/scripts/hypranium-beacon.sh",
    "return-type": "json",
    "interval": 1,
    "on-click": "pkill -f hypranium"
}
```

For a keyboard-only kill switch, add to `hyprland.conf`:

```ini
bind = SUPER SHIFT, BackSpace, exec, hypranium stop
```

`hypranium stop` is safe mid-action: the server's SIGTERM path runs its
registered cleanups, which release anything still held (a drag's button, a
`pointer down` waiting for its `up`, modifiers held through a click - see
`input.release_held`), so the agent can never die holding a mouse button
down. `pkill -f hypranium` works too, through the same SIGTERM cleanup.
