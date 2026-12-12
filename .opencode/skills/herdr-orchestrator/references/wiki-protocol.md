# Wiki protocol

The wiki (herdr-wiki-plugin, `wiki` CLI) is the shared, durable memory between the orchestrator, workers, and future sessions. It is local, so there are no permission concerns, and one wiki spans every repo — which is what makes multi-repo coordination work.

## Mechanics that matter

- `wiki capture` writes one atomic record to the inbox. It is visible to `wiki search` immediately (marked `inbox:`), so other agents see it right away without `organize`.
- `wiki organize` is the single writer to the graph. A separately authorized, single-writer scheduled organizer may run `wiki organize` with a non-overlapping lock; otherwise leave it to the user. Inbox captures are searchable before organizing.
- The vocabulary is closed. A capture with an unknown `--type` or link predicate is rejected; don't invent new ones. Adding types means editing `tbox.toml`, which is the user's call.
- **Write to the wiki only through the `wiki` commands** (`capture`, `claim`, `reserve`, `release`, `supersede`, `withdraw`, plan commands). Never create or edit files under the wiki's inbox/ or wiki/ directories by hand: a hand-written record (no capture id, bare-string links, no provenance) breaks organize for every orchestrator.
- `wiki audit` is read-only. `wiki delete page|inbox <exact>` really removes, `wiki archive page|inbox <exact>` moves to `wiki/.archive/`, and `wiki restore` undoes an archive — all exact-match, logged, **owner-only**. The orchestrator and workers never delete, archive or restore; they supersede or withdraw.

Types: `claim, contradiction, decision, entity, source, blocker, handoff, ack, release, contract_change, plan, backlog`
Predicates: `derived_from, contradicts, supports, about, relates_to, answers, acknowledges, blocks, supersedes, part_of`

## The four definitions (owner decisions, 2026-12-11)

| Type | It is |
|---|---|
| `handoff` | the historical record / minutes — what was done or not, and why |
| `decision` | what we chose |
| `backlog` | what someone should do later (new type; status open/picked_up/done/dropped, optional `for:`) |
| `plan` | how a session will do it |

Supersede is id-driven: capture the replacing record with `--link supersedes:<capture-id or page path>` and run `wiki supersede <old> --by <new>`. No subject/title heuristics.

## Session-scoped plans

Start a plan with `wiki plan start --title T --content C [--ttl 7d] [--replace]`: it allocates a serial `P-NNNN` id, captures the plan (`plan_id`, `session`, `expires_at`, `status: active`) and binds `$HERDR_SESSION` to it. Every capture in that session then links `part_of:<P-NNNN>` automatically (resolution order: `--plan`/`--no-plan` on the capture > `WIKI_PLAN` env > session binding if active > none; an unknown id is a hard error). A second `plan start` in a bound session is refused unless `--replace`, which supersedes the old plan. Keep durable design choices as `decision`, not `plan`. On successful completion, `wiki plan complete <id>` (clears the binding); on session interruption, rate limit, or crash, preserve plans as recoverable for another orchestrator — `wiki plan status` lists active/interrupted/expired plans with open tasks; do not expire unfinished tasks solely because a session ended. If the installed vocabulary lacks `plan`/`part_of`, ask the user to run `wiki migrate vocabulary` (opt-in, never overwrites).

## Search discipline

At worker startup, search the wiki for plan, decisions, contracts, and handoffs, then run targeted `rg` against the affected paths for code facts. Record searches and relevant IDs in the handoff; an empty result is valid. Require atomic logical commits and `gh stack` for dependent PRs; verify evidence before marking complete. Never rely only on a skill instruction as proof a worker complied.

## Durable vs transient

Goes in the wiki (durable): anything another worker, the user, or a future session needs to know — plans, decisions, interface contracts, blockers, handoffs, audit findings you act on.

Goes through `herdr agent prompt` (transient): nudges, clarifying answers that only matter to this worker right now, "rerun the tests", "scope back to X".

Test: if you'd need to repeat it to a second worker or remember it tomorrow, it's durable.

## Who captures what

| Situation | Who | Type | Links |
|---|---|---|---|
| Session plan / task graph | orchestrator | `decision` | `about:` goal |
| Design choice within a task | worker | `decision` | `about:` plan or component |
| Shared interface changes | worker (before changing) | `contract_change` | `about:` the contract's decision |
| Cannot proceed | worker or orchestrator | `blocker` | `blocks:` the task/plan decision |
| Task finished | worker | `handoff` | `about:` plan |
| Worker confirms it read a contract change | worker | `ack` | `acknowledges:` the contract_change |
| Two sources disagree | anyone | `contradiction` | `contradicts:` both |
| Stack/PR set ready for review | orchestrator | `release` | `about:` plan |

Title captures so they search well: lead with the component and the gist — `auth refresh: rotating tokens, 14d lifetime`.

## Contract changes across workers

When a worker captures a `contract_change`, the orchestrator finds every worker whose scope touches that contract and prompts each one: *"Contract change: <title>. Read it with `wiki search "<title>"`, adjust, and capture an `ack`."* Check for the acks on the next watch cycle.

## Supersession

The starter vocabulary has a `supersedes` predicate (migration: `wiki migrate vocabulary`). When a record replaces an older one:

1. Capture the new record with `--link supersedes:<capture-id or page path>` — the id is the tracing record; organize resolves it and sets `status: superseded` + `superseded_by` on the target. No title heuristics.
2. Run `wiki supersede <old> --by <new>` so the lifecycle edge exists now, not only after organize.
3. Link `derived_from:` whatever prompted the change (a blocker, a failed e2e, a contract_change).
4. Tell affected workers directly (transient) and ask for an `ack` if the change alters their task.

Use `supersedes`, not `contradicts`, when a newer record replaces an older one; `contradicts` is for two records that disagree and are both still live. Never edit, delete or archive the old record — supersede or withdraw keeps history; delete/archive are owner commands.

## Periodic audit

Run `wiki audit --json` at session start, after about every 5 completed tasks, and before the final report.

- **Stale inbox records** related to current work → mention to the user that `wiki organize` is due.
- **Broken links / orphans** related to current work → capture a fix (new record with the right links) if the correct target is clear; otherwise list it in the report.
- **Decisions that current work has overtaken** (you'll spot these while searching, not from audit output) → supersede as above.
- Everything unrelated to the current session → one line in the final report. Don't clean up the whole wiki unasked.

## Search order

1. `wiki search` for anything about intent, decisions, contracts, or who's doing what.
2. `rg` for code facts inside repos — faster and exact.
3. Only then open files or ask a worker.
