<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 9. The suite is removed only by its own names, and what is kept is set aside where no installation looks

Accepted, 2026-12-27 (spec #642, tickets #645, #648, #653 and #721). Amended 2026-12-31 (spec APS-Conecta/ia#309, ticket #775).

## Context

The uninstall deletes as root on servers that APS Conecta does not own. They may run other programs, in Docker too, and
their disks hold the staff's files and the backups. A deletion that is one name too wide cannot be taken back. A folder
left where the suite kept it would be taken up by the next installation, or refused by it.

## Decision

- `aps/uninstall/names.py` lists each container, volume, network, image, service, file and folder of the suite by its
  whole name, those of every release since v1.0.0 included. `test_names.py` compares the lists with the code that makes
  each thing, so one added to the suite and not to the lists fails the build.
- Each deletion names one thing. No pattern, prefix or label chooses what goes, and no `prune` runs: an image that only
  looks like the suite's stays. A folder is removed only if it is a real folder at its own path with no other disk
  mounted inside it.
- A folder that goes with all it holds is looked into first, for the disk's own mount may put the suite's places for
  backups inside it: a Borg repository there that the suite's key opens is kept or deleted as the other backups are, and
  one that it does not open, or what an earlier uninstall kept, stays with the folders above it. `not_to_lose` in
  `aps/uninstall/machine.py` finds them, once for the plan and again as `remove_folder` removes. What Docker's volumes,
  images and containers hold is left out of the plan: it goes or stays by the name of each.
- Docker and the packages that came with the suite go by the Installed record alone, and without one they stay. Docker
  goes when it holds nothing else, and a package when apt's own simulation takes no other that the record does not name.
  They are purged by name: never `autoremove`.
- What the wizard added for an NVIDIA card (ADR 0006) goes by the record too: the packages, NVIDIA's list with its key and
  its limits, Debian's components that were off, and the card's runtime in Docker's settings, where the rest stays as it
  is. A package that it asked apt for by name has the state `card`, for apt marks it as one that somebody asked for. An
  update of the driver or the kernel brings others of the same branch, which go with it. All of it stays while a
  container of another program has the card. The wizard brings no kernel: a server that starts with it could not lose it.
- What the lists do not hold, or cannot be removed, stays, and the report names it. A volume where people may have put
  something of their own goes only when it is empty, and so does the `aps-conecta/copias` folder on each disk mounted
  under `/mnt/aps-conecta`, worked out from the mounts and not listed, with those that `disco` numbers beside it.
- What is kept is moved, never copied, before the first deletion, to `aps-conecta/conservado-<date>-<centre>` at the
  root of the filesystem that holds it, or under `/srv` when that is the system's own. Where that `aps-conecta` is a folder
  that the uninstall removes, as on a disk mounted at `/opt` or `/var/lib`, it goes to `aps-conecta-conservado` beside it:
  `place_for` in `aps/uninstall/machine.py` asks it of every folder in the lists. The backup and the suite's
  disks use none of those paths, and the wizard only reads the backups there, to restore one. If the move is not possible,
  nothing is deleted and what was changed goes back; only a centre's name that was released stays so, which is why the
  move is checked before it is.
- A database that gives no copy does not stop the uninstall, for a suite may be uninstalled because it broke. The last
  export that AIO made of it and its own folder are moved instead, once it is stopped, so whoever knows PostgreSQL can
  still read it. One that is stopped is started first, unless its container would then empty the folder.
- The staff's files and the backups are deleted only if the person asks for it, with a word for each that the server
  checks, and once what is kept is safe. The files go from the folder that Nextcloud has them in, and their mark goes
  last, so that a deletion that was cut is found and ended. A repository goes if AIO's settings name it or if the suite's
  key opens it; any other is another server's, and stays. On another computer Borg deletes it, before the keys go here.
- The suite's disks are the lines of `/etc/fstab` that mount a filesystem by its UUID at `/mnt/aps-conecta/<UUID>`,
  whatever their options are now. One without anything kept on it loses its mount, that line and its mount point. No disk
  is formatted, and any other disk is left alone.
- The steps are one list, `ORDER` in `aps/uninstall/run.py`, each in a file of its own.
- An uninstall that is cut goes on from its memory, `/var/lib/aps-uninstall`: the answers, the step, what was found and
  what takes each change back, written before each change, with a copy of the uninstall's code. It holds no key and no
  password. Its presence means that an uninstall is half way, so the one command and the launcher ask nothing else first,
  neither Docker nor the internet. A step runs again over what it had done, and looks at the server anew.
- Nothing goes on by itself after a cut: somebody opens the link. Before the first stop, no container and no service of
  the suite is left to start with the server, so it does not open half removed; a cancelled uninstall puts that back.
- Before it goes on, the mastercontainer must be the one it began with and what is kept must be there: another All-in-One
  that came meanwhile has the suite's names, and a disk may not have come back. Until then it waits.

## Considered Options

- Remove whatever starts with `nextcloud-aio-`, or has the suite's label: shorter, and it would take another AIO's
  things, or a container that somebody made beside the suite.
- `docker system prune`: it removes any stopped container and unused image of the server's other programs.
- Leave the files and the backups where they are: the next installation finds the old folder on the disk.
- Delete a repository's folder on another computer with a command over SSH: the account there may allow Borg alone.
- Go on with a service that starts with the server: a deletion that nobody watches, on a server that just failed.
- Copy them: it needs as much free space again, and takes hours for what a move does at once.

## Consequences

- A container, volume, image or service added to the suite is added to `names.py` in the same change, and a name the suite
  stops using stays there while a server may still have it.
- Files and backups on different disks are kept in one folder on each.
- A disk with something kept stays mounted, with its line in `/etc/fstab`, what an earlier uninstall kept included.
- This server's key stays authorised on another computer: the report says where to take it out.
- After a cut the staff see no page at the suite's address, for the front that says that it was closed does not start.
- The backups' key is beside them, in a file only root reads: whoever takes the disk can open them. The page says so.
