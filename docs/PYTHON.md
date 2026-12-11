# Python scripting

[Setup](../README.md) · [Validation](VALIDATION.md)

Fusion runs scripts in its embedded **Windows** Python interpreter. A host Linux
venv cannot supply Fusion's `adsk` API or Windows extension modules. Cad Capsule
uses that installed interpreter to create separate package tooling, then installs
each managed script's dependencies beside its source. It does not install pip or
packages into Autodesk's deployment directory.

## Standard procedure

Complete the Autodesk installation first. If several deployments are installed,
leave one Fusion session running so the correct interpreter can be selected.
The commands do not close Fusion, sign in, or change a design.

```sh
./capsule python setup
./capsule python new MyScript
./capsule python install MyScript
./capsule python check MyScript
```

`setup` creates a private Windows venv and bootstraps pip **offline** using the
installed interpreter's `ensurepip`. Repeating it verifies and reuses that venv.
Tooling lives in the persistent container home under
`~/.local/share/cad-capsule/python-tools/`, keyed by deployment and Python version.
No additional host packages, alternative Python installer, or new service is used.

`new` creates a starter with `run(context)`, a manifest, and an initially empty
`requirements.txt`. Repeating it preserves edits. It refuses unrelated existing
directories and Windows device names. Script names must be ASCII Python
identifiers, starting with a letter and no longer than 64 characters.

| Location | Path for `MyScript` |
| --- | --- |
| Host, default installation | `~/.local/share/cad-capsule/projects/scripts/MyScript/` |
| Container | `/projects/scripts/MyScript/` |
| Fusion's Windows file picker | `Z:\projects\scripts\MyScript\` |

For a custom `CAPSULE_STATE_DIR`, replace the host state root accordingly. The
existing Projects desktop shortcut opens the shared `projects/` directory. Edit
`MyScript.py` using a host editor; Windows VS Code is not required for running it.

The command adds a symlink in Fusion's default per-user `API/Scripts` directory
for automatic discovery. This link is intended for Wine inside the container;
edit the actual source in the shared Projects folder on the host. Scripts and
add-ins already installed elsewhere are left alone.

In Fusion, open **Utilities → Add-Ins → Scripts and Add-Ins** or press **Shift+S**.
Find `MyScript` and run it. If an existing session has not discovered the new
directory, use its link/add-local-folder control and select
`Z:\projects\scripts\MyScript`. The starter reports Python and Fusion versions
without changing the active design. Replace the indicated section of `run()`
with your code. Files must keep the matching folder, `.py`, and `.manifest` names.

## Add dependencies

Put package requirements in the script's `requirements.txt`. Use one ordinary
package requirement per line; version specifiers and Python environment markers
are supported. Nested `-r` files, pip options, direct URLs and local source paths
are rejected before pip runs so the lock's input is explicit. Supply prebuilt
local wheels through `--wheelhouse`. Prefer a version you have reviewed and tested:

```text
package-name==VERSION
```

On the first installation:

```sh
./capsule python install MyScript
./capsule python check MyScript --import package_import_name
```

Package names and import names can differ. `--import` can be repeated. The helper
uses Windows pip with `--only-binary=:all:`; pip evaluates Windows/Python tags and
environment markers rather than selecting Linux wheels. Both pure-Python wheels
and compatible Windows x64 extension wheels are supported. A missing compatible
wheel is an error. Source distributions and local source projects are outside
this procedure; a non-wheel installation report is also rejected before activation.

The package index is pip's default PyPI, with inherited/user pip configuration
disabled. Installing third-party packages is executing code you choose to trust;
the capsule does not audit those packages. No third-party package is installed
just by creating the environment or an empty starter script.

Dependencies go in `MyScript/_vendor/`. The generated script temporarily adds
that directory to its import search path while `run()` executes and restores the
path afterward. Import your dependencies inside that block. It also checks the
embedded Python version before activating dependencies.

Fusion still has **one shared interpreter and module cache**. Script-local
directories do not isolate conflicting package versions loaded by different
scripts/add-ins. Stop a running script before replacing its dependencies. After
changing imported packages, restart Fusion when your designs are saved so stale
modules are not reused. Do not move model/API work to a background thread.

## Locks, updates, and failure recovery

A successful install generates `requirements.lock` containing the resolved
direct and transitive package versions and wheel SHA-256 hashes. Repeating
`install` replays that lock with pip's `--require-hashes`. Preserve the lock with
the script. It is specific to the selected Windows Python environment; it is not
a cross-platform lock and does not contain package binaries.

After changing `requirements.txt`, or after Fusion changes its embedded Python:

```sh
./capsule python setup
./capsule python install MyScript --refresh
./capsule python check MyScript --import package_import_name
```

`--refresh` explicitly resolves the requirements again. Review the new lock;
unchanged requirements with broad version ranges can now select newer packages.
Old tooling environments are retained. A deleted vendor deployment may make its
old venv unusable; use the current deployment rather than moving a venv.

Installation uses a temporary target, runs `pip check`, and activates the new
dependencies/lock only after validation. Failed resolution, missing wheels,
hash mismatches, or an activation write failure preserve the previous installed
dependencies, lock, and script source. Temporary downloads/staging are removed.
Raw diagnostics stay private under the container's `python-tools/` directory;
review them before sharing because dependency URLs may be private.

For a local/offline wheelhouse, use a **container** path:

```sh
./capsule python install MyScript --wheelhouse /projects/wheels --offline
```

Keep the same wheelhouse available when replaying locks for unpublished wheels.
`--offline` adds `--no-index`; setup itself never needs network access. A wheel
for a different OS, architecture, or Python ABI is rejected by Windows pip.

If no Fusion is running and several versions exist, pass `--deployment` to each
command with the intended application deployment directory inside the container.
It must contain both `Fusion360.exe` and `Python/python.exe`; an update can place
the vendor launcher in a separate directory, which is not the Python deployment.
Starting Fusion lets the helper select its actual running deployment. An explicit
selection must match any running Fusion session. Paths are passed as arguments,
without a shell; deployment directory names are not hardcoded.

## What the checks establish

`check` verifies the selected Windows interpreter and tooling. For a named script
it additionally checks its source syntax, environment/lock freshness, package
dependency consistency, and requested imports. It does **not** execute `run()`,
create geometry, or establish that a script's modeling logic is correct. Actual
Fusion API calls must run in Fusion. Long main-thread scripts can temporarily
stop UI updates; use the API's event/thread guidance for interactive work.

The current procedure does not configure Fusion's Edit/Debug integration, install
Windows VS Code, or open debugger/network ports. Use a host editor and Fusion's
Run command. Back up the shared project sources and locks separately from the
private home snapshot; snapshots exclude `projects/`.

Primary references: [Autodesk Python and additional modules](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/PythonSpecific_UM.htm),
[scripts and add-ins](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/WritingDebugging_UM.htm),
[Python venv](https://docs.python.org/3.14/library/venv.html),
[pip install](https://pip.pypa.io/en/stable/cli/pip_install/), and
[pip's installation report](https://pip.pypa.io/en/stable/reference/installation-report/).
