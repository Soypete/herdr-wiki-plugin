"""Wiki graph: pages and inbox records as nodes, links as predicated edges.

Node ids are page paths relative to the wiki root (``wiki/decision/x.md``),
pending inbox records (``inbox:<id>``) and processed records
(``inbox:processed:<id>``). Edges come from page wikilinks (raw ``[[target]]``
and predicated ``- predicate: [[target]]`` Links bullets) and capture links
(``{"predicate": ..., "target": ...}``). Link targets resolve to pages by
full path, ``category/slug`` or unique stem; ``P-NNNN`` targets resolve to
the plan page carrying that ``plan_id`` frontmatter; ``inbox:<id>`` targets
resolve to the pending record, to its filed page once organized (the
organized capture id IS the page — the graph never holds the processed
record and its page as two nodes), or to its processed copy when no page
exists (records filed before organize v2).

Traversal (``bfs``) follows outbound edges and, via the vocabulary's
inverses, inbound ones too: ``part_of`` reaches a plan page forward and
``has_part`` reaches the plan's captures backward. Cycles are safe; results
are deterministic (sorted by depth then ref).
"""

import json
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from .capture import wiki_root
from .vocabulary import load_vocabulary


class GraphError(ValueError):
    """Unknown graph root or unresolvable reference."""


PLAN_ID_RE = re.compile(r"^P-\d{4,}$")
WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")
LINK_BULLET_RE = re.compile(
    r"^-\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*\[\[([^\]]+)\]\]", re.M
)
_FM_TITLE_RE = re.compile(r"^title:\s*(.+)$", re.M)
_FM_CATEGORY_RE = re.compile(r"^category:\s*(.+)$", re.M)
_FM_PLAN_ID_RE = re.compile(r"^plan_id:\s*(P-\d{4,})\s*$", re.M)
_FM_CAPTURE_ID_RE = re.compile(r"^capture_id:\s*(\S+)\s*$", re.M)


@dataclass(frozen=True)
class Edge:
    src: str
    dst: str
    predicate: str


@dataclass
class Node:
    ref: str
    title: str
    category: str
    kind: str  # "page" | "inbox" | "processed"
    plan_id: str | None = None
    links: list = field(default_factory=list)  # [(predicate, raw target)]


@dataclass
class Graph:
    root: Path
    nodes: dict = field(default_factory=dict)        # ref -> Node
    out: dict = field(default_factory=dict)          # ref -> [Edge]
    inn: dict = field(default_factory=dict)          # ref -> [Edge]
    plan_pages: dict = field(default_factory=dict)   # plan_id -> page ref
    capture_pages: dict = field(default_factory=dict)  # capture_id -> page ref
    stems: dict = field(default_factory=dict)        # slug -> [page refs]
    aliases: dict = field(default_factory=dict)      # slug rel -> page rel
    raw_links: list = field(default_factory=list)    # [(src ref, predicate, target)]


@dataclass(frozen=True)
class Hit:
    ref: str
    depth: int
    via: str
    title: str = ""


def _page_title(text: str, stem: str) -> str:
    m = _FM_TITLE_RE.search(text)
    if m:
        return m.group(1).strip().strip('"')
    h1 = re.search(r"^#\s+(.+)$", text, re.M)
    if h1:
        return h1.group(1).strip()
    return stem


def build_graph(wiki_path: Path | None = None) -> Graph:
    root = Path(wiki_path) if wiki_path else wiki_root()
    g = Graph(root=root)
    from .aliases import load_aliases

    g.aliases = load_aliases(root)
    # Two passes: every node must be known before link targets resolve
    # (a capture page scanned before its plan page would drop its part_of
    # edge, since bare plan ids resolve through the plan_id frontmatter map).
    _scan_pages(g)
    _scan_records(g, root / "inbox", prefix="inbox:", kind="inbox")
    _scan_records(g, root / "inbox" / "processed", prefix="inbox:processed:", kind="processed")
    for src, predicate, target in g.raw_links:
        _add_edge(g, src, predicate, target)
    g.raw_links = []
    for edges in g.out.values():
        edges.sort(key=lambda e: (e.dst, e.predicate))
    for edges in g.inn.values():
        edges.sort(key=lambda e: (e.src, e.predicate))
    return g


def _scan_pages(g: Graph) -> None:
    wiki_dir = g.root / "wiki"
    if not wiki_dir.is_dir():
        return
    for path in sorted(wiki_dir.rglob("*.md")):
        try:
            text = path.read_text()
        except OSError:
            continue
        rel = path.relative_to(g.root).as_posix()
        category = path.parent.name if path.parent != wiki_dir else "general"
        m = _FM_CATEGORY_RE.search(text)
        if m:
            category = m.group(1).strip().strip('"')
        plan_m = _FM_PLAN_ID_RE.search(text)
        cap_m = _FM_CAPTURE_ID_RE.search(text)
        node = Node(
            ref=rel,
            title=_page_title(text, path.stem),
            category=category,
            kind="page",
            plan_id=plan_m.group(1) if plan_m else None,
        )
        g.nodes[rel] = node
        g.stems.setdefault(path.stem, []).append(rel)
        if plan_m:
            g.plan_pages[plan_m.group(1)] = rel
        if cap_m:
            g.capture_pages[cap_m.group(1)] = rel
        # links: predicated bullets first, then raw wikilinks outside them
        bullets = list(LINK_BULLET_RE.finditer(text))
        for m in bullets:
            node.links.append((m.group(1).strip(), m.group(2).strip()))
            g.raw_links.append((rel, m.group(1).strip(), m.group(2).strip()))
        for m in WIKILINK_RE.finditer(text):
            if any(m.start() >= b.start() and m.end() <= b.end() for b in bullets):
                continue
            node.links.append(("wikilink", m.group(1).strip()))
            g.raw_links.append((rel, "wikilink", m.group(1).strip()))


def _scan_records(g: Graph, records_dir: Path, prefix: str, kind: str) -> None:
    if not records_dir.is_dir():
        return
    for path in sorted(records_dir.glob("*.json")):
        try:
            record = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        ref = f"{prefix}{record.get('id', path.stem)}"
        # a processed record whose capture was filed as a page is that page
        # (one node, not two); its links live on the page
        if kind == "processed" and ref[len(prefix):] in g.capture_pages:
            continue
        node = Node(
            ref=ref,
            title=str(record.get("title", "")),
            category=str(record.get("entity_type", "")),
            kind=kind,
        )
        g.nodes[ref] = node
        for link in record.get("links", []):
            if not isinstance(link, dict):
                continue  # malformed (bare-string) links are quarantined elsewhere
            predicate = link.get("predicate")
            target = link.get("target")
            if not predicate or not target:
                continue
            node.links.append((str(predicate), str(target)))
            g.raw_links.append((ref, str(predicate), str(target)))


def _add_edge(g: Graph, src: str, predicate: str, raw_target: str) -> None:
    dst = resolve_ref(g, raw_target)
    if dst is None or dst == src:
        return
    edge = Edge(src=src, dst=dst, predicate=predicate)
    if any(e.dst == dst and e.predicate == predicate for e in g.out.get(src, [])):
        return
    g.out.setdefault(src, []).append(edge)
    g.inn.setdefault(dst, []).append(edge)


def resolve_ref(g: Graph, target: str) -> str | None:
    """Resolve a link target to a canonical node ref, or None."""
    t = target.strip()
    if not t:
        return None
    if t.startswith("inbox:"):
        rid = t[len("inbox:"):]
        processed = rid.startswith("processed:")
        if processed:
            rid = rid[len("processed:"):]
        if not processed and (g.root / "inbox" / f"{rid}.json").is_file():
            return f"inbox:{rid}"
        # an organized capture id IS its filed page: one node, not the
        # processed record and the page as two separate nodes
        page_ref = g.capture_pages.get(rid)
        if page_ref and (g.root / page_ref).is_file():
            return page_ref
        if (g.root / "inbox" / "processed" / f"{rid}.json").is_file():
            return f"inbox:processed:{rid}"
        return None
    if PLAN_ID_RE.match(t):
        return g.plan_pages.get(t)
    # page forms: wiki/<cat>/<slug>.md, <cat>/<slug>[.md], unique stem
    if t.startswith("wiki/"):
        cand = t if t.endswith(".md") else f"{t}.md"
        if (g.root / cand).is_file():
            return cand
        return _alias_ref(g, t)
    if "/" in t:
        cand = t if t.endswith(".md") else f"{t}.md"
        if (g.root / "wiki" / cand).is_file():
            return f"wiki/{cand}"
        return _alias_ref(g, t)
    refs = g.stems.get(t, [])
    if len(refs) == 1:
        return refs[0]
    return _alias_ref(g, t)


def _alias_ref(g: Graph, target: str) -> str | None:
    """Resolve through the slug alias map (organize v2).

    Only consulted when no real page matched; the alias target must exist.
    Alias keys are `wiki/<category>/<slug>.md`.
    """
    if not g.aliases:
        return None
    base = target.strip()
    if base.endswith(".md"):
        base = base[:-3]
    if base.startswith("wiki/"):
        base = base[len("wiki/"):]
    for key in (f"wiki/{base}.md", base):
        target_rel = g.aliases.get(key)
        if target_rel and (g.root / target_rel).is_file():
            return target_rel
    return None


def _inverse(vocab, predicate: str) -> str:
    inv = vocab.inverse_of(predicate)
    return inv if inv else "backlink"


def bfs(g: Graph, start: str, depth: int = 2, vocab=None) -> list[Hit]:
    """Breadth-first walk from a node, outbound and (via inverses) inbound."""
    ref = resolve_ref(g, start)
    if ref is None or ref not in g.nodes:
        if start in g.nodes:
            ref = start
        else:
            raise GraphError(f"unknown graph root: {start!r}")
    if depth < 0:
        depth = 0
    if vocab is None:
        vocab = load_vocabulary()
    hits: dict[str, Hit] = {}
    seen = {ref}
    frontier = [(ref, 0)]
    for _ in range(depth):
        nxt = []
        for cur, d in frontier:
            neighbours = [(e.dst, e.predicate) for e in g.out.get(cur, [])]
            neighbours += [(e.src, _inverse(vocab, e.predicate)) for e in g.inn.get(cur, [])]
            for other, via in neighbours:
                if other in seen or other == cur:
                    continue
                seen.add(other)
                node = g.nodes.get(other)
                hits[other] = Hit(
                    ref=other, depth=d + 1, via=via, title=node.title if node else ""
                )
                nxt.append((other, d + 1))
        frontier = nxt
        if not frontier:
            break
    return sorted(hits.values(), key=lambda h: (h.depth, h.ref))


def inbound_path(g: Graph, ref: str, coordination=(), max_hops: int = 2) -> list[dict]:
    """Shortest inbound path from a coordination-category node to ``ref``.

    Returns steps ordered origin -> target:
    ``[{"from": ..., "predicate": ..., "to": ...}, ...]``. Empty when no
    coordination node links to ``ref`` within ``max_hops``.
    """
    seen = {ref}
    parents: dict[str, tuple[str, str]] = {}
    frontier = [ref]
    origin = None
    for _ in range(max_hops):
        level_origins = []
        nxt = []
        for cur in frontier:
            for e in g.inn.get(cur, []):
                if e.src in seen:
                    continue
                seen.add(e.src)
                parents[e.src] = (cur, e.predicate)
                node = g.nodes.get(e.src)
                if node is not None and e.src != ref and node.category in coordination:
                    level_origins.append(e.src)
                nxt.append(e.src)
        if level_origins:
            # prefer the durable filed page over its archived inbox record
            pages = [r for r in sorted(level_origins) if g.nodes[r].kind == "page"]
            origin = pages[0] if pages else sorted(level_origins)[0]
            break
        frontier = nxt
        if not frontier:
            break
        if len(seen) > 1000:  # safety valve for pathological graphs
            break
    if origin is None:
        return []
    steps = []
    cur = origin
    while cur != ref:
        nxt, predicate = parents[cur]
        steps.append({"from": cur, "predicate": predicate, "to": nxt})
        cur = nxt
    return steps
