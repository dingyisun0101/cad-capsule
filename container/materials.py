#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Cache Fusion's current material catalog through its native download service.

The Linux CLI also supplies the original, temporary Fusion add-in: prepare
copies this source into the private prefix. Only run()/stop() execute in Fusion.
No Autodesk definitions, textures, account data, or server URLs are packaged.
"""
import argparse
import contextlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import uuid


ADDIN_ID = "d47ca8e9-3e3e-4b4e-834b-447bbf972b70"
ADDIN_NAME = "CadCapsuleMaterials"
EVENT_ID = "cad-capsule-material-cache-" + ADDIN_ID
ASSET_PREFIX = "slib/content/advancedappearance/"
READY_STATES = {6, 7}  # Native installed assets and completed native downloads.
LIBRARIES = ("appearance", "physical", "advancedappearance", "advancedphysical")
SESSION = None


def atomic_json(path, value):
    """Replace a private JSON record atomically so readers never see partial JSON."""
    descriptor, temporary = tempfile.mkstemp(prefix=".materials-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def asset_name(value):
    """Accept one short native asset ID, never a URI, command, or catalog path."""
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", value):
        raise ValueError("Invalid native material ID.")
    return value


class Cache:
    """Read the vendor cache without editing its databases or downloading URLs."""

    def __init__(self, root):
        self.root = Path(root)

    @contextlib.contextmanager
    def database(self, library):
        """Open a native store read-only, including when Fusion is updating it."""
        path = self.root / "slib/content" / library / "infostore.db"
        connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            yield connection
        finally:
            connection.close()

    def assets(self):
        """Return current appearance IDs/states; reject unknown catalog layouts."""
        with self.database("advancedappearance") as database:
            rows = dict(database.execute("SELECT materialID,status FROM infomaster"))
        if not rows or any(not path.startswith(ASSET_PREFIX) for path in rows):
            raise ValueError("Unrecognized or empty Fusion appearance catalog.")
        return {asset_name(path.removeprefix(ASSET_PREFIX)): state for path, state in rows.items()}

    def verify(self):
        """Report native readiness and nonempty texture files for all four stores.

        Native texture references use logical names; resource subdirectories
        differ between bundled and downloaded assets. Match the referenced
        basenames under the resource tree, as the observed native cache does.
        This checks local availability, not render quality or offline licensing.
        """
        resources = {p.name.casefold() for p in (self.root / "slib/resource").rglob("*")
                     if p.is_file() and p.stat().st_size}
        libraries = {}
        for name in LIBRARIES:
            with self.database(name) as database:
                states = dict(database.execute("SELECT status,count(*) FROM infomaster GROUP BY status"))
                references = {PurePosixPath(str(row[0]).replace("\\", "/")).name.casefold()
                              for row in database.execute("SELECT stringvalue FROM infodetail WHERE type='Textures'")}
            libraries[name] = {"asset_records": sum(states.values()), "native_states": states,
                               "texture_names": len(references), "missing_or_empty_textures": len(references - resources)}
        return {"complete": all(item["asset_records"] and set(item["native_states"]) <= READY_STATES
                                 and not item["missing_or_empty_textures"] for item in libraries.values()),
                "libraries": libraries,
                "verified_utc_epoch": time.time()}


def profile(prefix):
    """Require one installed Windows user profile, without guessing a username."""
    prefix = Path(prefix).resolve()
    users = prefix / "drive_c/users"
    choices = {path.relative_to(users).parts[0] for path in users.glob(
        "*/AppData/Local/Autodesk/webdeploy/production/*/Fusion360.exe") if path.is_file()}
    if len(choices) != 1:
        raise ValueError("A single installed Fusion profile is required for material setup.")
    result = users / choices.pop()
    if not result.resolve().is_relative_to(prefix):
        raise ValueError("Fusion profile must remain inside the private prefix.")
    return result


def addin_folder(user):
    """Locate only the owned material helper; reject redirected source/state files."""
    folder = user / "AppData/Roaming/Autodesk/Autodesk Fusion 360/API/AddIns" / ADDIN_NAME
    if folder.is_symlink() or not folder.resolve().is_relative_to(user.resolve()):
        raise ValueError("Material helper must remain inside the selected Fusion profile.")
    if folder.exists():
        manifest = folder / (ADDIN_NAME + ".manifest")
        if (any(path.is_symlink() for path in folder.iterdir()) or not manifest.is_file()
                or json.loads(manifest.read_text()).get("id") != ADDIN_ID):
            raise ValueError("Refusing to replace an unrelated material helper directory.")
    return folder


def cache_for(user):
    """Discover one material-cache version; fail rather than select an old cache."""
    base = user / "AppData/Local/Autodesk/Common/Material Library"
    choices = [path for path in base.iterdir() if re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", path.name)
               and (path / "slib/content/advancedappearance/infostore.db").is_file()]
    if len(choices) != 1 or not choices[0].resolve().is_relative_to(user.resolve()):
        raise ValueError("Open signed-in Fusion to initialize one current native material cache.")
    return Cache(choices[0])


def prepare(folder):
    """Install the owned add-in for the next startup; never start or stop Fusion."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    shutil.copyfile(Path(__file__).resolve(), folder / (ADDIN_NAME + ".py"))
    for name in ("request.json", "result.json"):
        (folder / name).unlink(missing_ok=True)
    atomic_json(folder / (ADDIN_NAME + ".manifest"), {
        "autodeskProduct": "Fusion360", "type": "addin", "id": ADDIN_ID,
        "author": "Cad Capsule", "version": "1.0.0", "supportedOS": "windows",
        "description": {"": "Download native library assets into the private material cache."},
        "runOnStartup": True,
    })


def exchange(folder, action, asset=None, timeout=30):
    """Round-trip one nonce-tagged request; an old response never counts as success."""
    request = {"id": uuid.uuid4().hex, "action": action}
    if asset is not None:
        request["asset"] = asset_name(asset)
    atomic_json(folder / "request.json", request)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            response = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            response = {}
        if response.get("id") == request["id"]:
            if not response.get("success"):
                raise ValueError("Fusion rejected a material request; wait for startup or inspect its native library UI.")
            return response
        time.sleep(0.1)
    raise ValueError("Material helper did not respond. Prepare it, start signed-in Fusion, and leave Fusion open.")


def disable(folder):
    """Persistently disable the owned helper, then stop its live worker if present."""
    manifest = folder / (ADDIN_NAME + ".manifest")
    if not manifest.is_file():
        return
    data = json.loads(manifest.read_text())
    data["runOnStartup"] = False
    atomic_json(manifest, data)
    try:
        exchange(folder, "stop", timeout=3)
    except ValueError:
        pass  # Already closed/unloaded: startup is still disabled.


def download(folder, cache, report, timeout):
    """Queue unfinished assets one at a time; completion requires cache verification.

    An acknowledgement only means the native service accepted a request. Wait
    for installed states and texture files before declaring success. Interrupts
    retain downloaded assets; rerunning queues only incomplete records.
    """
    started = time.monotonic()
    queued = 0
    record = {"state": "starting", "started_utc_epoch": time.time()}
    try:
        exchange(folder, "ping")
        assets = cache.assets()
        record.update(state="queuing", catalog_appearances=len(assets),
                      initially_ready=sum(state in READY_STATES for state in assets.values()))
        atomic_json(report, record)
        for name in sorted(assets):
            if time.monotonic() - started > timeout:
                raise ValueError("Material download deadline reached; cached assets were preserved.")
            if cache.assets().get(name) in READY_STATES:
                continue
            exchange(folder, "download", name)
            queued += 1
            record["queued"] = queued
            atomic_json(report, record)
            if queued % 10 == 0:
                print(f"Queued {queued} native appearance downloads.", flush=True)
        record["state"] = "waiting_for_native_downloads"
        atomic_json(report, record)
        while True:
            verification = cache.verify()
            if verification["complete"]:
                record.update(state="complete", queued=queued, verification=verification)
                atomic_json(report, record)
                return record
            if time.monotonic() - started > timeout:
                raise ValueError("Native downloads are incomplete; leave Fusion open, then resume the procedure.")
            time.sleep(2)
    except (Exception, KeyboardInterrupt):
        record.update(state="interrupted", queued=queued)
        atomic_json(report, record)
        raise
    finally:
        disable(folder)


def main(arguments=None):
    """Serialize private helper management and provide actionable, sanitized errors."""
    import fcntl  # Linux CLI only; Fusion's Windows interpreter must not import it.

    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "download", "status", "disable"))
    parser.add_argument("--timeout", type=int, default=1800, help="Download deadline in seconds (30–7200).")
    args = parser.parse_args(arguments)
    try:
        if not 30 <= args.timeout <= 7200:
            raise ValueError("Use a download deadline between 30 and 7200 seconds.")
        user = profile(Path(os.environ["WINEPREFIX"]))
        folder = addin_folder(user)
        state = Path(os.environ["HOME"]) / ".local/state/cad-capsule"
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (state / "materials.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.command == "prepare":
                prepare(folder)
                print("Material helper prepared. Start or restart Fusion when your designs are saved, then run materials download.")
            elif args.command == "disable":
                disable(folder)
                print("Material helper startup disabled.")
            elif args.command == "status":
                result = cache_for(user).verify()
                print(json.dumps(result, indent=2))
                return 0 if result["complete"] else 1
            else:
                if not (folder / (ADDIN_NAME + ".manifest")).is_file():
                    raise ValueError("Run materials prepare before starting Fusion.")
                result = download(folder, cache_for(user), state / "materials.json", args.timeout)
                print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, sqlite3.Error, KeyboardInterrupt):
        # Native responses/logs can contain account data. Never echo exceptions.
        print("Material operation incomplete. See docs/MATERIALS.md; keep Fusion open during downloads. Private progress: ~/.local/state/cad-capsule/materials.json", file=sys.stderr)
        return 1


def run(context):
    """Fusion add-in entry point: queue work onto its main event thread only."""
    import adsk.core

    global SESSION
    stop(context)
    app = adsk.core.Application.get()
    root = Path(__file__).resolve().parent
    halt = threading.Event()

    class Action(adsk.core.CustomEventHandler):
        """Accept only liveness, single-asset download, and helper-stop requests."""

        def notify(self, args):
            request = json.loads(args.additionalInfo)
            response = {"id": request.get("id"), "success": False}
            try:
                if not app.isStartupComplete:
                    raise ValueError("Startup pending")
                action = request.get("action")
                if action == "download":
                    name = asset_name(request.get("asset"))
                    result = app.executeTextCommand("Materials.DownloadMaterial " + name)
                    if "start downloading " + name not in str(result):
                        raise ValueError("Native download was not accepted")
                elif action == "stop":
                    manifest = root / (ADDIN_NAME + ".manifest")
                    data = json.loads(manifest.read_text())
                    data["runOnStartup"] = False
                    atomic_json(manifest, data)
                    stop(context)
                elif action != "ping":
                    raise ValueError("Unsupported material action")
                response["success"] = True
            except Exception:
                pass  # Return no vendor output, account identifiers, or URLs.
            atomic_json(root / "result.json", response)

    def worker():
        """Relay private requests without touching document or material APIs here."""
        seen = None
        while not halt.wait(2):
            try:
                content = (root / "request.json").read_text(encoding="utf-8")
                if content != seen:
                    json.loads(content)
                    app.fireCustomEvent(EVENT_ID, content)
                    seen = content
            except FileNotFoundError:
                continue
            except Exception:
                halt.set()

    handler = Action()
    event = app.registerCustomEvent(EVENT_ID)
    SESSION = {"app": app, "halt": halt, "event": event, "handler": handler}
    try:
        event.add(handler)
        threading.Thread(target=worker, name="cad-capsule-materials", daemon=True).start()
    except Exception:
        stop(context)
        raise


def stop(context):
    """Detach only this helper, including after partial startup; keep Fusion open."""
    global SESSION
    session, SESSION = SESSION, None
    if session:
        session["halt"].set()
        try:
            session["event"].remove(session["handler"])
        finally:
            session["app"].unregisterCustomEvent(EVENT_ID)


if __name__ == "__main__":
    sys.exit(main())
