# herdr-wiki-plugin

[![tests](https://github.com/Soypete/herdr-wiki-plugin/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Soypete/herdr-wiki-plugin/actions/workflows/tests.yml)

A [herdr](https://herdr.dev) plugin for a shared, provenance-tagged wiki for coding agents. Capture notes into an inbox, search from any pane or harness, and organize them into linked Markdown pages.

Read the [documentation site](https://soypete.github.io/herdr-wiki-plugin/) for concepts, tutorials and guides, and the [reference](docs/reference.md) for commands and configuration.

See the [command reference](docs/commands.md) for all CLI commands and options.

## Requirements and install

You need herdr 0.7.5 or later and Python 3.11 or later. There are no runtime Python dependencies. The default wiki is one shared directory at `~/code/wiki` (set `WIKI_PATH` to choose another root); you can also keep several named wikis and pick one per command with `--wiki` — see [named wikis](docs/reference.md#named-wikis). See [developer machines](docs/developer-machines.md).

```sh
herdr plugin install Soypete/herdr-wiki-plugin
herdr plugin list
herdr plugin action list --plugin herdr.wiki
```

For agent CLI access, clone the repository and put the launcher on your PATH:

```sh
git clone https://github.com/Soypete/herdr-wiki-plugin
mkdir -p ~/.local/bin
ln -s "$PWD/herdr-wiki-plugin/bin/wiki" ~/.local/bin/wiki
command -v wiki || echo 'add ~/.local/bin to your PATH'
wiki search "your topic"
wiki capture --title "A decision" --type decision --content "What we chose and why"
wiki organize
```

[Install, upgrade and uninstall](docs/install.md) covers requirements, the
declared-versus-tested compatibility matrix, upgrades, removal and a
first-run walkthrough; [troubleshooting](docs/troubleshooting.md) lists
common errors and how to report a bug.

In herdr, `prefix+w` opens search and `prefix+W` opens capture. The default workspace picker may also use `prefix+w`; rebind one if they conflict. See [agent skills](skills/README.md), [worker identity](docs/setting-up-a-worker-identity.md), and [contributing](CONTRIBUTING.md).

## Migration

### Migrating from haikei.wiki

The plugin id changed from `haikei.wiki` to `herdr.wiki` (owner decision,
2026-11-15); the plugin display name is now "Herdr Wiki". Action names moved
with the id: `haikei.wiki.search` → `herdr.wiki.search`, and likewise for
`capture`, `organize` and `context-dump`. To migrate an existing install:

1. Unlink the old id:

   ```
   herdr plugin unlink haikei.wiki
   ```

2. Move your config dir — herdr names it by plugin id, so the directory
   changed with the id:

   ```
   mkdir -p ~/.config/herdr/plugins/herdr.wiki
   mv ~/.config/herdr/plugins/haikei.wiki/tbox.toml \
      ~/.config/herdr/plugins/herdr.wiki/
   ```

   If you use a custom config root (`HERDR_PLUGIN_CONFIG_DIR`), move
   `tbox.toml` from the sibling `haikei.wiki` dir the same way. Until you
   move it, the plugin keeps reading the legacy file and prints a one-line
   migration hint to stderr — it never copies or deletes your files.

3. Link again:

   ```
   herdr plugin link /path/to/herdr-wiki-plugin
   ```

   (or `herdr plugin install Soypete/herdr-wiki-plugin` for a fresh install
   of the published plugin)

Then update any scripts or keybinding references to the old action names.
The scheduled launchd job keeps its label and file name
(`scripts/com.haikei.wiki-organize.plist`) — no unload/load is needed.

MIT licensed; see [LICENSE](LICENSE).
