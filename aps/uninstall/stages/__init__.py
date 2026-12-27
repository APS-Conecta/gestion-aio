# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The uninstall's steps, which aps/uninstall/run.py runs in its ORDER. Each is a module with its NAME on the page, empty
for one that has no row there, and run(work), which does it over that file's Work: `work.say` writes a line of the log,
`work.undo` notes what takes back a change, `work.pause` asks the person, and `work.attempt` and `work.remove_all` remove,
only with what is kept safe (`work.safe`). Until the address is released or something is removed (`work.final`), a step
that raises stops the uninstall and every change is taken back; from then on what fails is told in the report and the
rest goes on. A step can be run again: it does what is left to do."""
