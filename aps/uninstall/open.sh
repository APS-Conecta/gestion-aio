#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
# Opens the uninstall's page on this server, outside Docker, and prints its One-time link; run by the one command, from its
# release's bundle, and by «sudo aps-conecta desinstalar», from the mastercontainer's image, each from a copy of its own
# that it then removes. The page runs from another copy, in the server's memory, as a systemd service that nothing starts
# again: when it ends, however it ends, the packages that the one command added for it go (packages.sh), if the uninstall
# got to its end, and then its copy. With the page open already, this only prints another link, to the
# step where it is: an uninstall under way (run.py keeps `removing` meanwhile) goes on by itself or, with something written
# in that file, waits for an answer.
set -euo pipefail
UNIT=aps-uninstall
FOLDER=/run/$UNIT
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fail() { printf '\nError: %s\n' "$*" >&2; exit 1; }

if ! systemctl is-active --quiet "$UNIT.service"; then
  mkdir -m 700 "$FOLDER" || fail "la página se está abriendo o cerrando. Espera un momento y vuelve a ejecutar el comando."
  if ! { cp -R "$here/." "$FOLDER/" \
      && systemd-run --quiet --collect --unit "$UNIT" --description "APS Conecta Gestión: página de desinstalación" \
        --property "TimeoutStopSec=1800" --property "ExecStopPost=-/bin/bash $FOLDER/uninstall/packages.sh last $FOLDER/last" \
        --property "ExecStopPost=/bin/rm -rf $FOLDER" /usr/bin/python3 -B "$FOLDER/uninstall/uninstall.py" serve; }; then
    rm -rf "$FOLDER"
    fail "no se pudo abrir la página de desinstalación. No se desinstaló nada."
  fi
fi
if [ -s "$FOLDER/removing" ]; then
  printf '\n%s\n\n' "La desinstalación está en pausa y espera tu respuesta en el navegador. No apagues el servidor."
elif [ -e "$FOLDER/removing" ]; then
  printf '\n%s\n\n' "La desinstalación está en curso y sigue sola. No apagues el servidor."
else
  printf '\n%s\n\n' "Todavía no se elimina nada: las preguntas se responden en el navegador."
fi
python3 -B "$FOLDER/uninstall/uninstall.py" link
