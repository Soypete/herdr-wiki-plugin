---
title: Orchestrator and worker identities with Kei
---

# Orchestrator and worker identities with Kei

This tutorial describes a software factory: an orchestrator runs on the owner's host, while workers work in isolated sandboxes and use a bot identity for GitHub. The sandboxed factory is the intended direction; the bot wrapper described below is an interim setup.

```mermaid
flowchart LR
  O[Owner and orchestrator on host<br/>autogroup:admin, owner GitHub credentials] --> H[herdr worktrees]
  H --> W[Worker sandboxes<br/>workers group, connector via kei-proxy run]
  W --> P[Pull requests]
  P --> A[Owner approval]
  A --> M[Worker merges]
  M --> R[Orchestrator removes worktree]
```

## Define the worker role

In Kei, a role here is a custom **group**, for example `workers`, containing the worker agents. Standing policies name the group, never an individual agent, user or email. The owner and orchestrator are in `autogroup:admin`. Put worker policies in a separate workspace, for example `software-factory`:

```sh
kei policy create --workspace software-factory --group workers --allow shell:git
kei policy create --workspace software-factory --group workers --allow shell:herdr
kei policy create --workspace software-factory --group workers --allow shell:wiki
kei policy create --workspace software-factory --group workers --allow shell:python3
kei policy create --workspace software-factory --group workers --allow path:<worktree-dir>
kei harness sync --harness <kind> --dry-run
```

Replace the placeholders with your worktree directory and harness kind. A deny wins over any allow. Preview the generated harness configuration before applying it.

## Give workers a connector, not a token

Make the GitHub bot token a Kei connector and permit the worker group to use it. The worker runs:

```sh
GH_TOKEN=kei://connectors/<id>/token kei-proxy run -- git push
```

Replace `<id>` with the connector ID. kei-proxy checks connector policy, injects the secret only into the child process, masks it in output, and audits the call. The agent never holds the token. The owner reviews the PR; after approval, the worker merges it and the orchestrator removes the worktree. An optional pi reviewer can read the worker's wiki handoff and capture an acknowledgment or blocker before approval.

## The identity boundary matters

On the owner's developer machine, the owner runs `kei login`; every harness and worker on that host runs under the owner's Kei identity. Claude Code, Codex and OpenCode sessions on one machine share one runtime installation, and `kei harness sync` renders one native configuration per harness kind. An orchestrator and a worker of the same kind on that machine therefore get the same permissions. An unmatched command in desktop harnesses falls back to the harness's `ask` mode, not a deny. Pi is checked per call through kei-lime-pi (scopable with `harness:pi`), but still belongs to this machine's installation.

For real separation, run workers in their own OpenShell sandbox with their own runtime installation and agent, add that agent to `workers`, and keep the orchestrator on the host with the owner's role and GitHub credentials. This follows the pi-agent-template pattern: sandboxed custom harnesses fail closed. The factory is the image built by the evals harness plus `herdr worktree create`. Separate worker roles require those sandboxed worker identities.

## Interim: bot identity and wrapper

Today, add the bot identity as a repository collaborator and use a token file read only by its wrapper, as explained in [setting up a worker identity](../setting-up-a-worker-identity.md). The owner approves the PR and the worker merges it. This makes GitHub authorship distinct; it does not itself give host sessions separate Kei roles. See [merge on approve](../merge-on-approve.md) for the approval workflow.
