# Cad Capsule

An experimental rootless Linux container for Autodesk Fusion®. It uses Wine,
a persistent private home, and browser/protocol routing for sign-in. The original
integration code is [MIT licensed](LICENSE).

**Locally verified:** installation, host Chrome login, opening existing projects,
API modeling and local F3D export/import, and a replacement New Design chooser.
The native design-type selector still hangs under the tested Wine setup. These
results come from one NVIDIA PC; see [validation and limits](docs/VALIDATION.md)
for the environment and the difference between automated and interactive checks.

**Occasional Wine restarts are still needed.** If the canvas goes blank or
stops resizing, save and close Fusion. [Automatic cleanup](#automatic-wine-cleanup)
can end the idle Wine session after each exit. If it is disabled or the problem
persists, follow the [full restart procedure](docs/TROUBLESHOOTING.md#restart-the-full-wine-session).
The underlying intermittent fault remains unresolved.

Autodesk software and installers are obtained by the user at runtime. No Autodesk
binaries, account data, designs, or initialized images are published here. Read
[licensing and publication boundaries](docs/LEGAL.md) before contributing or
redistributing anything.

## Requirements

- An x86-64 Linux desktop with an NVIDIA GPU. Other GPU wiring is not implemented.
- Rootless Podman, Python 3.11 or newer, `xauth`, `xdg-utils`, and
  `desktop-file-utils`. On Ubuntu:

  ```sh
  sudo apt update
  sudo apt install podman python3 xauth xdg-utils desktop-file-utils
  ```

- [NVIDIA Container Toolkit with CDI](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/cdi-support.html).
  `nvidia-ctk cdi list` must list `nvidia.com/gpu=all`.
  For a private Podman installation, the launcher [checks GPU paths and device
  assignments](docs/TROUBLESHOOTING.md#nvidia-driver-updates) before creating
  a container, including after reboots and driver updates.
- A desktop terminal with a local `DISPLAY` and working Xauthority cookie.
  Wayland uses the host's XWayland server; no `xhost +` is needed.
- An authorized Autodesk account, an internet connection, and enough real free
  space for the application, downloads, caches, and optional snapshots.

The launcher does not install host packages or replace the host graphics driver.
Before changing drivers, Wine, DXVK or Fusion, follow the
[update checklist](docs/TROUBLESHOOTING.md#update-checklist).

## Build and install

```sh
./capsule build
./capsule gpu-check
```

`gpu-check` must show the real NVIDIA device. GPU visibility alone does not
verify Fusion's viewport.

Download the Windows streaming installer through your authorized
[Autodesk account](https://manage.autodesk.com/) or the
[official product page](https://www.autodesk.com/products/fusion-360/overview).
Check its origin, signature, and applicable terms yourself. The launcher's MZ
header check validates file format, not publisher identity.

```sh
./capsule install "$HOME/Downloads/Fusion Client Downloader.exe"
./capsule status
```

Use the actual filename. Cad Capsule privately stages the input by SHA-256,
initializes Wine, and runs the Windows installer from a writable working
directory. The installer downloads and registers the application normally;
review its dialogs and agreements yourself. Matching open-source Wine Mono and
Gecko components are cached from WineHQ using hashes from the installed Wine
modules. Interrupted Wine initialization is retried.

Before the installer runs, an original Windows helper creates and verifies the
current user's Quick Launch, User Pinned/TaskBar, and ImplicitAppShortcuts folders.
Launch repeats this preparation for existing prefixes. This carries the local
update repair into new installations without changing vendor files or folder
locations. The helper is compiled from source in a separate image-build stage;
the cross-compiler is not installed in the runtime image.

**Leave the container running until installation actually finishes.** The
bootstrap executable can exit while its children are still downloading or
installing. A zero exit code or discovered launcher does not establish a complete
installation. Do not start another installer while one is active.

`./capsule status` reports bootstrap state, launchers, protocol registration, and
installation-log paths. `./capsule shell` opens a container shell for inspecting
private logs. Vendor-documented installer arguments can follow `--`:

```sh
./capsule install "$HOME/Downloads/Fusion Client Downloader.exe" -- --process update
```

## Configure graphics and launch

Save your work and close Fusion before stopping the container. `stop` terminates
its Wine session and removes the container, while retaining the private home.

The tested configuration uses official DXVK 3.2 for Fusion's Direct3D viewport.
Obtain and verify an unmodified archive from
[upstream DXVK](https://github.com/doitsujin/dxvk/releases); check its
[driver requirements](https://github.com/doitsujin/dxvk/wiki/Driver-support).
After the Autodesk installation and its child processes have finished:

```sh
./capsule stop
./capsule dxvk "$HOME/Downloads/dxvk-X.Y.Z.tar.gz"
./capsule host-browser enable
./capsule launch --webview-wine --ui-scale 2 --new-design-bridge
```

Replace the DXVK filename with your downloaded release. Only the x32/x64
`d3d11.dll` and `dxgi.dll` are copied into the private prefix. Their native/builtin
overrides apply to `Fusion360.exe`; existing global overrides are preserved.
Launch setup also prefers Fusion's own supplied `msvcp140.dll` when needed,
preserving an existing per-application override. It downloads no Microsoft DLLs.

The example uses the tested compatibility options:

| Option | Effect and persistence |
| --- | --- |
| `--webview-wine` | Uses Qt OpenGL and disables Chromium GPU acceleration and the embedded Windows browser sandbox for this launch and its children. The embedded browser loses that additional isolation layer. |
| `--ui-scale 2` | Sets native Wine DPI to 200% (192 DPI). Accepts 0.5–4.0; persists in the prefix. A full Wine restart is required when changing it. Use `1` to restore 96 DPI. |
| `--new-design-bridge` | Installs/enables the original local Part/Assembly/Hybrid chooser. Its startup setting persists. |
| `--native-new-design` | Disables that add-in on the next Fusion startup. Omitting both design flags preserves its current setting. |
| `--webview-software` | Separate diagnostic mode for Qt WebEngine/Quick software rendering. Cannot be combined with `--webview-wine`; see [troubleshooting](docs/TROUBLESHOOTING.md). |

The design bridge uses Fusion's supported API and a local HTML palette. It
cancels the stuck native selector and defers document creation to the main event
loop. Closing the final design does not open the chooser. No vendor executable
is modified.

Launch discovery prefers an installer-created shortcut, then a vendor
`FusionLauncher.exe` whose INI points to an installed Fusion executable in the
same production tree. The launcher and application can occupy separate
deployment folders. If several fallback versions exist, use
`./capsule status` and `./capsule launch --launcher '/container/path/to/FusionLauncher.exe'`.
Keep the vendor launcher as the target; directly running `Fusion360.exe` failed
in the local test.

With `--webview-wine` and the default launcher, Cad Capsule starts the
installed Autodesk Identity Manager early when it recognizes the configuration.
This gives the sign-in service time to start before Fusion connects. See
[sign-in timing](docs/TROUBLESHOOTING.md#fusion-mentions-a-firewall-before-sign-in)
if Fusion reports a firewall error.

**Click once and let Fusion finish starting.** If the desktop shows
**Wait / Force Quit** during loading, choose **Wait** first. Cad Capsule
recognizes repeat launches and checks that Fusion finishes initialization
and answers a window message. If Fusion exits early, the default launcher
can try once more after Wine shuts down. It never force quits a live
application automatically.

See [startup monitoring](docs/TROUBLESHOOTING.md#startup-monitoring) for
the private startup history, retry conditions and confirmed restart option.
The launcher uses `notify-send` for optional desktop updates and Zenity for
restart confirmation. On Ubuntu these come from `libnotify-bin` and `zenity`.

## When Fusion will not close

Try closing Fusion normally so you can save your work. If it hangs, run
`./capsule force-quit` from the same host environment as your launcher.
With a private launcher, use its `force-quit` command. The desktop prompt
requires Zenity and defaults to Cancel. You can also add
[Force Quit Fusion to the desktop menu](docs/TROUBLESHOOTING.md#desktop-shortcuts-for-force-quit).

**Confirming Force Quit discards unsaved changes and interrupts any
installation, update or download inside that container.** The next launch
creates a new container with your existing private home and saved projects.
See [emergency shutdown](docs/TROUBLESHOOTING.md#force-quit-a-stuck-session).

## Automatic Wine cleanup

This policy defaults to off. Enable it once for the private profile, even
while Fusion is open.

```sh
./capsule wine-cleanup enable
./capsule wine-cleanup status
```

After the last Fusion process exits, the helper waits for at least ten quiet
seconds before ending the private Wine server and eligible background
helpers, including leftovers from a crash. An unresponsive Fusion process
still counts as running. The next launch starts Wine again. Closing a design
tab leaves Fusion running. A quick relaunch waits for pending cleanup. To check the last
shutdown, run `./capsule wine-cleanup status` again after closing Fusion.

The Podman container, desktop helpers, installed software, sign-in data and
projects stay in place. Run `./capsule wine-cleanup disable` to turn off
the monitor. See
[cleanup behavior and limits](docs/TROUBLESHOOTING.md#automatic-wine-cleanup)
for blocked cleanup and manual recovery.

## Browser sign-in

The initial browser is Linux Firefox inside the container. The host Chrome mode
used above opens your existing host Chrome session and registers a user-local
return handler for `adskidmgr:` and `adsk.idmgr:`.

Start sign-in from Fusion. Complete it in Chrome and allow **Open Cad Capsule —
Autodesk sign-in** when prompted. An old account-page tab may contain an expired
attempt. The container must remain running for the return link.

```sh
./capsule host-browser enable   # Use the existing host Chrome session
./capsule host-browser disable  # Return to container Firefox; restore prior handlers
```

The relay uses a private Unix socket and checks the caller's user ID. It forwards
HTTP(S) URLs and the installed Identity Manager sign-in page; arbitrary file URLs
are rejected. Chrome's profile and the host D-Bus are not mounted. Authentication
URLs are passed as single arguments without a shell and are not logged by the
relay. Re-enable host-browser mode if you move the checkout.

For **No Apps Available**, missing return links, or clock mismatch errors, use the
[troubleshooting guide](docs/TROUBLESHOOTING.md).

## Python scripting

After installing Fusion, prepare its Windows Python tooling and a script:

```sh
./capsule python setup
./capsule python new MyScript
./capsule python install MyScript
./capsule python check MyScript
```

Edit `~/.local/share/cad-capsule/projects/scripts/MyScript/MyScript.py` on the host
and run it from Fusion's **Scripts and Add-Ins** dialog (`Shift+S`). The helper
selects the running Fusion deployment, creates a private pip venv, and installs
script-local Windows dependencies with a hashed lock. It preserves Autodesk's
Python installation and existing add-ins. See the [Python procedure](docs/PYTHON.md)
for requirements, dependency updates, offline wheels, path mapping, and limits.

## Material and appearance libraries

After installation finishes, prepare the optional download helper before starting
Fusion. If Fusion is already open, save your work before restarting it:

```sh
./capsule materials prepare
./capsule launch --webview-wine --ui-scale 2 --new-design-bridge
# Sign in and wait for startup to finish. Leave Fusion open for the next command.
./capsule materials download
./capsule materials status
```

The helper asks Fusion's native service for unfinished appearance assets in its
current catalog. It also checks the installed physical-material stores and
referenced texture files. Downloaded files remain in the private prefix; no
Autodesk library is bundled in this project or its image. Successful downloads
are retained on interruption. The temporary helper stops and disables its own
startup afterward. See [the library procedure](docs/MATERIALS.md) for resuming,
cache locations, and verification limits.

## Gray file dialogs, floating panels and blurry measurements

Try this optional X11 workaround if a dialog ignores mouse clicks, if the
Browser tree floats over other apps or shows only empty outlines, or if
Fusion's lower-right measurements look blurry. You can toggle it with Fusion
open. The choice persists across launches.

```bash
./capsule window-overlays enable
./capsule window-overlays disable  # Restore normal Wine window handling
```

See [file dialogs and panels](docs/TROUBLESHOOTING.md#gray-file-dialogs-and-floating-browser-panels),
[missing tree labels](docs/TROUBLESHOOTING.md#browser-tree-shows-only-outlines)
and [measurement text](docs/TROUBLESHOOTING.md#blurry-edge-lengths-or-face-areas)
for details and limitations.

## Desktop health warnings

To suppress repeated GNOME **Wait / Force Quit** warnings while Fusion is working:

```sh
./capsule window-health suppress
./capsule window-health restore  # Re-enable normal desktop checks
```

This persistent, optional policy removes only `_NET_WM_PING` from windows owned
by Fusion in this Wine prefix. Close/focus protocols, other applications, and
GNOME's global timeout are preserved. **It also hides warnings for real Fusion
hangs; it does not fix a stalled operation.**

## Private state and snapshots

State defaults to `~/.local/share/cad-capsule/`, outside the checkout:

| Path | Contents |
| --- | --- |
| `home/` | Wine prefix, installed application, browser profile, caches, account state |
| `installers/` | Privately staged Windows installer, optional DXVK archive and optional session helper sources |
| `projects/` | Files shared read-write at `/projects` in the container |
| `snapshots/` | Offline copies of `home/` with image identity |
| `runtime/` | Private session directories, removed when their container is stopped |
| `startup.log`, `startup.log.1`, `startup.lock` | Recent launch milestones and the per-profile launch lock |
| `tooling/` | Optional private Podman installation, NVIDIA device configuration and previous configuration backup |

The filesystem containing `installers/` must support hard links. The launcher
copies each new input to a private temporary file in that directory before
linking the completed file under its content hash. It rejects symbolic links
at the destination.

Save and close Fusion, then take an offline snapshot before experimenting with
Wine versions or application updates:

```sh
./capsule stop
./capsule snapshot
```

Snapshots contain credentials and proprietary files: keep them private. They
exclude project files and the container image, so back up projects and retain the
recorded image separately. Rebuilding does not update an already running
container; stop and recreate it when you are ready to use the new image. A newer
Wine runner may upgrade the prefix. Snapshots do not guarantee future cloud
service compatibility.

| Environment variable | Default / purpose |
| --- | --- |
| `CAPSULE_STATE_DIR` | `~/.local/share/cad-capsule`; locations overlapping the checkout are rejected |
| `CAPSULE_CONTAINER` | `cad-capsule` |
| `CAPSULE_IMAGE` | `localhost/cad-capsule:dev` |
| `CAPSULE_UI_SCALE` | Optional launch default; `--ui-scale` takes precedence |
| `CAPSULE_CHROME` | `google-chrome`; choose another installed Chrome executable when enabling host-browser mode |
| `CAPSULE_TZ` | `Etc/UTC`; avoids the tested Wine clock-representation error without changing the host clock |
| `CAPSULE_BASE_IMAGE` | `docker.io/library/ubuntu:24.04`; resolved to a digest by `build` |
| `WINE_CHANNEL` | Build-time `staging`; also accepts `stable` or `devel` |
| `WINE_VERSION` | Optional exact available Wine package version at build time |

Builds fetch current signed packages and record versions at
`/usr/local/share/cad-capsule/packages.tsv`; the package set is not fully locked.
Retain a working image and retest dependency or host-driver changes. Proprietary
software is never installed during image build.

The container shares the host X server and GPU. Treat it as a compatibility
environment rather than a strong desktop security boundary.

See [troubleshooting](docs/TROUBLESHOOTING.md),
[validation and known limits](docs/VALIDATION.md), and
[contributor checks and architecture](CONTRIBUTING.md).

Autodesk and Fusion are trademarks of the Autodesk group of companies.
Cad Capsule is not affiliated with, endorsed by, or sponsored by Autodesk.
