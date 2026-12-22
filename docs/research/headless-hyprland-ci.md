# Headless / nested Hyprland in GitHub Actions

- Date: 2026-12-22
- Scope: can CI (GitHub-hosted Ubuntu runner, no GPU) run a real Hyprland so
  Hypranium can be exercised against a real compositor? Research only, no
  product code.
- Method: primary sources read directly - upstream source and workflows,
  Ubuntu package indexes, kernel source, and public CI workflows (with their
  recent run conclusions). Every claim below carries a confidence level;
  anything not checked is marked UNVERIFIED.

## Verdict

**Yes, but only by giving Hyprland a DRM device first - not by using the headless
backend alone, and not by nesting it in Weston/sway/labwc.** The proven recipe is:
`modprobe vkms` on the runner, then run Hyprland as an ordinary user with
`seatd` and `AQ_DRM_DEVICES` pointing at the vkms card (Mesa llvmpipe draws in
software). Two independent public repos do exactly this on `ubuntu-latest` and
their Hyprland jobs are green (verified below). Hyprland's own headless backend
then works, `hyprctl output create headless` can add virtual outputs, and
`hyprctl` / socket2 / grim / virtual pointer / virtual keyboard are all testable.
If a nested (host-compositor) setup is wanted instead, only KWin's virtual
backend is known to meet aquamarine's v6 requirements; Weston and sway/labwc
cannot host Hyprland.

Confidence: **high** that "vkms + seatd + Hyprland + hyprctl" works on a hosted
runner; **medium** for capture/input/headless-output details on vkms;
**medium** for the KWin-host route.

## Prior evidence check (Nightdrive)

Nightdrive's sandbox docs (`nightdrive-sh/nightdrive:docs/sandbox.md`,
`config/sandbox/inside`) claimed:

| Claim | Result | Evidence |
|---|---|---|
| Hyprland 0.56 / aquamarine 0.14 can't run on the headless backend alone ("no allocator available") | **Correct** | `aquamarine:src/backend/Backend.cpp` only builds `primaryAllocator` from a backend whose `drmFD() >= 0`; `CHeadlessBackend::drmFD()` returns `-1`. Without an allocator `start()` logs `Cannot open backend: no allocator available` and returns false. Also aquamarine issue #78: headless-only "is up to hyprland... right now it doesn't". |
| Needs a host compositor advertising `xdg_wm_base` v6 and `wl_compositor` v6 | **Correct for the Wayland backend** | `aquamarine:src/backend/Wayland.cpp` hardcodes `wl_registry_bind(..., &xdg_wm_base_interface, 6)` and `(..., &wl_compositor_interface, 6)`, and refuses to start without `zwp_linux_dmabuf_v1`. |
| sway 1.11 and Weston 15 are too old as hosts | **Correct in effect** | Empirically checked on Ubuntu 26.04 packages: sway 1.11 / wlroots 0.19.2 advertises `xdg_wm_base` v5; Weston 14.0.2 advertises `xdg_wm_base` v5 and `wl_compositor` v5. Binding v6 against a v5 global is a protocol error. |
| KWin 6.7's virtual backend works | **Plausible, not independently reproduced** | KWin 6.6.7 source advertises `wl_compositor` v6 and `xdg_wm_base` v6, and `kwin_wayland --virtual` exists. Nightdrive reports it working. Their own docs also say a GPU render node is required. |
| `WLR_BACKENDS` does not apply to Hyprland | **Correct** | `WLR_BACKENDS` is a wlroots variable; Hyprland uses aquamarine, whose env vars are `AQ_*` (`aquamarine:docs/env.md` lists `AQ_DRM_DEVICES`, `AQ_NO_ATOMIC`, ... - no backend selector). |

## Q1 - How existing projects run Hyprland in CI today

- **Hyprland's own CI does not run the compositor on the runner.**
  `.github/workflows/ci.yaml` builds in an `archlinux` container and runs
  clang-format/include-layering checks only. The integration suite runs in a
  NixOS VM: `nix-test.yml` builds `checks.x86_64-linux.tests`, and
  `nix/tests/default.nix` is a `runNixOSTest` with
  `qemu.options = [ "-vga none -device virtio-gpu-pci" ]`, running
  `hyprtester`. Confidence: high.
- **Hyprland ships its own integration framework, `hyprtester`.**
  `hyprtester/src/main.cpp` starts `Hyprland --config <lua>` (setting
  `HYPRLAND_HEADLESS_ONLY=1`, which I could not find read anywhere in current
  Hyprland source - treat as vestigial), waits for the socket, runs
  `/output create headless HEADLESS-2`, and the suite drives `hyprctl`.
  `hyprtester/test.lua` disables every real output (`hl.monitor({ output = "",
  disabled = true })`) and uses `HEADLESS-N` monitors, i.e. the VM's virtio-gpu
  supplies the allocator while all tested outputs are headless. Confidence:
  high.
- **Public projects that actually run Hyprland in CI use vkms.**
  - `asafelobotomy/noti-fi` (`.github/workflows/ci.yml`, `hyprland-focus` job +
    `tests/hyprland/focus.py`): `sudo modprobe vkms`, Docker
    `archlinux:latest`, user + `seatd`, `Hyprland -c hypr.lua`, `hyprctl
    clients/activewindow`, foot windows. Latest run I checked
    (`50993680173`, 2026-12-22): `hyprland-focus` **success**.
  - `abhimangs/arch-tracker` (`.github/workflows/ci.yml`, `desktops` job):
    `sudo modprobe vkms`, `chmod 666 /dev/dri/card*`, privileged Arch
    container, `seatd`, `AQ_DRM_DEVICES=$card`, `LIBSEAT_BACKEND=seatd`,
    headless Hyprland smoke. Run `47851068182` (2026-12-07): job **success**.
  - `SocialAcolyte/monet-shot` (`.github/workflows/hyprland.yml`,
    `desktop/tools/hypr-kmod.sh`, `hypr-session.sh`): vkms + uinput, Arch
    container, `seatd`, `AQ_DRM_DEVICES`, `LIBGL_ALWAYS_SOFTWARE=1`, screenshots
    and portal checks. Latest run I checked: **success** (2026-11-08).
  - `CapSoftware/Cap` (`.github/workflows/linux-desktop-reliability.yml`,
    `hyprland` job) and `daylerees/slate`, `lucerna-desktop/lucerna-shell`,
    `trycua/cua` also load vkms for Hyprland jobs (not all checked for green).
- No public project I found runs plain `Hyprland --headless`: that flag does not
  exist (`src/main.cpp` help lists `--config`, `--socket`, `--wayland-fd`,
  `--safe-mode`, `--systeminfo`, `--verify-config`, `--version`,
  `--version-json`, `--locked-cmd`, `--watchdog-fd`, `--i-am-really-stupid`).
  `egdev6/quorb`'s "Hyprland headless" job uses `Hyprland --headless` and is
  `continue-on-error` - it is not evidence.

## Q2 - What aquamarine requires without a GPU

- **Headless backend needs an allocator.** `CBackend::start()` creates
  `primaryAllocator = CGBMAllocator::create(fd, ...)` from the first backend
  with `drmFD() >= 0`; headless returns `-1` for both `drmFD()` and
  `drmRenderNodeFD()` (`aquamarine:src/backend/Headless.cpp`). With no DRM and
  no parent Wayland, startup aborts. A DRI device (or a host Wayland with
  dmabuf) is effectively mandatory. Confidence: high.
- **A render node specifically is not required.** The GBM allocator is created
  from a leased/opened DRM fd; a KMS card works. The wiki says with
  `AQ_NO_KMS_REQUIREMENT=1` a render-only node is accepted
  (`hyprland-wiki:content/configuring/extra/virtual-gpu.md`,
  `.../environment-variables.md`). Note **vkms creates no render node**:
  `DRIVER_MODESET | DRIVER_ATOMIC | DRIVER_GEM` only, no `DRIVER_RENDER`
  (`torvalds/linux:drivers/gpu/drm/vkms/vkms_drv.c`). So on a runner you use the
  vkms **card** node with a seat, not a render node.
- **Mesa llvmpipe can satisfy rendering, not the DRM fd.** llvmpipe provides
  software EGL/GLES; it has no device node. The working combination is
  vkms (DRM fd) + llvmpipe (`LIBGL_ALWAYS_SOFTWARE=1`), which is exactly what
  monet-shot describes ("vkms virtual display (llvmpipe)").
- **Runners have no usable GPU/DRM card by default.** GitHub docs list
  GPU-powered runners only under larger runners; the runner kernel is
  `7.0.0-1024-azure` (`actions/runner-images:images/ubuntu/Ubuntu2604-Readme.md`).
  Public workflows load vkms before starting Hyprland
  (`CapSoftware/Cap`, `SocialAcolyte/monet-shot`, `asafelobotomy/noti-fi`,
  `abhimangs/arch-tracker`). Confidence: high.
- **vkms is available on hosted runners.** `sudo modprobe vkms` succeeds on
  `ubuntu-latest` in the green jobs above; if it fails, installing
  `linux-modules-extra-$(uname -r)` is the documented fallback
  (`monet-shot:desktop/tools/hypr-kmod.sh`, `CapSoftware/Cap`). Whether vkms is
  in the base module package depends on the runner kernel version, so the job
  must try modprobe first and fail loudly if neither works. Confidence: high
  that it works today; medium that it keeps working across runner image
  updates.
- **Can /dev/dri be faked another way?** vkms is the practical answer.
  Alternatives seen: QEMU with virtio-gpu (what Hyprland's NixOS test does,
  TCG only on hosted runners - very slow), or KWin's virtual backend (needs a
  render node). CUSE/umockdev-style fake DRM nodes are not viable for GBM
  ioctls; do not attempt. Confidence: medium (negative result).

## Q3 - Host compositor options on a stock Ubuntu runner

aquamarine's Wayland backend needs `wl_compositor` v6, `xdg_wm_base` v6 and
`zwp_linux_dmabuf_v1` from the host. Measured/sourced versions:

| Host | Version checked | wl_compositor | xdg_wm_base | linux-dmabuf | Can host Hyprland? |
|---|---|---|---|---|---|
| Weston | 14.0.2 (Ubuntu 26.04; 13.0.0 on 24.04) | 5 (measured) | 5 (measured; source `WD_XDG_SHELL_PROTOCOL_VERSION 5`) | absent with pixman/headless | **No** |
| sway | 1.11 / wlroots 0.19.2 (Ubuntu 26.04) | 6 (measured) | 5 (measured) | absent with pixman | **No** |
| labwc | wlroots-based | ~6 | 5 (same wlroots global) | only with GL | **No** (inferred, same wlroots xdg-shell global) |
| KWin | 6.6.7 (Ubuntu 26.04) | 6 (source `static const int s_version = 6`) | 6 (`d->init(*display, s_version)`) | needs a DRM/render device | **Yes, subject to a DRM device**; Nightdrive reports 6.7 virtual works |
| Mutter | untested | ? | ? | ? | UNVERIFIED |

Notes:
- Weston's protocol versions are the same in 13 and 14 as far as the source
  shows (`libweston/compositor.c` `wl_global_create(..., &wl_compositor_interface,
  5, ...)`), so "Weston is too old" is right for every Weston Ubuntu ships.
- sway/labwc advertise `wl_compositor` v6 but `xdg_wm_base` v5 - the exact
  failure in aquamarine issue #398.
- KWin route costs: `kwin_wayland --virtual` exists in 6.6.7
  (`src/main_wayland.cpp`), KWin needs a DRM device for dmabuf, and Nightdrive's
  container image is ~4.5 GB / ~10 min to build. Use only as a fallback.
- Hyprland version needed for the host route: any build using aquamarine with
  the v6 binds (0.14 through current 0.16); Nightdrive tested 0.56. The vkms
  route does not depend on this.

## Q4 - Is Hyprland packaged for Ubuntu runners?

From packages.ubuntu.com (searched all suites, 2026-12-22):

| Ubuntu | hyprland |
|---|---|
| 24.04 LTS (noble) | **not packaged** |
| 26.04 LTS (resolute) | **0.53.3+ds-4** (universe), depends `libaquamarine9 >= 0.10.0` |
| 26.10 (stonking) | 0.56.2+ds-1 |
| next (tenacious) | 0.57.0+ds-1 |

- `ubuntu-latest` is in migration: `actions/runner-images` README currently
  maps `ubuntu-latest` to Ubuntu 26.04, while the GitHub docs page still links
  the 24.04 readme for `ubuntu-latest`. **Pin `ubuntu-26.04` or `ubuntu-24.04`
  explicitly**; do not rely on `-latest` for package availability.
- On 26.04 `sudo apt-get install hyprland` works, but 0.53.3 is the oldest
  dialect Hypranium must support (PRD §13), and its aquamarine is 0.10 - good
  for the "old dialect" matrix, not for current behavior.
- Current Hyprland is best obtained from a container: Arch `hyprland 0.57.2`
  with `aquamarine 0.16.0` (archlinux.org package API, 2026-12-16/20).
  `pacman -S hyprland` is minutes, no build.
- Building from source on Ubuntu is not worth it: Hyprland's own CI builds in
  an Arch container (build time not measured here), and it needs
  hyprutils/hyprlang/hyprgraphics/aquamarine/hyprcursor dev packages. Nix
  (Hyprland flake) is possible but a container is simpler.
- Recommendation: **Arch container** for the real compositor; optionally a
  second job on `ubuntu-26.04` with the distro 0.53.3 package for the old
  dialect.

## Q5 - What Hypranium could test there

Verified to exist on Hyprland:
- `hyprctl` IPC (`.socket.sock`): `version`, `monitors`, `clients`,
  `workspaces`, `activewindow`, `activeworkspace`, `cursorpos`, `dispatch`,
  `keyword`, `reload`, `output create/remove headless`, `getoption`.
- socket2 events (`.socket2.sock`): `workspace>>`, `openwindow>>`,
  `closewindow>>`, `activewindow>>`, etc.
- grim capture: Hyprland implements `zwlr_screencopy_manager_v1` v3
  (`src/protocols/ProtocolManager.cpp`), and grim 1.4 uses that protocol
  (`emersion/grim:main.c`).
- Virtual input: `zwlr_virtual_pointer_manager_v1` v2 and
  `zwp_virtual_keyboard_manager_v1` v1 (`src/protocols/ProtocolManager.cpp`) -
  exactly what hypruse's `wire.py`/`input.py` speak. Note Hyprland does **not**
  implement `ext_virtual_pointer_v1` or `ext-image-copy-capture`.
- Window management for kitty/foot windows, workspaces, focus, resize, close.

Testable in CI with high confidence: hyprctl state parsing, socket2 event
parsing, virtual pointer + keyboard, grim screenshots of a vkms or headless
output, nested-session start/stop/cleanup (hypruse `session.py` discovery logic
plus Hypranium's launcher), indicator suppression (nested mode writes no
state file), both config dialects (with the right Hyprland versions).

Testable with medium confidence (needs a private session bus + at-spi):
AT-SPI window trees of GTK/Qt apps. Set up `dbus-run-session`,
`at-spi2-core`, `toolkit-accessibility`, `NO_AT_BRIDGE=0`. Keep it a separate
non-blocking job; this is the flakiest layer.

Not testable in CI (or not meaningfully):
- Real hardware: Intel i915 specifics, hardware cursors, DPMS/suspend, monitor
  hotplug of real connectors, multi-GPU, colour management.
- Live-desktop mode against the human's session, focus-stealing guarantees,
  bar indicator visibility (no human, no Waybar session).
- Portals/screen-share chooser, signed-in browser profiles, file-chooser
  portal flows (AT-SPI dialogs are possible only with an app that opens one).
- Human handoff, phone handoff, seat guard against a real seat.
- DRM/seat behavior *basics* are in fact exercised on vkms (modeset, DRM master,
  page flip through a real kernel driver); hardware-specific behavior is not.

## Concrete workflow sketch

```yaml
name: hyprland-integration
on: [push, pull_request]
jobs:
  hyprland:
    runs-on: ubuntu-24.04        # pin; ubuntu-latest is migrating 24.04 -> 26.04
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v4

      - name: Virtual DRM card (vkms)
        run: |
          sudo modprobe vkms 2>/dev/null || {
            sudo apt-get update -qq
            sudo apt-get install -y "linux-modules-extra-$(uname -r)"
            sudo modprobe vkms
          }
          sudo modprobe uinput 2>/dev/null || true   # only if real evdev input is tested
          sudo udevadm settle --timeout=30 || true
          card=$(for c in /sys/class/drm/card[0-9]; do
                   case "$(readlink -f "$c")" in */vkms/*) echo /dev/dri/${c##*/};; esac
                 done | head -1)
          test -n "$card" || { echo '::error::no vkms card'; exit 1; }
          echo "CARD=$card" >> "$GITHUB_ENV"
          sudo chmod 666 /dev/dri/card* /dev/uinput 2>/dev/null || true

      - name: Hyprland in Arch (current) with a private seat
        run: |
          docker run --rm --privileged -e CARD -e UID_="$(id -u)" \
            -v "$GITHUB_WORKSPACE:/src" -w /src archlinux:base-devel \
            bash /src/tests/ci/hyprland-ci.sh

      # Optional second job on ubuntu-26.04, no container:
      #   sudo apt-get install -y hyprland kitty grim seatd
      #   same seatd/user setup, Hyprland from /usr/bin (0.53.3, hyprlang dialect)
```

Inside `tests/ci/hyprland-ci.sh` (sketch; not written as product code here):

```bash
pacman -Syu --noconfirm --needed hyprland kitty grim jq seatd mesa dbus ttf-dejavu
useradd -m -u "${UID_:-1000}" tester
chmod 666 "$CARD"
SEATD_VTBOUND=0 seatd -u tester -l error &
for _ in $(seq 50); do [ -S /run/seatd.sock ] && break; sleep 0.1; done
su tester -c '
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
  kitty --title ci & sleep 2
  hyprctl clients -j | jq -e ".[] | select(.title==\"ci\")"
  grim -o TEST-1 /tmp/shot.png && python3 -c "from PIL import Image; im=Image.open(\"/tmp/shot.png\"); assert im.getbbox()"
  python -m hypranium.wire ...        # virtual pointer move/click
  hyprctl dispatch exit
'
```

Minimal Hyprland config for CI:

```lua
hl.monitor({ output = "", mode = "1280x720@60", position = "auto", scale = 1 })
hl.config({ misc = { disable_hyprland_logo = true, disable_splash_rendering = true } })
```

(for 0.53.x use the hyprlang equivalent `monitor=,1280x720@60,auto,1`).

Assertions worth having: `hyprctl version -j` tag is the packaged version;
`monitors -j` has the vkms/headless output; a window opens and is listed;
workspace switch emits the socket2 event; grim PNG is non-blank; virtual
pointer moves `cursorpos` and changes `activewindow`; session stop leaves no
Hyprland process and cleans the runtime dir; nested mode writes no indicator
state file.

## What not to attempt

- `Hyprland --headless` - no such flag; Weston/sway/labwc as host - they cap
  `xdg_wm_base` at v5; the plain headless backend without any DRM device -
  aquamarine aborts with "no allocator available".
- Faking `/dev/dri` without a kernel driver; do not run Hyprland as root
  (`src/main.cpp` refuses it) - make a user and run `seatd`.
- Expecting vkms to provide a render node - it creates only a KMS card.
- Relying on `ubuntu-latest` staying on one Ubuntu release; pin the label.
- Hardware-specific tests (DPMS, hotplug, hardware cursor, multi-GPU) and the
  live-desktop/human-facing behavior in CI.

## Confidence summary

| Claim | Confidence |
|---|---|
| Headless backend alone fails without a DRM/Wayland allocator | High (source + issue) |
| Hosted runners have no usable GPU; vkms is loadable and works today | High (green public workflows) |
| Hyprland starts on vkms + seatd + llvmpipe and `hyprctl` works | High (two green jobs) |
| `output create headless` works on a vkms-backed Hyprland | Medium (proven in Hyprland's VM tests, not directly on vkms) |
| grim / virtual pointer / virtual keyboard work in that session | Medium-high (protocols in source; capture proven on vkms by monet-shot) |
| Weston and sway/labwc cannot host Hyprland | High (measured protocol versions) |
| KWin virtual can host Hyprland | Medium (source v6/v6 + Nightdrive report; needs a DRM device) |
| AT-SPI inside the nested session in CI | Medium-low (possible, flaky) |
| vkms availability across future runner images | Medium (depends on runner kernel) |
