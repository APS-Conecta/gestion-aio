# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Builds the APS Conecta theme in <folder> as the thin Nextcloud image ships it: the theme folder (aps/theme/apsconecta)
with the brand folder (the brand token file, its fonts and the favicon), its art rendered in the tokens' colours, the
suite's name, address and motto in defaults.php, which Nextcloud's legacy screens (maintenance, update and error) read
as they skip the theming app, and the text overrides. Each stylesheet imports the others with the Suite release's
version, since Nextcloud's web server tells a browser to keep a stylesheet for six months. The files that hold the
establishment's name, core/css/site.css and the lost-password help page, are the Suite app's theme step's to write
(aps/suite/lib/Steps/0012-theme.php).

The text overrides (aps/theme/texts.json) are Spanish translations, Nextcloud's and its apps', that name the suite
«Nextcloud», saying «APS Conecta Gestión» instead («Nextcloud Talk» is «Talk», and Euro-Office's «Nextcloud Office» is
«Office»), in «tú»; one that names Nextcloud's company, editions, versions or community keeps upstream's. They also give
Spanish to a text of «Nuevo» in Archivos and of the page «Oficina» that Nextcloud leaves in English, and replace a Spanish
text of Nextcloud's own that reads wrong (two on the page «Oficina»). Nextcloud's server adds a theme's translations to
its own on every screen and email it renders, and its browser gets them as aps/images/nextcloud/browser-texts.php builds
them.

Usage: theme.py <suite version> <folder>
"""

import json
import re
import shutil
import sys
from pathlib import Path

APS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APS / "provisionador"))
import brand

IMPORT = re.compile(r'(@import url\("[^"?]+)(?="\);)')


def php(text):
    """`text` as a PHP single-quoted string's content."""
    return text.replace("\\", "\\\\").replace("'", "\\'")


def rewrite(path, change):
    path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8")


def legacy_screens(text):
    """The legacy screens' defaults.php with the suite's name, its address and the motto written in."""
    for name, value in {
        "{suite}": brand.SUITE,
        "{site}": brand.SITE,
        "{motto}": brand.MOTTO,
    }.items():
        text = text.replace(name, php(value))
    return text


def build(version, folder):
    shutil.copytree(APS / "theme" / brand.THEME, folder)
    shutil.copytree(brand.FOLDER, folder / "brand")
    for art in folder.rglob("*.svg"):
        rewrite(art, brand.render)
    for sheet in folder.rglob("*.css"):
        rewrite(sheet, lambda text: IMPORT.sub(rf"\1?v={version}", text))
    rewrite(folder / "defaults.php", legacy_screens)
    texts = json.loads((APS / "theme/texts.json").read_text(encoding="utf-8"))
    for app, overrides in texts.items():
        spanish = folder / app / "l10n/es.json"
        spanish.parent.mkdir(parents=True)
        spanish.write_text(
            json.dumps({"translations": overrides}, ensure_ascii=False),
            encoding="utf-8",
        )


if __name__ == "__main__":
    build(sys.argv[1], Path(sys.argv[2]))
