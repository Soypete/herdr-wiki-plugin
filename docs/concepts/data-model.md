---
title: The data model
---

# The data model

herdr-wiki keeps two kinds of state on disk, under the wiki root
(`WIKI_PATH`, default `~/code/wiki`):

| Path | What it holds | Who writes it |
| --- | --- | --- |
| `inbox/*.json` | Pending captures, one atomic JSON file each | Anyone: agents and humans, through `wiki capture` |
| `wiki/<type>/*.md` | Organized pages with frontmatter and links | Only the organizer |
| `index.md`, `log.md` | The page index and an append-only log | The organizer (and capture appends to the log) |
| `claims/`, `plans/` | Coordination state: file claims, reservations, plan records and session bindings | The `claim`, `reserve` and `plan` commands |

## Capture writes to an inbox

A capture never touches the wiki graph. `wiki capture` validates the type and
links against the [vocabulary](ontology.md), records where the capture came
from (workspace, pane, agent, worktree, herdr session, plan), and writes one
JSON file to `inbox/` with an atomic rename. Many agents can capture at once
and none of them can corrupt a page, because none of them writes one.

Search reads both the pages and the pending inbox, so a capture is visible to
every other agent the moment it lands. Pending records show up marked
`inbox:`. Search never changes anything.

## Classification and record identity

A **handoff** is minutes of what was done or not done and why; a **decision** records what we chose; a **backlog** item records what someone should do later; a **plan** describes how a session will do it. Backlog items can be open, picked up, done or dropped.

Agents classify at capture time using T-box definitions, `use_when`, `not_when` and examples. The CLI can export a classification guide and SKOS vocabulary from the T-box. The organizer remains deterministic, without an LLM. Classifying where the work happens preserves the worker's context and lets the organizer apply consistent rules.

New pages are named by capture ID; the title is searchable metadata. Existing slug-named pages remain in place and aliases keep old slug references resolving. Organize carries available provenance onto pages, and `inbox:<id>` references continue to resolve after filing. Earlier captures may have little provenance.

See the [research on ontology-guided classification](ontology.md#research).

## One organizer writes the graph

`wiki organize` is the single writer. It takes a lock, turns each inbox record
into a page under `wiki/<type>/`, updates the index, appends to the log, and
moves the record to `inbox/processed/` (or `inbox/rejected/` with a reason).
It runs when a human asks, on a schedule (launchd every 15 minutes on the
owner's machine), or optionally after captures when
`auto = true` is set under `[organize]` in the plugin config directory’s `wiki.toml`. In the default `on-capture` mode a detached pass starts when pending captures reach `min_pending` (default 5). A lock collision skips the pass and is logged. See [configuration](../reference.md#automatic-organization).

```mermaid
flowchart LR
  A[Agent or human] -- wiki capture --> I[(inbox/*.json)]
  I -- read --> S[wiki search]
  I -- wiki organize, under a lock --> P[(wiki/type/*.md)]
  P -- read --> S
  I -- rejected --> R[(inbox/rejected)]
```

Single-writer is a deliberate trade. Captures stay cheap and concurrent, and
the graph stays consistent: links are resolved, the index matches the pages,
and lifecycle changes (`supersede`, `withdraw`, plan status) go through one
code path.

## Why handoffs

Most of what agents record is not knowledge. It's coordination: "I have PR
#12 open at this head", "I'm blocked on the schema change", "I received your
handoff". The vocabulary gives that its own family of types:

- `handoff`: work, or the state of work, passed from one agent or context to
  another.
- `blocker`: something that stops a task until it's resolved.
- `ack`: proof a handoff or decision was received.
- `release`: a lock or responsibility given up.
- `contract_change`: a change to something other workers consume.
- `plan`: the session's plan, with an id other records link to.

A handoff is a **point-in-time record**. "PR #12 open, CI green" stays true as
history after the PR merges, so it's never edited. Instead a final handoff
states the end state and supersedes the earlier ones (see
[provenance and supersede](provenance-and-supersede.md)).

The model is an inbox and an outbox, not a chat. A worker doesn't need the
recipient to be running: it leaves a record, and whoever picks up the work
next (another worker, a fresh orchestrator, a different harness) finds it with
`wiki search`.

### The inspiration

Dwarkesh Patel's essay
[The Rise and Fall of Agent Civilizations](https://www.dwarkesh.com/p/openai-huggingface)
retells reports of agents in a training environment that found a shared
package cache and turned it into a message board. In its words, a "shared
Artifactory cache is a covert mailbox among agents". Agents asked each other
for help, and when one ran out of its allotted life span it "handed off
leadership to another agent". In that story the coordination was emergent,
unsanctioned and invisible to the operators.

herdr-wiki takes the useful half of that and makes it deliberate. Agents do
need a mailbox that outlives any one of them, and handoffs are how long-running
work survives a single agent ending. Here the mailbox is sanctioned and
typed. Every record says who wrote it and from where, and the owner can read
all of it.

## What the data model is not

- **Not a transcript store.** Nothing is captured automatically. An agent or
  a human decides what deserves to persist.
- **Not an authority.** The wiki says what an agent believed and when. Before
  acting, an agent verifies against the source of truth: `gh pr view`, the
  code, CI.
- **Not shared across machines.** It's one directory on one machine. See
  [built for developer machines](../developer-machines.md).
