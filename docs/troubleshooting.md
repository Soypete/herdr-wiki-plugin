---
title: Troubleshooting
---

# Troubleshooting

Real error messages, what they mean, and what to do. Messages are copied
from actual runs; check the exit code too — `2` means invalid arguments or
configuration, `1` means the operation failed (see
[global options and exit codes](commands.md#global-options-and-exit-codes)).

## `wiki: command not found`

The shell cannot find the launcher. `bin/wiki` is a symlink you create
during install — see [install](install.md#install) for the `~/.local/bin`
steps and the PATH fix for zsh, bash and fish.

## `plan start: no herdr session to bind; run inside herdr, pass --session NAME, or pass --no-bind` (exit 2)

`wiki plan start` binds the plan to a herdr session (`HERDR_SESSION`). You
are outside herdr. Either run the command inside herdr, pass
`--session NAME`, or pass `--no-bind` to create the plan unbound.

## `wiki: bad config <path>: Expected '=' after a key in a key/value pair (at line 1, column 6); set WIKI_PATH to use a wiki in the meantime` (exit 2)

`wiki.toml` in the config dir does not parse (the reason text is the TOML
parser's error). Every command that needs a wiki stops. Fix the file — or
remove it — or export `WIKI_PATH` to point at a wiki root directly; with
`WIKI_PATH` set the broken config is ignored.

## `wiki: unknown wiki 'nosuch'; configured wikis: personal` (exit 2)

`--wiki NAME` (or `wiki.toml` `[wikis] default`) named a wiki that is not
configured. The message lists the names that are configured. With no
`[wikis]` table it lists `(none configured)` — then `WIKI_PATH` or the
default wiki root applies. Named wikis are defined under `[wikis.roots]` in
`wiki.toml`; see [named wikis](reference.md#named-wikis).

## `REJECTED: entity_type 'nosuchtype' violates constraint 'entity_type must be one of the loaded capture vocabulary types' (allowed: ack, backlog, blocker, claim, contract_change, contradiction, decision, entity, handoff, plan, release, source)` (exit 2)

The capture used a type that the loaded vocabulary (`tbox.toml`) does not
define. Use one of the allowed types, or add the type to `tbox.toml`.
The same shape applies to predicates:

```text
REJECTED: link predicate 'nosuchpred' violates constraint 'link predicate must be one of the loaded capture vocabulary predicates' (allowed: about, acknowledges, answers, blocks, contradicts, derived_from, part_of, relates_to, supersedes, supports)
```

`wiki vocab diff` compares the loaded vocabulary with the starter and
shows what changed; `wiki vocab export` prints the full loaded vocabulary.

## `wiki search: embedding server unreachable at <url>; showing lexical results`

`WIKI_EMBED_MODEL` is set, so search normally sends text to the embedding
server at `WIKI_EMBED_URL` (default `http://127.0.0.1:11434`), and the server
is not running (or returned a malformed reply). This line is a warning, not a
failure: hybrid search already fell back to the lexical index and exited with
the usual search code. Start the server to get semantic results back, or
unset `WIKI_EMBED_MODEL` to silence the warning (see
[semantic search](reference.md#semantic-search-over-http)).

With an explicit `--mode semantic`, search does not fall back: it prints one
line on stderr (`wiki search: embedding server unreachable at <url>: ...`)
and exits `2`. Capture and organize keep working while the server is down;
records are indexed lexically and embeddings are caught up when the server
returns.

## Reporting a bug

Open a GitHub issue at <https://github.com/Soypete/herdr-wiki-plugin/issues>
and include:

- the command and its full output, with the exit code;
- your OS and `python3 --version`;
- `herdr --version` if the problem involves plugin actions or popups;
- `wiki.toml` / `tbox.toml` if the problem is configuration-related.

Do not paste secrets: the wiki is not a secret store and issue comments are
public. Redact absolute paths if they contain private names.
