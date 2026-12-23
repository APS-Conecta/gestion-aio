# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One file, read in a process of its own that the parser can end: its answer goes to a file beside it.
Usage: parse.py <file> <request> <progress> <result>"""

import json
import resource
import sys
import traceback
from pathlib import Path

import extract
import inside
from split import MAX_PASSAGES, TooManyPassages, split


def crashed(kind, _, trace):
    """A file broke a library in a way nobody foresaw, which the parser answers as «damaged». The log keeps the error's
    class and place alone: its message can hold the document's text."""
    frame = traceback.extract_tb(trace)[-1]
    place = f"{Path(frame.filename).name}:{frame.lineno}"
    print(f"parse: {kind.__name__} at {place}", file=sys.stderr, flush=True)


def answer(file, request, progress):
    try:
        documents, scanned = inside.read(
            file, request["name"], request["ocr_pages"], progress
        )
        passages = []
        for name, pages in documents:
            for passage in split(pages):
                if name:  # «Convenio.pdf, página 3»
                    place = passage["place"]
                    passage["place"] = f"{name}, {place[0].lower()}{place[1:]}"
                passages.append(passage)
            if len(passages) > MAX_PASSAGES:
                raise TooManyPassages
    except extract.NeedsOcr as error:
        return {"needs_ocr": error.needed, "pages": error.pages}
    except extract.Unreadable as error:
        return {"reason": error.reason}
    except (TooManyPassages, MemoryError):
        return {"reason": "too_large"}
    if not passages:
        return {"reason": "no_text"}
    return {
        "passages": passages,
        "pages": sum(len(pages) for _, pages in documents),
        "scanned": scanned,
    }


if __name__ == "__main__":
    sys.excepthook = crashed
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))  # a dump would hold the document
    resource.setrlimit(resource.RLIMIT_FSIZE, (512 * 1024**2,) * 2)
    file, request, progress, result = map(Path, sys.argv[1:])
    found = answer(file, json.loads(request.read_text("utf-8")), progress.touch)
    result.write_text(json.dumps(found, ensure_ascii=False), "utf-8")
