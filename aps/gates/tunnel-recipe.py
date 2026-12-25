# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The console that prints the One-time link prints the SSH tunnel recipe beside it (#211): the Provisionador's
`print_link` calls aps/provisionador/tunnel.py's `recipe`, and the bootstrap prints its link through that
command, so an operator on another network reads how to reach the wizard on both.
"""

import argparse
import ast
import re
import sys
from pathlib import Path

PROVISIONADOR = "aps/provisionador/provisionador.py"
BOOTSTRAP = "aps/bootstrap/install.sh"
BOOTSTRAP_PRINT = re.compile(r"(?ms)^print_link\(\) \{$(.*?)^\}$")
LINK_COMMAND = 'provisionador.py" link'


def recipe_printed(source):
    """Whether `print_link` prints what `tunnel.recipe` returns."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef) and node.name == "print_link":
            return any(
                isinstance(call, ast.Call)
                and ast.unparse(call.func) == "print"
                and any(
                    ast.unparse(arg).startswith("tunnel.recipe(") for arg in call.args
                )
                for call in ast.walk(node)
            )
    return False


def problems(repo):
    """What breaks the rule, one line each."""
    found = []
    if not recipe_printed((repo / PROVISIONADOR).read_text(encoding="utf-8")):
        found.append(
            f"{PROVISIONADOR}: print_link prints the One-time link without the SSH tunnel recipe"
            " (tunnel.recipe)"
        )
    body = BOOTSTRAP_PRINT.search((repo / BOOTSTRAP).read_text(encoding="utf-8"))
    if not (body and LINK_COMMAND in body[1]):
        found.append(
            f"{BOOTSTRAP}: print_link does not print the One-time link through `provisionador.py link`,"
            " which carries the SSH tunnel recipe"
        )
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    found = problems(Path(parser.parse_args().repo).resolve())
    if found:
        print("tunnel recipe:\n" + "\n".join(found))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
