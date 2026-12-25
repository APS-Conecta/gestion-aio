# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Notes gate: each line of a notes file in aps/novedades/ names its audience.

A pull request that changes what staff or administrators see adds one plain Spanish line, in a file of its own
(aps/novedades/<name>.txt), starting `Novedades: ` for staff or `Administración: ` for administrators. A line with no
such mark fails, and so does a file aps/release/novedades.sh, which collects the lines into the release's notes, would
miss or could not read: one in a subfolder, of another extension, or with other characters in its name.
"""

import argparse
import re
import sys
from pathlib import Path

FILE = re.compile(r"[A-Za-z0-9._-]+\.txt")
LINE = re.compile(r"(Novedades|Administración): \S")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    repo = Path(parser.parse_args().repo)
    found = []
    folder = repo / "aps/novedades"
    for file in sorted(path for path in folder.rglob("*") if path.is_file()):
        if not FILE.fullmatch(str(file.relative_to(folder))):
            found.append(
                f"{file.relative_to(repo)}: a notes file is aps/novedades/<name>.txt, <name> of A-Z a-z 0-9 . _ -"
            )
        for n, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
            if line.strip() and not LINE.match(line):
                found.append(
                    f"{file.relative_to(repo)}:{n}: a line starts `Novedades: ` (staff) or `Administración: ` "
                    "(administrators)"
                )
    if found:
        print("novedades:\n" + "\n".join(found))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
