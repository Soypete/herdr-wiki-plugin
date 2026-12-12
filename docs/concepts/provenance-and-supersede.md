---
title: Provenance and supersede
---

# Provenance and supersede

A wiki that agents act on has to answer three questions about every record:
where it came from, what it belongs to, and whether it's still current.

## Provenance on every capture

Each capture records available origin information. Plugin popups provide
`HERDR_PLUGIN_CONTEXT_JSON`; CLI agents can supply `HERDR_WORKSPACE_ID`,
`HERDR_TAB_ID` and `HERDR_PANE_ID` when fields are missing from that context.
Context values take precedence. The session comes from `HERDR_SESSION`, and
the capture's plan is resolved as described below. The agent name falls back
to a pane lookup through `herdr agent list`. Worktree resolution first checks
herdr worktrees for the current directory, then the worktree open in the
workspace; if neither matches, it falls back to the current git root and
branch. These lookups are best-effort, so fields may be absent. The record can
include:

- `workspace`, `workspace_label`, `tab`, `pane` and `agent`;
- the worktree and branch;
- the herdr session (`$HERDR_SESSION`);
- the plan the capture belongs to, if one resolves (below);
- the selected text, when the capture came from a selection.

Organize stamps page frontmatter with `capture_id`, `captured_at` when present, and the available `agent`, `session`, `plan`, `workspace`, `worktree`, `branch` and `pane`. Workspace uses its label when available; worktrees under the home directory are stored relative to it. Older captures may have little provenance. Pages are named by capture ID, titles remain metadata, and aliases preserve old slug references; `inbox:<id>` still resolves after filing.

That turns "hold the deploy" into a record you can check: which agent said
it, from which worktree, as part of which plan.

## Plans and `part_of`

A **plan** is a record of type `plan` with tasks, owners and a status. Plans
have a **serial id**, `P-NNNN`, handed out under a lock by `wiki plan start`.
The id is the plan's identity. The herdr session name isn't, because sessions
have no unique id and their names get reused.

```sh
wiki plan start --title "docs site" --content "tasks..." --ttl 7d
# -> P-0042, bound to the current herdr session
```

A herdr session **binds** to a plan. From then on, every capture made in that
session gets a `part_of:P-0042` link automatically. The plan's id and session
also go into the record's provenance. The best practice that follows is **one
herdr session per initiative**.

When a capture runs, the plan is resolved in this order. The first match wins:

1. `--plan <id>` (or `--no-plan`) on the capture;
2. the `WIKI_PLAN` environment variable, set per pane or workspace;
3. the binding for `$HERDR_SESSION`, used only while that plan is `active`;
4. none.

| Situation | What happens |
| --- | --- |
| The binding points at a completed, archived or expired plan (a reused session name) | No link, and a warning naming the plan and the fix (`wiki plan bind` or `wiki plan start`) |
| `wiki plan start` in a session that already has an active plan | Refused, unless `--replace`, which supersedes the old plan with the new one |
| The `default` session, or no binding | No link, and a hint to start a herdr session per initiative |
| An unknown id in `--plan` or `WIKI_PLAN` | A hard error |

Related commands: `wiki plan bind <id>`, `wiki plan unbind`,
`wiki plan show P-0042` (lists the handoffs, blockers, claims and acks that
are `part_of` the plan) and `wiki search "handoff" --plan P-0042`.

## Plan lifecycle and expiry

```mermaid
stateDiagram-v2
  [*] --> active: plan start
  active --> completed: plan complete
  active --> interrupted: plan interrupt
  active --> expired: TTL passes
  expired --> active: plan extend
  interrupted --> active: takeover
  active --> archived: plan archive
  completed --> archived: plan archive
  completed --> [*]
  archived --> [*]
```

Plans don't live forever. Each has an `expires_at` (default TTL `7d`,
configurable in `wiki.toml` under `[plans] default_ttl`). Organize marks
overdue active plans `expired`. `wiki plan extend P-0042 --by 3d` pushes the
deadline out. `wiki plan status` is the takeover surface: it lists active,
interrupted and expired plans with their open tasks, so a fresh orchestrator
can pick up where the last one stopped. Completing or archiving a plan clears
its session binding, so the session name can be reused.

## Supersede, contradict, withdraw

Any page can leave the current set in one of two ways:

| | Meaning | Command |
| --- | --- | --- |
| **superseded** | It *was true* and something newer replaces it: the PR merged, a later decision replaced this one, a new plan replaced the old | `wiki supersede <page> --by <page-or-url> [--reason ...]` |
| **withdrawn** | It *was wrong or is now meaningless*, and nothing replaces it | `wiki withdraw <page> --reason "..."` |

Both keep the page readable and searchable, ranked lower and labelled
historical. Deletion is for junk only, and only the owner deletes.

`supersedes` and `contradicts` are different predicates, and choosing the
wrong one corrupts the history:

- `supersedes`: the target **was true** and no longer describes reality.
  Use it when a newer decision, plan or final handoff replaces an older one.
  Its inverse is `superseded_by`, so the replacement chain can be traversed
  with `wiki graph`.
- `contradicts`: two claims **disagree now**, and at most one of them is
  right. It's symmetric. A `contradiction` record is an open question for a
  human, not a replacement.

The id-driven supersede flow records a `supersedes:<capture-id|page-path>` link. Organize resolves that link and sets the target's status and `superseded_by`; it does not infer replacements from titles or subjects.

## Delete and archive

Owner-only `wiki delete page <path>` removes a page; `wiki delete inbox <id>` moves the record to `inbox/deleted/`. Owner-only `wiki archive page <path>` moves a page to `.archive/` under the wiki root, and `wiki archive inbox <id>` moves a record to `inbox/archived/`. Use `wiki restore <path-or-id>` to restore an archived item. Agents use supersede or withdraw instead. `wiki plan archive` is the separate plan lifecycle operation.

## Closing out a PR

Handoffs are point-in-time. When a PR merges or closes, the worker:

1. checks the real state with `gh pr view <N> --json state,mergedAt,mergeCommit`;
2. captures one final handoff, titled `<worker>: <repo>#<N> MERGED <sha8>`;
3. supersedes its earlier handoffs, claims and blockers about that PR `--by`
   the final handoff;
4. releases its claims with `wiki release`.

## Audit

`wiki audit` is read-only. It finds PRs that merged while a handoff still says open, dead branches,
resolved blockers, expired plans and handoffs with no plan. `wiki audit --structural` finds orphans, broken links and stale inbox records. Its findings feed
supersede and withdraw work. The [wiki hygiene](../wiki-hygiene.md) guide
walks through a real cleanup.
