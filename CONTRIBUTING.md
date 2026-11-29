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
| `Containerfile` | Free-dependency image; no Autodesk installation during build |
| `container/session.sh` | Long-lived private D-Bus session and helper lifecycle |
| `container/runtime.py` | Wine initialization, installer/launcher, callback routing, optional runtime settings |
| `container/new_design_bridge.py` | Original Fusion add-in template with a local HTML chooser |
| `container/window_health.py` | Optional prefix/process-scoped X11 ping policy |
| `tests/` | Original fixtures and unit tests; no vendor payloads or credentials |
| `tools/check_publication.py` | Exact Git-index allowlist and private/binary-content checks |
| `docs/` | Troubleshooting, validation evidence, and licensing policy |

## Run source checks

Python 3.11 or newer is required. On Ubuntu, the desktop-routing tests also need
`desktop-file-utils`, `xdg-utils`, `libglib2.0-bin`, and `python3-gi` (matching CI).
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

See [troubleshooting](docs/TROUBLESHOOTING.md) for the rationale and primary API
references. Avoid broad rewrites of authentication or Wine compatibility paths
without corresponding behavior checks.

## Report validation precisely

Describe what was tested and on which versions. A mocked subprocess, a real Wine
fixture, and a successful Fusion login establish different things. For actual
application checks, use your own authorized installation and keep artifacts
outside the checkout. Do not restart a user's session or close designs without
ensuring their work is saved.

Update [validation evidence](docs/VALIDATION.md) when compatibility results
change, and keep the README focused on the current setup. Report failures with
short, redacted text and reproduction steps. Do not attach raw installer or
account logs to public issues.
