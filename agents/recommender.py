"""
agents/recommender.py

Practice Recommender agent (design doc 3.3). Two parts, kept separate on
purpose:

1. rank_practices(): DETERMINISTIC ranking of candidate practices from graph
   triples. Each practice's score is the sum of confidence of the graph edges
   that support it, so every recommendation traces to concrete
   (source_document, graph_path, confidence) evidence (design doc 6.3).
2. explain(): optional LLM prose (local Ollama) that may only restate the
   supplied facts and cite them. If the LLM is unavailable, a plain template
   is used, so the ranking never depends on the model.
"""

import os
from dataclasses import dataclass, field

import requests

from agents.reflect import compatible
from graph.extraction_pipeline import is_practice_name
from observability import traced

# Relation roles: which side of the edge is the Practice, and how much it counts.
_PRACTICE_AS_SUBJECT = {"improves": 1.0, "fixesNutrient": 1.0, "requiresClimate": 0.0}
_PRACTICE_AS_OBJECT = {"affectedBy": 1.0, "fixedBy": 1.0, "appliesTo": 0.0}


@dataclass
class Recommendation:
    practice: str
    score: float
    paths: list[str] = field(default_factory=list)       # human-readable graph paths
    citations: list[str] = field(default_factory=list)   # source_citation of each supporting edge


def rank_practices(
    triples: list[dict],
    excluded: list[str] | tuple[str, ...] = (),
    min_score: float = 0.0,
    farm_profile: dict | None = None,
) -> list[Recommendation]:
    """Ranks practices by confidence-weighted supporting edges.

    `triples` are dicts with subject, relation, object, source_citation,
    confidence_score (as produced by agents.graphrag_retriever). Practices in
    `excluded` (case-insensitive) are skipped - this is how a replan avoids
    repeating a rejected practice.
    """
    banned = {e.strip().lower() for e in excluded}
    recs: dict[str, Recommendation] = {}

    def credit(practice: str, weight: float, t: dict) -> None:
        if practice.strip().lower() in banned or not is_practice_name(practice):
            return
        r = recs.setdefault(practice, Recommendation(practice, 0.0))
        region = t.get("region_applicability")
        farm = farm_profile or {}
        if region and (farm.get("region") or farm.get("climate")) and not compatible(region, farm):
            weight *= 0.5
        r.score += weight * float(t.get("confidence_score") or 0.0)
        r.paths.append(f"({t['subject']}) -[{t['relation']}]-> ({t['object']})")
        if t.get("source_citation"):
            r.citations.append(t["source_citation"])

    for t in triples:
        rel = t["relation"]
        if rel in _PRACTICE_AS_SUBJECT:
            credit(t["subject"], _PRACTICE_AS_SUBJECT[rel], t)
        if rel in _PRACTICE_AS_OBJECT:
            credit(t["object"], _PRACTICE_AS_OBJECT[rel], t)

    out = [r for r in recs.values() if r.score > min_score]
    for r in out:
        r.score = round(r.score, 3)
        r.citations = sorted(set(r.citations))
    return sorted(out, key=lambda r: (-r.score, r.practice))


@traced("recommender_explain")
def explain(rec: Recommendation, goal: str, model: str | None = None, timeout: int = 120) -> str:
    """Short grounded explanation. Falls back to a template if the LLM fails."""
    facts = "\n".join(f"- {p}" for p in rec.paths)
    fallback = (f"{rec.practice} is recommended for '{goal}' based on {len(rec.paths)} "
                f"supporting graph relationship(s) (score {rec.score}). Sources: "
                f"{'; '.join(rec.citations) or 'n/a'}.")
    try:
        r = requests.post(
            f"{os.environ.get('OLLAMA_BASE_URL', 'http://localhost:11434')}/api/chat",
            json={
                "model": model or os.environ.get("OLLAMA_MODEL", "llama3.2:3b"),
                "stream": False,
                "options": {"temperature": 0},
                "messages": [
                    {"role": "system", "content":
                     "Explain a farm practice recommendation in 2-3 sentences. Use ONLY the "
                     "facts provided; do not add numbers or claims. End with the sources."},
                    {"role": "user", "content":
                     f"Goal: {goal}\nPractice: {rec.practice}\nFacts:\n{facts}\n"
                     f"Sources: {'; '.join(rec.citations)}"},
                ],
            },
            timeout=timeout,
        )
        r.raise_for_status()
        text = r.json()["message"]["content"].strip()
        return text or fallback
    except Exception:
        return fallback
