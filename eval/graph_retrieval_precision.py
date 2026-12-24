"""
eval/graph_retrieval_precision.py

Custom graph-retrieval evaluation (design doc 4.5). RAGAS-style metrics do
not test whether graph traversal does its job, so this harness scores
retrieval against hand-labelled GOLD PATHS and compares two modes on the
same queries:

  vector_only  - passages only
  vector_graph - passages + graph triples (the hybrid pipeline)

Per query, a gold entry lists the triples a correct retrieval should surface
and the single `target` node (the causally connected entity, e.g. the
practice that fixes the nutrient asked about).

Metrics:
  target_hit     1 if the target is surfaced, else 0. In vector_graph mode a
                 target counts if it appears in a retrieved triple OR in the
                 passage text; in vector_only mode only passage text counts
                 (lexical match, which is the failure mode graph traversal
                 is meant to fix).
  triple_recall  share of gold triples present in the retrieved triples
                 (always 0 for vector_only: it retrieves no triples).
  triple_precision share of retrieved triples that are gold triples.

Golden file format (JSON list):
  {"query": str, "target": str, "gold_triples": [[subject, relation, object], ...]}

Usage:
  python -m eval.graph_retrieval_precision --golden eval/golden_set.json
  python -m eval.graph_retrieval_precision --fixture        (CI, no services)
Exit code is 1 if hybrid does not beat vector-only by --min-delta or falls
below --min-hybrid-target-hit (the regression gate).
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Callable

# retrieve_fn(query, use_graph) -> {"passages": [str], "triples": [[s, rel, o], ...]}
RetrieveFn = Callable[[str, bool], dict]


def _norm(x: str) -> str:
    return " ".join(x.lower().split())


def score_query(gold: dict, retrieved: dict) -> dict:
    target = _norm(gold["target"])
    text = _norm(" ".join(retrieved.get("passages", [])))
    got = {tuple(_norm(p) for p in t) for t in retrieved.get("triples", [])}
    want = {tuple(_norm(p) for p in t) for t in gold["gold_triples"]}
    in_triples = any(target in (s, o) for s, _, o in got)
    hits = want & got
    return {
        "target_hit": 1.0 if (target in text or in_triples) else 0.0,
        "triple_recall": len(hits) / len(want) if want else 0.0,
        "triple_precision": len(hits) / len(got) if got else 0.0,
    }


def evaluate(golden: list[dict], retrieve_fn: RetrieveFn) -> dict:
    report: dict = {"queries": len(golden), "modes": {}}
    for mode, use_graph in (("vector_only", False), ("vector_graph", True)):
        rows = [score_query(g, retrieve_fn(g["query"], use_graph)) for g in golden]
        report["modes"][mode] = {
            m: round(sum(r[m] for r in rows) / len(rows), 3) if rows else 0.0
            for m in ("target_hit", "triple_recall", "triple_precision")
        }
        report["modes"][mode]["per_query"] = rows
    report["delta_target_hit"] = round(
        report["modes"]["vector_graph"]["target_hit"] - report["modes"]["vector_only"]["target_hit"], 3)
    return report


def live_retrieve_fn(query: str, use_graph: bool) -> dict:
    from rag.hybrid_retrieval import retrieve
    res = retrieve(query, use_graph=use_graph)
    return {"passages": [c.text for c in res.chunks],
            "triples": [[t.subject, t.relation, t.object] for t in res.triples]}


def fixture_retrieve_fn(fixture: dict) -> RetrieveFn:
    """Deterministic stand-in for CI: keyword retrieval over a tiny corpus +
    pure-python 2-hop traversal over a tiny graph."""
    def retrieve(query: str, use_graph: bool) -> dict:
        q = set(_norm(query).replace("?", "").split())
        scored = sorted(fixture["passages"], key=lambda p: -len(q & set(_norm(p).split())))
        passages = [p for p in scored[:2] if q & set(_norm(p).split())]
        triples: list[list[str]] = []
        if use_graph:
            text = _norm(query + " " + " ".join(passages))
            seeds = {n for t in fixture["triples"] for n in (t[0], t[2]) if _norm(n) in text}
            frontier, seen = set(seeds), set()
            for _ in range(2):
                nxt = set()
                for s, r, o in fixture["triples"]:
                    if s in frontier or o in frontier:
                        if (s, r, o) not in seen:
                            seen.add((s, r, o))
                            triples.append([s, r, o])
                        nxt |= {s, o}
                frontier = nxt
        return {"passages": passages, "triples": triples}
    return retrieve


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--golden", default="eval/golden_set.json")
    ap.add_argument("--fixture", action="store_true", help="use bundled fixture (no services)")
    ap.add_argument("--min-delta", type=float, default=0.0)
    ap.add_argument("--min-hybrid-target-hit", type=float, default=0.0)
    args = ap.parse_args(argv)

    if args.fixture:
        data = json.loads(Path("eval/fixture_data.json").read_text(encoding="utf-8"))
        golden, retrieve_fn = data["golden"], fixture_retrieve_fn(data)
    else:
        golden, retrieve_fn = json.loads(Path(args.golden).read_text(encoding="utf-8")), live_retrieve_fn
        if not golden:
            print(f"{args.golden} has no queries yet; add hand-labelled gold paths.")
            return 0

    report = evaluate(golden, retrieve_fn)
    for mode, m in report["modes"].items():
        print(f"{mode:13s} target_hit={m['target_hit']:.3f} "
              f"triple_recall={m['triple_recall']:.3f} triple_precision={m['triple_precision']:.3f}")
    print(f"delta target_hit (hybrid - vector_only) = {report['delta_target_hit']:+.3f} "
          f"over {report['queries']} queries")

    ok = (report["delta_target_hit"] >= args.min_delta
          and report["modes"]["vector_graph"]["target_hit"] >= args.min_hybrid_target_hit)
    if not ok:
        print("EVAL GATE FAILED", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
