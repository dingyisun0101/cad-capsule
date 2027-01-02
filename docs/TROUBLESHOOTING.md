# Troubleshooting

[Setup and command reference](../README.md) · [Validation evidence](VALIDATION.md)

Save your work and close Fusion before `./capsule stop`. Stopping terminates Wine;
it preserves the private home but cannot save an unsaved design. Changes to Wine
DPI, the add-in startup setting, or the container image need a fresh session.

## Update checklist

1. Change one component at a time when possible. Record the working Cad
   Capsule commit, container image ID, driver, Wine, DXVK and Fusion versions.
   Keep the working image until the replacement passes the checks below.
2. Before a planned change, save and close Fusion. Let installers and
   downloads finish. Check free space before making a
   [private snapshot](../README.md#private-state-and-snapshots). It copies
   the entire private home. Back up local projects separately. A snapshot
   excludes the container image. An older Fusion build may lose access
   to Autodesk services.
3. After a driver update, check [NVIDIA startup](#nvidia-driver-updates)
   with `./capsule gpu-check` in a fresh container. Confirm the expected
   hardware and driver. After a Fusion update, run the
   [Python setup and script checks](#update-fails-while-refreshing-shortcuts)
   if you use scripts. Keep compatibility helpers outside Autodesk's versioned
   installation folders.
4. Launch with your usual shortcut. Open a known design and verify that the
   model and Browser names appear. Switch away and back, select an edge and
   a face, then open a file dialog and cancel it with the mouse. Check the
   New Design chooser without saving a test document.
5. If a check regresses, note the last changed component. Try a
   [full session restart](#restart-the-full-wine-session) after saving.
   If the problem persists, keep the working image and snapshot intact while
   diagnosing it. New Wine or Qt versions can change how panels are drawn.

In a private Podman installation, substitute the same launcher used by the
desktop shortcut for `./capsule` throughout these instructions.

## Startup monitoring

Launch Fusion once from the desktop or with `./capsule launch` and your
usual options. If GNOME shows **Wait / Force Quit** while Fusion is
loading, choose **Wait**. Check your browser for a sign-in request.
A second click during launch leaves the first request in charge. If Fusion
is already running, switch to its existing window.

To see progress, run the following on the host. For a custom profile,
substitute its state directory.

```sh
tail -n 20 ~/.local/share/cad-capsule/startup.log
```

The host records UTC times and fixed milestone names. It keeps one previous
file at rotation, around 64 KiB per file. The timeline omits account data,
window titles, command arguments and raw Fusion logs.

| Last event | What to do |
| --- | --- |
| `gpu-setup-failed` | Podman could not attach the NVIDIA GPU before Wine started. Check [GPU devices and driver paths](#nvidia-driver-updates). |
| `waiting-for-cleanup` | Allow up to 35 seconds for ongoing Wine work to finish. Only the [cleanup monitor](#automatic-wine-cleanup) can automatically end an idle Wine session. |
| `busy` | Check for an installer, update, surviving helper or open shell. Run `./capsule wine-cleanup status`. If cleanup remains blocked, save work before restarting the container. |
| `identity-dispatched` | The launcher started Autodesk Identity Manager early. Allow time for Fusion to connect and sign in. |
| `authenticating`, `initializing`, `finishing` | Allow sign-in and initialization to finish. The first window can be a splash screen. |
| `ready` | This launch logged startup completion, and an enabled, visible Fusion window answered a Windows message. |
| `waiting-to-retry`, `retrying` | Fusion exited early. The supervisor waits for the old Wine server and clients to leave before one more attempt with the same options. |
| `stalled` | Check for a dialog or ongoing work before deciding whether to restart. |
| `session-changed` | Check for another Fusion window. Monitoring stopped because it could no longer identify the original session unambiguously. |
| `unconfirmed`, `responsive-unconfirmed`, `monitor-failed` | Check the window directly. A missing milestone, unavailable probe or a stopped container can prevent verification. |
| `launch-failed`, `early-exit`, `exited` | See [launcher troubleshooting](#startup-fails-or-no-launcher-is-found). |

Automatic retry requires a previously observed Fusion process to exit
before the end of its startup timer, a returned launcher and two quiet
seconds with no Wine server or clients. Seeing a close event, a replacement
process or an explicit `--launcher` override prevents automatic replay.
If [automatic cleanup](#automatic-wine-cleanup) is off and Wine stays
alive, the supervisor leaves it alone. A stopped container stays stopped.

After two minutes without a new milestone, repeated native window timeouts
can trigger a **Force Quit and Restart** prompt. **Keep Waiting** is the
default. Dismissing the prompt or letting it expire after 60 seconds leaves
the session running. Confirming can **discard unsaved work and interrupt
updates and downloads**. The launcher checks the same session and tests
the same window again before proceeding. Each request can offer one
confirmed restart. Without Zenity, the launcher leaves Fusion running.

Monitoring ends after at most five minutes of observation per attempt plus
any in-flight check. The launcher does not monitor editing sessions. If
Fusion becomes unresponsive after startup, see [Force quit a stuck
session](#force-quit-a-stuck-session).

## Restart the full Wine session

Fusion occasionally needs a **full Wine restart** to recover from a blank
canvas, interface freezes or window contents that do not resize with the
frame. Without [automatic cleanup](#automatic-wine-cleanup), closing and
reopening Fusion can leave Wine and its background services running with the
same session state.

Save your designs and close Fusion first. Let any installer, updater, or library
download finish before stopping the container. From the checkout, run:

```sh
./capsule stop
./capsule launch --webview-wine --ui-scale 2 --new-design-bridge
```

`stop` terminates the entire contained Wine session and removes the container.
The next launch recreates it using the existing image and persistent private
home/prefix and Projects directory. It does not reinstall Fusion or erase saved
projects. **Unsaved work is lost if the container is stopped before saving.**
Use your usual launch options if they differ from the tested 200% example above.

The December 10 resize/maximize issue cleared after this recovery. Stale
window/DPI state is a hypothesis, not a confirmed root cause. Occasional restarts
remain a known limitation; this procedure does not establish that the
intermittent fault is fixed. If the problem returns, retain private logs and
record the triggering action before changing graphics settings.

## Force quit a stuck session

If Fusion still has a process after you try to close it, the automatic
monitor will keep waiting. A slow save, a hidden sign-in dialog and a real
hang can all look the same to a process monitor. Save any work you can.
If the problem occurs during sign-in, check the newest Autodesk page in
Chrome for an **Open** prompt first.

Run `./capsule force-quit` on the host, using the same wrapper or environment
as the launch command. The command needs Zenity. A desktop launcher can
also point to this command. The host asks for confirmation outside Wine.
Cancel, closing the prompt or letting it expire after 60 seconds leaves
Fusion alone.

**Force Quit affects the whole selected Cad Capsule.** All unsaved changes
are lost and updates or downloads can be interrupted. The command checks
the managed container, private home, container start time, Wine server IDs
and Fusion and launcher processes again after confirmation. If Fusion
restarts while the prompt is open, make a new request.
Podman gives the container three seconds to stop before forcing it down.
The launcher removes that container and its temporary session directory.
The next launch uses the existing installation and saved projects.

### Desktop shortcuts for Force Quit

Install Zenity on the host (`sudo apt install zenity` on Ubuntu). Both
shortcuts below use the same confirmation prompt. Replace
`/absolute/path/to/capsule` with the absolute path to the executable used
for your normal launch. If the launch command uses a wrapper to configure
Podman, use the wrapper here too. Omit the usual `launch` options.

For a searchable shortcut, save this as
`~/.local/share/applications/cad-capsule-force-quit.desktop`.

```ini
[Desktop Entry]
Type=Application
Name=Force Quit Fusion
Exec="/absolute/path/to/capsule" force-quit
Icon=application-exit
Terminal=false
Categories=Utility;
```

For a right-click action, add `Actions=ForceQuit;` to the `[Desktop Entry]`
section of your existing Fusion launcher. If it already has an `Actions`
line, append `ForceQuit;` to that list. Keep the original launch command
and append this separate section at the end of the file.

```ini
[Desktop Action ForceQuit]
Name=Force Quit Fusion…
Icon=application-exit
Exec="/absolute/path/to/capsule" force-quit
```

Validate the edited files with `desktop-file-validate` and refresh the
menu with `update-desktop-database ~/.local/share/applications`. To check
the shortcut while Fusion is running, open it and choose **Cancel**.

## Automatic Wine cleanup

Run `./capsule wine-cleanup enable` to monitor the current session and
subsequent launches from this profile. The helper runs inside the container.
The launcher stages it through the read-only installer mount. The tested
image already includes Python and `flock`, so no image rebuild is needed.
It recognizes the actual Fusion executable in the private Wine prefix and
tracks the server by process ID and start time. It ignores a launcher exit,
a minimized window and closing the last document. Fusion process termination,
including a crash, starts the check. This policy cannot save unsaved work.

`./capsule wine-cleanup status` reports the current state without starting
a stopped container.

| State | Meaning |
| --- | --- |
| `waiting-for-fusion` | The helper has not seen Fusion on this Wine server. |
| `fusion-running` | At least one Fusion process is still open. |
| `waiting-for-other-clients` | Another Wine client, new launcher, installer or unrecognized process is still active. |
| `waiting-for-command` | A capsule command such as an install, shell or script operation holds the shared lock. |
| `waiting-for-idle` | The helper is waiting for ten seconds with a stable set of background services. |
| `cleaned` | Wine shutdown completed. The helper remains available for the next launch. |
| `cleanup-failed` | The shutdown or wait command failed or timed out. Check for other work before a full restart. |

The helper checks again under an exclusive lock before running
`wineserver -k` and `wineserver -w` for this prefix. It permits only known
Wine system services, the desktop shell, the deployed ADP client service and
the resident Edge update core with stable CPU counters.

After a normal exit or crash, some Fusion helpers can survive. The monitor
accepts the original launcher, Identity Manager service, document services,
Qt renderers and Fusion or Identity Manager WebView processes only if it saw
the same process ID, start time and helper role alongside Fusion on this
Wine server. A new launcher or unknown client blocks cleanup. Changes to
the helper set restart the ten-second timer. The monitor never infers that
a running Fusion process is disposable from a missing window or inactivity.
Use the capsule CLI for other Wine work so commands share the same lock. Direct
`podman exec` commands bypass this lock. The automatic policy leaves the
container running. A full container restart remains a separate recovery step.

Use `./capsule wine-cleanup disable` to stop monitoring. This leaves Fusion
and the private prefix intact. If cleanup remains blocked, allow any pending
installer or update to finish before following the
[full restart procedure](#restart-the-full-wine-session).

## Installation is incomplete

The Windows downloader can return before `streamer.exe` and its children finish.
Keep the container running and inspect `./capsule status` before retrying. Do not
run concurrent installers. A registry file, launcher, or bootstrap exit code is
not a completion check.

The runtime prepares matching Wine Mono/Gecko packages before initialization and
verifies their hashes. If initialization was interrupted, retry the original
install command; the completion marker is written only after setup succeeds.

Use `./capsule shell` to inspect the log paths reported by `status`. Autodesk
describes its [streaming installation logs](https://help.autodesk.com/view/fusion360/ENU/?caas=caas%2Fsfdcarticles%2Fsfdcarticles%2FUsing-installation-log-files-to-resolve-installation-or-update-problems-in-Fusion-360.html).
Keep raw logs private and redact account details, paths, and URLs before sharing.

## Update fails while refreshing shortcuts

The locally observed update failure was `GetKnownFolderPath` returning
`0x80070003` during `CREATE_LAUNCH_ITEMS`, after the payload download. Wine had
not created Quick Launch, User Pinned/TaskBar, and ImplicitAppShortcuts. Creating
those folders through Windows resolved that failure; it was not a network or
disk-space workaround.

The image recipe includes an original preflight helper that uses
[`SHGetKnownFolderPath`](https://learn.microsoft.com/en-us/windows/win32/api/shlobj_core/nf-shlobj_core-shgetknownfolderpath)
with `KF_FLAG_CREATE` for those
[known folders](https://learn.microsoft.com/en-us/windows/win32/shell/knownfolderid),
then verifies flag-zero lookups. Both installation and launch run it, including
for an existing prefix. Rebuild the image, save and close Fusion, and take a
private snapshot before recreating the container. Launch normally with the new
image, then retry the ordinary vendor update. Keep the session running until
the updater finishes. No application version or streamer directory is pinned.

After a Fusion update, repeat `python setup`, then `python install NAME --refresh`
and `python check NAME` for each managed script. A changed deployment requires
new tooling even when its Python version is unchanged. Existing script sources,
projects, and old tooling are preserved. See [Python setup](PYTHON.md).

For library caching after an update, use [the material procedure](MATERIALS.md).
The known-folder repair addresses this specific shortcut failure; diagnose a
different updater failure from its private log before retrying.

## Fusion mentions a firewall before sign-in

Check the latest private Fusion log for `IDSDK_E_SERVER_PROCESS_NOT_READY`
during `idsdk_set_product_config`. This means Fusion timed out waiting for
its local sign-in service. The warning alone does not establish a firewall
block. Leave firewall protection enabled.

With `--webview-wine` and the default launcher, Cad Capsule tries to start
the installed Identity Manager as soon as Fusion appears. It skips this
step if a manager is already running, authentication has begun, or the
installed configuration is unfamiliar. The `identity-dispatched` event
records the attempt. Look for `ready` to confirm startup completed.
If Chrome opened but the return link failed, follow the steps below.

## Chrome says “No Apps Available” or does not return to Fusion

Enable routing from a desktop terminal:

```sh
./capsule host-browser enable
```

This registers both callback schemes and refreshes the application MIME cache.
The desktop handler must be visible to GNOME's chooser; a default association
alone was insufficient in the tested setup. Cancel an already-open chooser and
start a new sign-in from Fusion. If the portal still retains old application
information, refresh it in your desktop session:

```sh
systemctl --user restart xdg-desktop-portal-gnome.service xdg-desktop-portal.service
```

Allow **Open Cad Capsule — Autodesk sign-in** in Chrome. The container must be
running. Do not replay an old callback or begin from a stale account-page tab.
Re-enable routing after moving the checkout, changing Chrome's executable, or
changing the private state location.

The private state root contains `host-callback-status.json`. It records handler
invocation, container availability, URI scheme/length, and Wine dispatch outcome.
It excludes the callback URI, authentication parameters, and vendor output.
A successful dispatch still needs confirmation in Fusion.

### How the return path works

```text
Fusion → Wine browser wrapper → private Unix socket → host Chrome
Chrome → user-local protocol handler → running container
container callback wrapper → installed Windows registration → Identity Manager → Fusion
```

Without host-browser mode, container Firefox and its private D-Bus handle the
same browser/protocol round trip internally. No Windows browser is required.

Wine 11.23 failed a per-user-only registration test. The wrapper copies an
existing `HKCU\Software\Classes` registration unchanged to `HKCR` before
ShellExecute. That Wine build also rejected long callback URLs. If ShellExecute
fails, the fallback accepts only the vendor's exact `"executable.exe" "%1"`
registration, resolves the executable inside the private prefix, and passes the
original URL as one argument. It does not decode the URL or guess vendor flags.

See the [Freedesktop scheme-handler convention](https://specifications.freedesktop.org/shared-mime-info/latest/ar01s02.html)
and Autodesk's [browser sign-in guide](https://www.autodesk.com/support/technical/article/caas/sfdcarticles/sfdcarticles/Browser-Sign-in-Open-Product-Troubleshooting-Guide-for-Desktop.html).

## Fusion reports a clock mismatch

The launcher defaults the container to `Etc/UTC`. In the tested Wine build, Fusion
labeled Pacific wall time as UTC and reported an eight-hour mismatch even though
the clocks were synchronized. UTC corrected that representation without changing
the host clock or disabling a check.

If you set `CAPSULE_TZ`, remove the override and recreate the container after saving
and closing Fusion. Other container timezones have not been validated. A genuine
host clock error still needs correction on the host.

## Home or the data panel is blank, or a white stripe appears

The tested configuration uses:

```sh
./capsule stop
./capsule launch --webview-wine --ui-scale 2 --new-design-bridge
```

`--webview-wine` sets `QSG_RHI_BACKEND=opengl`, `QT_OPENGL=desktop`,
`QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu`, and `QTWEBENGINE_DISABLE_SANDBOX=1`,
and clears `QT_QUICK_BACKEND`. These variables apply to that launch and its child
processes. **Disabling the embedded Windows browser sandbox removes an additional
isolation layer.** Omit the mode on a fresh launch to restore the inherited
environment. Host Chrome settings and Fusion's CAD graphics driver are unchanged.

The separate `--webview-software` diagnostic sets Chromium's `--disable-gpu` and
`QT_QUICK_BACKEND=software`. It did not resolve the embedded Home/data-panel issue
in the final tested configuration. The two modes are mutually exclusive.

See Qt's [graphics backend controls](https://doc.qt.io/qt-6.8/qtwebengine-features.html#changing-the-graphics-api-backend-in-qt),
[sandbox controls](https://doc.qt.io/qt-6.8/qtwebengine-platform-notes.html#sandboxing-support),
and [hardware acceleration notes](https://doc.qt.io/qt-6.8/qtwebengine-features.html#hardware-acceleration).

## Text and controls are the wrong size

Save and close Fusion, stop its container, then launch with your desired scale:

```sh
./capsule stop
./capsule launch --webview-wine --ui-scale 2
```

The range is 0.5–4.0. Native Wine `LogPixels` is set to the nearest integer
`96 × scale` DPI and persists in the prefix. Omitting the flag retains the setting;
`--ui-scale 1` restores 96 DPI. It affects other Wine applications in this prefix,
with no change to host desktop or Chrome scaling. `CAPSULE_UI_SCALE` supplies a
launch default that an explicit flag overrides.

The earlier Qt multiplier alone did not affect Fusion. The current option clears
`QT_SCALE_FACTOR` and uses Windows DPI so automatic scaling does not multiply it
twice. See Wine's [DPI configuration](https://github.com/wine-mirror/wine/blob/master/programs/winecfg/x11drvdlg.c)
and [Qt's platform DPI guidance](https://doc.qt.io/qt-6/highdpi.html#configuring).

## New Design freezes but existing projects open

The local wait was inside `DocumentTypeSelectorDialog::show`. The native
**New document tab (+) creates default design** preference alone did not resolve
it. Use the replacement chooser:

```sh
./capsule stop
./capsule launch --webview-wine --ui-scale 2 --new-design-bridge
```

The add-in cancels `NewDocumentCommand`, displays a local Part/Assembly/Hybrid
palette, and queues creation outside the HTML event/command transaction. It
allows the internal New request raised by document creation. A separate deferred
guard suppresses the automatic New request after the final document closes while
preserving later explicit New requests.

To return to Fusion's native selector after a full restart, use
`--native-new-design`. Omitting both flags preserves the add-in's startup setting.
The private add-in's `events.jsonl` records event names, selected types, timestamps,
and error tracebacks. Review it before sharing; it is not a public artifact.

The palette uses an explicit size **after** becoming visible. Wine ignored the
constructor size in the local test and left Create outside a 94 × 24 browser
viewport. Do not remove that resize when editing the add-in. A false return from
`setSize` or `fireCustomEvent` did not establish failure in the tested build.

See Autodesk's [design workflow](https://help.autodesk.com/cloudhelp/ENU/Fusion-Designs/files/ASM-CREATE-DESIGN.htm),
[palette API](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/Palettes_UM.htm),
[document creation API](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_Documents_add.htm),
and [design intent example](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/DocumentCreation_Sample.htm).

## NVIDIA driver updates

After a reboot Linux may assign the same GPU a different device path,
even if the NVIDIA driver version stays the same. For example, a saved
mapping for `/dev/dri/card1` can fail when the card moves to
`/dev/dri/card0`. Podman then reports `failed to stat CDI host device`
before Fusion starts. Check `nvidia-smi` and `ls -l /dev/dri/by-path`.
The launcher can repair its private map on the next launch. Avoid
renaming device files or creating substitute links under `/dev`.

If startup fails after a reboot with `crun: cannot stat` and a versioned
`libEGL_nvidia.so` path, Podman may still be requesting files from the previous
driver. This happens before Wine starts. Compare the version in the missing
filename with `cat /sys/module/nvidia/version`. Use the same launcher and
environment as your desktop shortcut to run `./capsule gpu-check`.

**System-managed CDI.** Use the host's
[NVIDIA Container Toolkit procedure](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/cdi-support.html)
to refresh its device configuration. Cad Capsule leaves system directories
and the driver alone.

**Private Podman.** The launcher refreshes a dedicated, toolkit-generated
`nvidia.yaml` before creating a new container. Running sessions are left
alone. This applies only when all of the following are true.

- The state directory (default `~/.local/share/cad-capsule`) contains
  `tooling/containers.conf` and a real `tooling/cdi/` directory. Under
  `[engine]`, `cdi_spec_dirs` lists only the absolute path to that directory.
- The `podman` wrapper on `PATH` is `tooling/bin/podman` under that state
  directory and uses this configuration, or `CONTAINERS_CONF` points to the
  same absolute configuration path.
- The launcher's Python has PyYAML (`python3-yaml` on Ubuntu). Put
  `nvidia-ctk` and `nvidia-cdi-hook` on the host launcher's `PATH`.

Reserve this private file for generated output. Cad Capsule checks the EGL
version, host mount sources and device nodes in both shared and per-GPU
entries. It verifies device numbers and checks the toolkit's card and
render links against the host PCI links when available. This also catches
a device number reused by another GPU.

If a check fails, Cad Capsule generates a candidate outside the scanned
directory. The candidate must pass the same checks and resolve
`nvidia.com/gpu=all` before it replaces the file atomically. The previous
file is kept at `tooling/nvidia-cdi.previous`. If refresh fails, Podman
still tries the existing setup. Check the toolkit and driver installation
if `gpu-check` continues to fail. Keep both files private.

## Startup fails or no launcher is found

If Podman reports that the container name is already in use, the launcher
checks it again before retrying startup. It can recreate a stopped Cad Capsule
container while keeping the Wine profile and projects. If the name belongs to
another container or Podman cannot inspect it, startup stops without forcing
removal. Check `podman container inspect cad-capsule` in your desktop terminal
using the same Podman installation as the launcher.

Complete the official installation first and inspect `./capsule status`. Launch
through its installer-created shortcut or a complete `FusionLauncher.exe`
deployment. Multiple fallback deployments require an explicit `--launcher` path
inside the prefix. Do not substitute `Fusion360.exe`: that direct launch caused
the bundled Node document service to fail with `open EISDIR` in a local test.

Wine Staging 11.23's builtin MSVCP140 also raised an unimplemented
`std::get_new_handler` exception during startup. Launch setup prefers the
application-supplied `msvcp140.dll` only for `Fusion360.exe`, when available and
when no per-application override exists. Identity Manager's selection and global
Wine overrides are preserved. No runtime DLL is patched or redistributed.

## Gray file dialogs and floating Browser panels

A gray layer can sit above the actual file dialog under Wine on XWayland.
Keyboard focus still reaches the dialog. Press Esc to dismiss it if it blocks
the desktop. The same symptom appears in
[Wine report 60816](https://list.winehq.org/hyperkitty/list/wine-bugs@list.winehq.org/thread/DX4K37R6CPTMLTTDWZ2X3Z6VHXZC4TNY/).

Run `./capsule window-overlays enable` to try the workaround in the current
session. The launcher stages the project's Python helper on the existing
read-only installer mount and starts it inside the container. This also works
with retained images that include the window health helper and Python Xlib.
The display needs X11 SHAPE support. No image rebuild or DPI change is needed.

The helper checks Fusion's window class, process, private Wine prefix, owner
and geometry. When a second managed Fusion window is present it makes the
matching translucent backdrop invisible and passes clicks through it.
Fusion still controls which commands are enabled. While another app has focus
the helper hides matching unmanaged Browser and tool panels. Switching back
restores their opacity and mouse input. The helper polls periodically, so a flash
can occur during a transition. A different Wine or Fusion version can change
the window layout and prevent matching.

Run `./capsule window-overlays disable` to stop the helper and restore
surviving windows. This setting is independent of desktop health warnings.
If a forced termination left a panel invisible, save your work and restart
the [Wine session](#restart-the-full-wine-session).

## Browser tree shows only outlines

If the upper-left Browser still has row outlines but all names and icons
are missing, enable `./capsule window-overlays enable` and keep the design
in front for several seconds. This is separate from the
[Data panel](#home-or-the-data-panel-is-blank-or-a-white-stripe-appears).

The helper checks a small strip of the Browser header once per second.
It stores no images or labels. After three completely transparent samples,
the helper uses the installed Fusion Python under Wine to verify the Qt tool
window, its foreground owner and its style. It briefly clears and restores
the layered window style, then asks Fusion to repaint. This leaves the
design, window position and DPI unchanged. A cooldown limits repeated
attempts. Images without the scripting helper, different Qt window classes
or a detached Browser can prevent detection.

To reload an updated helper without closing Fusion, run
`./capsule window-overlays disable` followed by `./capsule window-overlays enable`.
Avoid toggling it while a modal dialog is open.

## Blurry edge lengths or face areas

If the lower-right measurement text looks broken even when the camera is
still, try `./capsule window-overlays enable`. The same helper recognizes
Fusion's native transparent message tray whether Wine exposes it as a
managed window or an unmanaged popup. On the tested system Wine supplied
a second outline around the individual letters. The helper keeps that
outline for mouse input and lets the tray's own transparency draw the text.
It updates the input region when Wine supplies a new outline. Fusion retains
control of selection, measurement, precision, units and formatting. If the
tray changes to a shape the helper cannot recognize, it releases the previous
mouse region and leaves the new outline intact.

Check a selected edge and a face, then clear the selection. If the tray
develops artifacts, `./capsule window-overlays disable` stops the shared
helper and restores the saved window regions. This policy leaves Wine DPI,
desktop scaling and graphics preferences unchanged. It cannot sharpen the
entire viewport.

## Repeated “Wait / Force Quit” warnings

`./capsule window-health suppress` opts only Fusion windows in this private prefix
out of X11 ping checks. `./capsule window-health restore` reverses the policy.
This also hides genuine hang warnings and does not make an operation responsive.

The helper checks the window class, owning process, and exact `WINEPREFIX`,
preserves close/focus protocols, and restores ping on surviving windows. It also
handles the private Xauthority cookie's FamilyWild entry for Python Xlib 0.33.
No global GNOME timeout or X server authorization is relaxed. See the
[window-manager protocol](https://specifications.freedesktop.org/wm/latest/ar01s06.html)
and [Mutter's ping handling](https://gitlab.gnome.org/GNOME/mutter/-/blob/main/src/x11/window-x11.c).
