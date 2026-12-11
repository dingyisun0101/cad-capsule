#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Prepare script-local Windows dependencies using Fusion's own Python ABI.

The tooling venv is disposable private state. Fusion continues to execute scripts
in its embedded interpreter; this command never installs into the vendor tree.
"""
import argparse
import contextlib
import fcntl
import hashlib
import json
import keyword
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit
import uuid


OWNER = "cad-capsule-python-v1"
SCRIPT_STATE = ".cad-capsule-script.json"
PROBE = """import json, struct, sys, sysconfig
print(json.dumps({'version': '.'.join(map(str, sys.version_info[:3])),
 'implementation': sys.implementation.name, 'bits': struct.calcsize('P') * 8,
 'platform': sys.platform, 'extension_suffix': sysconfig.get_config_var('EXT_SUFFIX')}))
"""
TEMPLATE = '''# SPDX-License-Identifier: MIT
"""A Fusion Python script. Edit run() and execute it from Scripts and Add-Ins."""
import json
from pathlib import Path
import platform
import struct
import sys

import adsk.core


def run(context):
    """Run on Fusion's main thread without modifying the active design."""
    app = adsk.core.Application.get()
    folder = Path(__file__).resolve().parent
    metadata = json.loads((folder / ".cad-capsule-script.json").read_text())
    expected = metadata.get("environment", {}).get("identity", {}).get("python", {})
    if (expected.get("version") != platform.python_version()
            or expected.get("platform") != sys.platform
            or expected.get("bits") != struct.calcsize("P") * 8):
        app.userInterface.messageBox("Run capsule python install NAME --refresh for this Fusion Python version.")
        return
    dependencies = str(folder / "_vendor")
    sys.path.insert(0, dependencies)
    try:
        # Import third-party packages here after `capsule python install NAME`.
        # Fusion shares sys.modules across scripts: avoid conflicting versions.
        app.userInterface.messageBox(
            f"Python {platform.python_version()} / Fusion {app.version}\\n"
            "Script environment is ready. No design was changed."
        )
    finally:
        sys.path.remove(dependencies)
'''


def winpath(path):
    """Address a container path through Wine's existing Z: mapping."""
    return "Z:" + str(Path(path).resolve()).replace("/", "\\")


def digest(path):
    """Hash a local configuration file without retaining its contents in logs."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_text(path, value):
    """Replace one private UTF-8 file on the same filesystem."""
    fd, temporary = tempfile.mkstemp(prefix=".python-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(value)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def lock_text(report):
    """Convert pip's v1 install report to fully pinned, hashed wheel requirements.

    A fresh --ignore-installed target makes the report include transitive
    dependencies. Missing hashes or non-wheel inputs fail before promotion.
    """
    if report.get("version") != "1":
        raise ValueError("Unsupported pip installation report version.")
    rows = []
    for item in report["install"]:
        metadata = item["metadata"]
        name, version = metadata["name"], metadata["version"]
        archive = item["download_info"]
        sha = archive.get("archive_info", {}).get("hashes", {}).get("sha256", "")
        wheel = unquote(urlsplit(archive["url"]).path).lower().endswith(".whl")
        if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name)
                or not re.fullmatch(r"[A-Za-z0-9.!+_-]+", version)
                or not re.fullmatch(r"[0-9a-f]{64}", sha) or not wheel):
            raise ValueError("Dependencies must resolve to wheels with SHA-256 hashes.")
        rows.append(f"{name}=={version} --hash=sha256:{sha}\n")
    return "".join(sorted(rows, key=str.casefold))


def validate_requirements(text):
    """Allow named requirements, leaving PEP 508 parsing to pip; reject source/path directives.

    Only named index requirements belong in this workflow. Prebuilt local wheels
    are supplied through --wheelhouse, never through arbitrary build inputs.
    """
    for line in text.splitlines():
        value = line.partition("#")[0].strip()
        if value and (value.startswith("-") or any(c in value for c in ("/", "\\", "@"))
                      or re.search(r"(^|\s)--", value)
                      or value.split(";", 1)[0].lower().endswith((".whl", ".zip", ".tgz", ".tar.gz", ".tar.bz2", ".tar.xz"))):
            raise ValueError("requirements.txt must contain named packages, not paths, URLs, nested files, or pip options. Use --wheelhouse for wheels.")


class Scripting:
    """Own private tooling, managed scripts, dependency transactions, and checks."""

    def __init__(self, prefix, home, projects=Path("/projects"), proc=Path("/proc")):
        self.prefix = Path(prefix).resolve()
        self.projects = Path(projects).resolve()
        self.proc = Path(proc)
        self.tools = Path(home).resolve() / ".local/share/cad-capsule/python-tools"
        if self.tools.resolve().is_relative_to(self.prefix):
            raise ValueError("Python tooling must remain outside the vendor Wine prefix.")

    @contextlib.contextmanager
    def locked(self):
        """Serialize setup/install/check so partial state is never mistaken for ready."""
        self.tools.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (self.tools / ".lock").open("w") as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Another Python environment operation is running.") from None
            yield

    def deployment(self, explicit=None):
        """Prefer the exact running deployment; never guess among inactive versions."""
        candidates = {p.parent.parent.resolve() for p in self.prefix.glob(
            "drive_c/users/*/AppData/Local/Autodesk/webdeploy/production/*/Python/python.exe")
            if (p.parent.parent / "Fusion360.exe").is_file()}
        candidates = {p for p in candidates if p.is_relative_to(self.prefix)}
        active = set()
        for process in self.proc.iterdir():
            if not process.name.isdigit():
                continue
            try:
                environment = (process / "environ").read_bytes().split(b"\0")
                if os.fsencode("WINEPREFIX=" + str(self.prefix)) not in environment:
                    continue
                value = (process / "cmdline").read_bytes().split(b"\0")[0].decode().replace("\\", "/")
                if value.lower().startswith("c:/"):
                    value = str(self.prefix / "drive_c" / value[3:])
                path = Path(value)
                if path.name.casefold() == "fusion360.exe" and path.is_absolute():
                    parent = path.parent.resolve()
                    if parent in candidates:
                        active.add(parent)
            except (OSError, UnicodeError):
                continue
        if explicit:
            selected = Path(explicit).resolve()
            if selected not in candidates or (active and active != {selected}):
                raise ValueError("--deployment must identify an installed deployment matching running Fusion.")
            return selected
        choices = active or candidates
        if len(choices) != 1:
            raise ValueError("Start one installed Fusion session, or pass --deployment with its container directory.")
        return choices.pop()

    def python(self, program, arguments, *, log="python.log", pythonpath=None, timeout=60, cwd=None):
        """Run Windows Python with bounded duration; keep raw diagnostics private.

        Inherited PYTHONHOME/PYTHONPATH and pip configuration must not redirect the
        selected interpreter. Package checks explicitly supply their own target.
        """
        environment = os.environ.copy()
        for key in ("PYTHONHOME", "PYTHONPATH"):
            environment.pop(key, None)
        environment.update(WINEPREFIX=str(self.prefix), PYTHONUTF8="1")
        if pythonpath is not None:
            environment["PYTHONPATH"] = winpath(pythonpath)
        self.tools.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.tools / log
        with path.open("wb") as stream:
            path.chmod(0o600)
            result = subprocess.run(["wine", str(program), "-B", *map(str, arguments)], env=environment, cwd=cwd,
                                    stdout=stream, stderr=subprocess.STDOUT, timeout=timeout, check=False)
        if result.returncode:
            raise ValueError(f"Windows Python operation failed. Private diagnostics: {path}")
        return path.read_text(encoding="utf-8")

    def info(self, deployment):
        """Probe the actual bundled interpreter rather than inferring from filenames."""
        info = json.loads(self.python(deployment / "Python/python.exe", ["-I", "-c", PROBE]))
        if info["platform"] != "win32" or info["bits"] != 64 or info["implementation"] != "cpython":
            raise ValueError("This scripting procedure requires Fusion's 64-bit Windows CPython.")
        return info

    def environment(self, deployment, info):
        """Key disposable tooling by deployment and interpreter, retaining older environments."""
        identity = {"deployment": str(deployment), "python": info}
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:20]
        return self.tools / key, identity

    def setup(self, deployment, info):
        """Create/repair only an owned venv and bootstrap pip offline with ensurepip."""
        folder, identity = self.environment(deployment, info)
        marker = folder / ".cad-capsule-tools.json"
        if folder.exists():
            if (folder.is_symlink() or not marker.is_file() or marker.is_symlink()
                    or json.loads(marker.read_text()).get("owner") != OWNER
                    or json.loads(marker.read_text()).get("identity") != identity):
                raise ValueError("Refusing to replace an unrecognized Python tools directory.")
        else:
            folder.mkdir(parents=True, mode=0o700)
            atomic_text(marker, json.dumps({"owner": OWNER, "identity": identity, "ready": False}) + "\n")
        tool = folder / "Scripts/python.exe"
        current = json.loads(marker.read_text())
        if not current.get("ready"):
            self.python(deployment / "Python/python.exe",
                        ["-I", "-m", "venv", "--copies", "--without-pip", winpath(folder)], timeout=180)
            self.python(tool, ["-I", "-m", "ensurepip", "--upgrade", "--default-pip"], timeout=180)
        observed = json.loads(self.python(tool, ["-I", "-c", PROBE]))
        if observed != info:
            raise ValueError("Tooling Python no longer matches Fusion. Its environment was retained for inspection.")
        self.python(tool, ["-I", "-m", "pip", "--isolated", "--version"])
        atomic_text(marker, json.dumps({"owner": OWNER, "identity": identity, "ready": True}, indent=2) + "\n")
        return tool

    def script(self, name, required=True):
        """Resolve a managed project without allowing names, links, or metadata to escape it."""
        devices = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name) or keyword.iskeyword(name) or name.casefold() in devices:
            raise ValueError("Use a Python identifier of 1–64 ASCII characters, excluding Windows device names.")
        folder = self.projects / "scripts" / name
        if folder.is_symlink() or not folder.resolve().is_relative_to(self.projects):
            raise ValueError("Script directories must remain in the shared Projects directory.")
        if folder.parent.exists() and any(p.name != name and p.name.casefold() == name.casefold() for p in folder.parent.iterdir()):
            raise ValueError("A script with the same case-insensitive Windows name already exists.")
        if folder.exists() or required:
            marker = folder / SCRIPT_STATE
            if (not marker.is_file() or marker.is_symlink()
                    or json.loads(marker.read_text()).get("owner") != OWNER):
                raise ValueError("Use python new NAME first; unrelated script directories are never overwritten.")
            for filename in (f"{name}.py", f"{name}.manifest", "requirements.txt", "requirements.lock", "_vendor"):
                if (folder / filename).is_symlink():
                    raise ValueError("Managed script files and dependency directories cannot be symlinks.")
        return folder

    def new(self, deployment, name):
        """Create an idempotent starter and a Wine-visible default Scripts-directory link."""
        folder = self.script(name, required=False)
        users = self.prefix / "drive_c/users"
        username = deployment.relative_to(users).parts[0]
        scripts = users / username / "AppData/Roaming/Autodesk/Autodesk Fusion 360/API/Scripts"
        if not scripts.resolve().is_relative_to(self.prefix):
            raise ValueError("Fusion's default Scripts directory must remain inside its private prefix.")
        link = scripts / name
        if scripts.exists() and any(p.name != name and p.name.casefold() == name.casefold() for p in scripts.iterdir()):
            raise ValueError("A script with the same case-insensitive Windows discovery name already exists.")
        if os.path.lexists(link) and (not link.is_symlink() or link.resolve() != folder.resolve()):
            raise ValueError("An unrelated script already occupies Fusion's default discovery path.")
        if not folder.exists():
            folder.mkdir(parents=True, mode=0o700)
            identifier = str(uuid.uuid4())
            manifest = {"autodeskProduct": "Fusion360", "type": "script", "id": identifier,
                        "author": "", "description": {"": "Local Python script"}, "version": "1.0",
                        "runOnStartup": False, "supportedOS": "windows"}
            (folder / f"{name}.py").write_text(TEMPLATE, encoding="utf-8")
            (folder / f"{name}.manifest").write_text(json.dumps(manifest, indent=2) + "\n")
            (folder / "requirements.txt").write_text("# Add package requirements here, then run capsule python install.\n")
            atomic_text(folder / SCRIPT_STATE, json.dumps({"owner": OWNER, "id": identifier}) + "\n")
        scripts.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not link.is_symlink():
            link.symlink_to(folder, target_is_directory=True)
        return {"script": str(folder), "fusion_folder": winpath(folder), "discovery_link": str(link)}

    def install(self, deployment, info, name, *, refresh=False, wheelhouse=None, offline=False):
        """Resolve wheels into staging, validate them, then replace dependencies with rollback.

        Existing code is untouched. Subsequent installs replay the hashed lock;
        changing inputs or interpreter requires explicit --refresh.
        """
        folder = self.script(name)
        requirements, lock = folder / "requirements.txt", folder / "requirements.lock"
        fingerprint = digest(requirements)
        validate_requirements(requirements.read_text())
        marker = folder / SCRIPT_STATE
        metadata = json.loads(marker.read_text())
        previous = metadata.get("environment", {})
        _, identity = self.environment(deployment, info)
        reuse = lock.is_file() and not refresh
        if reuse and (previous.get("identity") != identity or previous.get("requirements_sha256") != fingerprint):
            raise ValueError("Python or requirements changed. Use install NAME --refresh to resolve a new lock.")
        if reuse and digest(lock) != previous.get("lock_sha256"):
            raise ValueError("requirements.lock changed. Restore it or use install NAME --refresh.")
        if offline and not wheelhouse:
            raise ValueError("--offline requires --wheelhouse with a container directory of wheels.")
        if wheelhouse and not Path(wheelhouse).is_dir():
            raise ValueError("The wheelhouse must be an existing container directory.")
        tool = self.setup(deployment, info)
        with tempfile.TemporaryDirectory(prefix=".install-", dir=folder) as temporary:
            temporary = Path(temporary)
            target, report = temporary / "packages", temporary / "report.json"
            target.mkdir()
            arguments = ["-m", "pip", "--isolated", "install", "--disable-pip-version-check", "--no-input",
                         "--only-binary=:all:", "--ignore-installed", "--no-compile", "--target", winpath(target),
                         "--report", winpath(report), "-r", winpath(lock if reuse else requirements)]
            if reuse:
                arguments.append("--require-hashes")
            if wheelhouse:
                arguments.extend(["--find-links", winpath(wheelhouse)])
            if offline:
                arguments.append("--no-index")
            self.python(tool, arguments, log="pip-install.log", timeout=600, cwd=temporary)
            self.python(tool, ["-m", "pip", "--isolated", "check"], log="pip-check.log", pythonpath=target)
            text = lock_text(json.loads(report.read_text()))
            if digest(requirements) != fingerprint:
                raise ValueError("requirements.txt changed during installation; old dependencies were retained.")
            metadata["environment"] = {"identity": identity, "requirements_sha256": fingerprint,
                                       "lock_sha256": hashlib.sha256(text.encode()).hexdigest()}
            self.promote(folder, target, text, metadata, temporary)
        return {"script": name, "locked_packages": len(text.splitlines()), "replayed_lock": reuse}

    @staticmethod
    def promote(folder, target, lock, metadata, temporary):
        """Roll back the old target/lock/state if any activation write fails."""
        vendor, backup = folder / "_vendor", temporary / "previous"
        files = [folder / "requirements.lock", folder / SCRIPT_STATE]
        originals = [p.read_bytes() if p.exists() else None for p in files]
        moved = False
        try:
            if vendor.exists():
                vendor.rename(backup)
                moved = True
            target.rename(vendor)
            atomic_text(files[0], lock)
            atomic_text(files[1], json.dumps(metadata, indent=2) + "\n")
        except BaseException:
            if vendor.exists() and (moved or not target.exists()):
                shutil.rmtree(vendor)
            if moved:
                backup.rename(vendor)
            for path, value in zip(files, originals):
                if value is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(value)
            raise

    def check(self, deployment, info, name=None, imports=()):
        """Check tooling, syntax and package consistency, never executing run() or a design operation."""
        environment, identity = self.environment(deployment, info)
        tool = environment / "Scripts/python.exe"
        marker = environment / ".cad-capsule-tools.json"
        if not marker.is_file() or not json.loads(marker.read_text()).get("ready"):
            raise ValueError("Python tooling is not ready. Run python setup first.")
        observed = json.loads(self.python(tool, ["-I", "-c", PROBE]))
        if observed != info:
            raise ValueError("Python tooling does not match Fusion. Run python setup.")
        pip_version = self.python(tool, ["-I", "-m", "pip", "--isolated", "--version"]).strip()
        result = {"python": info, "pip": pip_version, "tooling": str(tool),
                  "fusion_api_execution": "Run scripts inside Fusion, not this tooling venv."}
        if name:
            folder = self.script(name)
            metadata = json.loads((folder / SCRIPT_STATE).read_text()).get("environment", {})
            lock = folder / "requirements.lock"
            if (metadata.get("identity") != identity or not lock.is_file()
                    or metadata.get("requirements_sha256") != digest(folder / "requirements.txt")
                    or metadata.get("lock_sha256") != digest(lock) or not (folder / "_vendor").is_dir()):
                raise ValueError("Script dependencies are missing or stale. Run python install NAME (with --refresh after changes).")
            if any(not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", value) for value in imports):
                raise ValueError("--import requires a dotted Python module name.")
            code = ("import importlib,json,pathlib,sys; "
                    "compile(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'),sys.argv[1],'exec'); "
                    "[importlib.import_module(name) for name in sys.argv[2:]]; print(json.dumps({'syntax':True,'imports':sys.argv[2:]}))")
            check = self.python(tool, ["-c", code, winpath(folder / f"{name}.py"), *imports],
                                log="script-check.log", pythonpath=folder / "_vendor")
            result["script"] = json.loads(check)
            self.python(tool, ["-m", "pip", "--isolated", "check"], log="pip-check.log", pythonpath=folder / "_vendor")
            result["dependencies_consistent"] = True
        elif imports:
            raise ValueError("Select a script when checking third-party imports.")
        return result


def main(arguments=None):
    """Container entry point; print bounded status and keep subprocess diagnostics private."""
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("setup", "new", "install", "check"):
        command = commands.add_parser(name)
        command.add_argument("--deployment", help="Explicit installed deployment directory inside the container.")
        if name in ("new", "install"):
            command.add_argument("name")
        if name == "check":
            command.add_argument("name", nargs="?")
            command.add_argument("--import", dest="imports", action="append", default=[])
        if name == "install":
            command.add_argument("--refresh", action="store_true", help="Resolve requirements.txt again and replace its lock after success.")
            command.add_argument("--wheelhouse", help="Container directory of pre-downloaded wheels.")
            command.add_argument("--offline", action="store_true")
    args = parser.parse_args(arguments)
    try:
        scripting = Scripting(os.environ["WINEPREFIX"], os.environ["HOME"])
        with scripting.locked():
            deployment = scripting.deployment(args.deployment)
            info = scripting.info(deployment)
            if args.command == "setup":
                result = {"python": info, "tooling": str(scripting.setup(deployment, info)), "scripts": str(scripting.projects / "scripts")}
            elif args.command == "new":
                result = scripting.new(deployment, args.name)
            elif args.command == "install":
                result = scripting.install(deployment, info, args.name, refresh=args.refresh,
                                           wheelhouse=args.wheelhouse, offline=args.offline)
            else:
                result = scripting.check(deployment, info, args.name, args.imports)
        print(json.dumps(result, indent=2))
        return 0
    except ValueError as error:
        print(str(error), file=sys.stderr)
    except (OSError, KeyError, subprocess.TimeoutExpired):
        print("Python environment operation failed; private state was retained. Check paths and local diagnostics.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
