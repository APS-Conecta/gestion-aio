<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Third-party notices of the reader image

`extract.py` and `split.py` are ported from Buscador Documental's worker, APS-Conecta/buscador-documental@42ea1af,
AGPL-3.0-or-later. `legacy.py` and `inside.py` are ported from Findling's readers,
street1983nk/nextcloud-search@fdb6c1b, AGPL-3.0.

The image carries these programs, unmodified. Each one's full licence is in the image, at the path given.

| Program | What the reader uses it for | Licence | In the image |
|---|---|---|---|
| Tesseract 5, with its Spanish, English and orientation data | OCR | Apache-2.0 | `/usr/share/doc/tesseract-ocr*/copyright` |
| Leptonica | Tesseract's images | BSD-2-Clause | `/usr/share/doc/libleptonica6/copyright` |
| pypdfium2, with PDFium | PDF text and pages | BSD-3-Clause, Apache-2.0 and those of PDFium's parts | `site-packages/pypdfium2-*.dist-info/` |
| Pillow | Images | MIT-CMU | `site-packages/pillow-*.dist-info/` |
| openpyxl and et_xmlfile | XLSX | MIT | `site-packages/openpyxl-*.dist-info/`, `site-packages/et_xmlfile-*.dist-info/` |
| olefile | Old Office files' container | BSD-2-Clause | `site-packages/olefile-*.dist-info/` |
| xlrd | XLS | BSD-3-Clause | `site-packages/xlrd-*.dist-info/` |
| defusedxml | XML without entities | PSF-2.0 | `site-packages/defusedxml-*.dist-info/` |

`site-packages` is `/usr/local/lib/python3.13/site-packages`. The base is Debian's and Python's official image
`python:3.13-slim`; its packages' licences are in `/usr/share/doc`.
