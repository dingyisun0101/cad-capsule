# Contributing

Submit original contributions under this repository's [MIT license](LICENSE).
Identify any third-party material, its source, license, and required notices
before adding it. Publicly readable code is not necessarily licensed for reuse;
no community Fusion installer source is vendored here.

Do not submit Autodesk code/assets, installers, Windows fonts or DLLs, initialized
prefixes, browser profiles, cookies, OAuth callbacks, license files, raw private
logs, screenshots, or design files. Do not add executable patches or
license/authentication bypasses. Read [publication boundaries](docs/LEGAL.md).

## Repository layout

| Path | Responsibility |
| --- | --- |
| `capsule` | Host CLI: rootless Podman lifecycle, private state, staged inputs, desktop callback registration |
| `host/browser_bridge.py` | Unix-socket relay to host Chrome that checks the caller's user ID |
| `host/nvidia_cdi.py` | Check and refresh the private NVIDIA device configuration before container creation |
| `Containerfile` | Free-dependency image; no Autodesk installation during build |
| `container/session.sh` | Long-lived private D-Bus session and helper lifecycle |
| `container/runtime.py` | Wine initialization, installer/launcher, callback routing, optional runtime settings |
| `container/new_design_bridge.py` | Original Fusion add-in template with a local HTML chooser |
| `container/window_health.py` | Optional prefix/process-scoped X11 ping policy |
| `container/window_overlays.py` | Optional Fusion dialog, Browser and native measurement fixes, staged at launch |
| `container/wine_cleanup.py` | Optional private Wine shutdown after the last Fusion process exits |
| `container/startup.py` | Sign-in service startup, milestones, process checks, native window probe and a bounded retry |
| `container/scripting.py` | Fusion interpreter selection, private package tooling, script scaffolds and dependency locks |
| `container/shell_folders.c` | Original Windows known-folder preflight, compiled during image build |
| `container/materials.py` | Private material-cache CLI and temporary main-thread Fusion download add-in |
| `tests/` | Original fixtures and unit tests; no vendor payloads or credentials |
| `tools/check_publication.py` | Exact Git-index allowlist and private/binary-content checks |
| `docs/` | Troubleshooting, validation evidence, and licensing policy |

## Run source checks

Python 3.11 or newer is required. On Ubuntu, the desktop-routing tests also need
`desktop-file-utils`, `xdg-utils`, `libglib2.0-bin`, and `python3-gi`. GPU refresh
tests use PyYAML (`python3-yaml`) with temporary fixtures and a simulated toolkit.
No Autodesk account or installed Fusion is needed for the unit suite.

```sh
python3 -m unittest discover -s tests -v
bash -n container/session.sh
```

Some tests use local Unix sockets and desktop-file/MIME tools in isolated
temporary directories. A sandbox that blocks local socket binding cannot run the
full suite; record the limitation rather than treating skipped checks as passed.

Review changes, stage only intended source files, then check what will be committed:

```sh
git diff --check
git add <reviewed-source-paths>
python3 tools/check_publication.py
git diff --cached --check
git diff --cached
```

The publication checker reads **the Git index**, not unstaged working files.
A newly added source/document path requires an intentional allowlist update in
`tools/check_publication.py`. Binary payloads, symlinks, submodules, unmerged
entries, and unknown paths are rejected. The checker cannot prove authorship or
find every secret; review the staged content yourself.

For container changes, build and smoke-test the image as described in
[CI](.github/workflows/check.yml). Keep `.containerignore` and `.dockerignore`
aligned with the explicit build-source allowlist. Never add local application
state to a build context or publish an initialized image. Source/image smoke
checks do not require restarting a user's active Fusion session.

## Preserve compatibility behavior

Keep these tested constraints explicit during refactoring:

- Run the official Windows installer in a persistent session. Its bootstrapper's
  exit does not imply its downloader children have finished.
- Prepare shortcut folders through Windows known-folder APIs before both install
  and launch. Verify normal lookups after creating the missing folders; do not
  relocate folders or patch the updater.
- Launch through the installed shortcut or complete `FusionLauncher.exe`
  deployment. Preserve per-application DLL scope and existing user overrides.
- Pass browser/callback URLs unchanged as single arguments without a shell.
  Reject arbitrary file URLs and unknown Windows callback command formats.
  Never include authentication URLs in diagnostics or exception output.
- Set native Wine DPI rather than relying on a Qt multiplier. Keep the two
  opt-in webview modes separate and document their process-local effects.
- Keep Fusion SDK event handlers alive and disconnect each subscription on
  shutdown, including a partially failed startup. Perform document creation in
  a deferred custom event, outside command/HTML transactions.
- Preserve the chooser's `creating` recursion guard and deferred last-document
  close guard. Resize the palette after it becomes visible; Wine ignored its
  constructor size. A false SDK queue/resize result did not imply failure in the
  tested build.
- Scope the health policy to the Fusion window class, owning executable, and
  exact private prefix. Preserve all protocols except the optional ping removal;
  do not change global desktop timeouts or relax X authorization.
- Keep overlay handling independent of the health policy. Verify the Fusion
  process, prefix, window role and owner before changing X11 regions. Preserve
  native measurement text and restore input and opacity when disabling the
  helper. Cover both managed and unmanaged trays. Only reset a Browser
  surface after repeated empty header checks and a matching native Qt
  tool window and owner. The launcher stages this script on the read-only
  installer mount so existing images can use it without a rebuild.
- Serialize launch requests for one profile independently of sign-in callbacks.
  Stage the supervisor and the matching Wine process scanner together. Read
  only new startup log bytes and send only known events and transient process
  identities to the host. A splash window or a launcher exit cannot prove
  readiness. Never stop a live process on elapsed time or a failed probe.
  Keep [startup recovery](docs/TROUBLESHOOTING.md#startup-monitoring)
  separate from routine shutdown.
- Start Identity Manager early only for the running Fusion deployment and a
  known server configuration. Check for existing instances and callbacks
  again under the activity lock. A dispatch alone cannot prove sign-in.
- Arm Wine cleanup only after observing the installed Fusion process in this
  prefix. Preserve the grace period, server identity check, command lock and
  final process scan. Only recognize leftover Fusion helpers by their
  expected invocation and process identity observed with that session.
  Unknown clients must delay shutdown. The installer or launcher returning
  alone must never trigger cleanup. Keep emergency shutdown on the host
  and recheck the target after desktop confirmation.
- Discover the running Fusion deployment and verify its Windows Python ABI.
  Keep package tooling out of the vendor tree, replay dependency hashes, and
  preserve old script dependencies on a failed installation. Script-local
  directories do not create separate interpreters inside Fusion. See the
  [Python procedure](docs/PYTHON.md) for the supported commands and ownership.
- Keep material downloads in the native service and the private prefix. A queued
  request is not completion. Preserve installed state 6 as well as downloaded
  state 7, use atomic nonce-tagged messages, and stop the temporary helper after
  each job. Never ship cached definitions/textures in source or the image.

See [troubleshooting](docs/TROUBLESHOOTING.md) for the rationale and primary API
references. Avoid broad rewrites of authentication or Wine compatibility paths
without corresponding behavior checks.

## Report validation precisely

Describe what was tested and on which versions. A mocked subprocess, a real Wine
fixture, and a successful Fusion login establish different things. For actual
application checks, use your own authorized installation and keep artifacts
outside the checkout. Do not restart a user's session or close designs without
ensuring their work is saved.

Keep temporary diagnostics opt-in and disable their automatic startup and queued
requests after use. Normal launch must not open diagnostic designs. Record a
successful Wine restart as recovery, not proof that an intermittent UI fault is
fixed; occasional full-session restarts are still a current limitation.

Update [validation evidence](docs/VALIDATION.md) when compatibility results
change, and keep the README focused on the current setup. Report failures with
short, redacted text and reproduction steps. Do not attach raw installer or
account logs to public issues.
