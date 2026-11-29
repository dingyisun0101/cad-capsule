#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""A private Unix socket that opens browser requests on the Linux host."""
import argparse
import datetime
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
from urllib.parse import unquote, urlsplit

MAX_REQUEST = 65536
CALLBACK_SCHEMES = {"adskidmgr", "adsk.idmgr"}


def validate_url(value, schemes):
    if not isinstance(value, str) or not value or len(value) > 32768 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Malformed browser request.")
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in schemes:
        raise ValueError("Unsupported browser request.")
    if parsed.scheme.lower() in {"http", "https"} and (not parsed.hostname or parsed.username or parsed.password):
        raise ValueError("Malformed web address.")
    return value


def host_url(value, shared_home):
    validate_url(value, {"http", "https", "file"})
    parsed = urlsplit(value)
    if parsed.scheme.lower() != "file":
        return value
    # Wine may pass Identity Manager's local sign-in page to its browser. Map
    # only that installed page, never arbitrary files on the host or in Wine.
    if parsed.netloc not in {"", "localhost"}:
        raise ValueError("Remote file requests are unsupported.")
    relative = Path(unquote(parsed.path)).relative_to("/home/capsule")
    base = Path(shared_home).resolve()
    target = (base / relative).resolve(strict=True)
    if not target.is_relative_to(base) or not target.is_file() or target.parts[-3:] != ("Autodesk Identity Manager", "html", "sign_in.html"):
        raise ValueError("File is not the installed Autodesk sign-in page.")
    deployment = base / ".local/share/cad-capsule/wineprefix/drive_c/users"
    if not target.is_relative_to(deployment):
        raise ValueError("File is outside the installed Wine prefix.")
    # Preserve the original query and fragment without decoding authentication
    # parameters. Only the private filesystem path changes between namespaces.
    separators = [pos for token in ("?", "#") if (pos := value.find(token)) >= 0]
    suffix = value[min(separators):] if separators else ""
    return target.as_uri() + suffix


def exchange(path, request):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(5)
        client.connect(str(path))
        client.sendall(json.dumps(request).encode() + b"\n")
        return client.recv(16) == b"OK\n"


def serve(path, shared_home, chrome):
    """Accept URL requests from this user only; never run a supplied command."""
    path = Path(path)
    os.umask(0o077)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(path))
        inode = path.stat().st_ino
        server.listen(8)
        server.settimeout(0.5)
        try:
            while True:
                try:
                    if path.stat().st_ino != inode:
                        break
                except FileNotFoundError:
                    break
                try:
                    client, _ = server.accept()
                except socket.timeout:
                    continue
                with client:
                    client.settimeout(5)
                    try:
                        _, uid, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                        if uid != os.getuid():
                            raise ValueError("Different user.")
                        data = bytearray()
                        while b"\n" not in data:
                            block = client.recv(4096)
                            if not block or len(data) + len(block) > MAX_REQUEST:
                                raise ValueError("Incomplete or oversized browser request.")
                            data.extend(block)
                        request = json.loads(data.decode())
                        if request == {"ping": True}:
                            client.sendall(b"OK\n")
                            continue
                        if not isinstance(request, dict) or set(request) != {"url"}:
                            raise ValueError("Unknown request.")
                        value = host_url(request["url"], shared_home)
                        subprocess.Popen([chrome, "--new-tab", value], stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         start_new_session=True)
                        parsed = urlsplit(value)
                        # Diagnostics retain no URL, path, query, or callback data.
                        status = {"dispatched_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                                  "scheme": parsed.scheme, "hostname": parsed.hostname}
                        (path.parent / "host-browser-status.json").write_text(json.dumps(status) + "\n")
                        client.sendall(b"OK\n")
                    except (OSError, ValueError, UnicodeError, TypeError):
                        try:
                            client.sendall(b"ERROR\n")
                        except OSError:
                            pass
        finally:
            if path.exists() and path.stat().st_ino == inode:
                path.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True)
    parser.add_argument("--shared-home", required=True)
    parser.add_argument("--chrome", required=True)
    args = parser.parse_args()
    serve(args.socket, args.shared_home, args.chrome)
