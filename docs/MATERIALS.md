# Material and appearance libraries

[Setup](../README.md) · [Validation evidence](VALIDATION.md)

The optional `materials` command downloads appearances through an already open,
signed-in Fusion session. It uses the application's native material service and
its current local catalog. It does not apply materials to a design, create a
document, or replace Autodesk's entitlement checks.

## Prepare and download

After the official installer and its child processes finish:

```sh
./capsule materials prepare
./capsule launch --webview-wine --ui-scale 2 --new-design-bridge
```

If Fusion was already running during `prepare`, save your work and restart it
yourself. Preparing the helper does not load it into an existing session. Sign
in, wait for startup to finish, and leave Fusion open. Then run:

```sh
./capsule materials download
./capsule materials status
```

Preparation installs only the original MIT-licensed `CadCapsuleMaterials` add-in
in the default API AddIns directory. An existing directory is replaced only if
its manifest has this project's helper ID; redirected files are rejected. The
helper has three operations: liveness, one native asset download, and stopping
itself. It accepts no arbitrary Python, text commands, executable paths, or URLs.
Fusion API calls run on the main event thread. The polling thread only queues
custom events.

The command reads the local catalog, queues each unfinished asset separately,
and then waits for the native cache and texture files. Installed native states
6 and 7 both count as ready: bundled assets do not acquire the downloaded flag.
Short asset IDs are passed to `Materials.DownloadMaterial`; full catalog paths
or multiple IDs in one request are not supported. This native text command and
cache schema are version-dependent, verified locally on Fusion 2707.1.23.

The default deadline is 30 minutes, including queueing and native downloads.
Use `--timeout SECONDS` (30–7200) for a different deadline. A download
acknowledgement alone never establishes completion. `status` opens databases
read-only and exits unsuccessfully if records are not ready, a store is absent,
or referenced texture basenames have no nonempty file in the resource tree.
It checks local availability, not hashes, render quality, or offline licensing.

The installed catalog contains bundled physical, legacy, and downloadable
appearance stores. Additive and nonlinear libraries are supplied with Fusion;
this helper does not obtain third-party libraries or undisclosed server assets.
New catalog entries are discovered on the next run rather than hardcoded into
the source. Multiple cache versions or Windows profiles require inspection;
the command refuses to choose an arbitrary version.

## Resume or disable

Completion, failure, and interruption preserve downloaded assets and disable
the helper's automatic startup. The helper stops without closing Fusion or a
design. To resume after an interruption or a later catalog update, repeat
`prepare`, restart Fusion when your work is saved, then run `download` again.
Already installed assets are skipped. Native downloads accepted before a CLI
interruption may continue inside Fusion.

```sh
./capsule materials disable
```

`disable` also works if Fusion is closed. If the helper cannot answer, its next
startup is still disabled; closing Fusion later unloads any remaining worker.
A private file lock prevents overlapping CLI jobs, and nonce-tagged, atomically
written request/results prevent stale or partial acknowledgements.

If a command reports an incomplete operation, check that the rebuilt image is
in use, the helper was prepared before this Fusion startup, Fusion is signed in
and responsive, and downloads have an internet connection. The CLI does not
launch Fusion, dismiss account dialogs, or accept agreements for you. For a new
Fusion version with a changed catalog schema/native command, inspect its library
UI rather than modifying database flags or inventing resource URLs.

## Private storage

With the default state directory, the host cache is under:

```text
~/.local/share/cad-capsule/home/.local/share/cad-capsule/wineprefix/
  drive_c/users/<wine-user>/AppData/Local/Autodesk/Common/Material Library/<version>/
```

The same prefix is under `/home/capsule/.local/share/cad-capsule/wineprefix` in
the container. The CLI discovers the Windows user and cache version; neither is
hardcoded. Private progress and verification are stored in the container at
`~/.local/state/cad-capsule/materials.json`, mapping on the host to
`~/.local/share/cad-capsule/home/.local/state/cad-capsule/materials.json`.

All Autodesk definitions, textures, native logs, and account state stay outside
the checkout and build context. They are not covered by the project's MIT
license and must not be added to Git, an image, or a release. Native logs can
contain account identifiers and signed URLs; keep them private. See
[publication boundaries](LEGAL.md).
