# SPDX-License-Identifier: MIT
"""Refresh the private Podman GPU specification before creating a container."""
import fcntl
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib

DRIVER_VERSION = Path("/sys/module/nvidia/version")
DRM_LINKS = Path("/dev/dri/by-path")


def _device_current(node):
    """Check the host character device, including zero minors omitted by nvidia-ctk."""
    path = Path(node["path"])
    source = Path(node.get("hostPath") or path)
    if not path.is_absolute() or not source.is_absolute():
        return False
    info = source.stat()
    if not stat.S_ISCHR(info.st_mode):
        return False
    if "major" in node:
        return (node["major"], node.get("minor", 0)) == (os.major(info.st_rdev), os.minor(info.st_rdev))
    return "minor" not in node or node["minor"] == os.minor(info.st_rdev)


def _drm_links_current(edit):
    """Detect a card number reused by another GPU when host PCI links are available."""
    for hook in edit.get("hooks", []):
        args = hook.get("args", [])
        if "create-symlinks" not in args:
            continue
        for arg in args:
            target, _, link = arg.partition("::")
            if not re.fullmatch(r"\.\./(?:card|renderD)\d+", target):
                continue
            name = Path(link)
            if name.parent == Path("/dev/dri/by-path"):
                host = DRM_LINKS / name.name
                if host.is_symlink() and not host.samefile(DRM_LINKS / target):
                    return False
    return True


def _current(path, driver):
    """Validate both shared and per-GPU entries before reuse or publication."""
    import yaml  # Only the private toolkit installation needs PyYAML.

    if not path.exists():
        return False
    try:
        spec = yaml.safe_load(path.read_bytes())
        if spec["kind"] != "nvidia.com/gpu" or not any(
            device["name"] == "all" for device in spec["devices"]
        ):
            return False
        edits = [spec["containerEdits"], *(d["containerEdits"] for d in spec["devices"])]
        sources = [Path(m["hostPath"]) for edit in edits for m in edit.get("mounts", [])]
        return (any(p.name == f"libEGL_nvidia.so.{driver}" for p in sources)
                and all(p.is_absolute() and p.exists() for p in sources)
                and all(_device_current(node) for edit in edits for node in edit.get("deviceNodes", []))
                and all(_drm_links_current(edit) for edit in edits))
    except (yaml.YAMLError, KeyError, TypeError, AttributeError, ValueError, OSError):
        return False


def _refresh(tooling, active):
    """Stage outside the scanned directory and publish only a verified replacement."""
    driver = DRIVER_VERSION.read_text().strip()
    if not driver or active.is_symlink() or (active.exists() and not active.is_file()):
        raise ValueError("Expected a loaded driver and a regular private CDI file.")
    if _current(active, driver):
        return
    toolkit = shutil.which("nvidia-ctk")
    hook = shutil.which("nvidia-cdi-hook")
    if not toolkit or not hook:
        raise ValueError("Check nvidia-ctk and nvidia-cdi-hook on PATH.")
    with tempfile.TemporaryDirectory(dir=tooling, prefix=".gpu-") as tmp:
        candidate = Path(tmp) / active.name
        subprocess.run([toolkit, "--quiet", "cdi", "generate", "--nvidia-cdi-hook-path",
                        hook, "--output", candidate], check=True, capture_output=True, timeout=30)
        if candidate.is_symlink() or not candidate.is_file() or not _current(candidate, driver):
            raise ValueError("Generated NVIDIA mounts or devices do not match the host.")
        devices = subprocess.run([toolkit, "--quiet", "cdi", "list", "--spec-dir", tmp],
                                 check=True, capture_output=True, timeout=10)
        if b"nvidia.com/gpu=all" not in devices.stdout.splitlines():
            raise ValueError("The toolkit could not resolve nvidia.com/gpu=all.")
        candidate.chmod(0o600)
        if active.exists():
            backup = Path(tmp) / "previous"
            backup.write_bytes(active.read_bytes())
            backup.chmod(0o600)
            backup.replace(tooling / "nvidia-cdi.previous")
        candidate.replace(active)
    print(f"Cad Capsule refreshed private GPU paths for NVIDIA {driver}.", file=sys.stderr)


def refresh_private_cdi(root):
    """Leave system CDI alone. On failure let Podman try the existing configuration."""
    tooling = root / "tooling"
    config = tooling / "containers.conf"
    directory = tooling / "cdi"
    try:
        if not config.is_file() or not directory.is_dir():
            return
        if (os.environ.get("CONTAINERS_CONF") != str(config)
                and shutil.which("podman") != str(tooling / "bin/podman")):
            return
        if any(p.is_symlink() for p in (tooling, config, directory)):
            raise ValueError("Refusing a linked private GPU configuration.")
        with config.open("rb") as stream:
            engine = tomllib.load(stream).get("engine")
            if not isinstance(engine, dict) or engine.get("cdi_spec_dirs") != [str(directory)]:
                return
            # Concurrent launches must check again after the first refresh so
            # the second does not replace the backup with the new file.
            fcntl.flock(stream, fcntl.LOCK_EX)
            _refresh(tooling, directory / "nvidia.yaml")
    except ImportError:
        print("Private GPU refresh requires PyYAML (python3-yaml on Ubuntu).", file=sys.stderr)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        # YAML, toolkit output and paths can contain private host information.
        reason = str(error) if type(error) is ValueError else type(error).__name__
        print(f"Private GPU refresh failed ({reason}). Trying the existing CDI setup.", file=sys.stderr)
