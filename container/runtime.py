#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Original container-side launch and installation glue; no vendor code."""
import argparse
import configparser
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import unquote, urlsplit
import urllib.request


CALLBACK_SCHEMES = {"adskidmgr", "adsk.idmgr"}
NEW_DESIGN_ID = "46ee0945-92aa-4143-b872-7641df844189"
NEW_DESIGN_TEMPLATE = Path("/usr/local/share/cad-capsule/addins/CadCapsuleNewDesign.py")
SHELL_FOLDERS = Path("/usr/local/lib/cad-capsule/shell-folders.exe")


def home():
    return Path(os.environ["HOME"])


def prefix():
    return Path(os.environ["WINEPREFIX"])


def state_dir():
    result = home() / ".local/state/cad-capsule"
    result.mkdir(parents=True, exist_ok=True, mode=0o700)
    return result


def wine(*arguments, capture=False, cwd=None, timeout=None, extra_env=None):
    environment = os.environ.copy()
    if extra_env:
        environment.update(extra_env)
    environment["WINEPREFIX"] = str(prefix())
    return subprocess.run(
        ["wine", *map(str, arguments)], env=environment, cwd=cwd,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.DEVNULL if capture else None,
        check=False, timeout=timeout,
    )


def register():
    config = configparser.ConfigParser(interpolation=None)
    path = home() / ".config/mimeapps.list"
    if path.exists():
        config.read(path)
    if not config.has_section("Default Applications"):
        config.add_section("Default Applications")
    for scheme in ("http", "https", *sorted(CALLBACK_SCHEMES)):
        config["Default Applications"][f"x-scheme-handler/{scheme}"] = (
            "capsule-callback.desktop;" if scheme in CALLBACK_SCHEMES
            else "capsule-browser.desktop;"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as stream:
        # xdg-utils matches key=value literally, unlike GLib's tolerant parser.
        config.write(stream, space_around_delimiters=False)


def component_manifest(wine_root):
    """Read dependency names and trusted hashes from installed Wine modules.

    Wine additionally checks each component's exact expected hash when using
    this cache. No Wine source code or component binaries are vendored here.
    """
    result = {}
    for module in wine_root.glob("lib*/wine/*-windows/appwiz.cpl"):
        data = module.read_bytes()
        names = set(re.findall(r"wine-(?:mono|gecko)-[0-9.]+-(?:x86|x86_64)\.msi",
                               data.decode("utf-16le", errors="ignore")))
        hashes = {value.decode("ascii") for value in re.findall(
            rb"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])", data)}
        if names and not hashes:
            raise ValueError("Wine component metadata has no integrity hashes.")
        for name in names:
            result.setdefault(name, set()).update(hashes)
    if not result:
        raise ValueError("Cannot find the installed Wine component metadata.")
    return result


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare_components(wine_root=None):
    if wine_root is None:
        loader = shutil.which("wine")
        if not loader:
            raise ValueError("Wine loader not found.")
        wine_root = Path(loader).resolve().parent.parent
    cache = Path(os.environ.get("XDG_CACHE_HOME", str(home() / ".cache"))) / "wine"
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, hashes in sorted(component_manifest(wine_root).items()):
        destination = cache / name
        if destination.is_file() and file_hash(destination) in hashes:
            continue
        match = re.fullmatch(r"(wine-(?:mono|gecko))-([0-9.]+)-(x86|x86_64)\.msi", name)
        if not match:
            raise ValueError("Unexpected Wine component filename.")
        url = f"https://dl.winehq.org/wine/{match[1]}/{match[2]}/{name}"
        print(f"Preparing upstream Wine component: {name}", flush=True)
        descriptor, temporary = tempfile.mkstemp(prefix=name + ".", suffix=".part", dir=cache)
        temporary = Path(temporary)
        try:
            digest = hashlib.sha256()
            size = 0
            with os.fdopen(descriptor, "wb") as output, urllib.request.urlopen(url, timeout=60) as response:
                if not response.geturl().startswith("https://"):
                    raise ValueError("Wine component download did not retain HTTPS.")
                while block := response.read(1024 * 1024):
                    size += len(block)
                    if size > 512 * 1024 * 1024:
                        raise ValueError("Unexpectedly large Wine component.")
                    digest.update(block)
                    output.write(block)
            if digest.hexdigest() not in hashes:
                raise ValueError("Wine component integrity check failed.")
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)


def prefix_ready():
    marker = prefix() / ".cad-capsule-initialized"
    # The running Wine server may not have flushed registry hives to disk yet.
    return marker.is_file() and marker.read_text() == "1\n"


def prepare_shell_folders():
    """Create updater-required known folders through Windows, without relocating them.

    Wine may omit Quick Launch, User Pinned, and ImplicitAppShortcuts. The
    Autodesk updater's later shortcut refresh then fails with 0x80070003.
    The original helper uses KF_FLAG_CREATE and verifies ordinary lookups;
    it runs for existing prefixes too, before any installer or app launch.
    """
    if not SHELL_FOLDERS.is_file() or wine(SHELL_FOLDERS, capture=True, timeout=60).returncode:
        raise ValueError("Cannot prepare Windows shortcut folders. Rebuild the image and inspect the private prefix.")


def initialize():
    prepare_components()
    prefix().mkdir(parents=True, exist_ok=True)
    if not prefix_ready():
        option = "--update" if (prefix() / "system.reg").exists() else "--init"
        if wine("wineboot", option, timeout=300).returncode:
            raise ValueError("Wine initialization failed; the prefix was retained.")
    for arguments in (
        ("reg", "add", r"HKCU\Software\Wine", "/v", "Version", "/d", "win10", "/f"),
        ("reg", "add", r"HKCU\Software\Wine\WineBrowser", "/v", "Browsers",
         "/d", "/usr/local/bin/capsule-browser", "/f"),
    ):
        if wine(*arguments, capture=True).returncode:
            raise ValueError("Wine browser configuration failed.")
    prepare_shell_folders()
    register()
    marker = prefix() / ".cad-capsule-initialized"
    temporary = marker.with_suffix(".tmp")
    temporary.write_text("1\n")
    temporary.replace(marker)


def validate_url(value, schemes):
    if not value or len(value) > 32768 or any(ord(c) < 32 for c in value):
        raise ValueError("Rejected malformed URL.")
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in schemes:
        raise ValueError("Rejected unsupported URL scheme.")
    if parsed.scheme.lower() in {"http", "https"} and not parsed.hostname:
        raise ValueError("Rejected URL without a hostname.")
    return value  # Never decode or reconstruct an OAuth callback.


def callback_registration(scheme):
    if scheme not in CALLBACK_SCHEMES:
        raise ValueError("Unsupported callback protocol.")
    # Prefer the vendor's per-user registration, matching Windows precedence.
    for base in (r"HKCU\Software\Classes", "HKCR"):
        key = rf"{base}\{scheme}\shell\open\command"
        if wine("reg", "query", key, "/ve", capture=True).returncode == 0:
            return rf"{base}\{scheme}"
    return None


def callback_registered(scheme="adskidmgr"):
    return callback_registration(scheme) is not None


def registered_callback_launch(source, value):
    result = wine("reg", "query", source + r"\shell\open\command", "/ve", capture=True)
    if result.returncode:
        raise ValueError("Cannot read the vendor callback command.")
    data = result.stdout.decode("utf-8", errors="strict")
    entry = re.search(r"\bREG_SZ\s+([^\r\n]+)", data)
    command = re.fullmatch(r'"([^"\r\n]+\.exe)"\s+"%1"\s*', entry[1]) if entry else None
    if command is None:
        raise ValueError("Unsupported vendor callback command format; no arguments were guessed.")
    # Recognize only the vendor's exact executable + one URL argument format.
    # ShellExecute's URL path fails for long callbacks in the tested Wine build.
    # /unix launches the registered executable with the URL as a parameter instead.
    mapped = subprocess.run(["winepath", "-u", command[1]], capture_output=True, text=True, check=True)
    path = Path(mapped.stdout.strip()).resolve(strict=True)
    if not path.is_relative_to(prefix().resolve()) or not path.is_file() or path.suffix.lower() != ".exe":
        raise ValueError("Registered callback executable is outside this Wine prefix.")
    if wine("start", "/unix", str(path), value, capture=True).returncode:
        raise ValueError("The registered callback executable could not be launched.")


def callback(value):
    value = validate_url(value, CALLBACK_SCHEMES)
    if not (prefix() / "system.reg").is_file():
        raise ValueError("No Autodesk callback registration in this Wine prefix. Finish installation first.")
    scheme = urlsplit(value).scheme.lower()
    source = callback_registration(scheme)
    if source is None:
        raise ValueError("No Autodesk callback registration in this Wine prefix. Finish installation first.")
    if source.startswith("HKCU\\"):
        # Wine 11.23 did not resolve a per-user-only protocol in an actual
        # ShellExecute test. Copy the vendor registration verbatim, including
        # its command and argument syntax, rather than inventing a launcher.
        if wine("reg", "copy", source, rf"HKCR\{scheme}", "/s", "/f", capture=True).returncode:
            raise ValueError("Cannot expose the vendor callback registration to Wine.")
    # ShellExecute uses the installed Windows protocol command and its arguments.
    # In particular, do not guess Identity Manager's command-line syntax.
    if wine("start", value, capture=True).returncode:
        registered_callback_launch(source, value)


def browser(value):
    value = validate_url(value, {"https", "http", "file"})
    parsed = urlsplit(value)
    if parsed.scheme.lower() == "file":
        path = Path(unquote(parsed.path)).resolve(strict=True)
        if parsed.netloc not in {"", "localhost"} or not path.is_relative_to(prefix().resolve()) or not path.is_file() or path.parts[-3:] != ("Autodesk Identity Manager", "html", "sign_in.html"):
            raise ValueError("Only the installed Autodesk sign-in page may be opened as a file.")
    config = home() / ".config/cad-capsule/browser.json"
    mode = json.loads(config.read_text()).get("mode", "internal") if config.exists() else "internal"
    if mode == "host-chrome":
        path = Path(os.environ["XDG_RUNTIME_DIR"]) / "host-browser.sock"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(5)
            client.connect(str(path))
            client.sendall(json.dumps({"url": value}).encode() + b"\n")
            if client.recv(16) != b"OK\n":
                raise ValueError("Host Chrome relay rejected the request.")
        return
    if mode != "internal":
        raise ValueError("Unsupported browser mode.")
    profile = home() / ".local/share/cad-capsule/browser"
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    # The private D-Bus and profile keep remoting within this container.
    os.execvp("firefox", ["firefox", "--profile", str(profile), "--new-window", value])


def checked_input(value, suffix):
    path = Path(value).resolve(strict=True)
    if not path.is_relative_to(Path("/installers")) or not path.is_file():
        raise ValueError("Input must be a regular file in the read-only /installers mount.")
    if not path.name.lower().endswith(suffix):
        raise ValueError("Unexpected input file type.")
    return path


def install(value, arguments):
    path = checked_input(value, ".exe")
    with path.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError("Installer does not have a Windows executable header.")
    initialize()
    if arguments[:1] == ["--"]:
        arguments = arguments[1:]
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    record = {
        "started_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "sha256": digest,
        "state": "bootstrap-running",
    }
    record_path = state_dir() / "installation.json"
    record_path.write_text(json.dumps(record, indent=2) + "\n")
    print("Running the Windows installer in the persistent Wine prefix.", flush=True)
    print("The session stays alive when the bootstrapper exits. Check the installer GUI and status.", flush=True)
    result = wine(path, *arguments, cwd=str(home()))
    record.update(state="bootstrap-exited", bootstrap_exit_code=result.returncode)
    record_path.write_text(json.dumps(record, indent=2) + "\n")
    print("Bootstrapper exited. This does not confirm that installation completed.")
    return result.returncode


def launcher_target(launcher):
    """Validate the vendor INI's app target, including split launcher deployments.

    The updated launcher can occupy its own production directory. Read its
    UTF-16/UTF-8 metadata without executing the command or guessing a version;
    require one quoted Fusion executable under the same production root.
    """
    try:
        if not launcher.resolve().is_relative_to(prefix().resolve()):
            return None
        raw = launcher.with_suffix(".exe.ini").read_bytes()
        if len(raw) > 65536:
            return None
        text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
        config = configparser.ConfigParser(interpolation=None)
        config.read_string(text)
        command = config.get("Launcher", "cmd")
        match = re.fullmatch(r'("{1,2})([cC]:\\[^"\r\n]+\\Fusion360\.exe)\1', command, re.IGNORECASE)
        if match is None:
            return None
        target = (prefix() / "drive_c" / match[2][3:].replace("\\", "/")).resolve()
        if (target.parent.parent != launcher.parent.parent.resolve()
                or not target.is_relative_to(prefix().resolve()) or not target.is_file()):
            return None
        return target
    except (OSError, UnicodeError, configparser.Error):
        return None


def launch_candidates():
    """Require a real vendor-configured target; ignore incomplete/cache-only EXEs."""
    candidates = []
    for path in prefix().glob("drive_c/users/*/AppData/Local/Autodesk/webdeploy/production/*/FusionLauncher.exe"):
        if path.is_file() and launcher_target(path) is not None:
            candidates.append(path)
    return sorted(candidates)


def shortcuts():
    result = []
    for path in prefix().glob("drive_c/users/*/**/*.lnk"):
        if path.stem.casefold() in {"autodesk fusion", "autodesk fusion 360", "fusion 360", "fusion"}:
            result.append(path)
    return sorted(result, key=lambda path: path.stat().st_mtime, reverse=True)


def configure_fusion_cpp_runtime():
    """Prefer the installed app's C++ runtime only for Fusion, preserving user overrides."""
    libraries = prefix().glob("drive_c/users/*/AppData/Local/Autodesk/webdeploy/production/*/msvcp140.dll")
    if not any(path.is_file() and (path.parent / "Fusion360.exe").is_file() for path in libraries):
        return
    key = r"HKCU\Software\Wine\AppDefaults\Fusion360.exe\DllOverrides"
    if wine("reg", "query", key, "/v", "msvcp140", capture=True).returncode == 0:
        return
    # Wine 11.23's builtin raises a stub exception for std::get_new_handler.
    # Use the runtime already supplied by Autodesk; do not copy or patch DLLs.
    # A per-executable setting leaves Identity Manager's load order unchanged.
    if wine("reg", "add", key, "/v", "msvcp140", "/t", "REG_SZ",
            "/d", "native,builtin", "/f", capture=True).returncode:
        raise ValueError("Cannot configure Fusion's installed C++ runtime.")


def configure_ui_scale(scale):
    """Set the private Wine desktop's native DPI, as winecfg does."""
    dpi = round(96 * scale)
    if wine("reg", "add", r"HKCU\Control Panel\Desktop", "/v", "LogPixels",
            "/t", "REG_DWORD", "/d", str(dpi), "/f", capture=True).returncode:
        raise ValueError("Cannot configure the private Wine desktop DPI.")
    print(f"Wine desktop UI scale: {scale:.0%} ({dpi} DPI). Restart existing Wine applications to apply.", flush=True)


def configure_new_design_bridge(launcher, enabled):
    users = prefix() / "drive_c/users"
    if launcher.is_relative_to(users):
        username = launcher.relative_to(users).parts[0]
    else:
        names = {p.relative_to(users).parts[0] for p in users.glob(
            "*/AppData/Local/Autodesk/webdeploy/production/*/Fusion360.exe")}
        if len(names) != 1:
            raise ValueError("Cannot select a unique Fusion profile for the new-design add-in.")
        username = names.pop()
    folder = users / username / "AppData/Roaming/Autodesk/Autodesk Fusion 360/API/AddIns/CadCapsuleNewDesign"
    if not folder.resolve().is_relative_to(prefix().resolve()):
        raise ValueError("New-design add-in folder must remain inside the private prefix.")
    manifest = folder / "CadCapsuleNewDesign.manifest"
    source = folder / "CadCapsuleNewDesign.py"
    if folder.exists():
        if manifest.is_symlink() or source.is_symlink() or not manifest.is_file():
            raise ValueError("Refusing to replace an unrecognized new-design add-in.")
        data = json.loads(manifest.read_text())
        if data.get("id") != NEW_DESIGN_ID:
            raise ValueError("Refusing to replace an unrelated new-design add-in.")
    elif not enabled:
        return
    else:
        folder.mkdir(parents=True, mode=0o700)
        data = {"autodeskProduct": "Fusion360", "type": "addin", "id": NEW_DESIGN_ID,
                "author": "Cad Capsule", "supportedOS": "windows"}
    if enabled:
        source.write_bytes(NEW_DESIGN_TEMPLATE.read_bytes())
        data.update({"version": "0.4", "description": {"": "Choose a design type without the stuck native selector."}})
    data["runOnStartup"] = enabled
    manifest.write_text(json.dumps(data, indent=2) + "\n")
    print("New-design compatibility add-in " + ("enabled" if enabled else "disabled") +
          "; restart Fusion to apply.", flush=True)


def configure_window_health(mode):
    marker = state_dir() / 'suppress-fusion-ping'
    if mode == 'suppress':
        marker.touch(mode=0o600)
        print('Fusion desktop health warnings suppressed for this prefix. Real Fusion hangs will also lack the desktop Wait / Force Quit popup.')
    else:
        marker.unlink(missing_ok=True)
        print('Native desktop health warnings restored for Fusion.')


def launch(override=None, webview_software=False, ui_scale=None, webview_wine=False, new_design_bridge=None):
    if webview_software and webview_wine:
        raise ValueError("Choose one embedded browser rendering mode.")
    if ui_scale is not None and not 0.5 <= ui_scale <= 4.0:
        raise ValueError("UI scale must be between 0.5 and 4.0.")
    if override:
        path = Path(override).resolve(strict=True)
        if not path.is_relative_to(prefix().resolve()) or path.suffix.lower() not in {".exe", ".lnk"}:
            raise ValueError("Launcher must be an EXE or shortcut inside the Wine prefix.")
    else:
        links = shortcuts()
        candidates = launch_candidates()
        if links:
            path = links[0]
        elif len(candidates) == 1:
            path = candidates[0]
        elif len(candidates) > 1:
            raise ValueError("Multiple installed versions found. Use status, then launch --launcher PATH.")
        else:
            raise ValueError("No installed launcher found. Complete the Windows installation first.")
    prepare_shell_folders()
    if new_design_bridge is not None:
        configure_new_design_bridge(path, new_design_bridge)
    configure_fusion_cpp_runtime()
    arguments = ("start", "/unix", str(path)) if path.suffix.lower() == ".lnk" else (str(path),)
    environment = {}
    if webview_software:
        # Qt's documented diagnostic controls affect embedded web/Quick content;
        # they do not change the application's CAD driver or Wine DLL overrides.
        environment = {"QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu",
                       "QT_QUICK_BACKEND": "software"}
        print("Diagnostic launch: Qt WebEngine and Qt Quick software rendering.", flush=True)
    elif webview_wine:
        # In the verified Wine setup, Chromium's Windows sandbox prevented
        # renderer startup. OpenGL avoids unsupported WineD3D shared textures.
        # Keep this explicit and process-local: the rootless container remains
        # isolated, but the embedded browser loses its Windows sandbox layer.
        environment = {"QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu",
                       "QTWEBENGINE_DISABLE_SANDBOX": "1",
                       "QSG_RHI_BACKEND": "opengl", "QT_OPENGL": "desktop",
                       "QT_QUICK_BACKEND": ""}
        print("Wine webview compatibility: Qt OpenGL; embedded Windows browser sandbox disabled.", flush=True)
    if ui_scale is not None:
        configure_ui_scale(ui_scale)
        # Fusion resets QT_SCALE_FACTOR during startup. Let its automatic
        # scaling read native Windows DPI; avoid multiplying it a second time.
        environment["QT_SCALE_FACTOR"] = ""
    return wine(*arguments, cwd=str(path.parent), extra_env=environment or None).returncode


def install_dxvk(value):
    path = checked_input(value, ".tar.gz")
    if not (prefix() / "system.reg").exists():
        raise ValueError("Initialize Wine with the installer before adding DXVK.")
    payloads = {}
    with tarfile.open(path, "r:gz") as archive:
        for member in archive.getmembers():
            pieces = Path(member.name).parts
            if len(pieces) != 3 or pieces[1] not in {"x32", "x64"} or pieces[2] not in {"d3d11.dll", "dxgi.dll"}:
                continue
            key = (pieces[1], pieces[2])
            if key in payloads or not member.isfile() or member.size > 64 * 1024 * 1024:
                raise ValueError("Unexpected DXVK archive layout.")
            with archive.extractfile(member) as source:
                data = source.read()
            if not data.startswith(b"MZ"):
                raise ValueError("DXVK DLL has no Windows executable header.")
            payloads[key] = data
    if len(payloads) != 4:
        raise ValueError("Expected x32 and x64 d3d11.dll and dxgi.dll in an upstream DXVK archive.")
    for (architecture, name), data in payloads.items():
        destination = prefix() / "drive_c/windows" / ("system32" if architecture == "x64" else "syswow64") / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_symlink():
            destination.unlink()  # Do not follow a Wine builtin DLL symlink.
        destination.write_bytes(data)
    for name in ("d3d11", "dxgi"):
        # Limit this CAD graphics choice to Fusion. Identity Manager and other
        # Windows applications retain their previous library selection.
        key = r"HKCU\Software\Wine\AppDefaults\Fusion360.exe\DllOverrides"
        if wine("reg", "add", key, "/v", name,
                "/d", "native,builtin", "/f", capture=True).returncode:
            raise ValueError("Could not configure DXVK overrides.")
    (state_dir() / "dxvk.json").write_text(json.dumps({"sha256": hashlib.sha256(path.read_bytes()).hexdigest()}) + "\n")
    print("DXVK D3D11 DLLs installed; overrides scoped to Fusion360.exe. Verify GPU rendering separately.")


def status():
    record = state_dir() / "installation.json"
    result = {
        "prefix_initialized": prefix_ready(),
        "bootstrap": json.loads(record.read_text()) if record.exists() else None,
        "launchers": list(map(str, launch_candidates())),
        "shortcuts": list(map(str, shortcuts())),
        "streamer_logs": list(map(str, prefix().glob("drive_c/users/*/AppData/Local/Autodesk/autodesk.webdeploy.streamer.log"))),
        "callback_registered": callback_registered() if (prefix() / "system.reg").exists() else False,
        "browser_mode": json.loads((home() / ".config/cad-capsule/browser.json").read_text()).get("mode", "internal") if (home() / ".config/cad-capsule/browser.json").exists() else "internal",
        "installation_verified": False,
        "note": "Bootstrap exit and file presence are not installation or login verification.",
    }
    print(json.dumps(result, indent=2))


def main(arguments=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("register", "status"):
        sub.add_parser(name)
    sub.add_parser("window-health").add_argument("mode", choices=("suppress", "restore"))
    for name in ("browser", "callback", "dxvk"):
        sub.add_parser(name).add_argument("value")
    install_parser = sub.add_parser("install")
    install_parser.add_argument("installer")
    install_parser.add_argument("arguments", nargs=argparse.REMAINDER)
    launch_parser = sub.add_parser("launch")
    launch_parser.add_argument("--launcher")
    webview = launch_parser.add_mutually_exclusive_group()
    webview.add_argument("--webview-software", action="store_true",
                         help="Use Qt WebEngine/Quick software rendering for this launch only.")
    webview.add_argument("--webview-wine", action="store_true",
                         help="Use Qt OpenGL and disable the embedded Windows browser sandbox for this launch.")
    launch_parser.add_argument("--ui-scale", type=float, help="Set private Wine desktop DPI, e.g. 3 for 300%%; persists across launches.")
    design = launch_parser.add_mutually_exclusive_group()
    design.add_argument("--new-design-bridge", dest="new_design_bridge", action="store_const", const=True, default=None,
                        help="Enable the persistent replacement design-type chooser.")
    design.add_argument("--native-new-design", dest="new_design_bridge", action="store_const", const=False,
                        help="Disable the new-design add-in on the next Fusion startup.")
    args = parser.parse_args(arguments)
    try:
        if args.command == "window-health":
            configure_window_health(args.mode)
        elif args.command == "register":
            register()
        elif args.command == "status":
            status()
        elif args.command == "install":
            return install(args.installer, args.arguments)
        elif args.command == "launch":
            return launch(args.launcher, webview_software=args.webview_software,
                          ui_scale=args.ui_scale, webview_wine=args.webview_wine,
                          new_design_bridge=args.new_design_bridge)
        elif args.command == "dxvk":
            install_dxvk(args.value)
        elif args.command == "callback":
            callback(args.value)
        elif args.command == "browser":
            browser(args.value)
        return 0
    except (OSError, ValueError, tarfile.TarError, subprocess.TimeoutExpired):
        # An exception's representation can contain an OAuth URL or a secret.
        print("Operation failed; check installation status, input paths, and the command documentation. Callback URLs are not logged.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    command = {"capsule-browser": "browser", "capsule-callback": "callback"}.get(Path(sys.argv[0]).name)
    sys.exit(main(([command] + sys.argv[1:]) if command else None))
