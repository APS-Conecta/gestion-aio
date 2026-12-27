# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lays the artboards out in three rows, each under its title and over its guidance."""

import datetime
import json
import sys
from pathlib import Path

OUT = Path(sys.argv[1])
titles = json.loads((OUT / "boards.json").read_text())
heights = {
    k: max(v, 640) for k, v in json.loads((OUT / "heights.json").read_text()).items()
}
ROWS = [
    (
        "1. Start: the button and the command",
        [
            (
                "Main",
                "Who: an administrator of the suite.\n\nA new section, last on the real page. The button only opens the steps. It deletes nothing, so a stolen account can't erase a centre.\n\nDecided: Q17.",
            ),
            (
                "Boton",
                "Three steps: tell the staff, run the command, open the link.\n\n«sudo aps-conecta desinstalar» uses the copy already on the server, so it works without internet.",
            ),
            (
                "Terminal",
                "Who: whoever has root access on the server.\n\nThe same command that installs. Enter still updates, as today. Option 2 prints a one-time link, as the installer does.\n\nTry it: press the link.",
            ),
        ],
    ),
    (
        "2. The guided page: five steps, same design as the installer",
        [
            (
                "Antes",
                "The server checks itself first: suite, last backup, running tasks, address service.\n\nThe page runs outside Docker, so it is still there when the suite is gone.\n\nThe questions are asked here, not in the terminal. Decided: Q18.",
            ),
            (
                "Conservar",
                "Everything is kept unless the person changes it. Files and backups are separate questions (Q1, Q2).\n\nTry it: choose «Eliminar» in one or both.",
            ),
            (
                "Revisar",
                "One summary and one last yes. The red button works only after typing «Desinstalar».\n\nThis is the last moment to leave with nothing changed.",
            ),
            (
                "Desinstalando",
                "It runs alone. Closing the page or a power cut doesn't lose it: the same command continues it.\n\nTry it: press «Listo» on the left to see the end.",
            ),
            (
                "Listo",
                "What was kept and where, what was removed, and what could not be removed (Q11).\n\nThe page removes itself last.",
            ),
        ],
    ),
    (
        "3. When something is different",
        [
            (
                "RevisarBorrar",
                "Shown when both are deleted. Each box appears only for what the person chose to delete.\n\nTyped words: «Eliminar» for each thing deleted, «Desinstalar» for the uninstall.",
            ),
            (
                "SuiteDanada",
                "A broken suite can still be uninstalled (Q7). It says what is lost and offers the repair first.",
            ),
            (
                "SinDireccion",
                "If the address can't be released, it stops before deleting anything (Q4). The person can retry, go on or go back.",
            ),
            (
                "Personal",
                "What staff see if they open the suite during the uninstall. Today's page would promise a return time, which would be false.\n\nOnce the address is released, the browser just can't find it.",
            ),
        ],
    ),
]
boards, order, notes, y = {}, [], {}, 0
for number, (title, row) in enumerate(ROWS, 1):
    wide = len(row) * 1360 - 80
    notes[f"t{number}"] = {
        "x": 0,
        "y": y - 240,
        "text": title,
        "kind": "title1",
        "maxW": wide,
    }
    for column, (name, guidance) in enumerate(row):
        entry = {
            "x": column * 1360,
            "y": y,
            "w": 1280,
            "h": heights[name],
            "title": titles[name]["title"],
            "expand": "fill",
        }
        if name != "Personal":
            entry["is_interactive"] = True
        boards[f"{name}.dc.html"] = entry
        order.append(f"{name}.dc.html")
        notes[f"n-{name}"] = {
            "x": column * 1360,
            "y": y + heights[name] + 48,
            "w": 620,
            "text": guidance,
            "size": "l",
            "fill": "purple",
        }
    y += max(heights[name] for name, _ in row) + 48 + 560 + 320
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
index = {
    "v": 3,
    "createdOnFiles": {"v": 1, "at": now},
    "title": "Desinstalar la suite: mock-up",
    "launch": {"view": "canvas"},
    "pages": [],
    "boards": boards,
    "order": order,
    "notes": notes,
    "designSystems": [],
}
(OUT / "project" / "canvas.json").write_text(
    json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8"
)
assert set(boards) == {f.name for f in (OUT / "project").glob("*.dc.html")}
print("canvas ok", {k: v["h"] for k, v in boards.items()})
