---
title: The ontology
---

# The ontology

The wiki has a small, closed vocabulary. This page explains how it's split
into schema and instances, and why there's a Turtle file next to the TOML.

## T-box and A-box

Description logics split a knowledge base in two:

- The **T-box** (terminology) is the schema: which classes exist, which
  relationships exist, and the axioms that constrain them.
- The **A-box** (assertions) is the data: individual things, and the facts
  about them stated in the T-box's terms.

In herdr-wiki:

| | herdr-wiki | Where |
| --- | --- | --- |
| **T-box** | Entity types, link predicates, classes and predicate axioms | `tbox.toml` in the plugin config dir, seeded from [`haikei_wiki/starter_tbox.toml`](https://github.com/Soypete/herdr-wiki-plugin/blob/main/haikei_wiki/starter_tbox.toml) |
| **A-box** | Each capture and each page: "this handoff `part_of` plan P-0042" | `inbox/*.json` and `wiki/<type>/*.md` |

The markdown pages are only the **hydration layer** of the A-box. A page's
frontmatter and its `## Links` section carry the assertions (its type, its
status, its typed edges). The prose is there for people and for retrieval.
Rebuild the pages from the processed inbox records and you have the same
A-box.

Jessica Talisman's
[Ontology, Part II](https://jessicatalisman.substack.com/p/ontology-part-ii)
describes the "three-box architecture — TBox, ABox, and CBox" as a design
methodology, not just a taxonomy of components. That is the framing used here:
deciding what is schema and what is data is a design choice you make on
purpose. Her series continues in
[Part III](https://jessicatalisman.substack.com/p/ontology-part-iii), on the
ABox instance data that exercises every term.

## What the T-box contains

```toml
[entity_types]          # the classes
handoff = "A task or claim passed from one agent or context to another."

[link_predicates]       # the relationships
part_of = "This capture belongs to the target plan."

[classes]               # groupings of types
coordination = ["plan", "handoff", "ack", "blocker", "release", "contract_change"]
knowledge = ["source", "claim", "entity", "contradiction", "decision"]

[predicate_axioms.part_of]   # domain, range, inverse, symmetric
range = ["plan"]
inverse = "has_part"
```

The vocabulary is **closed**. A capture whose type or predicate isn't in
`tbox.toml` is rejected at the write boundary, with the violated constraint
named. Nothing is coerced to a default. Domain and range axioms are advisory:
`wiki audit --vocabulary` reports mismatches, and the write boundary doesn't
reject them. Inverses are used for graph traversal and backlinks.

Changing the vocabulary is a human decision. Agents propose, the owner edits
`tbox.toml`. `wiki vocab diff` shows how a live file has drifted from the
starter, and `wiki migrate vocabulary` appends missing starter terms. It's
opt-in; its default mode never overwrites existing entries.

## Capture classification

Use `wiki vocab export --skill-md` to generate an agent classification guide from the T-box. Each starter type has a definition, `use_when`, `not_when` and examples, exported as SKOS. Agents choose a type at capture time, when they have the work's context; organize remains deterministic. A handoff records what was done or not and why; a decision records what we chose; a backlog item records what someone should do later; a plan describes how a session will do it.

### Research

Agents classifying against an explicit ontology is the approach this research supports; see:

- https://scholar.google.com/citations?view_op=view_citation&hl=en&user=qkYBMXkAAAAJ&sortby=pubdate&citation_for_view=qkYBMXkAAAAJ:DBa1UEJaJKAC
- https://scholar.google.com/citations?view_op=view_citation&hl=en&user=qkYBMXkAAAAJ&sortby=pubdate&citation_for_view=qkYBMXkAAAAJ:KNjnJ3z-R6IC
- https://scholar.google.com/citations?view_op=view_citation&hl=en&user=qkYBMXkAAAAJ&sortby=pubdate&citation_for_view=qkYBMXkAAAAJ:FiDNX6EVdGUC

## Why TOML, and why a `.ttl` too

TOML is the runtime config because Python reads it with the standard library
(`tomllib`). The plugin has no runtime dependencies and every agent harness can
read and diff it.

`wiki vocab export --ttl` renders the same vocabulary as RDFS/OWL Turtle:
classes become `owl:Class` with `rdfs:subClassOf`, predicates get
`rdfs:domain`, `rdfs:range` and `owl:inverseOf`. The starter's rendering is
committed as
[`haikei_wiki/capture_tbox.ttl`](https://github.com/Soypete/herdr-wiki-plugin/blob/main/haikei_wiki/capture_tbox.ttl),
and a test fails if it drifts from the TOML. The export exists so that:

- standard tools (Protégé, a reasoner, SHACL) can load and check the schema;
- the capture T-box can sit next to other ontologies under the
  `https://soypete.github.io/herdr-wiki-plugin/ns/capture#` namespace;
- making the `.ttl` the authored source of truth later is a small change, not
  a rewrite.

## Explore the T-box graph

![Graph of the capture T-box classes and relationships](../assets/tbox-graph.png)

*generated from haikei_wiki/capture_tbox.ttl with ontology-go's ontology-viz*

In a checkout of [ontology-go](https://github.com/Soypete/ontology-go), build the visualizer, then set a local listen address and point it at the Turtle file in your herdr-wiki-plugin checkout (replace the path if the file is elsewhere):

```sh
go build -o ontology-viz ./cmd/viz/main/
./ontology-viz -http='<listen-address>' haikei_wiki/capture_tbox.ttl
```

Only `acknowledges`, `blocks` and `part_of` declare domain and range, by design. Relating the remaining terms with SKOS broader/narrower is tracked in [issue #49](https://github.com/Soypete/herdr-wiki-plugin/issues/49). TOML is the source of truth and the Turtle file is generated; making Turtle the source of truth comes with the Go CLI ([issue #48](https://github.com/Soypete/herdr-wiki-plugin/issues/48)).

## Compared with markdown-ld

[markdown-ld](https://github.com/ozekik/markdown-ld) writes RDF inside
markdown. Headings, inline code IRIs and list items compile to Turtle (or
JSON-LD), as a kind of literate programming for linked data. The markdown *is*
the graph.

herdr-wiki doesn't embed linked data in its pages. The idea is the same,
readable documents that carry machine-readable assertions, but the direction
is reversed. Here the typed record (the inbox JSON, validated against the
T-box) comes first, and the markdown is generated from it. Agents write
records through a CLI that enforces the schema, so there's no markup syntax
for them to get wrong.

## Going deeper

This page is deliberately short. For schemas, taxonomies, ontologies,
RDF/OWL, provenance and when a knowledge graph is worth its cost, read
[Chapter 8: Knowledge Graphs and Semantic Context](https://github.com/Soypete/ctx-eng-book/tree/main/book/chapters/ch08-knowledge-graphs-and-semantic-context)
of the context engineering book.
