# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The reader image from outside, as AIO runs it: a supervisor and a parser that share one volume, each with a
read-only root and a memory cap, neither with a network: the files are posted from inside the supervisor. The image
itself makes them (MAKE), so no hostile file is committed.

Usage: READER_IMAGE=<image reference> python3 -I aps/images/reader/test_reader.py
"""

import contextlib
import io
import json
import os
import subprocess
import tarfile
import threading
import time
import unittest
from urllib.parse import urlencode

IMAGE = os.environ.get("READER_IMAGE", "")
URL = "http://127.0.0.1:8000/v1/passages?"
# As community-containers/reader caps them: 1 GiB between both, the reader's in the suite's memory rule.
MEMORY = {"supervisor": "128m", "parser": "896m"}
SECRET = "Zarzaparrilla"  # in a document's text and in its name, and nowhere else
CLIENT = """
import sys, urllib.error, urllib.request
request = urllib.request.Request(sys.argv[1], sys.stdin.buffer.read())
try:
    with urllib.request.urlopen(request, timeout=900) as response:
        status, body = response.status, response.read()
except urllib.error.HTTPError as error:
    status, body = error.code, error.read()
sys.stdout.write(f"{status}\\n{body.decode()}")
"""
# Writes a tar of every test file to its output, inside the image, with the libraries it already has.
MAKE = r'''
import base64, io, random, struct, sys, tarfile, zipfile, zlib
from email.message import EmailMessage
import openpyxl
import pypdfium2
from PIL import Image

files = {}
LAW = [
    "LEY DE PRUEBA", "TÍTULO I", "Disposiciones generales",
    "Artículo 1º.- Esta ley regula la ficha clínica de las personas. Según el artículo 13 del Código, se guarda.",
    "Artículo 2º.- La ficha clínica se conserva por quince años. " + "El plazo corre desde la última atención. " * 60,
    "Artículo 13.- Los terceros no tienen acceso a la ficha clínica.",
    "Artículo 13 A.- Rige lo anterior.",
    "Artículos transitorios", "Artículo primero.- Esta ley rige desde su publicación.",
]
SCAN = ["Informe de la reunión", "La señora directora acordó comprar vacunas en marzo.", "El próximo turno será el día 25."]

def pdf(pages, encrypt=False):
    """A PDF with a text layer, one list of lines a page, or one with a password."""
    objects = ["<</Type/Catalog/Pages 2 0 R>>", "", "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"]
    kids = []
    for lines in pages:
        body = "BT /F1 9 Tf 40 800 Td 11 TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
        objects.append(f"<</Length {len(body.encode('cp1252'))}>>stream\n{body}\nendstream")
        objects.append(f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 3 0 R>>>>/Contents {len(objects)} 0 R>>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<</Type/Pages/Kids[{' '.join(kids)}]/Count {len(kids)}>>"
    out, offsets = b"%PDF-1.7\n", []
    if encrypt:
        objects.append(f"<</Filter/Standard/V 1/R 2/P -4/O<{'41' * 32}>/U<{'42' * 32}>>>")
    for number, text in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{text}\nendobj\n".encode("cp1252")
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    lock = f"/Encrypt {len(objects)} 0 R/ID[<{'43' * 16}><{'43' * 16}>]" if encrypt else ""
    return out + f"trailer<</Size {len(objects) + 1}/Root 1 0 R{lock}>>\nstartxref\n{start}\n%%EOF".encode()

def zipped(parts):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return out.getvalue()

W = 'xmlns:w="w"'
def docx(paragraphs):
    body = "".join(f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>' for text, style in paragraphs)
    table = "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Vacuna</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>4 grados</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    return zipped({"word/styles.xml": f'<w:styles {W}><w:style w:styleId="Ttulo1"><w:name w:val="heading 1"/></w:style></w:styles>',
        "word/document.xml": f"<w:document {W}><w:body>{body}{table}</w:body></w:document>"})

def opendocument(kind, body, protected=False):
    parts = {"mimetype": f"application/vnd.oasis.opendocument.{kind}", "content.xml":
        f'<o:document-content xmlns:o="o" xmlns:t="t" xmlns:b="b" xmlns:d="d"><o:body>{body}</o:body></o:document-content>'}
    if protected:
        parts["META-INF/manifest.xml"] = '<m:manifest xmlns:m="m"><m:encryption-data/></m:manifest>'
    return zipped(parts)

def scan(lines, turn=0, dpi=200):
    page = pypdfium2.PdfDocument(pdf([lines]))[0].render(scale=dpi / 72).to_pil().convert("L")
    return page.rotate(turn, expand=True, fillcolor=255)

def saved(image, kind, **options):
    out = io.BytesIO()
    image.save(out, kind, **options)
    return out.getvalue()

files["ley.pdf"] = pdf([LAW[:4], [LAW[5]]])
files["guion.pdf"] = pdf([["La solicitud de aten-", "ción se pide en el formulario PR-", "01 de la sala."]])
files["ley.txt"] = "\n".join(LAW).encode()
files["windows.txt"] = "La atención del año pasado.".encode("cp1252")
files["guia.md"] = "# Alcance\n\nPara todo el **personal**.\n\n## Vigencia\n\nHasta marzo.".encode()
files["protocolo.docx"] = docx([("Alcance", "Ttulo1"), ("Rige para la sala de vacunas.", "Normal")])
files["simple.docx"] = docx([("Uno.", "Normal"), ("Dos.", "Normal")])
files["titulos.docx"] = docx([(f"Punto {n}", "Ttulo1") for n in range(1, 11)])
files["detalles.docx"] = zipped({"word/document2.xml": f"<w:document {W}><w:p><w:r><w:t>COVID</w:t><w:noBreakHyphen/><w:t>19</w:t></w:r></w:p>"
    "<w:p><w:r><w:t>Antes</w:t><w:p><w:r><w:t>en medio</w:t></w:r></w:p><w:Fallback><w:t>copia</w:t></w:Fallback><w:t>después</w:t></w:r></w:p></w:document>"})
cell, row = "<b:table-cell{}><t:p>{}</t:p></b:table-cell>", "<b:table-row>{}</b:table-row>"
inner = "<b:table>" + row.format(cell.format("", "Interna")) + "</b:table>"
files["detalles.odt"] = opendocument("text", "<o:text><t:tracked-changes><t:p>Borrado</t:p></t:tracked-changes>"
    "<t:p>El plazo es<o:annotation><t:p>Ojo</t:p></o:annotation> de<d:frame><d:text-box><t:p>Aviso</t:p></d:text-box></d:frame>diez días.</t:p><b:table b:name=\"x\">" + row.format(cell.format("", "Responsable")
    + f"<b:table-cell><t:p>Antes</t:p>{inner}<t:p>Después</t:p></b:table-cell>" + cell.format("", "Teléfono")) + "</b:table></o:text>")
files["semana.ods"] = opendocument("spreadsheet", '<o:spreadsheet><b:table b:name="Semana">' + row.format('<b:table-cell b:number-columns-repeated="2"/><b:covered-table-cell/>'
    + cell.format(' b:number-columns-repeated="2"', "NOCHE") + '<b:table-cell b:number-columns-repeated="16379"/>') + "</b:table></o:spreadsheet>")
files["acta.odt"] = opendocument("text", "<o:text><t:h>Acuerdos</t:h><t:p>Comprar<t:s/>vacunas.</t:p></o:text>")
files["turnos.ods"] = opendocument("spreadsheet", '<o:spreadsheet><b:table b:name="Turnos"><b:table-row><b:table-cell><t:p>Lunes</t:p></b:table-cell><b:table-cell><t:p>Rosa</t:p></b:table-cell></b:table-row></b:table></o:spreadsheet>')
files["charla.odp"] = opendocument("presentation", "<o:presentation><d:page><t:p>Bienvenida</t:p></d:page><d:page><t:p>Lavado de manos</t:p></d:page></o:presentation>")
book = openpyxl.Workbook()
book.active.title = "Turnos"
book.active.append(["Lunes", "Rosa", 8])
out = io.BytesIO(); book.save(out); files["turnos.xlsx"] = out.getvalue()
book = openpyxl.Workbook()
book.active.title = "Turnos"
book.active.append(["Lunes", "Rosa"]); book.active.append(["Martes", "Inés"])
out = io.BytesIO(); book.save(out)
with zipfile.ZipFile(out) as whole:  # a program that wrote the sheet's size wrong
    files["medidas.xlsx"] = zipped({n: whole.read(n).replace(b'ref="A1:B2"', b'ref="A1"') for n in whole.namelist()})
    files["lejos.xlsx"] = zipped({n: whole.read(n).replace(b'<row r="2"', b'<row r="999999999999"') for n in whole.namelist()})
    files["fondo.xlsx"] = zipped({n: whole.read(n).replace(b'<row r="2"', b'<row r="1048576"') for n in whole.namelist()})
slide = '<p:sld xmlns:p="p" xmlns:a="a"><a:p><a:r><a:t>{}</a:t></a:r></a:p></p:sld>'
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
files["charla.pptx"] = zipped({  # shown in the opposite order of the files' names
    "ppt/presentation.xml": f'<p:presentation xmlns:p="p" xmlns:r="{R}"><p:sldId r:id="b"/><p:sldId r:id="a"/></p:presentation>',
    "ppt/_rels/presentation.xml.rels": '<R><Relationship Id="a" Target="slides/slide1.xml"/><Relationship Id="b" Target="slides/slide2.xml"/></R>',
    "ppt/slides/slide1.xml": slide.format("Lavado de manos"), "ppt/slides/slide2.xml": slide.format("Bienvenida")})
files["escaneo.pdf"] = saved(scan(SCAN), "PDF", resolution=200.0)
files["girado.pdf"] = saved(scan(SCAN * 4, 90), "PDF", resolution=200.0)
files["inclinado.png"] = saved(scan(SCAN, 3), "PNG")
files["foto.jpg"] = saved(scan(SCAN), "JPEG", quality=70)
files["gris16.png"] = saved(scan(SCAN).convert("I").point(lambda v: v * 257).convert("I;16"), "PNG")
files["transparente16.png"] = saved(Image.open(io.BytesIO(files["gris16.png"])), "PNG", transparency=65535)
files["telefono.jpg"] = saved(scan(SCAN, dpi=700), "JPEG", quality=60)
files["fax.tiff"] = saved(scan(SCAN[:2]), "TIFF", save_all=True, append_images=[scan(SCAN[2:])])
files["largo.pdf"] = saved(scan(SCAN), "PDF", resolution=200.0, save_all=True, append_images=[scan(SCAN)] * 4)
files["clave.pdf"] = pdf([["Reservado"]], encrypt=True)
files["roto.doc"] = bytes.fromhex("d0cf11e0a1b11ae1") + bytes(512)
files["clave.odt"] = opendocument("text", "<o:text/>", protected=True)
files["clave24.odt"] = zipped({"mimetype": "application/vnd.oasis.opendocument.text", "encrypted-package": "x",
    "META-INF/manifest.xml": '<m:manifest xmlns:m="m"><m:encryption-data/></m:manifest>'})
files["roto.pdf"] = b"%PDF-1.7\n" + bytes(range(256)) * 8
files["roto.docx"] = files["protocolo.docx"][:-40]
files["roto.png"] = saved(scan(SCAN), "PNG")[:900]
files["falso.pdf"] = b"no es un PDF"
files["entidades.docx"] = zipped({"word/document.xml": f'<!DOCTYPE d [<!ENTITY a "aaaa">]><w:document {W}>&a;</w:document>'})
files["bomba.docx"] = zipped({"word/document.xml": b"a" * (200 * 1024 ** 2)})
files["bomba.png"] = saved(Image.new("1", (20000, 20000)), "PNG")
# As many passages as it gives, each of quotes, which JSON doubles, under four headings: too long an answer.
quotes = '"' * 190
files["comillas.md"] = (("".join(f"{'#' * level} {quotes}\n" for level in range(1, 5)) + "\n" + quotes * 7 + "\n\n") * 3990).encode()
files["vacio.txt"] = files["vacio.pdf"] = b""
files["blanco.pdf"] = pdf([[]])
files["video.mp4"] = b"\0\0\0\x20ftypisom" + bytes(64)

def ole(streams):
    """The container of an old Office file: one sector of table, one of names, then the streams."""
    entry = lambda name, kind, right, child, start, size: (name.encode("utf-16-le").ljust(64, b"\0")
        + struct.pack("<HBBIII", 2 * len(name) + 2, kind, 1, 2**32 - 1, right, child) + bytes(36) + struct.pack("<IQ", start, size))
    table, data = [2**32 - 3, 2**32 - 2], b""
    names = entry("Root Entry", 5, 2**32 - 1, 1, 2**32 - 2, 0)
    for number, (name, stream) in enumerate(streams.items(), 1):
        stream = stream.ljust(-(-max(len(stream), 4096) // 512) * 512, b"\0")
        right = number + 1 if number < len(streams) else 2**32 - 1
        names += entry(name, 2, right, 2**32 - 1, len(table), len(stream))
        table += [*range(len(table) + 1, len(table) + len(stream) // 512), 2**32 - 2]
        data += stream
    head = bytes.fromhex("d0cf11e0a1b11ae1") + bytes(16) + struct.pack("<HHHHH6xIIIIIIIII", 62, 3, 65534, 9, 6, 0, 1, 1, 0, 4096, 2**32 - 2, 0, 2**32 - 2, 0)
    free = lambda count: struct.pack("<I", 2**32 - 1) * count
    table = struct.pack(f"<{len(table)}I", *table)
    return head + struct.pack("<I", 0) + free(108) + table + free(128 - len(table) // 4) + names.ljust(512, b"\0") + data

def doc(pieces, flags=0x0200, rows=(), inside=()):
    """A Word 97 file; a piece in bytes is one byte a character, one in str two. `rows` are the marks that end a row
    and `inside` those of a paragraph in a cell, each as (piece, characters up to it)."""
    word = bytearray(2048)
    struct.pack_into("<HH", word, 0, 0xA5EC, 0x00C1)
    struct.pack_into("<H", word, 0x0A, flags)
    ends, places, starts = [0], b"", []
    for piece in pieces:
        narrow = isinstance(piece, bytes)
        starts.append((len(word), 1 if narrow else 2))
        places += struct.pack("<HIH", 0, len(word) * 2 | 0x40000000 if narrow else len(word), 0)
        ends.append(ends[-1] + (len(piece) if narrow else len(piece.encode("utf-16-le")) // 2))
        word += piece if narrow else piece.encode("utf-16-le")
    marks = sorted([(starts[p][0] + starts[p][1] * n, True) for p, n in rows] + [(starts[p][0] + starts[p][1] * n, False) for p, n in inside])
    word += bytes(-len(word) % 512)
    page = bytearray(512)
    page[511] = len(marks)
    struct.pack_into("<I", page, 0, 2048)
    for n, (stop, row) in enumerate(marks):
        struct.pack_into("<I", page, 4 * (n + 1), stop)
        page[4 * (len(marks) + 1) + 13 * n] = (400 + 12 * n) // 2
        # The paragraph's style, that it is in a table and that it ends a row; the last row's are in Data, as a wide one's.
        page[400 + 12 * n : 411 + 12 * n] = b"\x06" + bytes(2) + (struct.pack("<HIxx", 0x6646, 8) if n == len(marks) - 1 else struct.pack("<HBHBxx", 0x2416, 1, 0x2417, row))
    pages = struct.pack("<III", 2048, len(word), len(word) // 512)
    word += page
    table = struct.pack(f"<{len(ends)}I", *ends) + places
    table = b"\x01\x02\x00ab\x02" + struct.pack("<I", len(table)) + table
    struct.pack_into("<II", word, 0x01A2, 0, len(table))
    struct.pack_into("<II", word, 0x0102, len(table), len(pages))
    return ole({"1Table": table + pages, "WordDocument": bytes(word), "Data": bytes(8) + struct.pack("<HHBHB", 6, 0x2416, 1, 0x2417, 1)})

record = lambda kind, data: struct.pack("<HH", kind, len(data)) + data
start = lambda kind: record(0x0809, struct.pack("<HHHHII", 0x0600, kind, 0, 0, 0, 0))
def xls(name, rows, times=()):
    sheet = start(0x10)
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            if isinstance(value, str):
                sheet += record(0x0204, struct.pack("<HHHHB", r, c, 0, len(value), 1) + value.encode("utf-16-le"))
            elif value is not None:
                sheet += record(0x0203, struct.pack("<HHHd", r, c, 0, value))
    for r, value in enumerate(times, len(rows)):  # in the second format of cells, which is a time
        sheet += record(0x0203, struct.pack("<HHHd", r, 0, 1, value))
    formats = b"".join(record(0xE0, struct.pack("<HH", 0, kind) + bytes(16)) for kind in (0, 22))
    names = struct.pack("<BB", len(name), 0) + name.encode("latin-1")
    at = len(start(5)) + len(formats) + 4 + 6 + len(names) + 4
    return ole({"Workbook": start(5) + formats + record(0x85, struct.pack("<IH", at, 0) + names) + record(0x0A, b"") + sheet + record(0x0A, b"")})

table = "\U0001f489Lunes\x07\x07Noche\x07\x07Martes\x07In\x1fés\x07\x07\x07Uno\rDos\x07x\x07y\x07\x07Fin\r"
utf16 = lambda text: len(text.encode("utf-16-le")) // 2
after = lambda text: utf16(table[: table.index(text)])
files["oficio.doc"] = doc(["Oficio Nº 5\r".encode("cp1252"), "El plazo es de 10 €, según \x13 HYPERLINK x \x14la guía\x15.\r", "\x93bis\x94\r".encode("latin-1"), table],
    rows=[(3, after("Martes")), (3, after("Uno")), (3, after("Fin"))], inside=[(3, after("Dos"))])
files["clave.doc"] = doc([b"x"], flags=0x0300)
files["cortado.doc"] = files["oficio.doc"][:-7000]
files["antiguo.ppt"] = ole({"PowerPoint Document": b"x"})
files["turnos.xls"] = xls("Turnos", [["Lunes", "Rosa", 8], [], [None, "Inés", 2.5]], times=[8.5 / 24, 46086.5])
files["roto.xls"] = files["turnos.xls"][:1600]
files["clave.docx"] = files["clave.xls"] = ole({"EncryptedPackage": b"x"})
files["viejo.docx"], files["viejo.xlsx"], files["viejo.pptx"] = files["oficio.doc"], files["turnos.xls"], files["antiguo.ppt"]

def patched(data, *changes):
    data = bytearray(data)
    for at, *values in changes:
        struct.pack_into(f"<{len(values)}I", data, at, *values)
    return bytes(data)

# Its stream among the small ones, whose table is the last sector, of zeros: the first of them follows itself.
last = len(files["turnos.xls"]) // 512 - 2
files["ciclo.xls"] = patched(files["turnos.xls"], (60, last, 1), (512 + 4 * (last - 1), 2**32 - 2),
    (1024 + 116, 2, 512 * (last - 2)), (1152 + 116, 0, 1000))
# Its stream longer than the file, and its last sector follows itself.
files["largo.xls"] = patched(files["turnos.xls"], (512 + 4 * last, last), (1152 + 120, 2**30))
# It counts more tables than the file could hold, and the sector that lists them, the last one, follows itself.
files["tablas.xls"] = patched(files["turnos.xls"], (44, 80_000), (68, last, 630), (512 * (last + 1) + 508, last))
# 70 MB that hold each table they count, and still far more tables than such a file has sectors for.
tables = patched(files["turnos.xls"], (44, 140_000), (68, last, 1102), (512 * (last + 1) + 508, last)) + b"".join(random.Random(n).randbytes(64) + bytes(1984) for n in range(35_000))
files["doble.xls"] = ole({"Workbook": files["ciclo.xls"]})

def mail(body, attached=(), **options):
    message = EmailMessage()
    message["Subject"], message["From"] = "Vacunación de marzo", "Dirección <direccion@example.org>"
    message["Date"] = "Thu, 05 Mar 2026 14:30:00 -0300"
    message.set_content(body, **options)
    for name, data in attached:
        message.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    return message

files["aviso.eml"] = mail("Va el convenio.\n", [("Convenio de Vacunación.pdf", pdf([["Primera hoja"], ["La clave es zarigüeya"]])), ("dentro.zip", zipped({"a.txt": "tejón"}))]).as_bytes()
files["html.eml"] = mail("<style>p {}</style><p>Hola,\nequipo</p><table><tr><td>Lunes</td><td>Rosa</td></tr></table>", subtype="html").as_bytes()
whole = mail("Lo de abajo.\n")
whole.add_attachment(mail("El turno es el lunes.\n", [("nota.txt", b"tej\xc3\xb3n")]))
files["reenviado.eml"] = whole.as_bytes()

def raw(kind, *parts, head=b"Subject: Aviso\n"):
    return head + b"Content-Type: multipart/" + kind + b"; boundary=" + kind + b"\n\n" + b"".join(b"--" + kind + b"\n" + part + b"\n" for part in parts) + b"--" + kind + b"--\n"

HTML, PLAIN = b"Content-Type: text/html; charset=", b"Content-Type: text/plain; charset="
logo = b"Content-Type: image/png; name=image001.png\nContent-ID: <logo>\nContent-Transfer-Encoding: base64\n\n" + base64.b64encode(saved(scan(SCAN), "PNG"))
files["pie.eml"] = raw(b"mixed", HTML + "utf-8\n\n<p>El turno cambió.</p>".encode(), b"Content-Type: application/pdf\nContent-Transfer-Encoding: base64\n\n" + base64.b64encode(pdf([["Anexo"]])),
    HTML + "iso-8859-1\n\n<p>Cuesta 10 € – “hoy”</p>".encode("cp1252"), PLAIN + "us-ascii\n\nReunión mañana".encode(), b"Content-Disposition: attachment; filename=nota.txt\n\nUna nota")
files["firma.eml"] = raw(b"related", raw(b"alternative", PLAIN + b"utf-8\n\n \n", HTML + b"utf-8\n\n<p>Saludos<img src='cid:logo'></p>", head=b""), logo, head="Subject: Reunión\n".encode("cp1252"))
files["roto.eml"] = b"hola"
files["carpeta.zip"] = zipped({"Convenios/": "", "Convenios/Vacunas.pdf": pdf([["Primera hoja"], ["La clave es zarigüeya"]]), "ley.txt": "Artículo 1.- Uno.\nArtículo 2.- Dos.",
    "aviso.eml": files["aviso.eml"], "otro.zip": zipped({"a.txt": "tejón"}), "roto.doc": files["roto.doc"], "video.mp4": files["video.mp4"], "__MACOSX/ley.txt": "tejón"})
# Windows writes a name in its old alphabet, and says nothing of it.
files["windows.zip"] = zipped({"Resoluci?n.txt": "hola"}).replace(b"Resoluci?n", "Resolución".encode("cp850"))
files["escaneos.zip"] = zipped({"uno.pdf": files["escaneo.pdf"], "nota.txt": "hola", "dos.jpg": files["foto.jpg"]})
files["bomba.zip"] = zipped({"a.txt": b"a" * (200 * 1024 ** 2)})
files["mezcla.zip"] = zipped({"registro.txt": b"a" * (2 * 1024 ** 2), "filas.txt": "\n".join(f"Artículo {n}.- La fila {n}." for n in range(1, 5000)), "roto.png": files["roto.png"], **{n: files[n] for n in ("ciclo.xls", "largo.xls", "tablas.xls", "doble.xls")}, "mil-tablas.xls": tables, "ancho.png": saved(Image.new("1", (50_000_000, 1)), "PNG"), "carta.txt": "hola"})
# 60 KB that say 1.8 GB: sixty times the same sheet, whose cells are all the same text. A file of blank lines before it
# takes more than half of a parser of 256 MB, so that by size alone the parser would be the one to end.
head = start(5) + record(0xE0, bytes(20)) + record(0xFC, struct.pack("<IIHB", 1, 1, 8000, 0) + b"a" * 8000)
sheet = record(0x85, struct.pack("<IHBB", len(head) + 60 * 13 + 4, 0, 1, 0) + b"A")
cells = b"".join(record(0xFD, struct.pack("<HHHI", n // 200, n % 200, 0, 0)) for n in range(3700))
blank = random.Random(1).randbytes(4_000_000).translate(b" \n" * 128)
files["expande.xls"] = ole({"Workbook": head + sheet * 60 + record(0x0A, b"") + start(0x10) + cells + record(0x0A, b"")})
files["expande.zip"] = zipped({"blanco.txt": blank, "expande.xls": files["expande.xls"], "carta.txt": "hola"})
out = io.BytesIO()
with zipfile.ZipFile(out, "w") as archive:  # its second name, in Unicode, as some programs for Windows write it
    name = "Área – final.txt".encode()
    entry = zipfile.ZipInfo("Area - final.txt")
    entry.extra = struct.pack("<HHBI", 0x7075, 5 + len(name), 1, zlib.crc32(b"Area - final.txt")) + name
    archive.writestr(entry, "hola")
files["nombres.zip"] = out.getvalue()
files["mac.zip"] = zipped({"Resoluci??n.txt": "hola"}).replace(b"Resoluci??n", "Resolución".encode())
files["zip.zip"] = zipped({"otro.zip": zipped({"a.txt": "tejón"})})
files["roto.zip"] = files["carpeta.zip"][:-40]
files["clave.zip"] = zipped({"a.txt": "hola"}).replace(b"PK\x03\x04\x14\0\0\0", b"PK\x03\x04\x14\0\x01\0").replace(b"PK\x01\x02\x14\x03\x14\0\0\0", b"PK\x01\x02\x14\x03\x14\0\x01\0")
files["libro.epub.odt"] = zipped({"mimetype": "application/epub+zip", "a.xhtml": "hola"})
files["sangria.txt"] = "\tArtículo 1.- Uno.\n\tArtículo 2.- Dos.\n".encode()
long = Image.new("RGBA", (1700, 13000), "white")
long.paste(scan(SCAN).convert("RGBA"), (0, 0))
files["captura.png"] = saved(long, "PNG")
files["cien.pdf"] = pdf([[f"Página de la guía clínica número {n}"] + ["La atención de las personas es para todos los turnos del centro."] * 60 for n in range(100)])
with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
    for name, data in files.items():
        entry = tarfile.TarInfo(name)
        entry.size = len(data)
        tar.addfile(entry, io.BytesIO(data))
'''
# Posts forty scans, a minute's work, and leaves without the answer.
LEAVE = """
import io, socket
from PIL import Image
out = io.BytesIO()
page = Image.effect_noise((2400, 3200), 90)
page.save(out, "TIFF", save_all=True, append_images=[page] * 39)
data = out.getvalue()
with socket.create_connection(("127.0.0.1", 8000)) as client:
    client.sendall(b"POST /v1/passages?name=a.tiff HTTP/1.0\\r\\nContent-Length: %d\\r\\n\\r\\n" % len(data) + data)
"""
# Runs inside the parser: what a document that took it over could reach.
BREAKOUT = """
import socket
for reach in (lambda: socket.create_connection(("1.1.1.1", 443), 3), lambda: socket.getaddrinfo("reader", 8000)):
    try:
        reach()
        print("reached")
    except OSError:
        print("refused")
print(open("/proc/net/dev").read().count(":"))
"""
# Runs inside the parser until a process there says the kernel may end it first; the parser ends it with the job.
YIELDS = """
while :; do
  for file in /proc/[0-9]*/oom_score_adj; do read -r score < $file && [ "$score" = 1000 ] && exit; done
done 2> /dev/null
"""


def docker(*args, stdin=None):
    return subprocess.run(
        ["docker", *args], input=stdin, capture_output=True, check=True
    ).stdout


def made():
    """The test files, by name."""
    made = docker(
        *("run", "--rm", "--network", "none", "--entrypoint", "python3"),
        *(IMAGE, "-c", MAKE),
    )
    with tarfile.open(fileobj=io.BytesIO(made)) as tar:
        return {member.name: tar.extractfile(member).read() for member in tar}


class Reader:
    """The two containers and the volume they share."""

    def __init__(self, **memory):
        self.memory = MEMORY | memory
        self.volume = docker("volume", "create").decode().strip()
        self.parser = self.run("parser")
        self.supervisor = self.run("supervisor")

    def run(self, part):
        container = docker(
            *("run", "--detach", "--init", "--network", "none", "--read-only"),
            *("--cap-drop", "NET_RAW", "--security-opt", "label:disable"),
            *("--memory", self.memory[part], "--memory-swap", self.memory[part]),
            *("--pids-limit", "64", "--env", f"READER_PART={part}"),
            *("--volume", f"{self.volume}:/work", IMAGE),
        )
        container = container.decode().strip()
        for _ in range(60):
            if " ready" in self.log(container):
                return container
            time.sleep(0.5)
        raise AssertionError(f"the {part} was not ready: {self.log(container)}")

    @staticmethod
    def log(container):
        run = subprocess.run(
            ["docker", "logs", container], capture_output=True, check=True, text=True
        )
        return run.stdout + run.stderr

    def post(self, name, data, **query):
        """The status and answer to the file, posted under `name`."""
        return self.ask(URL + urlencode({"name": name, **query}), data)

    def ask(self, url, data=b""):
        out = docker(
            *("exec", "--interactive", self.supervisor),
            *("python3", "-c", CLIENT, url),
            stdin=data,
        )
        status, _, body = out.decode().partition("\n")
        return int(status), json.loads(body)

    def left(self):
        """The files in the shared volume."""
        found = docker("exec", self.parser, "find", "/work", "-type", "f")
        return found.decode().split()

    def peak(self):
        """The most memory the parser took, in MiB."""
        found = docker("exec", self.parser, "cat", "/sys/fs/cgroup/memory.peak")
        return int(found) // 1024**2

    def killed(self):
        """How many of the parser's processes the kernel ended for memory."""
        found = docker("exec", self.parser, "cat", "/sys/fs/cgroup/memory.events")
        return dict(line.split() for line in found.decode().splitlines())["oom_kill"]

    def close(self):
        subprocess.run(
            ["docker", "rm", "--force", self.parser, self.supervisor],
            capture_output=True,
            check=False,
        )
        docker("volume", "rm", self.volume)


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = made()
        cls.reader = Reader()
        cls.addClassCleanup(cls.reader.close)

    def read(self, name, **query):
        status, answer = self.reader.post(name, self.files[name], **query)
        self.assertEqual(status, 200, answer)
        return answer

    def assertReads(self, name, places, *words):
        """The file's passages stand at `places`, in order, and say each of `words`."""
        answer = self.read(name)
        self.assertEqual([p["place"] for p in answer.get("passages", [])], places)
        text = "\n".join(p["text"] for p in answer["passages"])
        for word in words:
            self.assertIn(word, text)
        return answer

    def test_each_format_gives_its_text_with_its_place(self):
        for name, places, words in (
            ("windows.txt", ["Párrafo 1"], ["atención del año"]),
            ("guia.md", ["Sección «Alcance»", "Sección «Vigencia»"], ["**personal**"]),
            ("protocolo.docx", ["Sección «Alcance»"], ["sala", "Vacuna\t4 grados"]),
            ("simple.docx", ["Párrafo 1"], ["Uno.\nDos."]),
            ("acta.odt", ["Sección «Acuerdos»"], ["Comprar vacunas."]),
            ("turnos.ods", ["Hoja «Turnos»"], ["Lunes\tRosa"]),
            ("turnos.xlsx", ["Hoja «Turnos»"], ["Lunes\tRosa\t8"]),
            (
                "turnos.xls",
                ["Hoja «Turnos»"],
                ["Lunes\tRosa\t8\n\tInés\t2.5\n08:30:00\n2026-03-05 12:00:00"],
            ),
            (
                "oficio.doc",
                ["Párrafo 1"],
                [
                    "Oficio Nº 5\nEl plazo es de 10 €, según la guía.",
                    "“bis”\n\U0001f489Lunes\t\tNoche\nMartes\tInés\nUno Dos\tx\ty\nFin",
                ],
            ),
            ("viejo.docx", ["Párrafo 1"], ["Oficio Nº 5"]),
            ("viejo.xlsx", ["Hoja «Turnos»"], ["Lunes\tRosa\t8"]),
        ):
            with self.subTest(name):
                answer = self.assertReads(name, places, *words)
                self.assertEqual((answer["pages"], answer["scanned"]), (1, False))
        for name in ("charla.pptx", "charla.odp"):
            with self.subTest(name):
                answer = self.assertReads(name, ["Diapositiva 1", "Diapositiva 2"])
                self.assertEqual(answer["passages"][1]["text"], "Lavado de manos")

    def test_an_email_gives_its_text_and_its_attachments(self):
        head = "Asunto: Vacunación de marzo\nFecha: 05-03-2026 14:30\nDe: Dirección <direccion@example.org>\n"
        for name, passages in (
            (
                "aviso.eml",
                {
                    "Correo": head + "Va el convenio.",
                    "Convenio de Vacunación.pdf, página 1": "Primera hoja",
                    "Convenio de Vacunación.pdf, página 2": "La clave es zarigüeya",
                },
            ),
            ("html.eml", {"Correo": head + "Hola, equipo\nLunes Rosa"}),
            (
                "reenviado.eml",
                {
                    "Correo": head + "Lo de abajo.",
                    "Correo adjunto.eml, correo": head + "El turno es el lunes.",
                },
            ),
            (
                "pie.eml",
                {
                    "Correo": "Asunto: Aviso\nEl turno cambió.\nCuesta 10 € – “hoy”\nReunión mañana",
                    "Adjunto.pdf, página 1": "Anexo",
                    "nota.txt, párrafo 1": "Una nota",
                },
            ),
            ("firma.eml", {"Correo": "Asunto: Reunión\nSaludos"}),
        ):
            with self.subTest(name):
                found = self.read(name, ocr_pages=0)["passages"]
                self.assertEqual({p["place"]: p["text"] for p in found}, passages)

    def test_a_zip_gives_the_files_the_reader_knows_one_level_deep(self):
        answer = self.assertReads(
            "carpeta.zip",
            [
                *("Convenios/Vacunas.pdf, página 1", "Convenios/Vacunas.pdf, página 2"),
                *("ley.txt, artículo 1", "ley.txt, artículo 2"),
                "aviso.eml, correo",
            ],
            "zarigüeya",
        )
        self.assertNotIn("tejón", str(answer))
        for name in ("windows.zip", "mac.zip"):
            self.assertReads(name, ["Resolución.txt, párrafo 1"])
        self.assertReads("nombres.zip", ["Área – final.txt, párrafo 1"])

    def test_a_file_that_cannot_be_read_leaves_those_beside_it(self):
        self.assertReads("mezcla.zip", ["carta.txt, párrafo 1"])

    def test_a_workbook_that_fills_the_memory_leaves_those_beside_it(self):
        reader = Reader(parser="256m")
        self.addCleanup(reader.close)
        yields = subprocess.Popen(["docker", "exec", reader.parser, "sh", "-c", YIELDS])
        answer = reader.post("expande.zip", self.files["expande.zip"])[1]
        places = [passage["place"] for passage in answer.get("passages", [])]
        self.assertEqual(
            (None, ["carta.txt, párrafo 1"]), (answer.get("reason"), places)
        )
        # The kernel can end a second process with the first, so none may bring it to that.
        self.assertEqual("0", reader.killed())
        self.assertEqual(0, yields.wait(60), "no process yields to the others")

    def test_a_workbook_is_held_to_the_memory_left_when_there_is_a_cap(self):
        for cap, name, reason in (
            ("72m", "expande.xls", "too_large"),  # less is left than it must spare
            ("0", "turnos.xls", None),  # docker's word for no cap
        ):
            with self.subTest(cap):
                reader = Reader(parser=cap)
                self.addCleanup(reader.close)
                answer = reader.post(name, self.files[name])[1]
                self.assertEqual((reason, "0"), (answer.get("reason"), reader.killed()))

    def test_scans_inside_a_zip_count_as_the_zip_s(self):
        self.assertEqual(
            self.read("escaneos.zip", ocr_pages=1), {"needs_ocr": 2, "pages": 3}
        )
        answer = self.assertReads(
            "escaneos.zip",
            ["uno.pdf, página 1", "nota.txt, párrafo 1", "dos.jpg, página 1"],
            "señora directora",
        )
        self.assertTrue(answer["scanned"])

    def test_an_office_file_loses_no_word_and_no_column(self):
        for name, place, text in (
            ("detalles.docx", "Párrafo 1", "COVID-19\nen medio\nAntes después"),
            (
                "detalles.odt",
                "Párrafo 1",
                "Aviso\nEl plazo es de diez días.\nResponsable\tAntes Interna Después\tTeléfono",
            ),
            (
                "guion.pdf",
                "Página 1",
                "La solicitud de atención se pide en el formulario PR-01 de la sala.",
            ),
            ("semana.ods", "Hoja «Semana»", "\t\t\tNOCHE\tNOCHE"),
            ("medidas.xlsx", "Hoja «Turnos»", "Lunes\tRosa\nMartes\tInés"),
            ("fondo.xlsx", "Hoja «Turnos»", "Lunes\tRosa\nMartes\tInés"),
        ):
            with self.subTest(name):
                self.assertEqual(
                    self.read(name)["passages"], [{"text": text, "place": place}]
                )

    def test_a_text_file_s_indented_articles_are_found(self):
        self.assertReads("sangria.txt", ["Artículo 1", "Artículo 2"], "Uno.", "Dos.")

    def test_a_word_a_scan_cuts_in_two_is_mended(self):
        lines = [
            "Lee la aten-",
            "ción con el PR-",
            "01 de la sala, RUT 12.345.678-",
            "k.",
        ]
        script = (
            "import split, sys; "
            "print(split.split([('Página 1', [(l, False) for l in sys.argv[1:]])]))"
        )
        found = docker(
            "exec",
            "-w",
            "/opt/reader",
            self.reader.parser,
            "python3",
            "-c",
            script,
            *lines,
        )
        self.assertIn(
            "Lee la atención con el PR-01 de la sala, RUT 12.345.678-k.", found.decode()
        )

    def test_a_file_whose_every_line_is_a_heading_still_comes_in_passages(self):
        self.assertReads(
            "titulos.docx",
            [f"Sección «Punto {n}»" for n in (4, 8, 10)],
            *(f"Punto {n}" for n in range(1, 11)),
        )

    def test_a_law_s_passages_start_at_its_articles_and_name_them(self):
        answer = self.read("ley.txt")
        places = [p["place"] for p in answer["passages"]]
        self.assertEqual(
            list(dict.fromkeys(places)),
            [
                "Párrafo 1",
                "Artículo 1º",
                "Artículo 2º",
                "Artículo 13",
                "Artículo 13 A",
                "Artículo primero",
            ],
        )
        self.assertEqual(
            answer["passages"][1]["text"].split("Según")[0],
            "TÍTULO I\nDisposiciones generales\n"
            "Artículo 1º.- Esta ley regula la ficha clínica de las personas. ",
        )
        # An article longer than a passage keeps its name in every one.
        long = [p for p in answer["passages"] if p["place"] == "Artículo 2º"]
        self.assertGreater(len(long), 1)
        for passage in long:
            self.assertTrue(passage["text"].startswith("Artículo 2º.-"), passage)
        pages = self.assertReads(
            "ley.pdf",
            ["Página 1", "Artículo 1º, página 1", "Artículo 13, página 2"],
            "Los terceros no tienen acceso",
        )
        self.assertEqual((pages["pages"], pages["scanned"]), (2, False))

    def test_a_scan_is_read_in_spanish_whatever_way_it_lies(self):
        for name, places in (
            ("escaneo.pdf", ["Página 1"]),
            ("girado.pdf", ["Página 1"]),
            ("inclinado.png", ["Página 1"]),
            ("foto.jpg", ["Página 1"]),
            ("gris16.png", ["Página 1"]),
            ("transparente16.png", ["Página 1"]),
            ("captura.png", ["Página 1"]),
            ("fax.tiff", ["Página 1", "Página 2"]),
        ):
            with self.subTest(name):
                answer = self.assertReads(name, places, "señora directora", "día 25")
                self.assertTrue(answer["scanned"])

    def test_scans_over_the_caller_s_limit_are_counted_and_not_read(self):
        self.assertEqual(
            self.read("largo.pdf", ocr_pages=4), {"needs_ocr": 5, "pages": 5}
        )
        self.assertEqual(self.read("largo.pdf", ocr_pages=5)["pages"], 5)
        self.assertEqual(
            self.read("foto.jpg", ocr_pages=0), {"needs_ocr": 1, "pages": 1}
        )
        self.assertFalse(self.read("ley.pdf", ocr_pages=0)["scanned"])

    def test_a_file_that_cannot_be_read_gives_its_reason_and_the_reader_goes_on(self):
        for reason, names in {
            "password": [
                *("clave.pdf", "clave.docx", "clave.odt", "clave24.odt"),
                *("clave.doc", "clave.xls", "clave.zip"),
            ],
            "damaged": [
                *("roto.pdf", "roto.docx", "roto.png", "falso.pdf", "vacio.pdf"),
                *("entidades.docx", "roto.doc", "cortado.doc", "roto.xls"),
                *("ciclo.xls", "largo.xls", "tablas.xls", "doble.xls"),
                *("roto.eml", "roto.zip"),
            ],
            "too_large": [
                *("bomba.docx", "bomba.png", "bomba.zip", "lejos.xlsx"),
                "comillas.md",
            ],
            "unsupported": [
                "antiguo.ppt",
                "viejo.pptx",
                "video.mp4",
                "zip.zip",
                "libro.epub.odt",
            ],
            "no_text": ["vacio.txt", "blanco.pdf"],
        }.items():
            for name in names:
                with self.subTest(name):
                    self.assertEqual(self.read(name), {"reason": reason})
        self.assertReads("simple.docx", ["Párrafo 1"])

    def test_a_stop_half_way_leaves_no_file(self):
        reader = Reader()
        self.addCleanup(reader.close)

        def post():
            with contextlib.suppress(subprocess.CalledProcessError):
                reader.post("largo.pdf", self.files["largo.pdf"])  # 5 scans

        client = threading.Thread(target=post)
        client.start()
        self.addCleanup(client.join)
        for _ in range(100):
            if any(name.endswith(".request") for name in reader.left()):
                break
            time.sleep(0.1)
        else:
            self.fail("the file was never being read")
        docker("stop", reader.supervisor, reader.parser)
        look = ("--entrypoint", "find", IMAGE, "/work", "-type", "f")
        found = docker("run", "--rm", "--volume", f"{reader.volume}:/work", *look)
        self.assertEqual(found.decode().split(), ["/work/alive"])

    def test_no_file_is_left_and_no_log_holds_a_document_s_words_or_name(self):
        for name in ("acta.txt", "roto.pdf", "acta.docx", "acta.zzz"):
            self.reader.post(f"{SECRET}-{name}", f"El acuerdo es {SECRET}.".encode())
        # A file that breaks a library: the error's message can quote the document.
        broken = self.files["turnos.xlsx"].replace(
            b"xl/sharedStrings", b"xl/sharedZarzap"
        )
        self.reader.post(f"{SECRET}.xlsx", broken)
        self.assertEqual(self.reader.left(), ["/work/alive"])
        for container in (self.reader.parser, self.reader.supervisor):
            self.assertNotIn(SECRET[:6], self.reader.log(container))

    def test_xlrd_is_used_by_its_own_program_alone(self):
        """xls.py alone imports xlrd, and runs as a program of its own."""
        imports = r"^\s*(import|from)\s.*\bxlrd\b"
        found = docker(
            "exec", self.reader.parser, "grep", "-rlP", imports, "/opt/reader"
        )
        self.assertEqual(found.decode().split(), ["/opt/reader/xls.py"])

    def test_the_parser_reaches_no_network(self):
        out = docker("exec", self.reader.parser, "python3", "-c", BREAKOUT)
        self.assertEqual(out.decode().split(), ["refused", "refused", "1"])  # lo alone

    def test_the_parser_has_no_privilege_and_no_way_to_one(self):
        parser = self.reader.parser
        status = docker("exec", parser, "cat", "/proc/self/status").decode()
        for held in ("CapEff", "CapPrm", "CapAmb"):
            self.assertIn(f"{held}:\t{0:016x}\n", status)
        setuid = ("find", "/", "-xdev", "-type", "f", "-perm", "/6000")
        found = docker("exec", "--user", "0", parser, *setuid)
        self.assertEqual(found, b"")


class Requests(unittest.TestCase):
    """What the supervisor does without a file to read, and without its parser."""

    @classmethod
    def setUpClass(cls):
        cls.reader = Reader()
        cls.addClassCleanup(cls.reader.close)

    def test_requests_it_does_not_take(self):
        self.assertEqual(self.reader.post("a.txt", b"hola", ocr_pages="x")[0], 400)
        self.assertEqual(self.reader.ask(URL.replace("passages", "other"))[0], 404)

    def test_a_client_that_leaves_does_not_hold_up_the_next(self):
        docker(  # beside the supervisor and not inside it: the scans take more than its memory
            *("run", "--rm", "--network", f"container:{self.reader.supervisor}"),
            *(
                "--memory",
                MEMORY["parser"],
                "--entrypoint",
                "python3",
                IMAGE,
                "-c",
                LEAVE,
            ),
        )
        started = time.monotonic()
        self.assertEqual(self.reader.post("a.txt", b"hola")[0], 200)
        self.assertLess(time.monotonic() - started, 10)

    def test_what_is_written_after_a_job_was_given_up_is_removed(self):
        docker(
            "exec",
            self.reader.parser,
            "touch",
            "/work/late.result",
            "/work/late.answer",
        )
        time.sleep(2)
        self.assertEqual(self.reader.left(), ["/work/alive"])

    def test_nothing_a_document_started_outlives_it(self):
        parser = self.reader.parser
        docker("exec", "-d", parser, "setsid", "sleep", "300")
        running = ("exec", parser, "sh", "-c", "cat /proc/[0-9]*/comm")
        self.assertIn(b"sleep", docker(*running))
        self.assertEqual(self.reader.post("a.txt", b"hola")[0], 200)
        self.assertNotIn(b"sleep", docker(*running))

    def test_without_its_parser_it_says_so_and_recovers_with_it(self):
        docker("kill", self.reader.parser)
        time.sleep(15)  # SILENT
        status, answer = self.reader.post("a.txt", b"hola" * 1024**2)
        self.assertEqual((status, list(answer)), (503, ["error"]))
        docker("start", self.reader.parser)
        for _ in range(20):
            status, answer = self.reader.post("a.txt", b"hola")
            if status == 200:
                break
            time.sleep(0.5)
        self.assertEqual(answer["passages"], [{"text": "hola", "place": "Párrafo 1"}])


class Cost(unittest.TestCase):
    """Seconds a page and the memory the parser took, which the release's log keeps, under the cap of MEMORY."""

    def test_what_a_page_costs(self):
        files = made()
        for name, pages in (("cien.pdf", 100), ("largo.pdf", 5), ("telefono.jpg", 1)):
            with self.subTest(name):
                reader = Reader()
                self.addCleanup(reader.close)
                started = time.monotonic()
                status, answer = reader.post(name, files[name])
                took = time.monotonic() - started
                self.assertEqual((status, answer.get("pages")), (200, pages), answer)
                how = "with OCR" if answer["scanned"] else "without OCR"
                print(
                    f"\n{pages} pages {how}: {took / pages:.2f} s a page, {reader.peak()} MiB at most"
                )


if __name__ == "__main__":
    if not IMAGE:
        raise SystemExit(
            "usage: READER_IMAGE=<image reference> python3 -I aps/images/reader/test_reader.py"
        )
    unittest.main()
