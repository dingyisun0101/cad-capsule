# Troubleshooting

[Setup and command reference](../README.md) · [Validation evidence](VALIDATION.md)

Save your work and close Fusion before `./capsule stop`. Stopping terminates Wine;
it preserves the private home but cannot save an unsaved design. Changes to Wine
DPI, the add-in startup setting, or the container image need a fresh session.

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
./capsule launch --webview-wine --ui-scale 1.75 --new-design-bridge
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
./capsule launch --webview-wine --ui-scale 1.75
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
./capsule launch --webview-wine --ui-scale 1.75 --new-design-bridge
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

## Startup fails or no launcher is found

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
