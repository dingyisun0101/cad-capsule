# Validation and known limits

[Setup](../README.md) · [Troubleshooting](TROUBLESHOOTING.md)

These are local observations from November 28–29, 2026, plus the scope of the
public automated checks. They establish compatibility on one PC, not general
Fusion support under Wine. Private installers, payloads, logs, screenshots,
account data, and test designs are not published.

## Tested environment

| Component | Local configuration |
| --- | --- |
| Host | Ubuntu 26.04.1, GNOME Wayland through XWayland |
| Hardware | Intel i9-13900KF, 32 GB RAM, NVIDIA RTX 4090 |
| Host driver | NVIDIA 580.178.04 |
| Container | Ubuntu 24.04 userland, rootless Podman, private persistent home |
| Wine | Staging 11.23 |
| Fusion | 2706.1.17 from the official Windows streaming installer |
| CAD graphics | Official DXVK 3.2; D3D11 overrides scoped to `Fusion360.exe` |
| Embedded browser | `--webview-wine` |
| Current local UI scale | 175% native Wine DPI (168 DPI) |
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
| DPI | Native 300% and 200% settings produced matching renderer scales. The final local preference was reduced to 175%. |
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

## Public automated checks

The [CI workflow](../.github/workflows/check.yml) contains no Autodesk software
and publishes no image or runtime-state artifacts. It checks:

- Unit tests for installation state, launcher selection, scoped DLL overrides,
  DPI configuration, add-in lifecycle, browser relay, desktop registration,
  callback argument preservation, window health policy, and publication rules.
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

## Remaining limits

Full production workflows, long sessions, cloud collaboration, manufacturing,
simulation, WebView2-dependent features, application updates, other hardware, and
other Wine/driver combinations remain unverified. Local API modeling is a smoke
test, not coverage of every interactive tool. A complete user-driven save,
restart, and reopen acceptance pass should be repeated for each new environment.

The native selector remains a known compatibility problem. The replacement
chooser, disabled embedded-browser sandbox, and optional desktop-warning policy
are explicit workarounds with the behavior described in the setup guide.
The container shares the host X server and GPU and is not a strong desktop
security boundary. Keep a private snapshot and the known-working image before
changing the runner; application snapshots do not guarantee continued access to
Autodesk online services.
