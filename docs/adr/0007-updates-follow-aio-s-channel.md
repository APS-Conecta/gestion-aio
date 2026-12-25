<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 7. Updates follow AIO's channel

Accepted, 2026-12-23 (spec #302, ticket #338).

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
  (antivirus, audit log, no «Recordarme», the APS brand). AIO's nightly backup is not on it: with its token the Suite
  app can only read AIO's settings. One step is an exception: `0015-team-folder-search` turns on the search of the team
  folders' documents once, even where it is saved as off, because the provider's settings page saves every option with
  the one changed. An administrator who turns it off afterwards keeps it off.
- A nightly release run publishes «Latest» only when every check passes. `stable` moves one day later, or the same night
  when the owner marks the release urgent, and never moves back: a release found bad after it moved is followed by an
  urgent fix.
- Only the release workflow, in a protected environment, moves `stable`.
- The Suite manifest and the lock file are replaced by the pin file and the image, and go at the end of the port.

## Considered Options

- Our own update engine on the host (the host timers and the one command rerun): rejected. It needs a person, duplicates
  what AIO's job does, and cannot keep an administrator's changes.
- Moving `stable` back to an older release: rejected. A server cannot go back to older images than the ones it runs, so
  the fix goes forward.

## Consequences

- A fix or a security patch reaches an establishment without anyone running a command, and no server runs a combination
  of versions we did not test.
- The keep-list grows as little as possible: AIO is changed through its settings wherever possible.
- A bad release reaches establishments only after the day on the test server, unless it was urgent.
