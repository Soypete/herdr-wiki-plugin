"""Optional plugin configuration: `$HERDR_PLUGIN_CONFIG_DIR/wiki.toml`.

Follows the workers_config.py pattern: absent file = today's behavior.

    # $HERDR_PLUGIN_CONFIG_DIR/wiki.toml
    [organize]
    auto = false                  # run organize automatically after captures
    mode = "on-capture"           # "on-capture" | "interval"
    min_pending = 5               # on-capture: organize at/above this many pending records
    interval = "15m"              # interval mode: cadence for the daemon runner

    [plans]
    default_ttl = "7d"            # wiki plan start default (flag overrides)

    [wikis]
    default = "personal"         # wiki used when WIKI_PATH is unset

    [wikis.roots]
    personal = "~/code/wiki"
    work = "~/code/work-wiki"

Wiki selection order (first match wins): `--wiki <name>`, `WIKI_PATH`,
`[wikis] default`, then `~/code/wiki`. An unknown `--wiki` name is an error
that lists the configured names; it never falls back to another wiki.

Mode semantics:

- **on-capture** — after each capture, when pending records reach
  `min_pending`, the CLI spawns a detached `wiki organize --daemon` pass
  (both `bin/wiki capture` and the `bin/wiki_capture.py` capture popup).
  The single-writer lock (`organizer._Lock`) keeps exactly one writer; a
  lock collision inside the detached pass is a logged skip, not a failure.
  In this mode `wiki organize --daemon` without `--interval` stays a
  ONE-SHOT pass — the launchd LaunchAgent use (StartInterval = the
  cadence in seconds).
- **interval** — captures never trigger organize; the cadence belongs to
  the daemon: `wiki organize --daemon` WITHOUT `--interval` loops at
  `[organize] interval` (schedule it with launchd KeepAlive/RunAtLoad or
  any supervisor, NOT StartInterval — StartInterval would stack loops).
  `--interval <seconds>` still overrides for one-shot or explicit-loop
  use. A `[[startup]]` manifest hook (herdr plugin manifest) can run the
  same command when the plugin host boots.

Durations reuse plan_registry.parse_duration: `<n><unit>` with unit
m/h/d/w (`90m`, `12h`, `7d`, `2w`). One parser, one set of units — a
`default_ttl` (or `interval`) accepted here is accepted by plan start.
"""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .plan_registry import PlanError, parse_duration


class ConfigError(ValueError):
    pass


@dataclass
class OrganizeConfig:
    auto: bool = False
    mode: str = "on-capture"  # "on-capture" | "interval"
    min_pending: int = 5
    interval: str = "15m"


@dataclass
class PlansConfig:
    default_ttl: str = "7d"


@dataclass
class WikisConfig:
    default: str | None = None
    roots: dict = field(default_factory=dict)


@dataclass
class WikiConfig:
    source: Path | None
    organize: OrganizeConfig = field(default_factory=OrganizeConfig)
    plans: PlansConfig = field(default_factory=PlansConfig)
    wikis: WikisConfig = field(default_factory=WikisConfig)


def config_path() -> Path:
    from .vocabulary import config_dir

    return config_dir() / "wiki.toml"


_UNIT_LABEL = "use 90m, 12h, 7d or 2w"


def duration_seconds(text: str, what: str = "duration") -> int:
    """Seconds for a plan_registry duration ('90m', '12h', '7d', '2w').

    Wraps plan_registry.parse_duration so there is ONE duration language:
    anything this config accepts, `wiki plan start --ttl` accepts too.
    """
    try:
        td = parse_duration(str(text))
    except PlanError as e:
        raise ConfigError(f"{what}: {e}") from e
    secs = int(td.total_seconds())
    if secs <= 0:
        raise ConfigError(f"{what} must be positive ({_UNIT_LABEL}), got {text!r}")
    return secs


def load_config(path: Path | None = None) -> WikiConfig:
    """Load wiki.toml. Missing file = defaults (today's behavior)."""
    p = Path(path) if path else config_path()
    if not p.exists():
        return WikiConfig(source=None)
    try:
        data = tomllib.loads(p.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, OSError) as e:
        raise ConfigError(f"bad config {p}: {e}") from e

    org_tbl = data.get("organize") or {}
    mode = str(org_tbl.get("mode", "on-capture"))
    if mode not in ("on-capture", "interval"):
        raise ConfigError(
            f"organize.mode must be on-capture or interval, got {mode!r}"
        )
    min_pending = org_tbl.get("min_pending", 5)
    if not isinstance(min_pending, int) or isinstance(min_pending, bool) or min_pending < 0:
        raise ConfigError("organize.min_pending must be a non-negative int")
    interval = str(org_tbl.get("interval", "15m"))
    duration_seconds(interval, "organize.interval")
    auto = org_tbl.get("auto", False)
    if not isinstance(auto, bool):
        raise ConfigError(
            f"organize.auto must be a TOML boolean (true or false), got {auto!r}"
        )

    plans_tbl = data.get("plans") or {}
    default_ttl = str(plans_tbl.get("default_ttl", "7d"))
    duration_seconds(default_ttl, "plans.default_ttl")

    wikis_tbl = data.get("wikis") or {}
    if not isinstance(wikis_tbl, dict):
        raise ConfigError("[wikis] must be a TOML table")
    roots_val = wikis_tbl.get("roots") or {}
    if not isinstance(roots_val, dict):
        raise ConfigError("[wikis.roots] must be a TOML table of name = path")
    roots = {}
    for name, root in roots_val.items():
        if not isinstance(root, str) or not root.strip():
            raise ConfigError(
                f"wikis.roots.{name} must be a non-empty path string, got {root!r}"
            )
        roots[str(name)] = root.strip()
    default_wiki = wikis_tbl.get("default")
    if default_wiki is not None:
        default_wiki = str(default_wiki).strip()
        if default_wiki not in roots:
            raise ConfigError(
                f"wikis.default {default_wiki!r} is not one of the configured "
                f"wikis: {', '.join(sorted(roots)) or '(none)'}"
            )

    return WikiConfig(
        source=p,
        organize=OrganizeConfig(auto=auto, mode=mode, min_pending=min_pending, interval=interval),
        plans=PlansConfig(default_ttl=default_ttl),
        wikis=WikisConfig(default=default_wiki, roots=roots),
    )
