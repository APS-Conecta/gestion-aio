# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The DEIS register: the public primary-care establishments, one of which is this install's centre.

The register is aps/deis/establecimientos-deis-<date>.csv; the date in its name is its provenance.
Beside it, establecimientos-prueba.csv holds APS Conecta's test establishments, in the same columns, under codes
outside DEIS's: they have names and the API takes their codes, as a release's acceptance runs send them, but the
search never lists them on a release; a test build's search lists them, for the dev sandbox to pick (#214).
Beside it again, establecimientos-corte.csv, in the same columns, holds the cut establishments: a release's two
acceptance jobs claim their rows alone, with APS's token on every deployment (#218), so no other claimant — the
dev sandbox's runs among them — shares their names' Let's Encrypt budget. Run as `deis.py slugs [<directory>]`, it
prints the slug table of the listed establishments (DEIS code to slug, as JSON) that the name service bundles; as
`deis.py tests [<directory>]`, the test establishments' table, whose names the name service gives with APS's token
alone; as `deis.py cuts [<directory>]`, the cut establishments' table, a release's two jobs alone. Each fails when
two codes, test and cut ones included, share a slug, or a test or cut establishment has a DEIS code.
"""

import argparse
import csv
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

# The screen's orders: regions north to south, and each type with the long name the list shows.
REGION_ORDER = (
    "15",
    "01",
    "02",
    "03",
    "04",
    "05",
    "13",
    "06",
    "07",
    "16",
    "08",
    "09",
    "14",
    "10",
    "11",
    "12",
)
TYPES = {
    "CESFAM": "Centro de Salud Familiar",
    "CECOSF": "Centro Comunitario de Salud Familiar",
    "PSR": "Posta de Salud Rural",
    "SAPU": "Servicio de Atención Primaria de Urgencia",
    "SUR": "Servicio de Urgencia Rural",
    "SAR": "Servicio de Alta Resolutividad",
    "COSAM": "Centro Comunitario de Salud Mental",
    "CGU": "Consultorio General Urbano",
    "CGR": "Consultorio General Rural",
}
SEARCH_LIMIT = 50
TESTS = "establecimientos-prueba.csv"  # beside the register: test establishments, hidden from the search
CUTS = "establecimientos-corte.csv"  # beside it again: the cut rows, a release's two jobs' alone (#218)


def fold(text):
    """Accent- and case-blind, so «castanos» finds «Castaños»."""
    return "".join(
        c
        for c in unicodedata.normalize("NFD", text.lower())
        if not unicodedata.combining(c)
    )


def hyphenated(text):
    return re.sub(r"[^a-z0-9]+", "-", fold(text)).strip("-")


def short_name(row):
    """«Centro de Salud Familiar Los Castaños» is «CESFAM Los Castaños», with the register's runs of spaces collapsed."""
    name, long_type = " ".join(row["nombre"].split()), TYPES.get(row["tipo"], "")
    if long_type and fold(name[: len(long_type)]) == fold(long_type):
        name = row["tipo"] + name[len(long_type) :]
    return name


def slugs(rows):
    """Each establishment's name label, by DEIS code: its short name folded and hyphenated, with its comuna
    added when another short name folds the same (cesfam-bellavista-tome). Two codes still sharing a slug
    raise ValueError."""
    base = {r["codigo"]: hyphenated(short_name(r)) for r in rows}
    shared = Counter(base.values())

    def slug(row):
        name = base[row["codigo"]]
        return (f"{name}-{hyphenated(row['comuna'])}" if shared[name] > 1 else name)[
            :63
        ].rstrip("-")

    table = {r["codigo"]: slug(r) for r in rows}
    codes = {}
    for code, label in sorted(table.items()):
        codes.setdefault(label, []).append(code)
    clashes = [f"{label}: {', '.join(c)}" for label, c in codes.items() if len(c) > 1]
    if clashes:
        raise ValueError("codes sharing a slug:\n  " + "\n  ".join(clashes))
    return table


def newest(directory):
    files = sorted(Path(directory).glob("establecimientos-deis-*.csv"))
    if not files:
        raise SystemExit(
            f"No se encontró el registro DEIS en {directory}. Descarga el instalador nuevamente."
        )
    return files[-1]


def timezone(row):
    """Isla de Pascua and Magallanes keep their own time; the rest of the country, continental time."""
    if row["comuna_codigo"] == "05201":  # Isla de Pascua
        return "Pacific/Easter"
    if row["region_codigo"] == "12":  # Magallanes y de la Antártica Chilena
        return "America/Punta_Arenas"
    return "America/Santiago"


def point(value):
    """A map point off the wire, {"latitude", "longitude"} in decimal degrees, or None when it is not one."""
    if not (isinstance(value, dict) and value.keys() == {"latitude", "longitude"}):
        return None
    lat, lon = value["latitude"], value["longitude"]
    if not all(
        isinstance(v, (int, float)) and not isinstance(v, bool) for v in (lat, lon)
    ):
        return None
    return (
        {"latitude": float(lat), "longitude": float(lon)}
        if abs(lat) <= 90 and abs(lon) <= 180
        else None
    )


def establishment(row):
    """A register row as the search answers it."""
    return {
        "code": row["codigo"],
        "type": row["tipo"],
        "name": row["nombre"],
        "address": row["direccion"],
        "comuna": row["comuna"],
        "region": row["region"],
        "point": {
            "latitude": float(row["latitud"]),
            "longitude": float(row["longitud"]),
        },
    }


def centre(row, moved=None):
    """The centre the install stores: the establishment's identity and short name, its official point, the point
    the operator confirmed and the timezone."""
    found = establishment(row)
    return {
        **found,
        "short_name": short_name(row),
        "comuna_code": row["comuna_codigo"],
        "region_code": row["region_codigo"],
        "health_service": row["servicio_salud"],
        "dependency": row["dependencia"],
        "official_point": found["point"],
        "point": moved or found["point"],
        "timezone": timezone(row),
    }


def csv_rows(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


class Register:
    def __init__(self, path):
        path = Path(path)
        self.date = path.stem.rsplit("-deis-", 1)[-1]
        self.listed = sorted(csv_rows(path), key=lambda r: fold(r["nombre"]))
        test_path = path.with_name(TESTS)
        tests = csv_rows(test_path) if test_path.exists() else []
        cut_path = path.with_name(CUTS)
        cuts = csv_rows(cut_path) if cut_path.exists() else []
        clashing = sorted(
            {r["codigo"] for r in tests + cuts} & {r["codigo"] for r in self.listed}
        )
        if clashing:
            raise ValueError(
                f"test or cut establishments with a DEIS code: {', '.join(clashing)}"
            )
        crossed = sorted({r["codigo"] for r in tests} & {r["codigo"] for r in cuts})
        if crossed:
            raise ValueError(
                f"cut establishments that are test ones: {', '.join(crossed)}"
            )
        self.test_codes = [r["codigo"] for r in tests]
        self.cut_codes = [r["codigo"] for r in cuts]
        self.rows = (
            self.listed + tests
        )  # what a search may list: the public rows, and on a test build the test ones
        self.every = (
            self.rows + cuts
        )  # everything the register holds: what by_code resolves and the slug table spans
        self.by_code = {r["codigo"]: r for r in self.every}

    def facets(self):
        """The regions, comunas and types the search filters offer."""
        regions = {r["region_codigo"]: r["region"] for r in self.listed}
        comunas = {
            r["comuna_codigo"]: (r["comuna"], r["region_codigo"]) for r in self.listed
        }
        types = {r["tipo"] for r in self.listed}
        return {
            "date": self.date,
            "regions": [
                {"code": c, "name": regions[c]} for c in REGION_ORDER if c in regions
            ],
            "comunas": sorted(
                ({"code": c, "name": n, "region": r} for c, (n, r) in comunas.items()),
                key=lambda x: fold(x["name"]),
            ),
            "types": [
                {"code": t, "name": name} for t, name in TYPES.items() if t in types
            ],
        }

    def search(self, region="", comuna="", type="", name="", tests=False):
        """The rows matching every filter given; a name matches when it holds every word typed. The test
        establishments join the search on a test build alone (`tests`), so a release's «Centro» never lists them."""
        rows = self.rows if tests else self.listed
        words = fold(name).split()
        found = [
            r
            for r in rows
            if region in ("", r["region_codigo"])
            and comuna in ("", r["comuna_codigo"])
            and type in ("", r["tipo"])
            and all(w in fold(r["nombre"]) for w in words)
        ]
        return {
            "total": len(found),
            "rows": [establishment(r) for r in found[:SEARCH_LIMIT]],
        }


def main():
    parser = argparse.ArgumentParser(
        description="Print the slug table of the newest DEIS register's listed "
        "establishments (slugs), of its test establishments (tests) or of its "
        "cut establishments (cuts)."
    )
    parser.add_argument("command", choices=["slugs", "tests", "cuts"])
    parser.add_argument(
        "directory", nargs="?", default=Path(__file__).resolve().parents[1] / "deis"
    )
    args = parser.parse_args()
    try:
        register = Register(newest(args.directory))
        table = slugs(register.every)
    except ValueError as e:
        print(f"deis: {e}", file=sys.stderr)
        return 1
    groups = {
        "slugs": {r["codigo"] for r in register.listed},
        "tests": set(register.test_codes),
        "cuts": set(register.cut_codes),
    }
    print(
        json.dumps(
            {c: s for c, s in table.items() if c in groups[args.command]},
            indent=0,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
