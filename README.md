# Cad Capsule

An experimental Linux container environment for use with Autodesk Fusion®.
Original orchestration code is licensed under [MIT](LICENSE).

**Status: installation, host Chrome login, and automated CAD smoke tests verified
on one PC on November 28, 2026. Fusion 2706.1.17 runs under Wine Staging 11.23;
DXVK 3.2 enabled verified viewport image export. Native Part/default-document
commands, sketch/extrude modeling, and a local F3D export/import round trip passed.
Existing projects open successfully. The native New design-type selector still
hangs under Wine. An opt-in replacement chooser offers Part, Assembly, and Hybrid;
all three types and Cancel passed automated tests through its HTML controls.
The user confirmed that the earlier default-only bridge fixed interactive New.
The user confirmed the replacement chooser works. This is not a full
compatibility claim.** Existing community
installers are not bundled or used as a foundation.

## What is in the project

- A rootless Podman launcher and Ubuntu 24.04 container recipe.
- Upstream Wine packages and a native Linux Firefox package from Mozilla's APT
  repository. Firefox is the initial freely licensed browser candidate; an
  optional host Chrome relay is available for browser-based sign-in.
- A private D-Bus session and container-local browser/protocol associations.
- A persistent home and Wine prefix for the Windows streaming installer, all
  subsequently downloaded components, login state, and application updates.
- Optional installation of D3D11 DLLs from a user-supplied upstream DXVK archive.
- Source checks and a build smoke test, with no application binaries published.

Autodesk software, browser profiles, model files, installers, fonts from Windows,
and downloaded proprietary dependencies are **not included in the repository**.
Read [licensing and provenance](docs/LEGAL.md) before publishing derivatives or
container images.

## Host prerequisites

The initial launcher targets an x86-64 Linux desktop with an NVIDIA GPU. The
development PC reports Ubuntu 26.04, GNOME/Wayland, an i9-13900KF, 32 GB RAM, and an
RTX 4090. The image uses Ubuntu 24.04 userland independently of the host version.

1. Install Podman, `xauth`, and desktop registration tools from your distribution. On Ubuntu:

   ```sh
   sudo apt update
   sudo apt install podman xauth desktop-file-utils
   ```

2. Install/configure [NVIDIA Container Toolkit with CDI](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/cdi-support.html).
   `nvidia-ctk cdi list` should list `nvidia.com/gpu=all`. The project never replaces
   the host graphics driver or installs host packages automatically.
3. Run from a desktop terminal with a local `DISPLAY` and working `xauth` cookie.
   Wayland is supported through the host's XWayland server. No `xhost +` is needed.
4. Have sufficient real free space for the installed application, installer
   downloads, caches, and snapshots. Installation is online. The launcher never
   falsifies disk-space checks or changes Autodesk executables.

## Build and check graphics

```sh
./capsule build
./capsule gpu-check
```

The local build resolves the Ubuntu base image to a digest. It fetches current
signed upstream packages and records their versions in the image at
`/usr/local/share/cad-capsule/packages.tsv`. This is **not** a fully locked package
build. Retain the built image; changing Wine, dependencies, or host drivers needs
retesting. `WINE_CHANNEL=stable|staging|devel` and an available exact `WINE_VERSION`
can be supplied when building; the initial default is staging. Proprietary
software is never installed during image build.

`gpu-check` must show the real NVIDIA device rather than only a software Vulkan
renderer. This checks container GPU visibility, not Fusion's viewport.

## Install from Autodesk's Windows downloader

Download the current Windows installer yourself through your authorized
[Autodesk account](https://manage.autodesk.com/) or
[official product page](https://www.autodesk.com/products/fusion-360/overview).
Check its origin/signature and applicable license terms. This project does not
authenticate the publisher of a supplied executable; an MZ header only checks its
file format.

```sh
./capsule install "$HOME/Downloads/Fusion Client Downloader.exe"
./capsule status
```

Use the actual downloaded filename. The launcher privately stages the file under
its SHA-256 outside the checkout, mounts that directory read-only, initializes
the persistent prefix, and runs the **Windows installer under Wine**. The
installer performs its own download, unpacking, registration, and setup. It runs
from a writable working directory. Standard UI installation is the default:
review Autodesk's dialogs and applicable agreements yourself.

Before Wine's first initialization, the runtime prepares its matching open-source
Mono and Gecko components in the private Wine cache. Filenames and integrity
hashes are read from the installed Wine modules; downloads use WineHQ over HTTPS.
Wine also checks the component-specific hash before installing from that cache.
This avoids Wine's separate component-download dialogs, which can block first-run
setup under native input restrictions on Wayland. An interrupted Wine prefix is
retried instead of treating the mere presence of a registry file as completion.

**Keep the container running until the actual installation finishes.** A small
bootstrapper can exit while `streamer.exe` and other children continue downloading
or installing. The long-lived container and private bus remain alive after the
`install` command returns. `status` reports the bootstrap state, discovered
launchers, Windows protocol registration, and installation-log paths. It does
not label a partial download or a zero exit code as a verified installation.
Do not run another installation while a downloader is still active.

Open `./capsule shell` to inspect local installation logs when necessary. Autodesk
documents its [streaming installation and logs](https://help.autodesk.com/view/fusion360/ENU/?caas=caas%2Fsfdcarticles%2Fsfdcarticles%2FUsing-installation-log-files-to-resolve-installation-or-update-problems-in-Fusion-360.html).
Logs can contain private information; review and redact before sharing.

Normal vendor-documented switches can be forwarded after `--`, for example a
per-user update with the current installer:

```sh
./capsule install "$HOME/Downloads/Fusion Client Downloader.exe" -- --process update
```

The project does not pre-accept vendor agreements, provide an Autodesk license,
extract an unofficial portable installation, or bypass authentication. If the
official installer fails under Wine, preserve its private logs and report the
failure without publishing proprietary files.

## Optional DXVK, then launch

When the installed Fusion directory includes `msvcp140.dll`, launch setup prefers
that runtime with a `native,builtin` Wine override scoped to `Fusion360.exe`.
An existing per-application override is preserved. Wine Staging 11.23's builtin
MSVCP140 raised an unimplemented `std::get_new_handler` exception during the
verified startup test. Preferring the application-supplied DLL let Fusion
authenticate and initialize its first blank document. The launcher configures
only `HKCU\Software\Wine\AppDefaults\Fusion360.exe\DllOverrides\msvcp140`;
Identity Manager's runtime selection is unchanged. No Microsoft runtime files
are downloaded, copied, patched, or redistributed by this setup step.

After the installer has completed, close its applications and restart the
container before changing DLLs. Obtain an unmodified `.tar.gz` release from
[upstream DXVK](https://github.com/doitsujin/dxvk/releases) and verify its origin.

```sh
./capsule stop
./capsule dxvk "$HOME/Downloads/dxvk-X.Y.Z.tar.gz"
./capsule launch
```

The DXVK command copies only the upstream x32/x64 `d3d11.dll` and `dxgi.dll` into
the private prefix, configures native/builtin overrides scoped to `Fusion360.exe`,
and records the archive hash. Existing global Wine overrides are left unchanged.
DXVK retains its own license; its binaries are not committed here. Current
DXVK releases have specific driver requirements: consult its upstream docs.

In the local comparison, WineD3D created valid geometry but produced no viewport
image files despite the API reporting success. With official DXVK 3.2 on NVIDIA
580.178.04, the same test produced PNG and JPEG images; the PNG was visually
checked and showed the expected solid cylinder. DXVK logs confirmed the RTX 4090.
The downloaded archive matched the SHA-256 digest in the upstream release
metadata. See [DXVK 3.2](https://github.com/doitsujin/dxvk/releases/tag/v3.2) and
[driver requirements](https://github.com/doitsujin/dxvk/wiki/Driver-support).

Launch discovery first uses an installer-created product shortcut. If none is
available, it looks for `FusionLauncher.exe` with its adjacent configuration and
`Fusion360.exe` in the per-user versioned `webdeploy/production` directory. It
does not hardcode a deployment hash or choose arbitrarily between multiple
fallback versions. Use the paths from `status` to select explicitly if necessary:

```sh
./capsule launch --launcher '/home/capsule/.local/share/cad-capsule/wineprefix/drive_c/users/capsule/AppData/Local/Autodesk/webdeploy/production/VERSION/FusionLauncher.exe'
```

If the embedded Home page times out or new-design initialization hangs, an
optional diagnostic launch disables GPU acceleration in Qt WebEngine and Qt
Quick. Fully close Fusion and stop its container first, then run:

```sh
./capsule stop
./capsule launch --webview-software
```

This uses Qt's documented `QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu` and
`QT_QUICK_BACKEND=software` controls for that launch and its child processes.
It replaces those two variables for the diagnostic process only; it does not
edit Fusion preferences, CAD graphics settings, or Wine DLL overrides. Omit
the switch on a subsequent fresh launch to return to the normal environment.
See [Qt WebEngine hardware acceleration](https://doc.qt.io/qt-6.8/qtwebengine-features.html#hardware-acceleration).
With the application-supplied C++ runtime above, this option and 150% UI scaling
allowed the local test to create a design and enter Sketch. The contribution of
the rendering option has not been isolated. The embedded Home page still timed
out and the left panel remained blank. Rebuild the image after updating the
source to add these options.

For small text and controls on a high-resolution display, use
`./capsule launch --ui-scale 1.75` for 175% Wine desktop UI scaling. The supported range is
0.5–4.0. `CAPSULE_UI_SCALE` supplies a default; an explicit flag takes precedence.
Close Fusion and stop its container before changing this setting. The option
sets `HKCU\Control Panel\Desktop\LogPixels` to the nearest integer DPI at
`96 × scale`, using the same setting as Wine's graphics configuration. It
persists in the private Wine prefix and affects other Wine applications there;
omitting the flag retains it. Use `--ui-scale 1` to restore 96 DPI. Host desktop
and Chrome settings are unchanged. Scaling works with either browser mode.

The earlier `QT_SCALE_FACTOR` approach did not change Fusion's UI: its effective
Qt factor remained 1.0. With native Wine DPI set to 288, Qt enabled native
high-DPI scaling and all six observed browser renderers reported an actual
device scale of 3. The launcher clears the global Qt multiplier when setting
native DPI to avoid multiplying the scale twice. See Wine's
[DPI configuration implementation](https://github.com/wine-mirror/wine/blob/master/programs/winecfg/x11drvdlg.c)
and [Qt's platform DPI guidance](https://doc.qt.io/qt-6/highdpi.html#configuring).
The 300% test was subsequently reduced to 200% (192 DPI), with browser renderer
arguments confirming an effective device scale of 2.
The current requested scale is 175% (168 DPI).

For a blank embedded Home page or data panel on the tested Wine setup, use the
separate Wine browser compatibility mode. Close Fusion before restarting:

```sh
./capsule stop
./capsule launch --webview-wine --ui-scale 1.75
```

This mode selects Qt's OpenGL compositor with `QSG_RHI_BACKEND=opengl` and
`QT_OPENGL=desktop`, clears `QT_QUICK_BACKEND`, and disables Chromium GPU
acceleration. It also sets `QTWEBENGINE_DISABLE_SANDBOX=1`: the embedded
browser's Windows sandbox prevented renderer startup in the local Wine test.
**The embedded browser therefore loses that additional isolation layer.**
The mode is opt-in and applies only to that launch and its children; container
isolation, the CAD graphics driver, and host Chrome settings are unchanged.
It cannot be combined with `--webview-software`. Omit it on a fresh launch to
restore the inherited environment. See Qt's
[sandbox controls](https://doc.qt.io/qt-6.8/qtwebengine-platform-notes.html#sandboxing-support)
and [graphics backend controls](https://doc.qt.io/qt-6.8/qtwebengine-features.html#changing-the-graphics-api-backend-in-qt).

In the actual installation test, this combination let Home finish loading and
reach its ready state, with renderer threads running and no shared-DXGI-texture
errors. Qt reported OpenGL, and visual testing confirmed the white stripe was
gone. The current local configuration uses 175% native Wine scaling and DXVK
for Fusion's Direct3D graphics.

Keep the installer-created shortcut or `FusionLauncher.exe` as the launch target.
In a direct `Fusion360.exe` diagnostic launch, the bundled Node document service
exited with `open EISDIR` while initializing standard error, and New Design
hung. Returning to the installer-created shortcut let that service connect and
initialize, and the startup document completed in 3.25 seconds. This did not
resolve the later New Design wait. A live trace located that wait in
`DocumentTypeSelectorDialog::show`; the user confirmed that the selector remained
open even after selecting a design type and clicking Create.

Fusion documents a preference for bypassing the dialog on New Tab (+): **Preferences > General >
New document tab (+) creates default design**. Autodesk also documents Ctrl+N as
the shortcut to create the default design directly. The local setting was changed
from OFF to ON and verified after container recreation. In this installed build,
the equivalent built-in Text Commands are:

```text
Options.Get NewDocTabCreatesDefaultDesign
Options.Set NewDocTabCreatesDefaultDesign ON
Options.Save
```

Use `OFF` to restore the preference. This setting alone did not resolve the
subsequent interactive freeze. These commands were checked against this
installation's `TextCommands.List` help. Its Python preference API does not yet
expose the newer property shown in current Autodesk documentation.

A temporary original add-in exercised Fusion's native `NewPartDocumentCommand`
and `NewSingleDocumentCommand`: each created a valid document and returned to
`SelectCommand`. Separate API checks created a circle and extruded it into a
solid with the expected volume, exported a local F3D, and re-imported it with the
same geometry. No cloud model was created or changed. Native desktop control
was unavailable in the test session, so tests used Fusion's supported API.
The user subsequently confirmed interactive New works with the default-only
bridge; that version skipped type selection. See
[Autodesk's design creation workflow](https://help.autodesk.com/cloudhelp/ENU/Fusion-Designs/files/ASM-CREATE-DESIGN.htm)
and [document creation API](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_Documents_add.htm).
The more targeted, optional command bridge can be enabled after rebuilding:

```sh
./capsule stop
./capsule launch --webview-wine --ui-scale 1.75 --new-design-bridge
```

This installs the original MIT-licensed `CadCapsuleNewDesign` add-in in the private
Fusion profile. It cancels `NewDocumentCommand` and displays a small local HTML
palette with Part, Assembly, and Hybrid choices, plus Create and Cancel. Create
queues a later main-thread event, creates a document, and sets its selected design
intent through the supported API. The bridge allows the internal New request
raised by document creation, preventing recursion. It does not modify vendor
binaries or load a remote webpage.

The palette avoids the native selector's command-dialog lifecycle and also works
without an open document. In the installed application, automated tests selected
each type and clicked the original HTML Create control through Fusion's palette
API. Each created exactly one valid document with the matching design intent
and returned to `SelectCommand`. The HTML Cancel control created no document.
An existing local F3D imported successfully and retained its expected solid volume.
The user subsequently confirmed the replacement chooser works interactively.
Closing the final document also raises an internal New request in Fusion. The
bridge cancels that request without showing the chooser; a later explicit New
still opens it. The palette is explicitly resized after each show: the initial
constructor size alone left a 94 × 24 browser viewport under Wine, placing Create
offscreen. Supported docking and size APIs now keep the controls in view. Temporary diagnostic code was removed after testing.

See Autodesk's [palette API](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/Palettes_UM.htm),
[document intent creation](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/DocumentCreation_Sample.htm),
[command cancellation](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_UserInterface_commandStarting.htm),
and [deferred custom events](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_Application_fireCustomEvent.htm).
The add-in has no network listener. Its private diagnostic log records event names,
selected design types, and timestamps, with error tracebacks if a call fails;
it does not record model contents or account information.

Enabling persists across launches. To disable it, close Fusion and run:

```sh
./capsule stop
./capsule launch --webview-wine --ui-scale 1.75 --native-new-design
```

Omitting both flags preserves its current startup setting. No vendor binaries
are modified or redistributed.

## False desktop “not responding” popups

On the tested GNOME desktop, the default health-check timeout is five seconds.
Fusion can miss that X11 ping while still doing useful work. To suppress the
repeated **Wait / Force Quit** dialog for Fusion in this private prefix:

```sh
./capsule window-health suppress
```

This setting persists in the private home. A container helper removes only
`_NET_WM_PING` from windows whose class and owning process identify Fusion and
whose `WINEPREFIX` matches this container. Window-close and focus protocols are
preserved. Other applications and GNOME's global timeout are unchanged. This
suppresses real hang warnings for Fusion too; it does not improve responsiveness
or recover a genuinely stalled operation.

Restore the normal window-manager checks with:

```sh
./capsule window-health restore
```

The helper restores ping on surviving windows and applies the selected policy to
new Fusion windows. It uses the separately packaged Python Xlib dependency;
no Wine or Autodesk binaries are patched. See the
[window-manager protocol](https://specifications.freedesktop.org/wm/latest/ar01s06.html)
and [Mutter's X11 ping handling](https://gitlab.gnome.org/GNOME/mutter/-/blob/main/src/x11/window-x11.c).

## Login round trip

```text
Fusion / Wine → capsule-browser → Linux Firefox in this container
Firefox → adskidmgr: URI → capsule-callback
capsule-callback → Wine ShellExecute → installed Identity Manager → Fusion
```

The Wine browser registry names the internal browser launcher explicitly. Linux
MIME associations route `adskidmgr:` to the callback wrapper. That wrapper passes
the original URL as a single argument to `wine start`, using the installed
Windows protocol registration and the same prefix. It does not guess Identity
Manager arguments, decode the callback, or write callback URLs to relay files.
Wine 11.23 failed a native test of a per-user-only protocol registration.
When Autodesk registers under `HKCU\Software\Classes`, the callback wrapper
copies that complete registration unchanged to `HKCR` before ShellExecute.
No executable is patched and no authentication parameters are fabricated.
The tested Wine build also rejected long protocol URLs. If URL ShellExecute
fails, the wrapper reads the vendor's registered command and recognizes only
the exact `"executable.exe" "%1"` form. It maps that executable with `winepath`
and launches it with the original URL as its single parameter. Unknown command
formats and executables outside the private prefix are rejected.
The application itself may retain authentication data in its private profile.

The internal browser has a dedicated profile and private D-Bus. The host home,
host D-Bus, and host desktop portal are not mounted. A browser confirmation to open the
registered application is expected. There is no Windows browser requirement.
Custom protocol routing follows the
[Freedesktop scheme-handler convention](https://specifications.freedesktop.org/shared-mime-info/latest/ar01s02.html);
Autodesk documents the [Identity Manager callback](https://www.autodesk.com/support/technical/article/caas/sfdcarticles/sfdcarticles/Browser-Sign-in-Open-Product-Troubleshooting-Guide-for-Desktop.html).

### Use your existing host Chrome

```sh
./capsule host-browser enable
./capsule launch
```

This opt-in mode opens browser requests in the host's existing Google Chrome
session. Chrome keeps its profile on the host. A private Unix socket forwards
browser requests; the host D-Bus and Chrome profile are not mounted into the
container. If Wine supplies Identity Manager's installed `html/sign_in.html`
page, only that page's path is mapped to the same private file on the host.
Arbitrary file URLs are rejected. Web URLs and authentication parameters are
passed as single arguments without a shell and are not logged by the relay.

Enabling this mode installs a user-local desktop handler for both `adskidmgr:`
and `adsk.idmgr:` and refreshes the desktop MIME cache used by GNOME's OpenURI
chooser. Setting a default without this cache can leave a **No Apps Available**
dialog. The handler is visible so GNOME does not filter it from that chooser.
Chrome's **Open Cad Capsule — Autodesk sign-in** confirmation
returns the complete callback to the running container, then to the vendor's
existing Windows registration. The wrapper does not invent Identity Manager
arguments or start a stopped container with a stale login callback. Begin each
attempt from Fusion; a previously opened login page may have expired.

`CAPSULE_CHROME` can name another installed Chrome executable. Run the launcher
from your desktop session so the host relay has that session's environment.
The return handler records the checkout and private state location; re-enable
the mode if you move the checkout. To return to the internal browser and restore
previous host protocol handlers:

```sh
./capsule host-browser disable
```

This mode intentionally uses the host browser rather than a contained browser.
It does not make a full Fusion login successful by itself; verify the actual
browser return and authenticated application state after signing in.

If an already-open GNOME chooser still says **No Apps Available** after
enabling the mode, cancel it. A long-running desktop portal may retain old
application information. Refresh it, then begin a fresh sign-in from Fusion:

```sh
systemctl --user restart xdg-desktop-portal-gnome.service xdg-desktop-portal.service
```

The private `host-callback-status.json` records whether the handler was invoked,
whether the container was running, and whether Wine accepted the dispatch. It
contains no callback URI, authentication parameters, or vendor output.
It includes the URI scheme and character count to help diagnose dispatch limits.

## Data and snapshots

Private state defaults to `~/.local/share/cad-capsule/`, **outside the repository**:

| Directory | Contents |
| --- | --- |
| `home/` | Complete Wine prefix, browser profile, installer caches, account state |
| `installers/` | User-supplied Windows installer and optional DXVK input |
| `projects/` | Files shared as `/projects` inside the container |
| `snapshots/` | Offline copies of `home/` plus image identity |
| `runtime/` | Dedicated private session directories; removed when their container is stopped |

`CAPSULE_STATE_DIR` selects a different private location; a location overlapping
the checkout is rejected. `CAPSULE_CONTAINER` and `CAPSULE_IMAGE` select the
container name and image. The container defaults to `Etc/UTC` independently of
the host's timezone. On the tested Wine build, Fusion labeled Pacific wall time
as UTC and falsely reported an eight-hour server mismatch despite synchronized
clocks. Using UTC inside the container fixes that representation without changing
the host clock or disabling a check. `CAPSULE_TZ` overrides this setting; other
zones need retesting before use.

```sh
./capsule stop
./capsule snapshot
```

Snapshots require a stopped container. They contain proprietary installed files
and credentials: keep them private. They do not include the container image or
project files, so retain the recorded image separately and back up projects.
Stopping or rebuilding the container does not delete persistent state. A new
Wine runner may upgrade a prefix; snapshot before testing changes. Autodesk may
require a current application version for online services; snapshots do not
guarantee continued cloud compatibility.

## Validation and limitations

The local installation check used Autodesk's official Windows streaming
downloader, SHA-256
`1e236876c03f7e3fd3ea1975057d7acfad54de8e933445e4e81e5a29a7fbbec3`.
Its Autodesk Authenticode signature, timestamp, certificate chain, and revocation
checks passed. The vendor's private streamer log recorded deployment of
**2706.1.17** and **Process Complete in 275.71873 seconds**. Fusion then opened
its welcome/sign-in screen. After stopping and removing the container, recreating
it with the same persistent home, and launching its installer-created shortcut,
Fusion reached that screen again. The private installer, payloads, logs, and
screenshots are not published.

This check used Ubuntu 26.04.1, Wine Staging 11.23, an RTX 4090, and NVIDIA
driver 580.178.04. Vulkan and OpenGL could see the actual GPU inside the
container. No DXVK overrides were installed for this check. GPU visibility and
a working sign-in screen do not verify Fusion's CAD viewport.

```sh
python3 -m unittest discover -s tests -v
python3 tools/check_publication.py
bash -n container/session.sh
```

CI validates the source publication allowlist, routing/lifecycle tests, an
image build/version smoke test, and actual Wine prefix initialization using a
virtual X display and verified open-source components. It does not run Autodesk's
installer or publish images. Full acceptance still requires finishing the browser
login round trip, creating and saving a design, restarting the container, and
reopening that design with hardware rendering. The host Chrome authentication
round trip has been completed, with the user confirming that Fusion signed in.
The fixes cover GNOME chooser registration and visibility, Wine's per-user
protocol registration, and long callback dispatch. CI compiles an original
Windows receiver and verifies that a long encoded URL arrives as one unchanged
argument. Modeling, WebView2-dependent workflows, and
application updates also remain unverified. The `status` command deliberately
reports observations rather than treating file presence or bootstrap exit as
automatic installation verification; the result above is a manual local check.

The current runtime is a compatibility experiment, not a strong desktop security
boundary: it shares the host's X server and GPU. Single-GPU passthrough to a
Windows VM is outside this project.

Autodesk and Fusion are trademarks of the Autodesk group of companies.
Cad Capsule is not affiliated with, endorsed by, or sponsored by Autodesk.
