# Licensing, provenance, and publication boundaries

Reviewed against the linked public upstream materials on November 28, 2026.
This document records the project's implementation and publication policy;
it is not a legal opinion or a guarantee of non-infringement.

## Original source

The repository's launcher, runtime wrappers, tests, container recipe, and
documentation were written for this project. They are provided under the
[MIT license](../LICENSE). No source files or patches from community Fusion
installers were copied or vendored. References to public command names,
documented installation locations, and standard URL-dispatch mechanisms do not
relicense the software those commands operate.

The project is a source-only integration layer. Its MIT license grants rights
only to this original material. It grants no rights to Autodesk software or
other separately licensed packages downloaded or installed by a user.

## Autodesk materials

The repository and CI contain no Autodesk executables, installer payloads, DLLs,
icons, screenshots, manuals, login data, product keys, or sample design files.
Users obtain their installer directly from Autodesk under their own entitlement.
Installation and downloaded application files remain in private local storage.
No initialized prefix, application image, snapshot, or installer is released.
Material and appearance definitions/textures obtained through Fusion's native
service also remain private. They are not bundled with the helper, copied into
the build context, or relicensed under MIT.

The wrappers invoke the ordinary installer and Windows protocol registration.
They do not patch/decompile Autodesk executables, disable entitlement checks,
intercept or forge authentication tokens, supply license keys, or automate
acceptance of Autodesk agreements. Normal browser authentication remains required.

Autodesk's [General Terms](https://www.autodesk.com/company/terms-of-use/en/general-terms)
include limitations on use and proprietary rights. Users must check the terms,
special terms, entitlement, and applicable law for their own installation.
Keeping proprietary files out of Git does not by itself establish that every
runtime use is contractually permitted. Autodesk lists Windows and macOS for
[Fusion platform support](https://www.autodesk.com/support/technical/article/caas/sfdcarticles/sfdcarticles/Is-there-any-way-to-install-Fusion-360-in-Linux.html);
this project does not imply Linux support or certification by Autodesk.

## Separately licensed dependencies

| Component | Treatment |
| --- | --- |
| Ubuntu and APT packages | Fetched from upstream repositories at local/CI build time; individual package licenses and notices apply. Installed copyright files remain under `/usr/share/doc/`. |
| Wine | Unmodified upstream packages; LGPL-2.1-or-later and component notices apply. See the [upstream license](https://github.com/wine-mirror/wine/blob/master/LICENSE). |
| Wine Mono and Gecko | Matching upstream MSIs downloaded from WineHQ into the user's private cache at runtime. Their separate bundled licenses and notices apply; these binaries are not stored in Git or published as project artifacts. |
| Mozilla Firefox | Unmodified upstream package; MPL-2.0 and other bundled licenses/notices apply. See [Mozilla licensing](https://www.mozilla.org/en-US/MPL/) and the browser's `about:license`. |
| Host Google Chrome | Optional invocation of the user's existing host installation. No Chrome package, profile, source, or branding assets are redistributed. Its own terms apply. |
| DXVK | Optional user-supplied unmodified release; the [upstream zlib license](https://github.com/doitsujin/dxvk/blob/master/LICENSE) applies. No DXVK code or binaries are vendored. |
| NVIDIA driver/toolkit | Installed/configured on the host separately; NVIDIA's applicable terms apply. Driver libraries exposed through CDI do not become MIT-licensed. |
| Autodesk and installer-supplied components | Supplied by the user/vendor at runtime; their own agreements apply. They are not project artifacts. |

Package installation during an image build does not make those packages MIT.
The source repository is public; **no prebuilt container images are published by
this project**. Before distributing an image or other binary bundle, review every
included component, preserve notices, and satisfy applicable source distribution,
source-offer, relinking, and other license obligations. A link to an upstream
homepage or a package manifest alone may not satisfy those obligations.

## Branding

The product name is Cad Capsule. Autodesk product names appear only as factual
references identifying intended compatibility. No Autodesk logos, product icons,
or imitated branding are used. See Autodesk's
[trademark guidelines](https://www.autodesk.com/company/legal-notices-trademarks/trademarks/guidelines-for-use).
Mozilla package names are factual references; the browser is not modified or
rebranded. [Mozilla trademark policy](https://www.mozilla.org/en-US/foundation/trademarks/policy/)
and [distribution policy](https://www.mozilla.org/en-US/foundation/trademarks/distribution-policy/)
remain applicable.

Autodesk and Fusion are trademarks of the Autodesk group of companies.
Cad Capsule is not affiliated with Autodesk.

## Publication checks

`.gitignore` excludes application state and binary inputs. Build contexts use
explicit allowlists. `tools/check_publication.py` rejects unknown tracked paths,
symlinks, non-text content, and common secret formats. CI repeats these checks.
These checks reduce accidental publication; they cannot determine the ownership
or licensing of arbitrary copied prose or source. Human review is still required
for contributions. Report provenance concerns through a repository issue without
attaching proprietary material or account information.
