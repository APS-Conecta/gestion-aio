# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Takes the NVIDIA card's runtime, which the wizard added (provisionador/nvidia.py), out of Docker's settings and leaves
the rest of them as it is. The wizard runs it when what it installs fails, and the uninstall imports it:
  runtime.py <added|created> <file>   `created`: the file was made for the runtime, and goes when nothing else is in it"""

import json
import os
import shutil
import sys
from pathlib import Path


def remove(state, file):
    if not file.exists():
        return
    settings = json.loads(file.read_text(encoding="utf-8"))
    held = settings.get("runtimes", {})
    if held.pop("nvidia", None) is None:
        return
    if not held:
        del settings["runtimes"]
    if not settings and state == "created":
        file.unlink()
        return
    # whole or not at all if the power fails: Docker does not start with half of it
    new = file.with_name(f".{file.name}.new")
    with open(new, "w", encoding="utf-8") as written:
        json.dump(settings, written, indent=4, ensure_ascii=False)
        written.flush()
        os.fsync(written.fileno())
    shutil.copymode(file, new)
    os.replace(new, file)


if __name__ == "__main__":
    remove(sys.argv[1], Path(sys.argv[2]))
