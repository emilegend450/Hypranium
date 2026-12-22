-- Minimal Hyprland config for the experimental CI smoke
-- (tests/ci/hyprland-ci.sh): one virtual output, no wallpaper or splash noise.
-- Current Hyprland reads Lua here; for the 0.53.x hyprlang dialect use
-- `monitor=,1280x720@60,auto,1` instead (docs/research/headless-hyprland-ci.md).
hl.monitor({ output = "", mode = "1280x720@60", position = "auto", scale = 1 })
hl.config({ misc = { disable_hyprland_logo = true, disable_splash_rendering = true } })
