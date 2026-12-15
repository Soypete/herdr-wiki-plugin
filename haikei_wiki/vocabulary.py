"""Closed capture vocabulary loaded from tbox.toml.

The vocabulary is a pure config artifact. It is intentionally shaped like a
minimal T-box (entity types + link predicates) so it can later be replaced by
a proper capture T-box (a new .ttl in the ontologies repo) without changing
plugin code. It is NOT the education T-box
(education/TBOX_LEARNING_SOFTWARE.ttl), which models curricula, not captures.

Enforcement is at the write boundary: a capture whose entity type or link
predicate is not in the loaded vocabulary is rejected. Nothing is normalized
or coerced to a default.
"""

import errno
import json
import os
import re
import shutil
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

STARTER_TBOX = Path(__file__).resolve().parent / "starter_tbox.toml"

# The plugin id herdr names config/state dirs by (herdr-plugin.toml).
PLUGIN_ID = "herdr.wiki"
# Pre-rename id: existing installs have their config under this name.
LEGACY_PLUGIN_ID = "haikei.wiki"


class VocabularyViolation(ValueError):
    """A capture violated the closed capture vocabulary."""


# The predicate a legacy (pre-T-box-v2) vocabulary may lack without the
# capture failing: `part_of` was added with plan provenance, and session-bound
# captures legitimately carry it against older tbox.toml files.
NEVER_FATAL_PREDICATE = "part_of"


@dataclass(frozen=True)
class EntityType:
    """One entity type: the old string form is `description` only.

    The rich form (PR 7, T-box v2) adds `definition`, `use_when`, `not_when`
    (naming the type to use instead) and `examples`. The TOML table form is

        [entity_types.backlog]
        description = "..."
        definition = "..."
        use_when = "..."
        not_when = "You are recording a choice already made: use decision."
        examples = ["...", "..."]

    while `claim = "description"` stays valid. TTL export maps definition to
    skos:definition, use_when and not_when to skos:scopeNote, and examples to
    skos:example.
    """

    name: str
    description: str = ""
    definition: str = ""
    use_when: str = ""
    not_when: str = ""
    examples: tuple = ()


_RICH_TYPE_KEYS = ("description", "definition", "use_when", "not_when", "examples")


def _entity_type(name: str, value) -> EntityType:
    if isinstance(value, str):
        return EntityType(name=name, description=value)
    if isinstance(value, dict):
        unknown = sorted(set(value) - set(_RICH_TYPE_KEYS))
        if unknown:
            raise ValueError(
                f"entity type '{name}' has unknown key(s) {', '.join(unknown)} "
                f"(known: {', '.join(_RICH_TYPE_KEYS)})"
            )
        examples = value.get("examples", [])
        if not isinstance(examples, (list, tuple)) or not all(
            isinstance(e, str) for e in examples
        ):
            raise ValueError(f"entity type '{name}': examples must be a list of strings")
        for key in ("description", "definition", "use_when", "not_when"):
            if not isinstance(value.get(key, ""), str):
                raise ValueError(f"entity type '{name}': {key} must be a string")
        return EntityType(
            name=name,
            description=str(value.get("description", "")),
            definition=str(value.get("definition", "")),
            use_when=str(value.get("use_when", "")),
            not_when=str(value.get("not_when", "")),
            examples=tuple(examples),
        )
    raise ValueError(
        f"entity type '{name}' must be a description string or a table "
        f"with any of {', '.join(_RICH_TYPE_KEYS)}"
    )


@dataclass(frozen=True)
class PredicateAxioms:
    """Optional T-box axioms for one link predicate.

    Domain is ADVISORY: real captures use predicates across types (a
    9k-record audit found `acknowledges` on handoffs and `blocks` on
    claims), so a mismatch is reported by `wiki audit`, never rejected at
    the write boundary. Range is enforced at the write boundary since
    2026-12-15 (haikei_wiki/link_targets.py): a link target that resolves to
    a record or page must be of a type inside the range, and `part_of` must
    resolve at all — a plan id, a plan page, or the capture id of a plan.
    The audit keeps reporting range mismatches on records written before
    that, plus unresolvable targets of other ranged predicates.
    """

    domain: frozenset = field(default_factory=frozenset)
    range: frozenset = field(default_factory=frozenset)
    inverse: str | None = None
    symmetric: bool = False


@dataclass(frozen=True)
class Vocabulary:
    entity_types: frozenset = field(default_factory=frozenset)
    link_predicates: frozenset = field(default_factory=frozenset)
    descriptions: dict = field(default_factory=dict, compare=False)
    axioms: dict = field(default_factory=dict, compare=False)
    classes: dict = field(default_factory=dict, compare=False)
    type_defs: dict = field(default_factory=dict, compare=False)

    def domain_violation(self, entity_type: str, predicate: str) -> str | None:
        ax = self.axioms.get(predicate)
        if ax is None or not ax.domain or entity_type in ax.domain:
            return None
        return (
            f"'{entity_type}' uses '{predicate}' outside its domain "
            f"({', '.join(sorted(ax.domain))})"
        )

    def range_violation(self, predicate: str, target_type: str | None) -> str | None:
        ax = self.axioms.get(predicate)
        if target_type is None or ax is None or not ax.range or target_type in ax.range:
            return None
        return (
            f"'{predicate}' points at a '{target_type}' outside its range "
            f"({', '.join(sorted(ax.range))})"
        )

    def inverse_of(self, predicate: str) -> str | None:
        ax = self.axioms.get(predicate)
        if ax is None:
            return None
        if ax.symmetric:
            return predicate
        return ax.inverse

    def types_in_class(self, name: str) -> frozenset:
        if name not in self.classes:
            allowed = ", ".join(sorted(self.classes)) or "none defined"
            raise VocabularyViolation(f"unknown class '{name}' (known: {allowed})")
        return self.classes[name]

    def check_entity_type(self, entity_type: str) -> None:
        if entity_type not in self.entity_types:
            allowed = ", ".join(sorted(self.entity_types))
            raise VocabularyViolation(
                f"entity_type '{entity_type}' violates constraint "
                f"'entity_type must be one of the loaded capture vocabulary "
                f"types' (allowed: {allowed})"
            )

    def check_link_predicate(self, predicate: str) -> None:
        if predicate not in self.link_predicates:
            allowed = ", ".join(sorted(self.link_predicates))
            raise VocabularyViolation(
                f"link predicate '{predicate}' violates constraint "
                f"'link predicate must be one of the loaded capture "
                f"vocabulary predicates' (allowed: {allowed})"
            )

    def check_capture(self, entity_type: str, links: list[dict]) -> None:
        if not entity_type:
            raise VocabularyViolation(
                "entity_type is missing; constraint 'entity_type must be one "
                "of the loaded capture vocabulary types' requires an explicit "
                "type - no default is applied"
            )
        self.check_entity_type(entity_type)
        for link in links or []:
            if not isinstance(link, dict):
                # Real-data case (PR 8): an old capture recorded links as
                # bare strings. Such a record is malformed - rejected at
                # capture time, quarantined by organize (inbox/rejected/)
                # instead of crashing the pass.
                raise VocabularyViolation(
                    f"link is not an object (got {type(link).__name__}): "
                    f"{link!r}; links must be {{predicate, target}} dicts - "
                    "re-capture with structured links"
                )
            predicate = link.get("predicate", "")
            if not predicate:
                raise VocabularyViolation(
                    "link is missing a predicate; constraint 'link predicate "
                    "must be one of the loaded capture vocabulary predicates' "
                    "requires an explicit predicate"
                )
            if (
                predicate == NEVER_FATAL_PREDICATE
                and predicate not in self.link_predicates
            ):
                # Owner decision (PR 7): part_of is never fatal. A vocabulary
                # that predates plan provenance must not reject session-bound
                # captures; the link is kept and `wiki migrate vocabulary`
                # makes the predicate first-class.
                continue
            self.check_link_predicate(predicate)
            if not link.get("target"):
                raise VocabularyViolation(
                    f"link with predicate '{predicate}' is missing a target; "
                    "constraint 'links require a non-empty target' was violated"
                )

    def missing_part_of(self, links: list[dict]) -> bool:
        """True when a capture carries a part_of link the vocabulary lacks.

        Such a link is never fatal (see check_capture); callers use this to
        print the one-line `wiki migrate vocabulary` hint.
        """
        return any(
            isinstance(link, dict)
            and link.get("predicate") == NEVER_FATAL_PREDICATE
            and NEVER_FATAL_PREDICATE not in self.link_predicates
            for link in links or []
        )


def config_dir() -> Path:
    d = os.environ.get("HERDR_PLUGIN_CONFIG_DIR")
    if d:
        return Path(d)
    return Path.home() / ".config" / "herdr" / "plugins" / PLUGIN_ID


def legacy_config_dir() -> Path:
    """The pre-rename per-id config dir, a sibling of the current one.

    herdr names each plugin's config dir by its plugin id, so the id rename
    moved the directory: the legacy dir sits next to the new one under the
    same parent (whether that parent is ~/.config/herdr/plugins or whatever
    HERDR_PLUGIN_CONFIG_DIR points at).
    """
    return config_dir().parent / LEGACY_PLUGIN_ID


def vocabulary_path() -> Path:
    """Locate tbox.toml, falling back to a legacy haikei.wiki config dir.

    After the id rename the config dir moved. Until the user moves their
    tbox.toml over, keep reading the legacy file and print a one-line hint
    to stderr. Never copy or delete the user's files: migration is a human
    decision (README, 'Migrating from haikei.wiki').
    """
    tbox = config_dir() / "tbox.toml"
    if tbox.exists():
        return tbox
    legacy = legacy_config_dir() / "tbox.toml"
    if legacy.exists():
        print(
            f"{PLUGIN_ID}: no tbox.toml in this config dir; using the legacy "
            f"{legacy} - move it to {tbox} (README: 'Migrating from "
            f"{LEGACY_PLUGIN_ID}')",
            file=sys.stderr,
        )
        return legacy
    return tbox


def seed_config_dir() -> Path:
    """Ensure the config dir exists and contains tbox.toml.

    Seeds the shipped starter vocabulary on first run. Never overwrites an
    existing tbox.toml - schema changes are a human decision. Skipped while
    a legacy haikei.wiki vocabulary exists: seeding a fresh starter here
    would shadow the user's customized legacy file.

    The seed is published atomically (see _publish_starter): a concurrent
    capture on a fresh setup sees either no tbox.toml or a complete one,
    never the empty or half-written file a plain copy would expose.
    """
    d = config_dir()
    d.mkdir(parents=True, exist_ok=True)
    tbox = d / "tbox.toml"
    if not tbox.exists() and not (legacy_config_dir() / "tbox.toml").exists():
        _publish_starter(tbox)
    return d


# Errnos meaning "this filesystem cannot hard-link these files" (some
# network mounts, certain container volumes, macOS exFAT): fall back to a
# re-checked os.replace. The re-check still refuses to replace a tbox.toml
# that exists at publish time; the no-overwrite window just widens to it.
# ENOTSUP is listed separately from EOPNOTSUPP: on macOS os.link on a
# filesystem without hard-link support fails with ENOTSUP (45), which is
# a different number from EOPNOTSUPP (102) there (on Linux they alias).
# Anything else (EACCES, EIO, ...) is a real error and is raised.
_NO_HARDLINK_ERRNOS = frozenset(
    {
        errno.EPERM,
        errno.ENOTSUP,
        errno.EOPNOTSUPP,
        errno.ENOSYS,
        errno.EXDEV,
        errno.EMLINK,
    }
)


def _publish_starter(tbox: Path) -> None:
    """Put the starter vocabulary at tbox atomically, never overwriting.

    shutil.copyfile opens the destination first, so tbox.toml exists empty
    before the starter content lands; a concurrent first-run capture can
    then read it empty ('must define non-empty [entity_types] and
    [link_predicates] tables') or half-written (TOMLDecodeError). Instead:
    write the starter to a uniquely named temporary file in the same
    directory, then os.link it into place. link() is atomic and fails with
    FileExistsError instead of overwriting a tbox.toml the user or another
    process just created - theirs wins, ours is discarded. The temporary
    file is always removed, also on errors.
    """
    tmp = tbox.parent / f".{tbox.name}.{os.getpid()}.{uuid4().hex}.tmp"
    try:
        # open() creates the temp with 0666 & ~umask, the mode a plain
        # copy would produce (tempfile's 0600 would not).
        with open(STARTER_TBOX, "rb") as src, open(tmp, "wb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        try:
            os.link(tmp, tbox)
        except FileExistsError:
            # Another process (or the user) created tbox.toml first: keep
            # theirs, drop ours.
            return
        except OSError as e:
            if e.errno not in _NO_HARDLINK_ERRNOS:
                raise
            if not tbox.exists():
                os.replace(tmp, tbox)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def load_vocabulary(path: Path | None = None) -> Vocabulary:
    if path is None:
        seed_config_dir()
        path = vocabulary_path()
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"capture vocabulary not found: {path}")
    with open(path, "rb") as f:
        data = tomllib.load(f)
    types_tbl = data.get("entity_types", {})
    preds_tbl = data.get("link_predicates", {})
    entity_types = frozenset(types_tbl)
    link_predicates = frozenset(preds_tbl)
    if not entity_types or not link_predicates:
        raise ValueError(
            f"vocabulary file {path} must define non-empty [entity_types] "
            "and [link_predicates] tables"
        )

    def _types(where: str, names) -> frozenset:
        unknown = sorted(set(names) - entity_types)
        if unknown:
            raise ValueError(
                f"vocabulary file {path}: {where} names unknown entity "
                f"type(s) {', '.join(unknown)}"
            )
        return frozenset(names)

    axioms = {}
    for pred, tbl in data.get("predicate_axioms", {}).items():
        if pred not in link_predicates:
            raise ValueError(
                f"vocabulary file {path}: [predicate_axioms.{pred}] names a "
                "predicate missing from [link_predicates]"
            )
        axioms[pred] = PredicateAxioms(
            domain=_types(f"{pred}.domain", tbl.get("domain", [])),
            range=_types(f"{pred}.range", tbl.get("range", [])),
            inverse=tbl.get("inverse") or None,
            symmetric=bool(tbl.get("symmetric", False)),
        )
    classes = {
        name: _types(f"class {name}", members)
        for name, members in data.get("classes", {}).items()
    }
    type_defs = {
        name: _entity_type(name, value) for name, value in types_tbl.items()
    }
    descriptions = {
        **{td.name: td.description for td in type_defs.values()},
        **{k: str(v) for k, v in preds_tbl.items()},
    }
    return Vocabulary(
        entity_types=entity_types,
        link_predicates=link_predicates,
        descriptions=descriptions,
        axioms=axioms,
        classes=classes,
        type_defs=type_defs,
    )


def _type_is_rich(td: EntityType | None) -> bool:
    """A type carries classification metadata (vs a bare description string)."""
    return td is not None and bool(td.definition or td.use_when or td.examples)


def diff_vocabulary(live: Vocabulary, starter: Vocabulary) -> dict:
    """Report drift between an installed vocabulary and the shipped starter.

    Read-only: migration is a human decision. Beyond missing/extra terms it
    reports classification drift: types the starter describes richly that
    the install still carries as a bare string (`missing_metadata`) and
    types whose description text differs (`description_differs`). Neither is
    auto-fixed: taking the starter's wording is an explicit opt-in
    (`wiki migrate vocabulary --definitions`).
    """
    both = starter.entity_types & live.entity_types
    return {
        "missing_types": sorted(starter.entity_types - live.entity_types),
        "extra_types": sorted(live.entity_types - starter.entity_types),
        "missing_predicates": sorted(starter.link_predicates - live.link_predicates),
        "extra_predicates": sorted(live.link_predicates - starter.link_predicates),
        "missing_axioms": sorted(set(starter.axioms) - set(live.axioms)),
        "missing_classes": sorted(set(starter.classes) - set(live.classes)),
        "missing_metadata": sorted(
            t
            for t in both
            if _type_is_rich(starter.type_defs.get(t))
            and not _type_is_rich(live.type_defs.get(t))
        ),
        "description_differs": sorted(
            t
            for t in both
            if live.descriptions.get(t, "") != starter.descriptions.get(t, "")
        ),
    }


# Namespace for the generated capture T-box. It resolves under the project's
# GitHub Pages site; it is deliberately NOT the education T-box namespace.
TTL_NAMESPACE = "https://soypete.github.io/herdr-wiki-plugin/ns/capture#"


def _camel(name: str, upper: bool) -> str:
    parts = [p for p in name.split("_") if p]
    head = parts[0].capitalize() if upper else parts[0]
    return head + "".join(p.capitalize() for p in parts[1:])


def _ttl_str(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"@en'


def export_ttl(vocab: Vocabulary) -> str:
    """Render the vocabulary as an RDFS/OWL Turtle T-box (deterministic).

    TOML stays the zero-dependency runtime config; this export is for people
    and tools that want the ontology as Turtle.
    """
    cls = lambda n: "hw:" + _camel(n, upper=True)  # noqa: E731
    prop = lambda n: "hw:" + _camel(n, upper=False)  # noqa: E731
    out = [
        "# GENERATED from starter_tbox.toml by `wiki vocab export --ttl`.",
        "# Do not edit by hand: edit the TOML and regenerate.",
        f"@prefix hw: <{TTL_NAMESPACE}> .",
        "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix skos: <http://www.w3.org/2004/02/skos/core#> .",
        "",
        "hw: a owl:Ontology ;",
        '    rdfs:label "herdr wiki capture T-box"@en .',
        "",
    ]
    member_of = {}
    for cname in sorted(vocab.classes):
        out.append(f"{cls(cname)} a owl:Class .")
        for t in vocab.classes[cname]:
            member_of.setdefault(t, []).append(cname)
    if vocab.classes:
        out.append("")
    for t in sorted(vocab.entity_types):
        lines = [f"{cls(t)} a owl:Class"]
        for parent in sorted(member_of.get(t, [])):
            lines.append(f"    rdfs:subClassOf {cls(parent)}")
        lines.append(f'    rdfs:label "{t}"@en')
        if vocab.descriptions.get(t):
            lines.append(f"    rdfs:comment {_ttl_str(vocab.descriptions[t])}")
        td = vocab.type_defs.get(t)
        if td is not None:
            if td.definition:
                lines.append(f"    skos:definition {_ttl_str(td.definition)}")
            if td.use_when:
                lines.append(f"    skos:scopeNote {_ttl_str(td.use_when)}")
            if td.not_when:
                lines.append(f"    skos:scopeNote {_ttl_str(td.not_when)}")
            for example in td.examples:
                lines.append(f"    skos:example {_ttl_str(example)}")
        out.append(" ;\n".join(lines) + " .")
    out.append("")
    for p in sorted(vocab.link_predicates):
        ax = vocab.axioms.get(p)
        kind = "owl:ObjectProperty"
        if ax and ax.symmetric:
            kind += ", owl:SymmetricProperty"
        lines = [f"{prop(p)} a {kind}"]
        if ax:
            for d in sorted(ax.domain):
                lines.append(f"    rdfs:domain {cls(d)}")
            for r in sorted(ax.range):
                lines.append(f"    rdfs:range {cls(r)}")
            if ax.inverse and not ax.symmetric:
                lines.append(f"    owl:inverseOf {prop(ax.inverse)}")
        lines.append(f'    rdfs:label "{p}"@en')
        if vocab.descriptions.get(p):
            lines.append(f"    rdfs:comment {_ttl_str(vocab.descriptions[p])}")
        out.append(" ;\n".join(lines) + " .")
    # Inverses are named for traversal; declare them so the graph is closed.
    inverses = sorted(
        {ax.inverse for ax in vocab.axioms.values() if ax.inverse and not ax.symmetric}
        - set(vocab.link_predicates)
    )
    if inverses:
        out.append("")
        for inv in inverses:
            out.append(f'{prop(inv)} a owl:ObjectProperty ;\n    rdfs:label "{inv}"@en .')
    return "\n".join(out) + "\n"


# Where the skills worker commits the generated classification guide (PR 7).
# plan-core owns the generator; the drift test skips until the file exists.
SKILL_MD_REL = Path("skills/claude/wiki/references/classification.md")


def export_skill_md(vocab: Vocabulary) -> str:
    """Render the vocabulary as the wiki skill's classification guide.

    Deterministic: same vocabulary, same bytes. The skills worker commits the
    generated file at SKILL_MD_REL (mirrored across the harness skill copies);
    tests/test_tbox_v2.py drift-checks the committed copy against this output.
    """
    lines = [
        "<!-- GENERATED from starter_tbox.toml by `wiki vocab export --skill-md`.",
        "     Do not edit by hand: edit the TOML and regenerate. -->",
        "",
        "# Capture classification guide",
        "",
        "The capture vocabulary is CLOSED: a capture whose entity type or link",
        "predicate is not listed here is rejected at the write boundary.",
        "",
    ]
    for t in sorted(vocab.entity_types):
        td = vocab.type_defs.get(t) or EntityType(name=t)
        lines.append(f"## {t}")
        lines.append("")
        if td.description:
            lines.append(td.description)
            lines.append("")
        if td.definition:
            lines.append(f"- Definition: {td.definition}")
        if td.use_when:
            lines.append(f"- Use when: {td.use_when}")
        if td.not_when:
            lines.append(f"- Not when: {td.not_when}")
        for example in td.examples:
            lines.append(f"- Example: {example}")
        lines.append("")
    lines.append("## Link predicates")
    lines.append("")
    for p in sorted(vocab.link_predicates):
        lines.append(f"- `{p}`: {vocab.descriptions.get(p, '')}")
    lines.append("")
    return "\n".join(lines) + "\n"


def _toml_str(text: str) -> str:
    # JSON string escaping is valid for TOML basic strings.
    return json.dumps(text, ensure_ascii=False)


def _axiom_table(pred: str, ax: PredicateAxioms) -> str:
    lines = [f"[predicate_axioms.{pred}]"]
    if ax.domain:
        lines.append(f"domain = {json.dumps(sorted(ax.domain))}")
    if ax.range:
        lines.append(f"range = {json.dumps(sorted(ax.range))}")
    if ax.inverse:
        lines.append(f"inverse = {_toml_str(ax.inverse)}")
    if ax.symmetric:
        lines.append("symmetric = true")
    return "\n".join(lines)


def _insert_after_header(text: str, header: str, lines: list[str]) -> str:
    if not lines:
        return text
    if header not in text:
        raise ValueError(f"installed vocabulary has no {header} table")
    return text.replace(header, header + "\n" + "\n".join(lines), 1)


def _entity_type_table(td: EntityType) -> list[str]:
    lines = [f"[entity_types.{td.name}]"]
    if td.description:
        lines.append(f"description = {_toml_str(td.description)}")
    if td.definition:
        lines.append(f"definition = {_toml_str(td.definition)}")
    if td.use_when:
        lines.append(f"use_when = {_toml_str(td.use_when)}")
    if td.not_when:
        lines.append(f"not_when = {_toml_str(td.not_when)}")
    if td.examples:
        lines.append(f"examples = {json.dumps(list(td.examples), ensure_ascii=False)}")
    return lines


def _remove_entity_string_line(text: str, name: str) -> str:
    """Drop the `name = "..."` line from the [entity_types] table (used only
    by the explicit --definitions opt-in; never by the default migration)."""
    out = []
    in_types = False
    removed = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            in_types = stripped == "[entity_types]"
        elif in_types and not removed and re.match(rf"^{re.escape(name)}\s*=", stripped):
            removed = True
            continue
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def migrate_vocabulary_text(
    text: str, live: Vocabulary, starter: Vocabulary, *, definitions: bool = False
) -> tuple[str, list[str], list[tuple[str, str, str]]]:
    """Append starter terms the installed vocabulary lacks. Append-only.

    Never rewrites or removes an existing line by default: custom types,
    custom descriptions and custom axioms are kept. New types arrive in the
    starter's form (rich table when the starter carries classification
    metadata). Returns (new_text, changes, replacements).

    `definitions=True` is the explicit opt-in to take the starter's
    classification for types the install still has as a bare string: their
    string line is replaced by the starter's rich table - which REPLACES
    the user's one-line description. `replacements` lists that as
    (type, old_description, new_description) so the caller can say so
    plainly and show the old text. Types the user already has in rich form
    are never touched, whatever their wording.
    """
    d = diff_vocabulary(live, starter)
    changes: list[str] = []
    replacements: list[tuple[str, str, str]] = []
    string_types = [t for t in d["missing_types"] if not _type_is_rich(starter.type_defs.get(t))]
    rich_types = [t for t in d["missing_types"] if _type_is_rich(starter.type_defs.get(t))]
    pred_lines = [
        f"{p} = {_toml_str(starter.descriptions.get(p, p))}" for p in d["missing_predicates"]
    ]
    text = _insert_after_header(
        text,
        "[entity_types]",
        [f"{t} = {_toml_str(starter.descriptions.get(t, t))}" for t in string_types],
    )
    text = _insert_after_header(text, "[link_predicates]", pred_lines)
    changes += [f"type {t}" for t in d["missing_types"]]
    changes += [f"predicate {p}" for p in d["missing_predicates"]]

    tail: list[str] = []
    for t in rich_types:
        tail.append("")
        tail.extend(_entity_type_table(starter.type_defs[t]))
    if "[classes]" not in text and starter.classes:
        tail.append("")
        tail.append("[classes]")
        for name in sorted(starter.classes):
            tail.append(f"{name} = {json.dumps(sorted(starter.classes[name]))}")
        changes.append("classes " + ", ".join(sorted(starter.classes)))
    for pred in d["missing_axioms"]:
        if f"[predicate_axioms.{pred}]" in text:
            continue
        tail.append("")
        tail.append(_axiom_table(pred, starter.axioms[pred]))
        changes.append(f"axioms for {pred}")
    if definitions:
        take = [
            t
            for t in sorted(set(d["missing_metadata"]) | set(d["description_differs"]))
            if not _type_is_rich(live.type_defs.get(t))
        ]
        for t in take:
            old_desc = live.descriptions.get(t, "")
            new_desc = starter.descriptions.get(t, "")
            text = _remove_entity_string_line(text, t)
            tail.append("")
            tail.extend(_entity_type_table(starter.type_defs[t]))
            changes.append(f"definition for {t} (was a plain string)")
            replacements.append((t, old_desc, new_desc))
    if tail:
        text = text.rstrip("\n") + "\n\n# --- added by `wiki migrate vocabulary` ---\n" + "\n".join(tail) + "\n"
    return text, changes, replacements
