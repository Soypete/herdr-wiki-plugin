---
title: Orchestrator and workers
---

# Orchestrator and workers

herdr-wiki is built for one way of running agents: an **orchestrator** that
plans and dispatches, and **workers** that do the work in parallel.

## The pattern

Anthropic's cookbook describes the pattern in
[Orchestrator workers](https://platform.claude.com/cookbook/patterns-agents-orchestrator-workers):
a "central LLM dynamically delegates tasks to worker LLMs and synthesizes
their combined results." The point is that the subtasks "aren't pre-defined,
but determined by the orchestrator based on the specific input." The
orchestrator reads the goal, decides what pieces it splits into, hands each
piece to a worker with the context that piece needs, and combines what comes
back.

The cookbook's example runs inside one program: one orchestrator call, then
N worker calls, then a synthesis. It also lists when not to use it. Simple
single-output tasks, latency-critical work, and subtasks you could have
written down in advance are better served by plain parallelization.

## The same pattern, with coding agents

Scale the pattern up from LLM calls to coding agents and a few things change.

| Cookbook | A herdr swarm |
| --- | --- |
| The orchestrator is one LLM call | The orchestrator is a long-running agent in its own herdr pane |
| A worker is one LLM call | A worker is an agent (Claude Code, Codex, pi, OpenCode) in its own pane and git worktree |
| Results come back as return values | Results come back as pull requests and wiki handoffs |
| Everything lives in one process for seconds | Work runs for hours, across harnesses, and outlives sessions |

The last row is why the wiki exists. A worker's transcript dies with its
pane. An orchestrator can run out of credits halfway through a plan, and the
next one may be a different harness. Anything that has to survive (what was
decided, who holds which files, which PR is waiting on which) has to live
outside any one agent. herdr-wiki is that place.

## Roles

**The orchestrator** decomposes the goal into tasks, writes a brief for each,
starts each worker in its own worktree, watches them, and re-plans when one
fails. It never writes code: if it did, it would be a worker with no reviewer.
It reads the wiki every tick, and it captures the plan and every decision it
makes.

**A worker** owns one task, one branch and one set of files. Before it edits,
it claims its paths (`wiki claim`). It coordinates in exactly two ways:
claims and captures. It does not message other workers. When it finishes or
gets stuck, it captures a `handoff` or a `blocker` and opens a pull request.

**The owner** (you) approves pull requests. Approval is the gate: once the
owner approves the exact head commit, the worker merges and the orchestrator
removes the worktree. See [merge on approve](../merge-on-approve.md).

**A reviewer** is an optional extra worker, typically pi, that reads a
handoff, reviews the diff and captures an `ack` or a `blocker` answering it.
It never merges.

```mermaid
sequenceDiagram
  participant Owner
  participant Orch as Orchestrator
  participant Wiki
  participant Worker
  participant GH as GitHub
  Owner->>Orch: goal
  Orch->>Wiki: search, then capture plan
  Orch->>Worker: brief + worktree
  Worker->>Wiki: search, claim paths
  Worker->>GH: commits, PR
  Worker->>Wiki: capture handoff (part_of plan)
  Orch->>Wiki: read handoff
  Owner->>GH: approve head
  Worker->>GH: merge (match head commit)
  Orch->>Orch: herdr worktree remove
  Worker->>Wiki: final handoff, supersede, release
```

## Why not just message each other

Agents can message each other directly. Claude Code, for example, has
cross-session messaging. That's useful for live coordination, but a message
only reaches sessions that are running now, in the same harness. A wiki
record reaches whoever comes next, in any harness, and keeps its provenance.
The [data model](data-model.md) page explains how records flow.

## Further reading

- [The data model](data-model.md)
- [Running an orchestrator with Kei and a bot PAT](../tutorials/kei-pat-orchestrator.md)
- [My setup](../my-setup.md): how the owner routes work across harnesses
- [A shared wiki for agent swarms (white paper)](../agent-swarm-coordination-whitepaper.md)
