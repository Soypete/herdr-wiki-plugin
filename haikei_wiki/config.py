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

Mode semantics:

- **on-capture** — after each capture, when pending records reach
  `min_pending`, the CLI spawns a detached `wiki organize --daemon` pass.
  The single-writer lock (`organizer._Lock`) keeps exactly one writer; a
  lock collision inside the detached pass is a logged skip, not a failure.
- **interval** — captures never trigger organize; the cadence belongs to a
  scheduler. macOS launchd: a LaunchAgent calling
  `python3 -m haikei_wiki organize --daemon` every `interval`
  (`StartInterval` = the interval in seconds). Any scheduler that can run
  the same command on a wall clock works; `wiki organize --daemon
  --interval <seconds>` also loops in-process. A `[[startup]]` manifest
  hook (herdr plugin manifest) can run the same command when the plugin
  host boots.

Durations are `<n><unit>` with unit s/m/h/d (`15m`, `1h`, `7d`).
"""

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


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
class WikiConfig:
    source: Path | None
    organize: OrganizeConfig = field(default_factory=OrganizeConfig)
    plans: PlansConfig = field(default_factory=PlansConfig)


def config_path() -> Path:
    from .vocabulary import config_dir

    return config_dir() / "wiki.toml"


_DURATION_RE = re.compile(r"\s*(\d+)\s*([smhd]?)\s*")
_UNIT_SECONDS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def duration_seconds(text: str, what: str = "duration") -> int:
    """Parse a `<n><unit>` duration ('15m', '2h', '45s', '7d') into seconds."""
    m = _DURATION_RE.fullmatch(str(text))
    if not m:
        raise ConfigError(
            f"{what} must look like '15m', '2h', '45s' or '7d', got {text!r}"
        )
    n = int(m.group(1))
    if n <= 0:
        raise ConfigError(f"{what} must be positive, got {text!r}")
    return n * _UNIT_SECONDS[m.group(2)]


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
    auto = bool(org_tbl.get("auto", False))

    plans_tbl = data.get("plans") or {}
    default_ttl = str(plans_tbl.get("default_ttl", "7d"))
    duration_seconds(default_ttl, "plans.default_ttl")

    return WikiConfig(
        source=p,
        organize=OrganizeConfig(auto=auto, mode=mode, min_pending=min_pending, interval=interval),
        plans=PlansConfig(default_ttl=default_ttl),
    )
