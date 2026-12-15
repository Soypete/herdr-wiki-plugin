---
title: Built for developer machines
---

# Built for developer machines

herdr-wiki is built for one developer running a swarm of agents on their own
machine. That shapes several choices.

## One wiki per machine

There's one wiki root per machine by default: `~/code/wiki`, or `WIKI_PATH`.
Every herdr session, every pane and every harness on that machine reads and
writes the same directory. That's the point. A Codex worker in one session
can find the decision a Claude orchestrator recorded in another.

You can also keep several named wikis on one machine (issue #59). Name them
in `$HERDR_PLUGIN_CONFIG_DIR/wiki.toml`:

```toml
[wikis]
default = "personal"

[wikis.roots]
personal = "~/code/wiki"
work = "~/code/work-wiki"
```

Then pick one per command with `wiki --wiki work ...`. The wiki is chosen in
this order, first match wins: `--wiki <name>`, `WIKI_PATH`, `[wikis] default`,
then `~/code/wiki`. An unknown name is an error that lists the configured
names; it never falls back to another wiki. Each wiki has its own inbox,
index, claims and organizer lock, so two wikis never share state or block
each other's organize pass. With no `[wikis]` table nothing changes.

It also means:

- **No server.** The wiki is plain files. Capture is an atomic rename into
  `inbox/`, and organize takes a file lock. There's no database or daemon to
  run (the scheduled organizer is optional).
- **No network and no accounts.** Capture, organize and search are local file
  operations. Nothing leaves the machine unless you put the wiki directory
  under git or sync it yourself — or you enable semantic search: when
  `WIKI_EMBED_MODEL` is set, search queries and record text are sent to the
  configured embedding server (by default an Ollama-style endpoint on this
  same machine, `127.0.0.1:11434`). See
  [environment variables](reference.md#environment-variables).
- **Local trust.** Anyone who can run a process as you can read and write the
  wiki. That's the same trust boundary as your shell history and your git
  checkouts. Don't capture secrets: the wiki is not a secret store.
- **Concurrency is local.** Locks are file locks and claims are files. They
  coordinate processes on one machine, not across machines.

## What one wiki per machine rules out

- A team sharing one live wiki between laptops.
- Picking a wiki automatically from a repository or a herdr session. You can
  keep several named wikis and choose one with `--wiki`, but the routing
  itself is still manual (a follow-up to #59).
- Agents on a remote box (a GPU server, a cloud sandbox) capturing into your
  laptop's wiki.

## Multi-wiki

Named wikis landed in #59: a `[wikis]` table in `wiki.toml` and a global
`--wiki` flag. Still open, and good follow-ups:

- choosing a wiki automatically from the herdr session or the repository;
- search that spans several roots, with results labelled by root;
- claims scoped to the wiki that owns the repository;
- sharing a wiki between machines.

If you want to pick one up, read [CONTRIBUTING.md](https://github.com/Soypete/herdr-wiki-plugin/blob/main/CONTRIBUTING.md)
first, then open a draft PR with the config shape before writing much code.
