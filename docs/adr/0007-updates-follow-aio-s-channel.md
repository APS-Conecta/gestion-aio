<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 7. Updates follow AIO's channel

Accepted, 2026-12-23 (spec #302, ticket #338). Amended 2026-12-25 (spec #408, ticket #422): the one way back. Amended
2026-12-27 (ticket #308): the Intranet's permissions.

## Context

A server moved to a new Suite release only when someone reran the one command in its console. That run re-applied the
suite's settings and undid what the administrator had changed, deleted the previous release's files, had no way back and
needed a person to open the wizard link. Store apps updated on two schedules, and a store app could replace one of ours
that shares its id. AIO already runs a nightly job: backup, master container update, container updates, start.

## Decision

- Servers update through AIO's own nightly job, not an update engine of ours. The master container's tag is the
  [Channel](../../CONTEXT.md): `stable` for establishments, `ci` for the test server.
- A Suite release is one tested set of signed images pinned by digest; our thin Nextcloud image carries our apps at the
  pin file's versions, the theme and the Suite app, which installs or upgrades them at start.
- The Suite app owns the suite's Nextcloud settings in versioned steps. A step changes a setting only while it holds the
  value the suite set before; a repair step after every update sets the short [Safety list](../../CONTEXT.md) again
  (antivirus, audit log, no «Recordarme», the APS brand). AIO's nightly backup is not on it: the Suite app cannot turn
  that backup on or off. Two steps are exceptions. `0019-welcome` gives back the permissions the suite declares in the
  Intranet at every update, for IntraVox reaches its pages and staff edit them through those, and keeps the ones an
  administrator gave other groups. `0015-team-folder-search` turns on the search of the team folders' documents once,
  even where it is saved as off, because the provider's settings page saves every option with the one changed. An
  administrator who turns it off afterwards keeps it off.
- The Suite app may change these of AIO's settings: `automatic_updates` (the pause), `daily_backup_time` (the start of
  the ventana nocturna) and four [Components](../../CONTEXT.md), `talk`, `eurooffice`, `clamav` and `fulltextsearch`, on
  or off. Only an administrator makes these changes, in «Administración de la suite», and the Suite app sends them with
  AIO's token to AIO's route `/api/aps/settings`, on its private Docker network. AIO refuses all of them on a server
  without a daily backup, and refuses to turn a Component on where the server has less than the installer's own least
  memory or CPU cores, or another architecture, and full-text search where AIO runs without seccomp. Every other setting
  of AIO is read only for the Suite app.
- AIO's configuration alone holds which Components are on, and the choice that waits. The night applies the choice once
  its backup has stopped the suite: a switch turned by day would leave a container that AIO no longer stops. The install
  turns every Component on once; an upgrade, and the wizard on a Restored server, read AIO's switches and keep them.
- A nightly release run publishes «Latest» only when every check passes. `stable` moves one day later, or the same night
  when the owner marks the release urgent, and never moves back: a release found bad after it moved is followed by an
  urgent fix.
- Only the release workflow, in a protected environment, moves `stable`.
- One exception goes back, on one server and never on the channel: after an update that left the suite down,
  `sudo aps-conecta` restores the whole data of the backup made just before that update together with the images of the
  release that made it, never one without the other. It needs both on the server and the centre's name typed. The
  server then skips the release that failed until the channel names a newer one.
- The pin file is the only list of the apps, and the image holds each at its pinned version: a server keeps no record of
  the versions installed.
- The one command run again with a newer release starts AIO's nightly job at once: it makes the job's lock file while it
  has the suite, and starts the mastercontainer again. It installs and configures nothing itself.

## Considered Options

- Our own update engine on the host (the host timers and the one command rerun): rejected. It needs a person, duplicates
  what AIO's job does, and cannot keep an administrator's changes.
- Moving `stable` back to an older release: rejected. A server cannot go back to older images over the data a newer
  release changed, so the fix goes forward.
- Going back by the images alone, or by the data alone: rejected for the same reason. Older images may not read the
  data, and the failed release would change the restored data in the same way.

## Consequences

- A fix or a security patch reaches an establishment without anyone running a command, and no server runs a combination
  of versions we did not test.
- The keep-list grows as little as possible: AIO is changed through its settings wherever possible.
- A bad release reaches establishments only after the day on the test server, unless it was urgent.
