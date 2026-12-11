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

import json
import os
import shutil
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

STARTER_TBOX = Path(__file__).resolve().parent / "starter_tbox.toml"

# The plugin id herdr names config/state dirs by (herdr-plugin.toml).
PLUGIN_ID = "herdr.wiki"
# Pre-rename id: existing installs have their config under this name.
LEGACY_PLUGIN_ID = "haikei.wiki"


class VocabularyViolation(ValueError):
    """A capture violated the closed capture vocabulary."""


@dataclass(frozen=True)
class PredicateAxioms:
    """Optional T-box axioms for one link predicate.

    Domain and range are ADVISORY: real captures use predicates across types
    (a 9k-record audit found `acknowledges` on handoffs and `blocks` on
    claims), so a mismatch is reported by `wiki audit`, never rejected at the
    write boundary. Range is checked after organize because a link target's
    type is often unknown when the capture is written.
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
            predicate = link.get("predicate", "")
            if not predicate:
                raise VocabularyViolation(
                    "link is missing a predicate; constraint 'link predicate "
                    "must be one of the loaded capture vocabulary predicates' "
                    "requires an explicit predicate"
                )
            self.check_link_predicate(predicate)
            if not link.get("target"):
                raise VocabularyViolation(
                    f"link with predicate '{predicate}' is missing a target; "
                    "constraint 'links require a non-empty target' was violated"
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
    """
    d = config_dir()
    d.mkdir(parents=True, exist_ok=True)
    tbox = d / "tbox.toml"
    if not tbox.exists() and not (legacy_config_dir() / "tbox.toml").exists():
        shutil.copyfile(STARTER_TBOX, tbox)
    return d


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
    descriptions = {
        **{k: str(v) for k, v in types_tbl.items()},
        **{k: str(v) for k, v in preds_tbl.items()},
    }
    return Vocabulary(
        entity_types=entity_types,
        link_predicates=link_predicates,
        descriptions=descriptions,
        axioms=axioms,
        classes=classes,
    )


def diff_vocabulary(live: Vocabulary, starter: Vocabulary) -> dict:
    """Report drift between an installed vocabulary and the shipped starter.

    Read-only: migration is a human decision.
    """
    return {
        "missing_types": sorted(starter.entity_types - live.entity_types),
        "extra_types": sorted(live.entity_types - starter.entity_types),
        "missing_predicates": sorted(starter.link_predicates - live.link_predicates),
        "extra_predicates": sorted(live.link_predicates - starter.link_predicates),
        "missing_axioms": sorted(set(starter.axioms) - set(live.axioms)),
        "missing_classes": sorted(set(starter.classes) - set(live.classes)),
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


def migrate_vocabulary_text(text: str, live: Vocabulary, starter: Vocabulary) -> tuple[str, list[str]]:
    """Append starter terms the installed vocabulary lacks. Append-only.

    Never rewrites or removes an existing line: custom types, custom
    descriptions and custom axioms are kept. Returns (new_text, changes).
    """
    d = diff_vocabulary(live, starter)
    changes: list[str] = []
    type_lines = [f"{t} = {_toml_str(starter.descriptions.get(t, t))}" for t in d["missing_types"]]
    pred_lines = [
        f"{p} = {_toml_str(starter.descriptions.get(p, p))}" for p in d["missing_predicates"]
    ]
    text = _insert_after_header(text, "[entity_types]", type_lines)
    text = _insert_after_header(text, "[link_predicates]", pred_lines)
    changes += [f"type {t}" for t in d["missing_types"]]
    changes += [f"predicate {p}" for p in d["missing_predicates"]]

    tail: list[str] = []
    if "[classes]" not in text and starter.classes:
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
    if tail:
        text = text.rstrip("\n") + "\n\n# --- added by `wiki migrate vocabulary` ---\n" + "\n".join(tail) + "\n"
    return text, changes
