# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: BSD-3-Clause
"""The cells of an Excel workbook from 97 to 2003 as texts, with xlrd: its stream on stdin, JSON on stdout.
Usage: xls.py <the most cells to read>

It answers {"sheets": [{"name", "rows"}, …]}, each row the texts up to its last cell and the empty rows left out, or
{"refused": r}, where r is password or too_large. A damaged workbook ends it with an error."""

import json
import sys
from collections import defaultdict
from pathlib import Path

import xlrd

ERRORS = defaultdict(str, xlrd.error_text_from_code)


def number(cell, _):
    whole = cell.value.is_integer() and abs(cell.value) < 1e16
    return str(int(cell.value) if whole else cell.value)


def date(cell, epoch):
    try:
        moment = xlrd.xldate_as_datetime(cell.value, epoch)
    except (ValueError, OverflowError):  # no calendar has it
        return number(cell, epoch)
    # Under one day there is only a time.
    return moment.isoformat(" ") if cell.value >= 1 else moment.time().isoformat()


# What a cell says, by its type; an empty one says nothing.
TEXTS = {
    xlrd.XL_CELL_TEXT: lambda cell, _: cell.value,
    xlrd.XL_CELL_NUMBER: number,
    xlrd.XL_CELL_DATE: date,
    xlrd.XL_CELL_BOOLEAN: lambda cell, _: str(cell.value != 0),
    xlrd.XL_CELL_ERROR: lambda cell, _: ERRORS[cell.value],
    xlrd.XL_CELL_EMPTY: lambda cell, _: "",
    xlrd.XL_CELL_BLANK: lambda cell, _: "",
}


def sheets(stream, most):
    with xlrd.open_workbook(
        file_contents=stream, logfile=sys.stderr, on_demand=True, ragged_rows=True
    ) as book:
        read = 0
        for index, name in enumerate(book.sheet_names()):
            sheet, rows = book.sheet_by_index(index), []
            for row in sheet.get_rows():
                read += len(row)
                if read > most:
                    raise MemoryError  # answered as too_large
                texts = [TEXTS[cell.ctype](cell, book.datemode) for cell in row]
                if any(texts):
                    rows.append(texts)
            yield {"name": name, "rows": rows}
            book.unload_sheet(index)


def answer(stream, most):
    try:
        found = json.dumps({"sheets": list(sheets(stream, most))}, ensure_ascii=False)
        return found.encode("utf-8", "surrogatepass")
    except MemoryError:
        return b'{"refused": "too_large"}'
    except xlrd.XLRDError as error:
        if str(error) != "Workbook is encrypted":
            raise
        return b'{"refused": "password"}'


if __name__ == "__main__":
    # When the memory runs out, this process ends and not the one that waits for it.
    Path("/proc/self/oom_score_adj").write_text("1000")
    sys.stdout.buffer.write(answer(sys.stdin.buffer.read(), int(sys.argv[1])))
