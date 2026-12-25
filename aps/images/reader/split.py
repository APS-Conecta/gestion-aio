# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pages into passages, for the reader's parser. Ported from Buscador Documental's worker
(APS-Conecta/buscador-documental@42ea1af).

A unit is an article («Artículo 13.») or the text under one heading. Inside it, whole sentences and table rows are
packed up to TARGET tokens, never across a page; each passage of an article carries the article's label, and
consecutive ones share their last sentences. A heading goes with the text it opens. A document over MAX_PASSAGES is refused, never cut."""

import math
import re
import unicodedata

MAX_PASSAGES = 4000
TARGET = 350  # tokens, counted on the safe side: see tokens()
OVERLAP = 52
MAX_HEADINGS = 4  # that wait for one text: a file can style every line as a heading
MAX_TITLE = 80  # characters of a heading in a passage's place

UNITS = (
    r"(?:primero|segundo|tercero|cuarto|quinto|sexto|s[eé]ptimo|octavo|noveno"
    r"|und[eé]cimo|duod[eé]cimo)"
)
TENS = (
    r"(?:d[eé]cimo?|vig[eé]simo?|trig[eé]simo?|cuadrag[eé]simo?|quincuag[eé]simo?"
    r"|sexag[eé]simo?|septuag[eé]simo?|octog[eé]simo?|nonag[eé]simo?)"
)
ORDINAL = rf"(?:{TENS}(?:\s*{UNITS})?|{UNITS})"
SUFFIX = r"bis|ter|quáter|quater|quinquies|sexies|septies|octies|nonies|decies"
# Capitalised, at the start of a line and followed by punctuation: «el artículo 173 del Código» and «Artículo 21.719»
# are references, not the start of an article.
ARTICLE = re.compile(
    r"((?:Art[íi]culo|ART[ÍI]CULO)\s+"
    rf"(?i:(?:\d+|{ORDINAL}|[IVXLC]+)(?![A-Za-záéíóúñüÁÉÍÓÚÑÜ])"
    rf"(?:\s*(?:º|°|\.º|{SUFFIX}))*(?:\s+transitorio)?|transitorio)"
    r"(?:\s+[A-Z](?=\s*[.\-–]))?"  # «Artículo 42 A.-»
    r"\s*[.\-–]+(?!\d))"
)
HEADING = re.compile(
    r"(?:(?:T[ÍI]TULO|T[íi]tulo|Cap[íi]tulo|CAP[ÍI]TULO|P[áa]rrafo|P[ÁA]RRAFO|LIBRO|Libro)"
    rf"\s+(?:\d+|[IVXLC]+|(?i:{ORDINAL}|preliminar|final|[úu]nico))"
    rf"(?:\s*[º°])?(?:\s+(?i:{SUFFIX}))?"
    r"|Disposiciones\s+[Tt]ransitorias|DISPOSICIONES\s+TRANSITORIAS"
    r"|Art[íi]culos\s+[Tt]ransitorios|ART[ÍI]CULOS\s+TRANSITORIOS)"
    r"(?=\s*$|\s*[.:\-–—]|\s+[A-ZÁÉÍÓÚÑ])"
)
SENTENCE = re.compile(r"(?<=[.!?;:])\s+(?=[A-ZÁÉÍÓÚÑ¿¡«\"(])")
# What JSON or a search index chokes on: control characters and halves of a broken UTF-16 pair.
UNSAFE = re.compile("[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]")


class TooManyPassages(Exception):
    pass


class Unit:
    """An article, or what stands under one heading. Its atoms, and the headings right above it, are (page, paragraph,
    text, whether it opens a line)."""

    def __init__(self, article, section, headings, atoms=()):
        self.article, self.section, self.headings = article, section, headings
        self.atoms = list(atoms)


def tokens(text):
    return max(math.ceil(len(text.split()) * 1.3), math.ceil(len(text) / 4))


def units(pages):
    """The document's units. A heading waits for the text it opens, so it is found with it."""
    found, waiting, section, unit, paragraph = [], [], None, None, 0
    lines = []  # the paragraph being read
    subtitle = False  # the line after «Título II» names it: «De los derechos»

    def add(page, text, opens=True):
        nonlocal unit, waiting
        if unit is None:
            unit = Unit(None, section, waiting)
            waiting = []
            found.append(unit)
        unit.atoms.append((page, paragraph, text, opens))

    def close(page):
        nonlocal lines
        # A hyphen at a line's end goes from a word cut in two and stays in «PR-01» or a RUT.
        whole = re.sub(r"(?<=[^\W\d_])-\n(?=[a-záéíóúüñ])", "", "\n".join(lines))
        whole = " ".join(re.sub(r"(?<=\w)-\n(?=\w)", "-", whole).split())
        lines = []
        if whole:
            for index, sentence in enumerate(SENTENCE.split(whole)):
                add(page, sentence, index == 0)

    for page, (name, content) in enumerate(pages):
        for raw, heading in content:
            # Files from a Mac arrive with their accents apart, which the patterns above do not match.
            raw = UNSAFE.sub(" ", unicodedata.normalize("NFC", raw))
            # A row keeps its empty first cells: they say which column the rest stand in.
            line = raw.rstrip() if "\t" in raw else raw.strip()
            article = ARTICLE.match(line)
            numbered = len(line) <= 100 and HEADING.match(line)
            titled = (heading and len(line) <= 200) or numbered
            if subtitle and line and not article:
                titled = titled or (len(line) <= 100 and line[-1] not in ".:;,")
            subtitle = bool(numbered) or (subtitle and not line)
            # A PDF's or a scan's lines are wrapped, and a blank one ends the paragraph; elsewhere each is one.
            wrapped = name is not None and name.startswith("Página")
            if not line or article or titled or "\t" in line or not wrapped:
                close(page)
            if not line:
                continue
            paragraph += 1
            if article:
                label = " ".join(article[1].split())
                unit = Unit(label, section, waiting)
                waiting = []
                found.append(unit)
                lines = [line[article.end() :]]
                if not lines[0].strip():
                    unit.atoms.append((page, paragraph, "", True))
            elif titled:
                section = line if heading or numbered else f"{section}: {line}"
                unit = None
                if len(waiting) == MAX_HEADINGS:
                    found.append(Unit(None, waiting[-1][2], [], waiting))
                    waiting = []
                waiting.append((page, paragraph, line, True))
            elif "\t" in line:
                add(page, line)
            else:
                lines.append(line)
        close(page)
    if waiting:  # headings with nothing under them
        found.append(Unit(None, section, [], waiting))
    return found


def pieces(text, limit):
    """An atom over the limit, cut between words; a word over it, by characters."""
    if tokens(text) <= limit:
        yield text
        return
    piece = []
    for word in re.findall(rf"\S{{1,{limit * 4}}}\s*", text):
        if piece and tokens("".join(piece) + word) > limit:
            yield "".join(piece).strip()
            piece = []
        piece.append(word)
    if piece:
        yield "".join(piece).strip()


def place(unit, page_name, paragraph):
    """Where a person finds the passage."""
    if unit.article:
        article = unit.article.rstrip(".-– ")
        if article.startswith("ART"):  # «ARTÍCULO PRIMERO»
            article = article.capitalize()
        return (
            f"{article}, {page_name[0].lower()}{page_name[1:]}"
            if page_name
            else article
        )
    if page_name:
        return page_name
    if unit.section:
        title = unit.section
        return (
            f"Sección «{title if len(title) <= MAX_TITLE else title[:MAX_TITLE] + '…'}»"
        )
    return f"Párrafo {paragraph}"


def split(pages):
    """The document's passages, in order, each as its text and its place."""
    passages = []
    for unit in units(pages):
        label = unit.article or ""
        above = "\n".join(heading[2] for heading in unit.headings)
        room = TARGET - tokens(label)
        atoms = [
            (page, paragraph, piece, opens and index == 0)
            for page, paragraph, text, opens in unit.atoms
            for index, piece in enumerate(pieces(text, room) if text else [""])
        ]
        start = 0
        while start < len(atoms):
            page, paragraph = atoms[start][:2]
            end, used = start, 0
            while end < len(atoms) and atoms[end][0] == page:
                used += tokens(atoms[end][2])
                if end > start and used > room:
                    break
                end += 1
            body = "".join(
                ("\n" if opens else " ") + text
                for _, _, text, opens in atoms[start:end]
            )
            if start == 0:
                body = body.replace("\n", " ", 1) if label else body
                body = f"{above}\n{label}{body}"
            else:
                body = f"{label}{body}"
            passages.append(
                {
                    "text": body.strip("\n "),
                    "place": place(unit, pages[page][0], paragraph),
                }
            )
            if len(passages) > MAX_PASSAGES:
                raise TooManyPassages
            back = end
            if end < len(atoms) and atoms[end][0] == page:
                budget = OVERLAP
                while back > start + 1 and tokens(atoms[back - 1][2]) <= budget:
                    back -= 1
                    budget -= tokens(atoms[back][2])
            start = back
    return passages
