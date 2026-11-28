# Contributing

Keep contributions original or clearly identify third-party material, its source,
license, and required notices before adding it. Submit original contributions
under this repository's MIT license. Do not paste code from another installer
project without checking its license; publicly readable code is not necessarily
licensed for reuse.

Do not submit installers, Autodesk code/assets, Windows fonts, DLLs, Wine
prefixes, browser profiles, cookies, OAuth callbacks, license files, private logs,
or design files. Reproduce problems using text descriptions and carefully
redacted diagnostics. Do not add executable patches or authentication/license
bypasses. Read [the publication boundaries](docs/LEGAL.md).

Before a commit, run the unittest suite and the publication checker described in
README. New source paths need an intentional update to the checker's allowlist.
Describe exactly what was tested: a mocked process test, a container build, and
a real Fusion login are different evidence. Never present one as another.
