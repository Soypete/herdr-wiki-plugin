---
title: Built for developer machines
---

# Built for developer machines

herdr-wiki is built for one developer running a swarm of agents on their own
machine. That shapes several choices.

## One wiki per machine

There's one wiki root per machine: `~/code/wiki` by default, or `WIKI_PATH`.
Every herdr session, every pane and every harness on that machine reads and
writes the same directory. That's the point. A Codex worker in one session
can find the decision a Claude orchestrator recorded in another.

It also means:

- **No server.** The wiki is plain files. Capture is an atomic rename into
  `inbox/`, and organize takes a file lock. There's no database or daemon to
  run (the scheduled organizer is optional).
- **No network and no accounts.** Nothing leaves the machine unless you put
  the wiki directory under git or sync it yourself.
- **Local trust.** Anyone who can run a process as you can read and write the
  wiki. That's the same trust boundary as your shell history and your git
  checkouts. Don't capture secrets: the wiki is not a secret store.
- **Concurrency is local.** Locks are file locks and claims are files. They
  coordinate processes on one machine, not across machines.

## What one wiki per machine rules out

- A team sharing one live wiki between laptops.
- One machine keeping separate wikis per client or project, with captures
  routed by repository or session.
- Agents on a remote box (a GPU server, a cloud sandbox) capturing into your
  laptop's wiki.

You can get partway today by pointing `WIKI_PATH` at a different directory
per shell, but the plugin doesn't know about more than one wiki: search,
claims and audit only see the root they're given.

## Multi-wiki is a good first issue

Multi-wiki support is a deliberately open
[good first issue](https://github.com/Soypete/herdr-wiki-plugin/issues?q=is%3Aissue+label%3A%22good+first+issue%22).
A reasonable shape:

- a `[wikis]` table in `wiki.toml`, naming roots;
- a way to pick one per herdr session or per repository (the same resolution
  order plans use: flag, then env, then binding);
- search that can span several roots, with results labelled by root;
- claims scoped to the wiki that owns the repository.

If you want to pick it up, read [CONTRIBUTING.md](https://github.com/Soypete/herdr-wiki-plugin/blob/main/CONTRIBUTING.md)
first, then open a draft PR with the config shape before writing much code.
