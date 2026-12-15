---
title: Command reference
---

# Command reference

## Start here

Use `wiki search` to find notes, `wiki show` to read one, `wiki capture` to save a note, `wiki organize` to fold pending notes into pages, and `wiki stats` to check counts. Captures first enter the inbox and are searchable there before organization. See the [data model](concepts/data-model.md) and [provenance](concepts/provenance-and-supersede.md) for the flow.

## Contents

- Reading: [search](#search), [show](#show), [graph](#graph), [stats](#stats), [inbox](#inbox)
- Writing: [capture](#capture)
- Organizing: [organize](#organize)
- Plans and backlog: [plan](#plan), [backlog](#backlog)
- Coordination: [claim](#claim), [claims](#claims), [release](#release), [reserve](#reserve)
- Lifecycle: [supersede](#supersede), [withdraw](#withdraw), [archive](#archive), [restore](#restore), [delete](#delete)
- Maintenance: [audit](#audit), [migrate](#migrate), [vocab](#vocab)
- [Global options and exit codes](#global-options-and-exit-codes)
- [Common workflows](#common-workflows)

Examples using `$record`, `$claim`, `$page`, or `$replacement` require references returned by earlier commands; set them to the relevant inbox ID, claim ID, or page path.

## Reading

### search

Find matching pages and pending captures when looking for context.

```text
wiki search [-h] [--top-k TOP_K] [--no-inbox] [--json] [--mode {hybrid,lexical,semantic}] [--explain] [--type TYPE] [--since SINCE] [--repo REPO] [--expand N] [--status STATUS] [--plan PLAN] query
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--top-k` | Maximum results. | 10 |
| `--no-inbox` | exclude pending inbox records (by default they are included) | off |
| `--json` | Print JSON. | off |
| `--mode` | retrieval mode (default hybrid; degrades to lexical offline; semantic fails if the configured embedding server is unreachable) | hybrid |
| `--explain` | show per-result score breakdown (--json adds a search meta block) | off |
| `--type` | filter by record type (claim, decision, handoff, …) | none |
| `--since` | only records created within a window (24h, 7d) or after a date | none |
| `--repo` | only records mentioning a repo (owner/name or name) | none |
| `--expand` | also return nodes within N link-hops of each hit (via predicate) | 0 |
| `--status` | filter by lifecycle status (active, expired, superseded, withdrawn; inbox records default to pending) | none |
| `--plan` | only records part_of the plan: a plan id (P-0001) or plan page ref | none |

```sh
wiki search "release notes" --top-k 5
```

Search is read-only; pending records are included unless excluded.

With no matches, text output prints `no results for '<query>'` and exits `1`;
with `--json` it prints an empty `results` array and exits `0`.

### show

Read a full page or pending record after finding its reference.

```text
wiki show [-h] [--json] spec
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--json` | structured output | off |

```sh
wiki show "$record"
```

Use a page reference or `inbox:<id>` from search or capture.

### graph

Follow links from a page or inbox record to explore related context.

```text
wiki graph [-h] [--depth DEPTH] [--json] ref
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--depth` | max link hops (default 2) | 2 |
| `--json` | Print JSON. | off |

```sh
wiki graph "$record" --depth 1
```

Traversal is read-only.

### stats

Count wiki records when checking its size.

```text
wiki stats [-h] [--json]
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--json` | Print JSON. | off |

```sh
wiki stats --json
```

JSON output is available for scripts.

### inbox

List pending captures before organizing.

```text
wiki inbox [-h] [--json]
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--json` | Print JSON. | off |

```sh
wiki inbox --json
```

This does not move inbox records.

## Writing

### capture

Write a note to the inbox when you have context to save.

```text
wiki capture [-h] --title TITLE --type TYPE --content CONTENT [--link LINK] [--plan PLAN] [--no-plan]
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--title` | Title. | required |
| `--type` | Capture type or search filter. | required |
| `--content` | Body text. | required |
| `--link` | predicate:target (repeatable) | none |
| `--plan` | link this capture part_of a plan id (overrides WIKI_PLAN and the session binding) | `WIKI_PLAN` or session binding |
| `--no-plan` | do not link this capture to any plan | off |

```sh
wiki capture --title "Release notes" --type claim --content "Review the release notes."
```

Prints the inbox record path; search can find it before organization. The type and link predicates must be in the configured vocabulary.

A link predicate with a `range` axiom must point in range: `part_of` must point at a plan — a plan id (`P-0001`), a plan page path, or the capture id of a plan (pending in the inbox or already organized); anything else is rejected with a `REJECTED:` line. For other ranged predicates (e.g. `acknowledges`) a target that resolves to a wiki record must be of a type inside the predicate's range; out-of-wiki targets stay allowed and are reported by `wiki audit --vocabulary`.

## Organizing

### organize

Fold pending captures into pages when you want to update the graph.

```text
wiki organize [-h] [--daemon] [--interval SECONDS]
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--daemon` | scheduled-runner mode: one locked pass, logged (for launchd) | off |
| `--interval` | with --daemon: loop forever on this cadence (default 900 via launchd) | 0 |

```sh
wiki organize
```

Uses a single-writer lock; processed records leave the active inbox.

## Plans and backlog

### plan

Create and manage session plans when coordinating work.

```text
wiki plan [-h] [--reason REASON] [--title TITLE] [--content CONTENT] [--link LINK] [--ttl TTL] [--replace] [--session SESSION] [--no-bind] [--by BY] [--json] [{start,status,show,bind,unbind,extend,active,complete,interrupt,archive}] [page]
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--reason` | interrupt reason | none |
| `--title` | start: plan title | none |
| `--content` | start: plan body (tasks as `- [ ] ...`) | none |
| `--link` | start: extra predicate:target links | none |
| `--ttl` | start: time to live | configured value, else 7d |
| `--replace` | start: supersede the session's active plan | off |
| `--session` | herdr session to bind | `HERDR_SESSION` |
| `--no-bind` | start: create the plan without a session binding | off |
| `--by` | extend: how much longer (e.g. 3d) | none |
| `--json` | show: structured output | off |

```sh
wiki plan start --title "Release" --content "- [ ] Review notes" --no-bind
```

Start allocates an ID; lifecycle actions update the plan and may clear its session binding.

Actions: `start` creates a plan; `status` lists plans needing attention; `show` reads one (members linked `part_of` the plan are listed by their filed page path once organized, by their inbox ref while pending); `bind` and `unbind` manage session bindings (`unbind` needs a session — inside herdr it takes `HERDR_SESSION`, otherwise pass `--session`); `extend` adds time; `active`, `complete`, `interrupt`, and `archive` are lifecycle verbs — `active` sets a plan's status back to active. Use a plan ID such as `P-0001` as the `page` argument where required.

### backlog

Track work items through their lifecycle when work needs follow-up.

```text
wiki backlog [-h] [--title TITLE] [--content CONTENT] [--for REF] [--status STATUS] [--json] [--plan PLAN] [--no-plan] {add,list,set} [ref] [state]
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--title` | add: item title | none |
| `--content` | add: item body | none |
| `--for` | add: what the item is for (e.g. a plan id) | none |
| `--plan` | add: link this item part_of a plan id (overrides WIKI_PLAN and the session binding) | none |
| `--no-plan` | add: do not link this item to any plan | off |
| `--status` | list: filter by state (open, picked_up, done, dropped) | none |
| `--json` | list: emit JSON | off |

```sh
wiki backlog add --title "Review notes" --content "Check the release notes."
```

Add captures an inbox item; states are `open`, `picked_up`, `done`, and `dropped`.

Like `wiki capture`, `add` records provenance (agent, workspace, tab, pane,
session, worktree) and links the item `part_of` the active session plan:
`--plan P-NNNN` overrides, `--no-plan` suppresses, and a `--plan` naming no
plan is rejected with exit 2.

Actions: `add` creates an item, `list` shows items, and `set` changes the state of an inbox reference or page.

## Coordination

### claim

Claim paths when coordinating work on a branch.

```text
wiki claim [-h] --repo REPO --paths PATHS [--branch BRANCH] [--pr PR] [--owner OWNER] [--expires EXPIRES]
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--repo` | owner/name | required |
| `--paths` | comma-separated globs | required |
| `--branch` | Branch associated with the claim. | none |
| `--pr` | Pull request number. | 0 |
| `--owner` | orchestrator/worker id | none |
| `--expires` | Claim lifetime. | 24h |

```sh
wiki claim --repo your-org/your-repo --paths "docs/*.md" --branch docs/update --owner worker --expires 7d
```

Prints a claim ID; claims expire and overlapping claims are reported.

### claims

Inspect active claims before editing shared paths.

```text
wiki claims [-h] [--repo REPO] [--paths PATHS] [--json]
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--repo` | Repository filter or owner/name. | none |
| `--paths` | Comma-separated path globs. | none |
| `--json` | Print JSON. | off |

```sh
wiki claims --repo your-org/your-repo
```

Lists overlaps and reservations as well as claims.

### release

Release a claim or reservation when the work is finished.

```text
wiki release [-h] claim_id
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |

```sh
wiki release "$claim"
```

The ID comes from `wiki claim` or `wiki reserve`.

### reserve

Reserve a sequence value when workers may choose the same number.

```text
wiki reserve [-h] --repo REPO --kind KIND --value VALUE [--owner OWNER]
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--repo` | Repository filter or owner/name. | required |
| `--kind` | Kind. | required |
| `--value` | Value. | required |
| `--owner` | Worker or orchestrator ID. | none |

```sh
wiki reserve --repo your-org/your-repo --kind migration --value 074 --owner worker
```

A duplicate is recorded rather than refused; check `wiki claims` for conflicts.

## Lifecycle

### supersede

Mark an older page as replaced when a newer record takes its place.

```text
wiki supersede [-h] --by BY [--reason REASON] page_path
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--by` | page path or URL that supersedes it | required |
| `--reason` | optional reason | none |

```sh
wiki supersede "$page" --by "$replacement" --reason "Updated"
```

Updates lifecycle metadata; the target may be a page or URL.

### withdraw

Mark a page withdrawn when it was wrong when written.

```text
wiki withdraw [-h] --reason REASON page_path
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--reason` | Reason for the change. | required |

```sh
wiki withdraw "$replacement" --reason "Incorrect"
```

Updates lifecycle metadata and retains the record.

### archive

Move a page or inbox record aside when the owner wants it out of active use.

```text
wiki archive [-h] {page,inbox} spec
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |

```sh
wiki archive page "$page"
```

Owner-only and logged; choose `page` or `inbox` and supply an exact reference. Agents should supersede or withdraw instead.

### restore

Restore an archived page or inbox record when the owner needs it again.

```text
wiki restore [-h] spec
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |

```sh
wiki restore "$page"
```

Owner-only; restores the item to its original location.

### delete

Remove a page or move an inbox record out of the active inbox when the owner chooses deletion.

```text
wiki delete [-h] {page,inbox} spec
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |

```sh
wiki delete page "$page"
```

Owner-only and logged; choose `page` or `inbox` and supply an exact reference. Pages are removed; inbox records move to `inbox/deleted/`.

## Maintenance

### audit

Inspect coordination or structural findings when checking wiki health.

```text
wiki audit [-h] [--json] [--stale-days STALE_DAYS] [--repo-dir REPO_DIR] [--collisions] [--repo COL_REPO] [--vocabulary] [--structural]
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--json` | Print JSON. | off |
| `--stale-days` | age threshold for the unresolved-claim check (default 7) | 7 |
| `--repo-dir` | extra directory to search for a repo (repeatable) | none |
| `--collisions` | diff open PRs against active claims (overlaps, unclaimed PRs) | off |
| `--repo` | with --collisions: restrict to these repos (repeatable) | none |
| `--vocabulary` | advisory T-box check: domain/range mismatches and unknown types or predicates | off |
| `--structural` | run structural audit (orphans, broken links, unindexed, etc.) instead | off |

```sh
wiki audit --structural
```

Read-only; use the finding to locate the record needing attention. For
`--collisions`, repo discovery can be overridden with `WIKI_AUDIT_REPOS`
(JSON name → path) and `WIKI_AUDIT_REPO_DIRS` (colon-separated extra roots);
see [environment variables](reference.md#environment-variables).

### migrate

Preview or apply an opt-in configuration migration when upgrading.

```text
wiki migrate [-h] [--yes] [--definitions] [migration]
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--yes` | apply without prompting | off |
| `--definitions` | vocabulary: take the starter's classification metadata for types you still have as a plain string (prints what it will change) | off |

```sh
wiki migrate vocabulary
```

Without `--yes`, vocabulary migration previews changes. Available migrations are `vocabulary`, `plan-vocabulary`, and `worker-capacity`.

### vocab

Inspect the configured capture vocabulary when checking drift or exporting it.

```text
wiki vocab [-h] [--ttl] [--skill-md] [--starter] [--json] {diff,export}
```

| Flag | Meaning | Default |
| --- | --- | --- |
| `-h`, `--help` | show this help message and exit | off |
| `--ttl` | export: emit an RDFS/OWL Turtle T-box | off |
| `--skill-md` | export: emit the wiki skill's classification guide (skills worker commits it) | off |
| `--starter` | export the shipped starter, not the installed vocabulary | off |
| `--json` | Print JSON. | off |

```sh
wiki vocab diff
```

Diff is read-only; export writes to standard output.

Actions: `diff` compares the installed vocabulary with the starter; `export` emits the selected representation.

## Global options and exit codes

`-h`, `--help` print help. `--wiki NAME` selects a named wiki and works before or after the command. Configure names in `wiki.toml`; see [named wikis](reference.md#named-wikis). Selection order is `--wiki`, `WIKI_PATH`, configured default, then the default wiki directory. An unknown name fails. A broken `wiki.toml` stops commands requiring a wiki with exit code `2` unless `WIKI_PATH` selects one; `--wiki` requires a readable configuration.

Exit code `0` indicates success; `1` indicates an operation failed, and `2` indicates invalid arguments or configuration. Individual checks can return a nonzero result when they find a problem.

`wiki search` is the main case: no matches exit `1` in text mode
(`no results for '<query>'`) and `0` in `--json` mode (an empty `results`
array). With `--mode semantic` and an unreachable embedding server, search
prints one line on stderr and exits `2`; hybrid mode (the default) degrades
to lexical with one warning line on stderr and the usual exit code.

## Common workflows

- **First setup:** install the launcher and configure a wiki as described in [installation and configuration](reference.md#configuration); run `wiki stats`.
- **Capture and find:** capture a note, inspect `wiki inbox`, search for its title, then organize when ready.
- **Run a plan with workers:** start a plan, bind sessions, and have workers claim paths and capture handoffs linked to the plan. See [orchestrator and workers](concepts/orchestrator-workers.md).
- **After a PR merges:** capture a final handoff and release the relevant claim; see [wiki hygiene](wiki-hygiene.md).
- **Fix an audit finding:** run `wiki audit`, inspect the referenced record with `wiki show`, and use the appropriate lifecycle command or capture a correction.
