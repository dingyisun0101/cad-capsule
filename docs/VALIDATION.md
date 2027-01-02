# Validation and known limits

[Setup](../README.md) · [Troubleshooting](TROUBLESHOOTING.md)

These local observations from November 2026 through January 2027 cover one PC
and the scope of the public automated checks. Other Wine installations
may behave differently. Private installers, payloads, logs,
screenshots, account data, and test designs are not published.

## Tested environment

| Component | Local configuration |
| --- | --- |
| Host | Ubuntu 26.04.1, GNOME Wayland through XWayland |
| Hardware | Intel i9-13900KF, 32 GB RAM, NVIDIA RTX 4090 |
| Host driver | NVIDIA 580.178.04 initially, 580.196.11 during the reboot recovery check |
| Container | Ubuntu 24.04 userland, rootless Podman, private persistent home |
| Wine | Staging 11.23 |
| Fusion | 2706.1.17 initially; updated through the official streamer to 2707.1.23 |
| CAD graphics | Official DXVK 3.2; D3D11 overrides scoped to `Fusion360.exe` |
| Embedded browser | `--webview-wine` |
| UI scale during the original checks | 175% native Wine DPI (168 DPI) |
| Current local UI preference | 200% native Wine DPI (192 DPI) |
| Sign-in browser | Existing host Chrome with the optional return-link relay |

## Actual application checks

| Area | Evidence and result |
| --- | --- |
| Installation | The streaming installer completed deployment of 2706.1.17. Its private log reported completion in 275.71873 seconds. Fusion opened its welcome/sign-in screen. |
| Persistence | After stopping/removing and recreating the container with the same private home, the installer-created shortcut reached that screen again. |
| Authentication | The user confirmed successful sign-in after the Chrome callback returned to Fusion. Tests addressed GNOME handler discovery, per-user Windows registration, and long URL dispatch. |
| Existing projects | The user confirmed opening existing projects works. A local API import also retained the expected solid geometry. |
| Modeling | Temporary original API probes created a circle, extruded a solid with the expected volume, exported a local F3D, and re-imported it with matching geometry. No cloud model was created or changed. |
| CAD rendering | WineD3D produced geometry but no viewport image files despite an API success result. DXVK 3.2 produced PNG/JPEG exports; visual inspection of the PNG showed the expected cylinder, and DXVK logs identified the RTX 4090. |
| Embedded Home/data panel | Wine browser mode reached the ready state without the prior shared-DXGI-texture errors. The user confirmed the white stripe was fixed. |
| Native design selector | Still blocked in `DocumentTypeSelectorDialog::show`; the default-design preference alone did not resolve interactive New. |
| Replacement chooser | Automated checks through its HTML controls created exactly one Part, Assembly, and Hybrid document with the requested intent and returned to `SelectCommand`. Cancel created none. The user confirmed the chooser works interactively. |
| Closing the final design | The bridge ignored Fusion's automatic New request after close; a later explicit New still opened the chooser. |
| Profile menu | The user confirmed My Profile, My Account, and Preferences work after restart. Other account/subscription operations were not exhaustively tested. |
| DPI | Native 300% and 200% settings produced matching renderer scales. The original checks ended at 175%; the current local preference is 200%. |
| Desktop warnings | Scoped ping suppression/restoration was checked with a disposable X11 window and against the local Fusion configuration; global GNOME timeout remained unchanged. |

The installer used for the initial check had SHA-256
`1e236876c03f7e3fd3ea1975057d7acfad54de8e933445e4e81e5a29a7fbbec3`.
Its Autodesk Authenticode signature, timestamp, certificate chain, and revocation
checks passed locally. This identifies that tested input; the project does not
authenticate future user-supplied installers. The DXVK archive digest matched
[upstream 3.2 release metadata](https://github.com/doitsujin/dxvk/releases/tag/v3.2).

Temporary application probes were removed after testing. Desktop automation was
unavailable for these checks; API-driven results and the user's interactive
confirmations are identified separately above.

## Python scripting procedure, December 7

The active Fusion deployment still reported 2706.1.17.0 with Windows 64-bit
CPython 3.14.7 under Wine Staging 11.23. The existing Python New Design add-in
logged successful creation in the active session. Separate interpreter checks
passed file I/O, SQLite, compression, SSL-context creation, Windows API calls,
and spawning a child Python process. Those checks alone do not establish HTTPS
connectivity or compatibility of arbitrary third-party packages.

The [Python procedure](PYTHON.md) was applied without restarting Fusion:

- `setup` created a private Windows venv and installed its bundled pip using
  offline `ensurepip`. It reused the environment on later operations.
- `new`, `install`, and `check` prepared an empty `ExampleScript` in the shared
  Projects folder, with valid syntax, lock metadata, and dependency consistency.
- An original temporary pure-Python wheel installed from a local wheelhouse
  without an index. Its module imported, and its function returned 42.
- Reinstalling replayed the hashed lock. Altering the wheel archive caused
  rejection, preserving the previous installed module and lock.
- A separate default-PyPI install resolved Requests 2.34.2 and four dependencies,
  generating a five-package lock. Requests and charset-normalizer imported;
  the latter's target contained Windows `cp314-win_amd64.pyd` extension files.
  A Requests HTTPS call to public PyPI returned the expected project metadata.
  This temporary script and its dependencies were removed afterward.
- Windows Python could read the script through Fusion's C: default discovery
  path, whose container symlink targets the shared Projects folder.
- Interpreter/DLL digests were unchanged, and pip remained absent from the
  vendor Python's site-packages. The temporary fixture script and wheelhouse
  were removed; the editable starter and private tooling remain.

The updated local image was built on the retained free-dependency image to
preserve its Wine/package versions. An isolated image smoke check confirmed the
helper's executable entry point, source syntax, Wine version, and absence of an
Autodesk payload. The running container received the same helper; the new image
is selected for its next recreation. No initialized container was committed to
an image, and no image was published.

The source suite passed 86 checks, including interpreter selection, script
ownership, Windows name collisions, venv reuse, lock replay, failure rollback,
and CLI argument preservation. The new script's interactive Run button, other
third-party packages such as NumPy, private indexes, and editor/debugger integration
were not verified. Core in-process Python API evidence comes from the existing
add-in and earlier modeling probes, not from the standalone tooling checker.

## Update repair and library caching, December 8

The auto-update downloaded its payload but failed in `CREATE_LAUNCH_ITEMS` when
a Windows known-folder lookup returned `0x80070003`. Quick Launch, User Pinned,
and ImplicitAppShortcuts were missing in the Wine profile. The private repair
created those folders using `SHGetKnownFolderPath` with `KF_FLAG_CREATE`, created
the User Pinned TaskBar child, and verified ordinary flag-zero lookups. A stopped
prefix snapshot was retained privately before retrying the official updater.

The updater exited successfully and reported completion. Windows file-version
inspection confirmed 2707.1.23.0, and a subsequent Fusion API probe reported
2707.1.23 with startup complete. The vendor shortcut/launcher targeted the new
deployment. Windows CPython remained 3.14.7; the private tooling and existing
scripts were refreshed for the new deployment without replacing their sources.

An original temporary add-in queued native material-service requests on Fusion's
main thread. The current appearance store finished with 408 assets: 371 newly
downloaded and 37 already installed. The physical store contained 327 installed
records; legacy stores were installed too. Referenced texture basenames all
resolved to nonempty local resource files, and the native service log contained
no errors during the bulk downloads. The helper was stopped and its automatic
startup disabled. No material was applied to a user design. These checks do not
establish that every material renders correctly or that Fusion can operate
offline.

The installer-source update incorporates the known-folder preflight as an
original compiled Windows helper and provides [repeatable library commands](MATERIALS.md).
It passed 70 focused unit checks plus Python/shell syntax and source publication
checks. At the user's request, this source update was not rebuilt into an image,
installed, or launch-tested. The preceding live repair/download results came
from the private diagnostic helpers; they do not constitute an integration test
of the new packaged helpers.

## Window resize recovery, December 10

The user reported that maximizing could close Fusion or enlarge its frame
without resizing the application contents. A full container/Wine restart was
performed while retaining the private prefix and saved projects. Subsequent
native window checks showed both the main client and its child windows resizing,
and the user reported the issue fixed. This recovery did not include a renderer,
driver, Wine version, or application-binary change.

The precise cause was not established. Stale window/DPI state is a working
hypothesis. **Occasional full Wine restarts remain necessary at this stage**;
this observation is not a durable fix or a long-session reliability result.
The [restart procedure](TROUBLESHOOTING.md#restart-the-full-wine-session) requires
saving and closing Fusion before stopping the container.

Temporary startup diagnostics were disabled and their queued requests cleared.
Test designs and diagnostic startup actions are not part of the normal launcher
or the published image.

## Fusion file dialogs, Browser panels and measurement text

On Fusion 2707.1.38 under GNOME XWayland at 192 Wine DPI, a translucent
unmanaged window covered nearly the full client while the smaller file
dialog retained keyboard focus. With the optional overlay policy active, the
backdrop had zero opacity and an empty mouse input region. The user confirmed
mouse interaction with the dialog and normal app switching with the Browser
expanded. A separate test on disposable X11 windows checked restoration of
opacity and input while preserving a custom bounding shape. These checks
cover one desktop and one dialog layout. Other modal workflows and compositor
versions remain unverified.

The lower-right readout was a separate 32-bit Qt message tray. Its text
remained fuzzy at rest with high-DPI and high-resolution canvas graphics
enabled. At 200% Wine scale and 125% desktop scale, the user confirmed that
removing the extra X11 visual outline made the native text sharper and
readable. A disposable X11 fixture checked transfer of successive outlines
to the input region and restoration of the latest one on disable. No alternate
measurement display or design edits were involved. The live checks used an
existing Wine session. Long sessions, other display scales and later Fusion
builds remain unverified.

The overlay consolidation passed 120 source tests. Disposable X11 windows
also confirmed that a shorter label releases the previous mouse region.
After toggling the policy off and on, one watcher was active and its staged
source matched the checkout. The check did not launch Fusion or rebuild the
image.

### Later Browser and readout recovery

The earlier measurement improvement did not persist across all launches.
Wine also exposed the native tray as an unmanaged dialog outside the
desktop's client list. The helper now recognizes both forms. A disposable
off-screen X11 window verified that the unmanaged tray kept its glyph input
region, passed clicks through while hidden and recovered its original shape
when released. The user confirmed sharp, readable native measurements at
200% with the new helper enabled.

The upper-left Browser tree also appeared with empty row outlines. Its
header and row samples were transparent, even after a redraw and a temporary
resize. Recreating only its Qt layered surface restored painted pixels.
The user confirmed labels and icons remained visible after switching apps.
The staged Windows matcher recognized that live tree with the reset suppressed
and rejected a different owner. Unit tests cover the repeated blank-header
trigger. Automatic recovery during a future recurrence remains unverified.

## Blank canvas recovery and automatic Wine cleanup

After a later launch the Browser and menus worked but the 3D canvas was
blank. Fusion had closed normally while its Wine session had been running
for about 40 hours. A full container restart using the same image and
private profile restored the model with the window fixes enabled and Wine
at 200%. Fusion reported DirectX 11 hardware initialization on the RTX 4090.
The user confirmed the model was visible. The cause remains unresolved.

The [optional cleanup monitor](TROUBLESHOOTING.md#automatic-wine-cleanup)
detected a running Fusion process in the private prefix. A separate test
simulated the transition from Fusion running to idle and stopped a real
Wine server in a disposable prefix. The original server stayed running.
In a later session the monitor reported `fusion-running` and then `cleaned`
after Fusion shut down. Another launch reached the main window. These
observations do not establish that cleanup prevents the blank canvas.

### Recovery from a stalled sign-in

On one launch Identity Manager reported that the cached session had
expired. Cad Capsule dispatched the sign-in request to Chrome. No callback
arrived before shutdown. The blank Identity Manager dialog ignored Close
and Escape. After that helper was terminated, the startup window accepted
a normal Close and the Wine monitor reported `cleaned`. A later launch
received the Chrome callback, authenticated and initialized hardware
graphics. The cause of the missing first callback remains unknown.

The updated monitor recognized the launcher and helper processes in the
running session. Fixtures covered a simulated crash with surviving helpers,
an overlapping launcher and a reused process ID. The desktop entries and
the live shutdown target were checked without stopping the new session.
Tests simulated confirmation, cancellation, timeout and target replacement,
including a new Fusion process using the same Wine server.
An offline disposable container deliberately ignored termination. After
three seconds Podman forced that container to exit. The launcher removed it
and preserved the test file on its host mount. The live container retained
its original ID and running state. A real Fusion force quit and automatic
cleanup after a new crash with surviving helpers remain unverified.

### Identity Manager startup timing

On two failed launches, Fusion requested a second Identity Manager 91 ms
and 54 ms before the first reported ready. The duplicate exited and Fusion
timed out after 15 seconds with `IDSDK_E_SERVER_PROCESS_NOT_READY`. Both the
host and container reached Autodesk's sign-in and account sites over HTTPS.

A temporary monitor started the installed manager when Fusion appeared.
Fusion connected and reached a responsive Home window in 32 seconds.
On a subsequent fresh Wine session, the desktop launcher staged the updated
supervisor and process scanner. Identity Manager reported ready about
20 seconds before Fusion connected. Sign-in completed with a single manager
and Home passed the native window check 41 seconds after the launch request.
Neither test required a firewall change or a sign-in reset.

Fixtures cover delayed launcher preparation, an authentication or shutdown
that begins during the check, existing managers and callbacks, changed
deployments, and a second process briefly sharing Fusion's command line.
The live checks used the saved session on one PC. Sign-in after a future
update or session expiry remains unverified with this change.

### Supervised startup

On one PC, 24 recorded startup completions ranged from 24 to 112 seconds,
with a median near 28 seconds. Authentication took about 93 seconds on the
slowest start. One reported failure reached the startup completion marker
before the user stopped the container. Another ended about 17 seconds
into startup. These records cannot establish why the windows stopped
responding.

With supervision enabled, a desktop-wrapper launch at 200% reached
`ready` in 37 seconds. Fusion reached Home, its native window responded,
and the user reported no desktop warning. A second request during startup
reported `in-progress`. A later request reported `already-running`.
Both left the same session in place. No design was opened for this check.
Fusion later logged a normal close and the Wine monitor reported `cleaned`.

Fixtures cover slow authentication, an early exit followed by recovery,
retry exhaustion, a normal close, a changing session, incomplete logs,
unresponsive windows and restart confirmation. No real crash was induced
and no live session was forcibly restarted. A successful launch cannot
establish that the intermittent warning or hang is gone.

## NVIDIA driver update and reboot recovery

After a reboot, the private Podman CDI file still pointed to NVIDIA
580.196.07. The host had loaded 580.196.11 and 31 of 57 mount sources
were missing. Regenerating the file with the private toolkit restored all
57 paths. Vulkan reported the RTX 4090 and Fusion initialized hardware
DirectX 11 at 200% UI scale. The user confirmed launch.

The [launcher refresh](TROUBLESHOOTING.md#nvidia-driver-updates) was then
tested against an isolated copy of that stale file with the installed
toolkit. It reproduced the working file exactly, backed up the stale one and
left a second check unchanged.

On a later reboot the driver stayed at 580.196.11 and all 57 mount
sources remained present. The GPU moved from `card1` to `card0`.
Podman rejected the missing device on three launches before Wine started.
The updated launcher backed up the old map and regenerated the device
entries and links. All seven distinct device nodes matched the host.
The normal desktop wrapper reached `ready` in 35 seconds at 200% scale.
Fusion reached Home, its native window responded, and the container
reported the RTX 4090. No design was opened for verification.

Replaying the saved map in a temporary directory reproduced the repaired
configuration byte for byte. The second check preserved the file and its
backup. A fixture covers an occupied card number pointing at a different
GPU. A subsequent reboot and that multi-GPU case remain untested on hardware.

## Public automated checks

The [CI workflow](../.github/workflows/check.yml) contains no Autodesk software
and publishes no image or runtime-state artifacts. It checks:

- Unit tests for installation state, launcher selection, scoped DLL overrides,
  DPI configuration, add-in lifecycle, browser relay, desktop registration,
  callback argument preservation, window health policy, overlay matching and
  restoration, cleanup timing and process isolation, and publication rules.
- The exact Git index against a reviewed text-source allowlist and common secret
  shapes, plus shell syntax.
- Building the free-dependency image and starting its persistent session/private
  D-Bus, MIME registration, and a child process that outlives its bootstrapper.
- Actual Wine prefix initialization under a virtual X display using verified
  open-source components.
- An original compiled Windows receiver getting a long encoded callback as one
  unchanged argument, an original Windows DPI probe, and a disposable X11 window
  for ping removal/restoration.

CI success does not establish successful Autodesk installation, sign-in, or CAD
behavior. `./capsule status` deliberately reports observations and leaves
`installation_verified` false; the actual checks above are separate evidence.
See [contributor instructions](../CONTRIBUTING.md) for running source checks.

The December 10 consolidation passed all 105 source unit tests, Python and shell
syntax checks, local documentation links, and the staged publication checks.
It did not rebuild the image, install Fusion, or launch the application. The
packaged updater/material helpers still need their own integration validation;
the earlier private live checks do not replace it.

## Remaining limits

Full production workflows, long sessions, cloud collaboration, manufacturing,
simulation, WebView2-dependent features, updates beyond the one recorded above,
other hardware, and other Wine/driver combinations remain unverified. Local API
modeling is a smoke test, not coverage of every interactive tool. A complete
user-driven save, restart, and reopen acceptance pass should be repeated for each
new environment.
Intermittent UI/window faults can still require the full Wine restart documented
above; closing only the Fusion window is not always sufficient recovery.

The native selector remains a known compatibility problem. The replacement
chooser, disabled embedded-browser sandbox, optional desktop-warning policy
and window overlay helper are workarounds described in the setup guide.
The container shares the host X server and GPU and is not a strong desktop
security boundary. Keep a private snapshot and the known-working image before
changing the runner; application snapshots do not guarantee continued access to
Autodesk online services.
