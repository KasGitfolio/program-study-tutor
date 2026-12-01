# Third-party notices

Program Study Tutor is released under the MIT License (see `LICENSE`). It does not include or redistribute any
third-party code or binaries in this repository: the packages below are downloaded by `pip` when you install the
app, and each package ships its own licence files. This page lists them for transparency and records the
attributions some of them ask for.

## Python packages installed by `requirements.txt`

| Package | Licence | Used for |
|---|---|---|
| [anthropic](https://github.com/anthropics/anthropic-sdk-python) | Apache-2.0 | Claude API client (AI features) |
| [fastapi](https://github.com/fastapi/fastapi) | MIT | Web server framework |
| [starlette](https://github.com/Kludex/starlette) | BSD-3-Clause | Used by FastAPI |
| [uvicorn](https://github.com/Kludex/uvicorn) | BSD-3-Clause | Runs the web server |
| [python-multipart](https://github.com/Kludex/python-multipart) | Apache-2.0 | PDF uploads |
| [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) | Apache-2.0 or BSD-3-Clause | PDF engine (Python wrapper around PDFium) |
| [Pillow](https://github.com/python-pillow/Pillow) | MIT-CMU | Image conversion (figures, previews) |
| [pytesseract](https://github.com/madmaze/pytesseract) | Apache-2.0 | Optional OCR (calls an installed Tesseract) |
| [keyring](https://github.com/jaraco/keyring) | MIT | Stores the API key in Windows Credential Manager |
| pydantic, pydantic-core, annotated-types, annotated-doc, typing-inspection | MIT | Data validation (FastAPI) |
| anyio, h11, sniffio, jiter, docstring-parser, truststore | MIT (sniffio: MIT or Apache-2.0) | Networking and API client internals |
| httpx2, httpcore2, idna, click, pywin32-ctypes | BSD-3-Clause | Networking, command line, Windows credential access |
| jaraco.classes, jaraco.context, jaraco.functools, more-itertools | MIT | Used by keyring |
| opentelemetry-api | Apache-2.0 | Used by the Anthropic client |
| packaging | Apache-2.0 or BSD-2-Clause | Used by pytesseract |
| typing-extensions | PSF-2.0 | Python typing support |

Small platform-specific helpers may also be installed (for example `colorama` on Windows, BSD-3-Clause).

Development-only tools in `requirements-dev.txt` (not needed to run the app): pytest (MIT), httpx (BSD-3-Clause)
and ReportLab (BSD; used only to generate synthetic test PDFs).

## PDFium (inside the pypdfium2 package)

pypdfium2 includes a compiled copy of [PDFium](https://pdfium.googlesource.com/pdfium/), which is available under a
BSD-style licence (its LICENSE file also contains the Apache License 2.0). PDFium itself contains third-party
components under their own permissive licences, including FreeType, ICU (Unicode License V3), libjpeg-turbo,
OpenJPEG, libpng, libtiff, zlib, Little CMS, HarfBuzz, Abseil and others. Their full licence texts are included in
the installed package under `pypdfium2-*.dist-info/licenses/`.

Attributions requested by those licences:

- Portions of this software are copyright © The FreeType Project (https://freetype.org). All rights reserved.
- This software is based in part on the work of the Independent JPEG Group.

Pillow's binary wheels also bundle image libraries (including FreeType, libjpeg-turbo, libpng, zlib and others);
their licences are included in Pillow's `LICENSE` file inside the installed package.

## Tesseract OCR (optional, installed separately)

Optional OCR uses [Tesseract](https://github.com/tesseract-ocr/tesseract) (Apache-2.0) and its language data
(Apache-2.0), which you install yourself. Tesseract is not bundled with or distributed by this project.

## Icons

The interface icons are simple inline SVG line drawings. Some shapes follow common open icon designs such as
[Lucide](https://lucide.dev) (ISC License):

> ISC License — Copyright (c) for portions of Lucide are held by Cole Bemis 2013-2022 as part of Feather (MIT).
> All other copyright (c) for Lucide are held by Lucide Contributors 2022. Permission to use, copy, modify, and/or
> distribute this software for any purpose with or without fee is hereby granted, provided that the above copyright
> notice and this permission notice appear in all copies. THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS
> ALL WARRANTIES WITH REGARD TO THIS SOFTWARE.

## History

Before version 0.1.0 the app used PyMuPDF (AGPL-3.0) to read PDFs. It was replaced by PDFium so that the project
can be released under the MIT License; no PyMuPDF code is included or required.
