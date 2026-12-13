---
title: My setup
---

# My setup

This is the owner's local routing configuration, not a herdr-wiki plugin default. A Claude orchestrator plans and delegates; it does not write code. Workers run in separate worktrees and capture handoffs in the wiki.

```mermaid
flowchart TD
  O[Orchestrator: Claude] --> C[Code: pi with self-hosted GLM or Qwen]
  O --> D[Prose docs and skills: Codex]
  O --> I[Infrastructure: Claude]
  O --> T[TypeScript and UI: Codex]
  O --> E[Agentware evals: pi]
  C --> P[Pull request]
  D --> P
  I --> P
  T --> P
  E --> P
  P --> A[Owner approves from phone]
  A --> M[Worker merges]
  M --> R[Orchestrator removes worktree]
```

The self-hosted models run on a two-node GPU cluster and a separate GPU workstation. They take the bulk of code work through pi; Codex handles prose documentation, skills, TypeScript and UI, while Claude handles infrastructure. Pi also runs the agentware evals. The orchestrator never writes code, keeping its context focused on planning and coordination.

The owner sets direction and approves changes. The orchestrator breaks work into briefs, dispatches workers, tracks their handoffs and removes finished worktrees. Each worker claims its paths, implements and tests its task, opens a PR and merges after approval. An optional pi reviewer reads the handoff and diff and records an acknowledgment or blocker. The bot identity makes a genuine owner approval possible because the owner is not the PR author.

Dependent PRs are GitHub stacks (`gh stack`). A stack merges up to the highest approved PR: the orchestrator works out that layer, and the stack-owning worker runs `gh stack merge` after re-checking every head. Single PRs merge with `gh pr merge --squash --match-head-commit <sha>`. The owner can review and approve from a phone; the worker checks the approval against the current head before merging. The orchestrator then removes the worktree. See [merge on approve](merge-on-approve.md) and the [Kei tutorial](tutorials/kei-pat-orchestrator.md).

Stream: TODO(stream-link)
