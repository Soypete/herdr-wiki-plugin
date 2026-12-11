# Changelog

## Unreleased

### Added

- **T-box axioms.** `tbox.toml` can now declare `[classes]` (the starter
  groups types into `knowledge` and `coordination`) and
  `[predicate_axioms.<name>]` with `domain`, `range`, `inverse` and
  `symmetric`. Domain and range are advisory: the write boundary still only
  checks that a type or predicate exists, and the new
  `wiki audit --vocabulary` reports mismatches. Existing `tbox.toml` files
  load unchanged.
- **New predicates `supersedes` and `part_of`.** Use `supersedes`, not
  `contradicts`, when a newer decision or plan replaces an older one.
  `part_of` links a capture to its plan.
- **`wiki vocab diff`** shows how the installed vocabulary differs from the
  starter. **`wiki migrate vocabulary`** appends whatever is missing and
  never rewrites or removes a line. It is opt-in: without `--yes` it only
  prints the changes. `plan-vocabulary` still works.
- **Turtle export.** `wiki vocab export --ttl` renders the vocabulary as an
  RDFS/OWL T-box. The starter's rendering ships as
  `haikei_wiki/capture_tbox.ttl`, and a test fails if it drifts from the
  TOML.

### Changed

- **Plugin id renamed `haikei.wiki` → `herdr.wiki`** (owner decision,
  2026-11-15). Action names moved with the id (`herdr.wiki.search`,
  `herdr.wiki.capture`, `herdr.wiki.organize`, `herdr.wiki.context-dump`)
  and the plugin display name is now "Herdr Wiki". The `haikei_wiki`
  Python package, the `wiki` CLI and the launchd label
  (`com.haikei.wiki-organize`) are unchanged. The config dir herdr gives a
  plugin is named by its id, so existing installs move their `tbox.toml`
  once — see [README › Migrating from haikei.wiki](README.md#migrating-from-haikeiwiki).
  Until then the plugin keeps reading the legacy config file and prints a
  one-line migration hint to stderr; it never copies or deletes your files.
