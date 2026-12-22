<!-- aps-agent-rules: start f55540fc5da9596de29fe4dbb6eaa3faaa0cceb9; generated, edit in APS-Conecta/.github -->
<!-- SPDX-FileCopyrightText: 2026 APS Conecta -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# AGENTS.md: APS-Conecta/gestion-aio

These shared rules are written once in APS-Conecta/.github. The rules of this repo alone sit under "This repo", below the block.

- Language: code, identifiers, comments, tests, commits, PRs and issues are English. Text a person reads is Spanish (es-CL) in «tú». Domain terms keep the spelling `CONTEXT.md` gives them.
- Names: a shipped table, column, route, operation id or API field is never renamed; anything else is renamed only in code the change already touches.
- Change: the smallest change that fixes the root cause. DRY, KISS, YAGNI, SOLID.
- Gate: before a PR, run what CI runs (the "This repo" section lists the commands). A step not run is named in the PR, never reported as passed. Never weaken a gate; fix the input.
- Never hand-edit lockfiles, generated files, or dependency lists outside a ticket that names the dependency.
- One ticket per PR, holding every change its description claims; under 50 added lines of hand-written source (deleted lines don't count; generated output, upstream syncs and text-only rewrites excluded). A text-only rewrite changes only text a person reads (strings, prose and the tests that assert that text), never logic, names or structure.
- Commits and PR titles: English Conventional Commits; trailer `Assisted-by: <agent>:<model>`; author = the identity of `main`'s commits; no `Signed-off-by`; never force-push `main`.
- New files carry SPDX headers (`2026 APS Conecta`, `AGPL-3.0-or-later`).
- Secrets never appear on a command line or in a log.
- Security work starts with the repo's threat model when it has one.
- Cross-repo citations: `APS-Conecta/<repo>#N` and `<repo>#ADR-NNNN`.
- Agent skills: issues on GitHub (`APS-Conecta/gestion-aio`) through `gh`, see `docs/agents/issue-tracker.md`; canonical triage labels, see `docs/agents/triage-labels.md`; `CONTEXT.md` plus `docs/adr/`, see `docs/agents/domain.md`.
- `docs/agents/` and `.github/workflows/aps-agent-rules.yml` are rendered with this block from APS-Conecta/.github: edit them there.
<!-- aps-agent-rules: end -->

## This repo

- Vanilla first: this fork of [Nextcloud All-in-One](https://github.com/nextcloud/all-in-one) stays as close to
  upstream as possible.
- New APS files go under `aps/` or `docs/`. Files whose location is fixed (`AGENTS.md`, `CONTEXT.md`,
  `.github/workflows/aps-*.yml`) and any change to an upstream path need an entry in `aps/keep-list.txt`
  with a one-line reason.
- Prefer an upstream switch, setting or hook over changing upstream code. Switch unused upstream
  features off; never delete them.
- Upstream's contribution policy (`AI_POLICY.md` and upstream's
  [`CONTRIBUTING.md`](https://github.com/nextcloud/all-in-one/blob/v14.4.3/CONTRIBUTING.md)) governs changes sent upstream.
  Work in this repo follows this file: agents open, review and merge PRs here.
- The Conventional Commit scope names the component (`aps`, `provisionador`, `bootstrap`, `mastercontainer`,
  `nextcloud`, …), in commits and PR titles alike. A rollback of `main` is a revert.
- No tracked file outside the DEIS register names an establishment's DEIS code.
- Test only at the five seams of spec #1 and #302: the clean-machine acceptance run, the Provisionador's HTTP API
  with the fake suite port, the static gates, the name service's HTTP API against a fake Cloudflare, and seam 2 of
  spec APS-Conecta/gestion-aio#302 (`aps/suite/seam`, the `suite-seam` job in `.github/workflows/aps-gates.yml`).
  Start each ticket with a red test at the lowest suitable seam.
- Gate: `aps/gates/run.sh` runs the static gates exactly as CI does. Run it in the foreground before pushing. CI also
  runs the job in `.github/workflows/aps-voice-check.yml`, which calls a reusable workflow (`uses:`): it runs that
  workflow's steps at its pinned commit, with the inputs under `with:`.
- Code style: one per language, each language's standard tool as shipped (rule 13 of «Estándares de código»), over our
  own files under `aps/` only; upstream paths and the vendored Leaflet are never formatted. The style gate,
  `aps/gates/style.sh`, checks it in `aps/gates/run.sh`, and `aps/gates/style.sh fix` writes what the tools fix. A
  reformat is a commit of the tools' output alone, listed in `.git-blame-ignore-revs`.
- Upstream's workflows are disabled on this fork. Only `aps-*` workflows, the Copilot cloud agent, the
  org's CodeQL default setup and the dependency graph's Dependabot update (`dynamic/dependabot/update-graph`)
  may be active; the `workflows` job in `.github/workflows/aps-gates.yml` fails if another workflow is active.
