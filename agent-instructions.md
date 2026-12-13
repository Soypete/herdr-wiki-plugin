<!--
Paste the block below into your project's CLAUDE.md (for Claude Code) and/or
AGENTS.md (for Codex and other agents that read the AGENTS.md standard).
This puts the wiki commands in the agent's context at session start, so it
knows how to use them without any skill/plugin mechanism.
-->

## Wiki (personal knowledge base)

You have a `wiki` command for a personal LLM-Wiki knowledge base. It prints
results to stdout, so run it and read the output.

- **Before answering** about a topic, search for prior notes/claims:
  `wiki search <query> [--top-k N] [--no-inbox] [--json] [--type T] [--since 24h] [--repo owner/name]`
  Search includes pending inbox records (another agent's unorganized
  captures) by default, marked `inbox:`; pass `--no-inbox` to see only
  settled wiki pages. Add `--expand N` to pull in linked neighbours of hits.
- **What a record connects to** (supersedes, part_of, blocks, answers):
  `wiki graph <page> [--depth N]`.
- **When you learn something durable**, capture it:
  `wiki capture --title "..." --type claim --content "..." [--link predicate:target]`
- **Before writing code**, search for the conventions that bind the work and
  follow the pages they return — the page is authoritative, not memory:
  - `wiki search "package placement conventions"` — pkg/database boundary,
    repository shape
  - `wiki search "commit and pr shape"` — granular commits, one per PR by default
  - `wiki search "duplicate handler implementations"` — check what is actually
    wired before hardening it
- **Stats:** `wiki stats`
- **Reconcile the inbox into the graph** (usually a human does this, not you):
  `wiki organize`
- **Audit wiki health** (find orphans, broken links, stale inbox, unindexed
  pages, empty pages): `wiki audit [--json] [--stale-days N]`
- **Plans:** `wiki plan start --title T --content C [--ttl 7d] [--replace]`
  allocates a `P-NNNN` id and binds the session; captures in that session link
  `part_of:<P-NNNN>` automatically. `wiki plan status` lists active/interrupted
  plans with open tasks (the takeover surface).
- **Delete, archive or restore a wiki page or inbox record** (exact match
  required — no globbing) — **owner-only commands, never run them yourself**:
  `wiki delete page|inbox <exact>` really removes; `wiki archive` moves to
  `wiki/.archive/`; `wiki restore` undoes an archive. Agents supersede or
  withdraw instead.
- **PR closeout** — when a PR you worked on merges or closes (or you stop
  working on it), close out your wiki records before the pane closes (wiki
  decision "PR closeout protocol", 2026-11-15):
  - Verify the real state:
    `gh pr view <N> -R <owner>/<repo> --json state,mergedAt,mergeCommit`.
  - Capture ONE final handoff titled `<worker>: <repo>#<N> MERGED <sha8>` or
    `<repo>#<N> CLOSED (<reason>)`, with merge/head sha, CI result and follow-ups.
  - `wiki supersede` your earlier handoffs, claims and blockers about that PR
    `--by` the final handoff (`wiki withdraw` if one was wrong), including
    blockers the merge resolves; `wiki release` every claim and reservation
    you hold.
  - Verify: `wiki search "<repo>#<N>"` shows nothing of yours still asserting
    the PR is open. Never `wiki delete` or `wiki archive`: those are owner
    commands; supersede or withdraw keeps history.
  - Orchestrators: each tick, check `gh pr view` for every tracked PR; if one
    is MERGED or CLOSED and the worker has not closed out, send it this
    checklist and keep its pane open until done. Run `wiki audit` every ~5 tasks.

The four definitions (owner decisions, 2026-12-11): `handoff` = the historical
record / minutes; `decision` = what we chose; `backlog` = what someone should
do later (the resolving handoff links `answers:` to it); `plan` = how a session
will do it. Supersede by id: capture the new record with
`--link supersedes:<capture-id or page path>`.

Rules:
- `--type` must be one of: `claim`, `contradiction`, `decision`, `entity`,
  `source`, `blocker`, `handoff`, `ack`, `release`, `contract_change`, `plan`,
  `backlog`.
- Link `predicate` must be one of: `derived_from`, `contradicts`, `supports`,
  `about`, `relates_to`, `answers`, `acknowledges`, `blocks`, `supersedes`,
  `part_of`.
- Invalid types/predicates are rejected — do not guess or coerce a value.
- Captures land in an inbox; do **not** edit wiki pages directly. Search is
  read-only on the inbox — only a human's `wiki organize` changes it.
- **Write to the wiki only through the `wiki` commands** (`capture`, `claim`,
  `reserve`, `release`, `supersede`, `withdraw`, plan commands). Never create
  or edit files under the wiki's inbox/ or wiki/ directories by hand: a
  hand-written record (no capture id, bare-string links, no provenance)
  breaks organize for every orchestrator.
- If `wiki` is not on PATH, run
  `/path/to/herdr-wiki-plugin/bin/wiki <args>`.
