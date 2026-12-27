# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Builds the uninstall mock-up's artboards (.dc.html) and a plain preview of each, from one set of parts."""

import json
import re
import sys
from pathlib import Path

OUT = Path(sys.argv[1])
PROJECT, PREVIEW = OUT / "project", OUT / "preview"
for folder in (PROJECT, PREVIEW):
    folder.mkdir(parents=True, exist_ok=True)

# aps/brand/tokens.css
V, VD, TINT, WASH = "#7f21fe", "#5315a8", "#ece6ff", "#faf8fe"
INK, MUTED, CANVAS, BORDER, PAPER = (
    "#101828",
    "#485363",
    "#f1f2f4",
    "#e2e5e9",
    "#ffffff",
)
ERR, WARN = "#cc0033", "#9a4c00"
DISPLAY = "Fraunces, Georgia, serif"
BODY = "'Nunito Sans', system-ui, -apple-system, sans-serif"

CENTRE = "Centro de Salud Familiar Prueba APS Conecta"
NAME = "cesfam-prueba-aps-conecta.gestion.apsconecta.cl"
KEPT = "aps-conecta/conservado-2026-12-26-cesfam-prueba-aps-conecta"
DISK = "ST4000VN006 (sdb)"

BTN = (
    f"display: inline-block; font: 600 16px {BODY}; padding: 9px 18px; border-radius: 10px; "
    "border: 1px solid {b}; background: {bg}; color: {c}; text-decoration: none; cursor: pointer"
)
PRIMARY = BTN.format(b=V, bg=V, c=PAPER)
PLAIN = BTN.format(b=BORDER, bg=PAPER, c=INK)
DANGER = BTN.format(b=ERR, bg=ERR, c=PAPER)
OFF = "; opacity: .5; cursor: not-allowed"
H1 = f"font: 600 28px/1.2 {DISPLAY}; margin: 0 0 8px"
H2 = f"font: 600 20px/1.3 {DISPLAY}; margin: 28px 0 0"
LEAD = f"max-width: 60rem; color: {MUTED}; margin: 0 0 20px"
ROWS = "list-style: none; max-width: 46rem; margin: 12px 0 0; padding: 0"
CODE = "font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 14px; overflow-wrap: anywhere"

FONTS = (
    '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Fraunces:wght@600;700&amp;'
    'family=Nunito+Sans:wght@400;600;700&amp;display=swap">'
)
SIZES = (
    {k: max(v, 640) for k, v in json.loads((OUT / "heights.json").read_text()).items()}
    if (OUT / "heights.json").exists()
    else {}
)


def page(
    name, title, body, state=None, logic="return {}", defaults=None, w=1280, h=800
):
    """One artboard; `defaults` are the holes' first values, for the preview."""
    h = SIZES.get(name, h)
    props = json.dumps({"$preview": {"width": w, "height": h}})
    source = f"""<!doctype html>
<!-- SPDX-FileCopyrightText: 2026 APS Conecta -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<html lang="es-CL">
<head>
<meta charset="utf-8">
<title>{title}</title>
<script src="./support.js"></script>
</head>
<body>
<x-dc>
<helmet>
{FONTS}
<style>
body{{margin:0}}
a{{color:{VD}}}a:hover{{color:{V}}}
</style>
</helmet>
{body.strip()}
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{props}'>
class Component extends DCLogic {{
state = {json.dumps(state or {})};
renderVals() {{
{logic}
}}
}}
</script>
</body>
</html>
"""
    (PROJECT / f"{name}.dc.html").write_text(source, encoding="utf-8")
    values = defaults or {}

    def branch(match):
        return match[2] if values[match[1]] else ""

    plain = re.sub(
        r'<sc-if value="\{\{ (\w+) \}\}"[^>]*>(.*?)</sc-if>',
        branch,
        body,
        flags=re.DOTALL,
    )
    plain = re.sub(r' on\w+="\{\{ \w+ \}\}"', "", plain)
    plain = re.sub(
        r' (checked|disabled)="\{\{ (\w+) \}\}"',
        lambda m: f" {m[1]}" if values[m[2]] else "",
        plain,
    )
    plain = re.sub(r"\{\{ (\w+) \}\}", lambda m: str(values[m[1]]), plain)
    (PREVIEW / f"{name}.html").write_text(
        f'<!doctype html><html lang="es-CL"><head><meta charset="utf-8">{FONTS}<style>body{{margin:0}}</style></head>'
        f"<body>{plain}</body></html>",
        encoding="utf-8",
    )
    BOARDS[name] = {"w": w, "title": title}


def when(flag, html, shown):
    hint = "{{ true }}" if shown else "{{ false }}"
    return (
        f'<sc-if value="{{{{ {flag} }}}}" hint-placeholder-val="{hint}">{html}</sc-if>'
    )


def row(label, value, colour=None, note="", weight=400):
    colour = colour or MUTED
    extra = (
        f'<p style="flex-basis: 100%; margin: 4px 0 0; color: {ERR if colour == ERR else MUTED}">{note}</p>'
        if note
        else ""
    )
    return (
        f'<li style="display: flex; flex-wrap: wrap; justify-content: space-between; gap: 0 16px; padding: 7px 0; '
        f'border-bottom: 1px solid {BORDER}; color: {ERR if colour == ERR else INK}"><span>{label}</span>'
        f'<span style="color: {colour}; font-weight: {weight}; overflow-wrap: anywhere">{value}</span>{extra}</li>'
    )


def step(label, state, note=""):
    look = {
        "Completado": (VD, 700),
        "En curso": (VD, 700),
        "Pendiente": (MUTED, 400),
        "No se completó": (ERR, 700),
    }
    return row(label, state, *([look[state][0], note, look[state][1]]))


def pair(term, text, colour=INK):
    return f'<dt style="font-weight: 700">{term}</dt><dd style="margin: 0; color: {colour}; overflow-wrap: anywhere">{text}</dd>'


def summary(*pairs):
    return (
        f'<dl style="display: grid; grid-template-columns: minmax(7rem, max-content) minmax(0, 1fr); gap: 10px 24px; '
        f'max-width: 60rem; margin: 0">{"".join(pairs)}</dl>'
    )


STEPS = [
    ("Antes", "Antes de empezar"),
    ("Conservar", "Qué conservar"),
    ("Revisar", "Revisar"),
    ("Desinstalando", "Desinstalar"),
    ("Listo", "Listo"),
]


def guided(current, content):
    """The install wizard's page (aps/provisionador/www): header, steps on the left, content on the right."""
    items = ""
    for number, (target, label) in enumerate(STEPS, 1):
        here = target == current
        look = (
            f"background: {TINT}; color: {VD}; font-weight: 700"
            if here
            else f"color: {MUTED}"
        )
        items += (
            f'<li{" aria-current=" + chr(34) + "step" + chr(34) if here else ""} style="border-radius: 10px; {look}">'
            f'<a href="{target}.dc.html" style="display: flex; align-items: center; gap: 10px; padding: 8px 12px; color: inherit; text-decoration: none">'
            f'<span style="display: inline-grid; place-items: center; width: 26px; height: 26px; box-sizing: border-box; border-radius: 50%; border: 1px solid currentColor; font-size: 13.6px">{number}</span>{label}</a></li>'
        )
    return f"""
<div style="min-height: 100vh; display: flex; flex-direction: column; font: 15px/1.5 {BODY}; color: {INK}; background: {PAPER}">
<header style="display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; padding: 12px 20px; background: {V}; color: {PAPER}">
<span style="font: 600 19px {DISPLAY}">APS Conecta Gestión</span>
<span>Desinstalación</span>
<span style="margin-left: auto; font-style: italic">La salud que compartimos es la que mejora</span>
</header>
<div style="flex: 1; display: flex; flex-wrap: wrap">
<nav aria-label="Pasos de la desinstalación" style="flex: 1 0 260px; box-sizing: border-box; display: flex; flex-direction: column; padding: 12px; border-right: 1px solid {BORDER}; background: {WASH}">
<ol style="list-style: none; margin: 0; padding: 0">{items}</ol>
<p style="margin: auto 0 0; padding: 12px; font-size: 13px; color: {MUTED}">Huella SHA-256 del certificado<code style="display: block; margin-top: 4px; font-size: 12.8px; overflow-wrap: anywhere">4F:9A:1C:E2:07:B3:58:D1:6E:90:2B:C4:7F:35:A8:0D:91:EE:42:6B:F0:13:9C:77:58:AD:04:E6:2F:B9:81:3C</code></p>
</nav>
<main style="flex: 999 1 560px; min-width: 0; box-sizing: border-box; padding: 24px 32px 40px">{content}</main>
</div>
</div>
"""


def actions(*buttons):
    return f'<div style="display: flex; flex-wrap: wrap; gap: 8px; margin-top: 24px">{"".join(buttons)}</div>'


def link(label, target, look=PLAIN):
    return f'<a href="{target}.dc.html" style="{look}">{label}</a>'


BOARDS = {}

# 1 and 2: «Administración de la suite» (aps/suite/src), with the new section at the end.
SIDE = [
    "Vista general",
    "Administración de la suite",
    "Configuración básica",
    "Compartir",
    "Seguridad",
    "Registro",
]
MARK = (
    '<svg viewBox="8 5 48 48" width="34" height="34" aria-hidden="true"><path d="M32 12 L45 23 M32 12 L19 23 M45 23 L38 39 M19 23 L26 39 M38 39 L26 39 M38 39 L45 51 M26 39 L19 51" fill="none" stroke="#fff" stroke-width="1.6" stroke-linecap="round" opacity=".5"></path>'
    '<path d="M11 33 Q23 27 32 33 T53 30" fill="none" stroke="#f28f36" stroke-width="2" stroke-linecap="round"></path>'
    '<circle cx="45" cy="23" r="2.5" fill="#fff"></circle><circle cx="19" cy="23" r="2.5" fill="#fff"></circle><circle cx="38" cy="39" r="2.3" fill="#fff"></circle><circle cx="26" cy="39" r="2.3" fill="#fff"></circle><circle cx="45" cy="51" r="2.1" fill="#fff"></circle><circle cx="19" cy="51" r="2.1" fill="#fff"></circle>'
    '<path d="M32 7.2 L33.25 10.75 L36.8 12 L33.25 13.25 L32 16.8 L30.75 13.25 L27.2 12 L30.75 10.75 Z" fill="#f28f36"></path></svg>'
)
NCBTN = f"display: inline-block; font: 600 15px {BODY}; padding: 6px 16px; border-radius: 8px; border: 0; text-decoration: none; cursor: pointer; "
NCPLAIN, NCPRIMARY = (
    NCBTN + f"background: {TINT}; color: {VD}",
    NCBTN + f"background: {V}; color: {PAPER}",
)


def section(title, description, inner, last=False):
    line = "" if last else f"border-bottom: 1px solid {BORDER}; "
    return (
        f'<section style="{line}padding: 26px 30px"><h2 style="font: 600 20px/1.3 {DISPLAY}; letter-spacing: -.015em; margin: 0 0 6px">{title}</h2>'
        f'<p style="margin: 0 0 14px; max-width: 56rem; color: {MUTED}">{description}</p>{inner}</section>'
    )


def suite(button):
    side = "".join(
        f'<li style="padding: 9px 14px; border-radius: 8px; {"background: " + TINT + "; color: " + VD + "; font-weight: 700" if name == SIDE[1] else ""}">{name}</li>'
        for name in SIDE
    )
    apps = "".join(
        f'<span style="{NCPLAIN}">{name}</span>'
        for name in ("Estadística", "IA", "Recursos Humanos", "Territorio", "Tótem")
    )
    history = "".join(
        f'<li style="padding: 8px 0; border-bottom: 1px solid {BORDER}">{what}<div style="color: {MUTED}">{when_}</div></li>'
        for what, when_ in (
            ("La suite se actualizó a v1.5.0.", "Hoy, 02:41 · Sistema"),
            (
                "La ventana nocturna empieza a las 02:00.",
                "18 de diciembre, 09:12 · admin",
            ),
        )
    )
    return f"""
<header style="display: flex; align-items: center; gap: 12px; height: 50px; padding: 0 16px; color: {
        PAPER
    }; background: linear-gradient(90deg, {VD}, {V})">
{MARK}<span style="flex: 1; min-width: 0; font: 700 18px/1.25 {
        DISPLAY
    }; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">{CENTRE}</span>
<span aria-label="Cuenta: admin" role="img" style="display: grid; place-items: center; width: 32px; height: 32px; border-radius: 50%; background: {
        TINT
    }; color: {VD}; font-weight: 700">A</span>
</header>
<div style="display: flex; flex-wrap: wrap; margin: 0 8px 8px; border-radius: 12px; overflow: hidden; background: {
        PAPER
    }">
<nav aria-label="Administración" style="flex: 1 0 270px; box-sizing: border-box; padding: 16px 12px; border-right: 1px solid {
        BORDER
    }">
<p style="margin: 0 0 6px; padding: 0 14px; font-weight: 700">Administración</p>
<ul style="list-style: none; margin: 0; padding: 0">{side}</ul>
</nav>
<main style="flex: 999 1 560px; min-width: 0">
{
        section(
            "Actualizaciones",
            "Versión instalada: v1.5.0",
            f'<label style="display: flex; align-items: center; gap: 10px"><input type="checkbox" style="width: 18px; height: 18px; accent-color: {V}">Pausar las actualizaciones automáticas</label>',
        )
    }
{
        section(
            "Ventana nocturna",
            "Una vez al día la suite hace la copia de seguridad, se actualiza y se reinicia. Durante esa hora la suite se cierra y nadie puede usarla: elige una en que nadie trabaje.",
            f'<label style="font-weight: 600">Hora de tu centro<br><select style="font: inherit; margin-top: 4px; padding: 6px 10px; border: 1px solid #8b93a1; border-radius: 8px; background: {PAPER}"><option>02:00–03:00</option></select></label>',
        )
    }
{
        section(
            "Configuración de las aplicaciones",
            "Cada aplicación se configura en su propia página.",
            f'<div style="display: flex; flex-wrap: wrap; gap: 8px">{apps}</div>',
        )
    }
{
        section(
            "Historial",
            "Las actualizaciones de la suite y los últimos cambios hechos en esta página.",
            f'<ul style="list-style: none; margin: 0; padding: 0">{history}</ul>',
        )
    }
{
        section(
            "Desinstalar la suite",
            "Quita APS Conecta Gestión de este servidor. Se hace en el servidor mismo: el botón muestra los pasos y no elimina nada.",
            button,
            last=True,
        )
    }
</main>
</div>
"""


FRAME = f"font: 15px/1.5 {BODY}; color: {INK}; background: {VD}; min-height: 100vh; position: relative"
page(
    "Main",
    "1 · El botón en la suite",
    f'<div style="{FRAME}">{suite(link("Desinstalar la suite", "Boton", NCPLAIN))}</div>',
)

number = f"flex: none; display: grid; place-items: center; width: 26px; height: 26px; border-radius: 50%; background: {TINT}; color: {VD}; font-weight: 700"
item = lambda n, html: (
    f'<li style="display: flex; gap: 12px"><span style="{number}">{n}</span><div style="flex: 1; min-width: 0">{html}</div></li>'
)
dialog = f"""
<div style="{FRAME}">
<div aria-hidden="true">{suite(f'<span style="{NCPLAIN}">Desinstalar la suite</span>')}</div>
<div style="position: absolute; inset: 0; box-sizing: border-box; padding: 90px 16px 16px; background: rgba(0, 0, 0, .5)">
<div role="dialog" aria-labelledby="dialogo" style="box-sizing: border-box; max-width: 660px; margin: 0 auto; padding: 26px 30px; border-radius: 12px; background: {PAPER}; box-shadow: 0 8px 40px rgba(0, 0, 0, .3)">
<h2 id="dialogo" style="font: 600 22px/1.3 {DISPLAY}; letter-spacing: -.015em; margin: 0 0 6px">Desinstalar la suite</h2>
<p style="margin: 0 0 18px; color: {MUTED}">Se hace en el servidor, con una cuenta que pueda usar sudo. Aquí no se elimina nada.</p>
<ol style="list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 16px">
{item(1, "<strong>Avisa al personal.</strong> La suite se cierra para todos apenas empieza la desinstalación, y la dirección del centro deja de existir.")}
{item(2, f'<strong>Ejecuta este comando en el servidor:</strong><code style="display: block; margin-top: 8px; padding: 12px 14px; border-radius: 8px; background: {CANVAS}; {CODE}">sudo aps-conecta desinstalar</code>')}
{item(3, "<strong>Abre el enlace que aparece.</strong> Una página te pregunta qué conservar, te pide confirmar y muestra el avance.")}
</ol>
<p style="margin: 20px 0 0; padding: 12px 14px; border-radius: 8px; background: {WASH}; border: 1px solid {BORDER}">Última copia de seguridad: hoy a las 02:24, sin errores.<br>Ten a mano la hoja de recuperación si piensas volver a instalar la suite con sus datos.</p>
<div style="display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; margin-top: 22px">
{link("Cerrar", "Main", NCPLAIN)}
<button type="button" onClick="{{{{ copy }}}}" style="{NCPRIMARY}">{{{{ label }}}}</button>
</div>
</div>
</div>
</div>
"""
page(
    "Boton",
    "2 · Los pasos, al presionar el botón",
    dialog,
    {"copied": False},
    "return { label: this.state.copied ? 'Comando copiado' : 'Copiar el comando', copy: () => this.setState({ copied: true }) };",
    {"label": "Copiar el comando"},
)

# 3: the server's console.
T = "#d4bfff"
page(
    "Terminal",
    "3 · El comando en el servidor",
    f"""
<div style="min-height: 100vh; box-sizing: border-box; padding: 28px 36px; background: #1a0638; color: #f4f0fb; font: 15px/1.6 ui-monospace, Menlo, Consolas, monospace">
<h1 style="position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); margin: 0">El comando en el servidor</h1>
<p style="margin: 0; overflow-wrap: anywhere"><span style="color: {T}">admin@servidor:~$</span> curl -fsSL https://github.com/APS-Conecta/gestion-aio/releases/latest/download/install.sh | sudo bash</p>
<p style="margin: 18px 0 0">APS Conecta Gestión v1.5.0 está instalada en este servidor.</p>
<p style="margin: 14px 0 0 24px">1  Actualizar<br>2  Desinstalar<br>3  Salir</p>
<p style="margin: 14px 0 0">Elige una opción [1]: <strong style="color: {T}">2</strong></p>
<p style="margin: 22px 0 0">Todavía no se elimina nada: las preguntas se responden en el navegador.</p>
<p style="margin: 14px 0 0">Abre este enlace en un computador o teléfono conectado a la red del establecimiento:</p>
<p style="margin: 14px 0 0 24px"><a href="Antes.dc.html" style="color: {T}; overflow-wrap: anywhere">https://192.168.1.50:8081/#ejemplo-de-enlace-de-un-solo-uso</a></p>
<div role="img" aria-label="Código QR del enlace" style="display: grid; place-items: center; width: 150px; height: 150px; margin: 18px 0 0 24px; background: #fff; color: {INK}; text-align: center">Código QR<br>del enlace</div>
<p style="margin: 18px 0 0">El navegador advertirá que la conexión no es privada: el Provisionador usa un certificado propio y temporal. Continúa solo si la huella SHA-256 del certificado es:</p>
<p style="margin: 14px 0 0 24px; overflow-wrap: anywhere">4F:9A:1C:E2:07:B3:58:D1:6E:90:2B:C4:7F:35:A8:0D:91:EE:42:6B:F0:13:9C:77:58:AD:04:E6:2F:B9:81:3C</p>
<p style="margin: 14px 0 0">El enlace sirve una sola vez. Para obtener uno nuevo, vuelve a ejecutar el comando.</p>
</div>
""",
)

# 4 to 8: the guided page's five steps.
card = lambda title, lines: (
    f'<div style="flex: 1 1 280px; padding: 14px 18px; border: 1px solid {BORDER}; border-radius: 10px"><h2 style="font: 600 18px/1.3 {DISPLAY}; margin: 0 0 6px">{title}</h2>'
    f'<ul style="margin: 0; padding-left: 18px">{"".join("<li>" + line + "</li>" for line in lines)}</ul></div>'
)
GOES = card(
    "Se quita",
    [
        "La suite, sus aplicaciones y las cuentas del personal",
        "La dirección del centro, que queda libre",
        "Los modelos de «IA»",
        "Docker, solo si lo instaló la suite y nadie más lo usa",
    ],
)
STAYS = card(
    "No se toca",
    [
        "Los otros programas de este servidor",
        "Los discos: ninguno se formatea",
        "Los archivos y las copias, salvo que pidas eliminarlos",
    ],
)

page(
    "Antes",
    "4 · Antes de empezar",
    guided(
        "Antes",
        f"""
<h1 style="{H1}">Antes de empezar</h1>
<p style="{LEAD}">Vas a quitar APS Conecta Gestión de este servidor. Nada cambia hasta que presiones «Desinstalar» en el paso 3.</p>
<ul aria-label="Estado de este servidor" style="{ROWS}">
{row("Centro", CENTRE)}
{row("Dirección", NAME)}
{row("La suite", "Funciona", VD, weight=700)}
{row("Última copia de seguridad", "Hoy a las 02:24, sin errores", VD, weight=700)}
{row("Tareas en curso", "Ninguna", VD, weight=700)}
{row("Servicio de nombres", "Responde", VD, weight=700)}
</ul>
<div style="display: flex; flex-wrap: wrap; gap: 16px; max-width: 46rem; margin-top: 24px">{GOES}{STAYS}</div>
<h2 style="{H2}">Haz esto primero</h2>
<ol style="max-width: 46rem; margin: 8px 0 0; padding-left: 20px">
<li>Avisa al personal: perderá el acceso apenas empiece la desinstalación.</li>
<li>Descarga los registros que el centro deba guardar y que solo se leen dentro de la suite, como los de Recursos Humanos y Estadística.</li>
<li>Detén los tótems y las pantallas de sala: dejarán de funcionar.</li>
</ol>
{actions(link("Continuar", "Conservar", PRIMARY), link("Salir sin desinstalar", "Main"))}
""",
    ),
)

choice = lambda group, flag, handler, title, text, colour=INK: (
    f'<label style="display: flex; align-items: flex-start; gap: 10px; padding: 10px 0; border-bottom: 1px solid {BORDER}">'
    f'<input type="radio" name="{group}" checked="{{{{ {flag} }}}}" onChange="{{{{ {handler} }}}}" style="flex: none; width: 18px; height: 18px; margin: 3px 0 0; accent-color: {V}">'
    f'<span><strong style="color: {colour}">{title}</strong><br><span style="color: {MUTED}">{text}</span></span></label>'
)
fieldset = lambda legend, inner: (
    f'<fieldset style="max-width: 46rem; margin: 26px 0 0; padding: 0; border: 0"><legend style="font: 600 20px/1.3 {DISPLAY}; padding: 0">{legend}</legend>{inner}</fieldset>'
)

page(
    "Conservar",
    "5 · Qué conservar",
    guided(
        "Conservar",
        f"""
<h1 style="{H1}">Qué conservar</h1>
<p style="{
            LEAD
        }">Si no cambias nada, se conserva todo. Puedes corregir tus respuestas hasta que presiones «Desinstalar».</p>
{
            fieldset(
                "Archivos del personal",
                f'<p style="margin: 4px 0 6px; color: {MUTED}">184 GB en el disco {DISK}</p>'
                + choice(
                    "archivos",
                    "keepFiles",
                    "onKeepFiles",
                    "Conservar los archivos",
                    "Quedan en una carpeta normal, que se abre sin la suite, junto con una copia de la base de datos.",
                )
                + choice(
                    "archivos",
                    "dropFiles",
                    "onDropFiles",
                    "Eliminar los archivos",
                    "No se podrán recuperar. En el paso siguiente te pediremos escribir «Eliminar».",
                ),
            )
        }
{
            fieldset(
                "Copias de seguridad",
                f'<p style="margin: 4px 0 6px; color: {MUTED}">31 copias en el disco {DISK}</p>'
                + choice(
                    "copias",
                    "keepCopies",
                    "onKeepCopies",
                    "Conservar las copias",
                    "Con ellas puedes volver a instalar la suite con todos sus datos. Su clave queda al lado, en un archivo que solo lee la administración del servidor: quien se lleve el disco podrá abrirlas.",
                )
                + choice(
                    "copias",
                    "dropCopies",
                    "onDropCopies",
                    "Eliminar las copias",
                    "Tiene su propia confirmación en el paso siguiente.",
                ),
            )
        }
{
            when(
                "keepCopies",
                fieldset(
                    "Última copia",
                    f'<label style="display: flex; align-items: flex-start; gap: 10px; padding: 10px 0"><input type="checkbox" checked="{{{{ last }}}}" onChange="{{{{ onLast }}}}" style="flex: none; width: 18px; height: 18px; margin: 3px 0 0; accent-color: {V}"><span><strong>Hacer una última copia antes de desinstalar</strong><br><span style="color: {MUTED}">Guarda lo que el personal hizo hoy. La suite se cierra mientras se hace.</span></span></label>',
                ),
                True,
            )
        }
{
            when(
                "nothing",
                f'<p role="status" style="max-width: 46rem; margin: 18px 0 0; color: {ERR}; font-weight: 700">Vas a eliminar los archivos y las copias. No quedará nada del centro en este servidor y no habrá forma de recuperarlo.</p>',
                False,
            )
        }
{
            actions(
                f'<a href="{{{{ next }}}}" style="{PRIMARY}">Continuar</a>',
                link("Volver", "Antes"),
            )
        }
""",
    ),
    {"files": True, "copies": True, "last": True},
    """const { files, copies, last } = this.state;
return {
keepFiles: files, dropFiles: !files, keepCopies: copies, dropCopies: !copies, last, nothing: !files && !copies,
onKeepFiles: () => this.setState({ files: true }), onDropFiles: () => this.setState({ files: false }),
onKeepCopies: () => this.setState({ copies: true }), onDropCopies: () => this.setState({ copies: false }),
onLast: () => this.setState({ last: !last }),
next: files && copies ? 'Revisar.dc.html' : 'RevisarBorrar.dc.html',
};""",
    {
        "keepFiles": True,
        "dropFiles": False,
        "keepCopies": True,
        "dropCopies": False,
        "last": True,
        "nothing": False,
        "next": "#",
    },
)

field = lambda label, value, handler, place: (
    f'<label style="display: flex; flex-direction: column; gap: 4px; max-width: 24rem; margin-top: 18px; font-weight: 600">{label}'
    f'<input value="{{{{ {value} }}}}" onInput="{{{{ {handler} }}}}" autocomplete="off" spellcheck="false" placeholder="{place}" style="font: inherit; font-weight: 400; padding: 8px 10px; border: 1px solid #8b93a1; border-radius: 10px; color: inherit"></label>'
)
ACCESS = (
    '<p style="max-width: 46rem; margin: 24px 0 0; font-weight: 700">El personal pierde el acceso a la suite apenas presiones «Desinstalar».</p>'
    + field(
        "Para desinstalar la suite, escribe: Desinstalar",
        "word",
        "onWord",
        "Desinstalar",
    )
)
PLAIN_JS = "const plain = (text) => text.trim().toLowerCase();"
GO = when("ready", link("Desinstalar", "Desinstalando", DANGER), False) + when(
    "waiting",
    f'<button type="button" disabled style="{DANGER + OFF}">Desinstalar</button>',
    True,
)

page(
    "Revisar",
    "6 · Revisar",
    guided(
        "Revisar",
        f"""
<h1 style="{H1}">Revisar</h1>
<p style="{
            LEAD
        }">Esto es lo que pasará. Cuando presiones «Desinstalar», el servidor hace todo solo.</p>
{
            summary(
                pair("Última copia", "Se hace primero, antes de quitar nada."),
                pair(
                    "Dirección", f"{NAME} queda libre: otra instalación podrá usarla."
                ),
                pair(
                    "Archivos del personal",
                    f"Se conservan: 184 GB en el disco {DISK}, carpeta {KEPT}/archivos.",
                ),
                pair(
                    "Copias de seguridad",
                    f"Se conservan con su clave en el mismo disco, carpeta {KEPT}/copias.",
                ),
                pair(
                    "Suite",
                    "Se quitan las aplicaciones, las cuentas, los modelos de «IA» y sus servicios.",
                ),
                pair(
                    "Disco", f"{DISK} sigue conectado, porque guarda lo que conservas."
                ),
                pair(
                    "Docker",
                    "Se quita: lo instaló la suite y ningún otro programa lo usa.",
                ),
            )
        }
{ACCESS}
{actions(GO, link("Volver", "Conservar"))}
""",
    ),
    {"word": ""},
    PLAIN_JS
    + "\nconst { word } = this.state;\nconst ready = plain(word) === 'desinstalar';\nreturn { word, ready, waiting: !ready, onWord: (e) => this.setState({ word: e.target.value }) };",
    {"word": "", "ready": False, "waiting": True},
)

log = lambda *lines: (
    f'<h2 style="{H2}">Registro de la desinstalación</h2><ol aria-label="Registro de la desinstalación" style="list-style: none; max-width: 60rem; margin: 12px 0 0; padding: 8px 12px; border: 1px solid {BORDER}; border-radius: 10px; font-size: 13.6px">'
    + "".join(
        f'<li><time style="color: {MUTED}">{at}</time> {text}</li>'
        for at, text in lines
    )
    + "</ol>"
)
WORK = [
    "Hacer la última copia",
    "Liberar la dirección",
    "Apartar los archivos y las copias",
    "Quitar la suite",
    "Quitar los servicios y las carpetas",
    "Quitar Docker",
    "Revisar que no quede nada",
]

page(
    "Desinstalando",
    "7 · Desinstalar",
    guided(
        "Desinstalando",
        f"""
<h1 style="{H1}">Desinstalando</h1>
<p style="{
            LEAD
        }">No apagues el servidor. Puedes cerrar esta página: la desinstalación sigue sola, y el mismo comando te da un enlace nuevo para volver.</p>
<ul aria-label="Avance de la desinstalación" style="{ROWS}">
{
            "".join(
                step(
                    name,
                    "Completado" if i < 3 else "En curso" if i == 3 else "Pendiente",
                )
                for i, name in enumerate(WORK)
            )
        }
</ul>
{
            log(
                ("18:02:11", "La suite se cerró para el personal."),
                ("18:02:40", "Haciendo la última copia de seguridad."),
                ("18:09:57", "La última copia terminó sin errores."),
                ("18:10:03", f"Se liberó el nombre de {CENTRE}."),
                ("18:10:05", f"Los archivos y las copias quedaron en {KEPT}."),
                ("18:10:21", "Quitando los contenedores de la suite: 14 de 21."),
            )
        }
""",
    ),
)

page(
    "Listo",
    "8 · Listo",
    guided(
        "Listo",
        f"""
<h1 style="{H1}">Listo</h1>
<p style="{LEAD}">APS Conecta Gestión ya no está en este servidor. Se revisó de nuevo y no quedó nada de la suite, salvo lo que elegiste conservar.</p>
<h2 style="{H2}; margin-top: 0">Lo que conservaste</h2>
<p style="margin: 4px 0 0; color: {MUTED}">Disco {DISK}, carpeta <code style="{CODE}; color: {INK}">{KEPT}</code></p>
<ul aria-label="Lo que se conservó" style="{ROWS}">
{row("Archivos del personal, 184 GB", "archivos")}
{row("Copia de la base de datos", "base-de-datos.sql")}
{row("Copias de seguridad, 32", "copias")}
{row("Clave de las copias", "clave-de-las-copias.txt")}
{row("Qué es cada cosa", "LEEME.txt")}
</ul>
<h2 style="{H2}">Lo que se quitó</h2>
<ul aria-label="Lo que se quitó" style="{ROWS}">
{row("La suite, sus aplicaciones y sus servicios", "Quitados", VD, weight=700)}
{row("La dirección " + NAME, "Libre", VD, weight=700)}
{row("Docker", "Quitado", VD, weight=700)}
{row("Lo que no se pudo quitar", "Nada", VD, weight=700)}
</ul>
<h2 style="{H2}">Si quieres volver a usar la suite</h2>
<p style="max-width: 46rem; margin: 6px 0 0">Ejecuta el comando de instalación, elige «Restaurar una copia» e indica la carpeta de las copias y su clave.</p>
{actions(f'<button type="button" style="{PRIMARY}">Descargar el informe</button>')}
<p style="max-width: 46rem; margin: 12px 0 0; color: {MUTED}">El informe también quedó en la carpeta, como informe.txt. Esta página es lo último que se quita: se cierra sola en 30 minutos.</p>
""",
    ),
)

# 9 to 12: the other paths.
page(
    "RevisarBorrar",
    "9 · Revisar, si pediste eliminar todo",
    guided(
        "Revisar",
        f"""
<h1 style="{H1}">Revisar</h1>
<p style="{
            LEAD
        }">Pediste eliminar los archivos y las copias. Después de presionar «Desinstalar» no hay vuelta atrás.</p>
{
            summary(
                pair(
                    "Archivos del personal",
                    f"Se eliminan: 184 GB en el disco {DISK}.",
                    ERR,
                ),
                pair(
                    "Copias de seguridad",
                    f"Se eliminan: 31 copias en el disco {DISK}. La última es de hoy a las 02:24.",
                    ERR,
                ),
                pair(
                    "Dirección", f"{NAME} queda libre: otra instalación podrá usarla."
                ),
                pair(
                    "Suite",
                    "Se quitan las aplicaciones, las cuentas, los modelos de «IA» y sus servicios.",
                ),
                pair("Disco", f"{DISK} se desconecta. No se formatea."),
                pair(
                    "Docker",
                    "Se quita: lo instaló la suite y ningún otro programa lo usa.",
                ),
            )
        }
<p style="max-width: 46rem; margin: 18px 0 0; padding: 12px 14px; border: 1px solid {
            BORDER
        }; border-radius: 10px; background: {
            WASH
        }">Es una eliminación normal, no un borrado seguro. Si el disco va a salir del centro, haz que lo destruyan o lo limpien por completo.</p>
{field("Para eliminar los archivos, escribe: Eliminar", "files", "onFiles", "Eliminar")}
{field("Para eliminar las copias, escribe: Eliminar", "copies", "onCopies", "Eliminar")}
{ACCESS}
{actions(GO, link("Volver", "Conservar"))}
""",
    ),
    {"files": "", "copies": "", "word": ""},
    PLAIN_JS
    + """
const { files, copies, word } = this.state;
const ready = plain(files) === 'eliminar' && plain(copies) === 'eliminar' && plain(word) === 'desinstalar';
return { files, copies, word, ready, waiting: !ready,
onFiles: (e) => this.setState({ files: e.target.value }), onCopies: (e) => this.setState({ copies: e.target.value }), onWord: (e) => this.setState({ word: e.target.value }) };""",
    {"files": "", "copies": "", "word": "", "ready": False, "waiting": True},
)

page(
    "SuiteDanada",
    "10 · Si la suite está dañada",
    guided(
        "Antes",
        f"""
<h1 style="{H1}">Antes de empezar</h1>
<p style="{LEAD}">La suite no funciona, pero se puede desinstalar igual. Nada cambia hasta que presiones «Desinstalar» en el paso 3.</p>
<ul aria-label="Estado de este servidor" style="{ROWS}">
{row("Centro", CENTRE)}
{row("Dirección", NAME)}
{row("La suite", "No responde", ERR, "La base de datos no inicia, así que no se puede hacer una última copia.", 700)}
{row("Última copia de seguridad", "23 de diciembre a las 02:24", WARN, "Lo que el personal guardó después solo está en los archivos.", 700)}
{row("Tareas en curso", "Ninguna", VD, weight=700)}
{row("Servicio de nombres", "Responde", VD, weight=700)}
</ul>
<h2 style="{H2}">Qué puedes hacer</h2>
<ul style="max-width: 46rem; margin: 8px 0 0; padding-left: 20px">
<li><strong>Repararla primero.</strong> Ejecuta <code style="{CODE}">sudo aps-conecta</code> en el servidor y vuelve a esta página. Así alcanzas a hacer la última copia.</li>
<li><strong>Seguir sin última copia.</strong> Los archivos se conservan. Si quieres eliminarlos, te pediremos escribir «Eliminar».</li>
</ul>
{actions(link("Revisar de nuevo", "Antes", PRIMARY), link("Seguir sin última copia", "Conservar"), link("Salir sin desinstalar", "Main"))}
""",
    ),
)

page(
    "SinDireccion",
    "11 · Si la dirección no se puede liberar",
    guided(
        "Desinstalando",
        f"""
<h1 style="{H1}">Desinstalación en pausa</h1>
<p style="{LEAD}">No se ha eliminado nada. La suite está cerrada mientras decides.</p>
<ul aria-label="Avance de la desinstalación" style="{ROWS}">
{step(WORK[0], "Completado")}
{step(WORK[1], "No se completó", "El servicio de nombres de APS Conecta no responde. Revisa la conexión a internet del servidor.")}
{"".join(step(name, "Pendiente") for name in WORK[2:])}
</ul>
<h2 style="{H2}">Si sigues sin liberarla</h2>
<p style="max-width: 46rem; margin: 6px 0 0">{NAME} quedará ocupada y ninguna instalación podrá usarla, tampoco una nueva de este centro, hasta que APS Conecta la libere.</p>
{actions(link("Reintentar", "Desinstalando", PRIMARY), link("Seguir sin liberarla", "Desinstalando"), link("Cancelar y volver a abrir la suite", "Main"))}
""",
    ),
)

page(
    "Personal",
    "12 · Lo que ve el personal",
    f"""
<div style="min-height: 100vh; box-sizing: border-box; display: grid; place-items: center; padding: 24px; background: {WASH}; color: {INK}; font: 16px/1.5 {BODY}">
<main style="box-sizing: border-box; max-width: 34rem; padding: 32px; background: {PAPER}; border: 1px solid {BORDER}; border-top: 6px solid {V}; border-radius: 8px">
<h1 style="margin: 0 0 14px; color: {VD}; font: 700 30px/1.2 {DISPLAY}">Esta suite se cerró</h1>
<p style="margin: 0 0 14px">APS Conecta Gestión se está quitando de este centro y no volverá a abrir en esta dirección.</p>
<p style="margin: 0; color: {MUTED}">Si necesitas un archivo, pídeselo a quien administra el servidor.</p>
</main>
</div>
""",
)

(OUT / "boards.json").write_text(
    json.dumps(BOARDS, ensure_ascii=False), encoding="utf-8"
)
print(len(BOARDS), "artboards")
