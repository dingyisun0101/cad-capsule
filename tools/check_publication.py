#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Reject unexpected tracked files and obvious private/binary publication."""
from pathlib import Path
import re
import subprocess
import sys

ALLOWED = frozenset({
    "LICENSE", "README.md", "CONTRIBUTING.md", "docs/LEGAL.md",
    "docs/TROUBLESHOOTING.md", "docs/VALIDATION.md", "Containerfile", "capsule",
    ".gitignore", ".containerignore", ".dockerignore", ".github/workflows/check.yml",
    "container/session.sh", "container/runtime.py", "container/capsule-browser.desktop",
    "container/capsule-callback.desktop", "tools/check_publication.py",
    "tests/test_runtime.py", "tests/test_launcher.py", "tests/test_publication.py",
    "host/browser_bridge.py", "tests/test_browser_bridge.py",
    "host/nvidia_cdi.py", "tests/test_nvidia_cdi.py",
    "container/new_design_bridge.py", "tests/test_new_design_bridge.py",
    "container/window_health.py", "tests/test_window_health.py",
    "container/window_overlays.py", "tests/test_window_overlays.py",
    "container/wine_cleanup.py", "tests/test_wine_cleanup.py",
    "container/startup.py", "tests/test_startup.py",
    "container/scripting.py", "tests/test_scripting.py", "docs/PYTHON.md",
    "container/materials.py", "container/shell_folders.c", "tests/test_materials.py", "docs/MATERIALS.md",
})
SECRETS = [
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"adskidmgr:/[^\s]*[?&]code=(?!\[|EXAMPLE|REDACTED)[A-Za-z0-9_-]{16,}"),
]


def check_content(name, data):
    if name not in ALLOWED:
        return "path is outside the reviewed publication allowlist"
    if len(data) > 256 * 1024 or b"\0" in data:
        return "binary or unexpectedly large content"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "non-UTF-8 content"
    if any(pattern.search(text) for pattern in SECRETS):
        return "possible secret; matched content is deliberately omitted"
    return None


def main():
    root = Path(__file__).resolve().parents[1]
    entries = subprocess.check_output(["git", "ls-files", "--stage", "-z"], cwd=root).decode().split("\0")
    failures = []
    count = 0
    for entry in filter(None, entries):
        metadata, name = entry.split("\t", 1)
        mode, _sha, stage = metadata.split()
        count += 1
        if mode not in {"100644", "100755"} or stage != "0":
            failures.append((name, "symlink, submodule, non-regular file, or unresolved index entry"))
            continue
        # Scan exactly what Git will commit, even if the working file differs.
        data = subprocess.check_output(["git", "show", f":{name}"], cwd=root)
        reason = check_content(name, data)
        if reason:
            failures.append((name, reason))
    if not count:
        failures.append(("index", "no staged/tracked source files; stage the project first"))
    for name, reason in failures:
        print(f"REJECT {name}: {reason}", file=sys.stderr)
    if failures:
        return 1
    print(f"Publication checks passed for {count} tracked source files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
