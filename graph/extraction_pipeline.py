"""
graph/extraction_pipeline.py

Graph side of the dual-representation pipeline (Section 4.1/4.2). Extracts
schema-constrained (subject, relation, object) triples from narrative chunks
using a local Ollama LLM via Instructor, validates them against the SoilGraph
schema, and MERGEs them into Neo4j with mandatory provenance.

Design notes:
- The extractor is constrained to the node labels and the relationship
  vocabulary in graph/schema.py.
- Each relation has fixed allowed (subject_type, object_type) pairs; triples
  that violate them are dropped rather than written, so the graph can't be
  polluted by a small model's type confusion.
- Triples are extracted per chunk, independent of chunk boundaries for the
  graph itself; linkage back to the vector layer is via source_citation
  (document + page + chunk_id), per Section 4.4.
- Neo4j relationship types can't be parameterised in Cypher, so they are
  interpolated — but only after validation against the RelationType enum.
"""

import os
import re
from datetime import date
from typing import Literal

import instructor
from dotenv import load_dotenv
from neo4j import Driver, GraphDatabase
from openai import OpenAI
from pydantic import BaseModel, Field, ValidationError, field_validator

from graph.schema import NODE_LABELS, RelationType, initialize_schema
from observability import traced
from rag.chunking import Chunk

load_dotenv()

OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
EXTRACTION_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")
REQUEST_TIMEOUT_S = 600
MAX_OUTPUT_TOKENS = 1024

NodeType = Literal[
    "Practice", "SoilProperty", "Crop", "Nutrient", "Region", "CarbonMethodology",
    "ClimateType", "SoilType", "DocumentType",
]

# relation -> (allowed subject label, allowed object label)
RELATION_ENDPOINTS: dict[RelationType, tuple[str, str]] = {
    RelationType.IMPROVES: ("Practice", "SoilProperty"),
    RelationType.REQUIRES_CLIMATE: ("Practice", "Region"),
    RelationType.FIXES_NUTRIENT: ("Practice", "Nutrient"),
    RelationType.AFFECTED_BY: ("SoilProperty", "Practice"),
    RelationType.DEPLETES: ("Crop", "Nutrient"),
    RelationType.PRECEDES_WELL: ("Crop", "Crop"),
    RelationType.FIXED_BY: ("Nutrient", "Practice"),
    RelationType.DEPLETED_BY: ("Nutrient", "Crop"),
    RelationType.APPLIES_TO: ("CarbonMethodology", "Practice"),
    RelationType.DEPENDS_ON: ("SoilProperty", "SoilType"),
    RelationType.HAS_CLIMATE: ("Region", "ClimateType"),
    RelationType.HAS_SOIL_TYPE: ("Region", "SoilType"),
    RelationType.REQUIRES_EVIDENCE: ("CarbonMethodology", "DocumentType"),
}
UsableRelation = Literal[tuple(r.value for r in RELATION_ENDPOINTS)]  # type: ignore[valid-type]


class ExtractedTriple(BaseModel):
    subject: str = Field(..., description="Entity name, singular/canonical, e.g. 'Cover cropping'")
    subject_type: NodeType
    relation: UsableRelation
    object: str
    object_type: NodeType
    confidence: float = Field(..., ge=0.0, le=1.0, description="0-1, how explicitly the text states this")
    region: str | None = Field(None, description="Region or climate the text limits this to, else null")


class ExtractionResult(BaseModel):
    triples: list[ExtractedTriple] = Field(
        default_factory=list,
        description="Only relationships explicitly supported by the text. Empty if none.",
    )

    @field_validator("triples", mode="before")
    @classmethod
    def _drop_malformed(cls, value):
        if not isinstance(value, list):
            return value
        kept = []
        for item in value:
            try:
                kept.append(ExtractedTriple.model_validate(item))
            except ValidationError:
                continue
        return kept


MAX_NAME_WORDS = 5
MAX_NAME_CHARS = 50
# Generic or non-entity names a small model tends to emit; never valid nodes.
GENERIC_NAMES = {
    "nutrient", "nutrients", "soil", "soils", "practice", "practices", "crop", "crops",
    "region", "regions", "property", "properties", "environment", "environmental change",
    "land-management practices", "land management practices", "interactions",
}
# Words that signal a non-crop entity mistyped as Crop (organisms, systems, etc.).
NON_CROP_WORDS = {"organism", "organisms", "monoculture", "monocultures", "microbe", "microbes",
                  "bacteria", "fungi", "system", "systems", "soil", "biodiversity"}

# A Practice must read like a management action. Entities typed Practice whose
# name contains none of these stems (e.g. "Soil biodiversity") are rejected.
PRACTICE_HINTS = (
    "crop", "till", "rotat", "applic", "manag", "compost", "biochar", "mulch", "fertili",
    "irrigat", "graz", "agroforest", "residue", "amend", "lime", "liming", "intercrop", "fallow",
    "restor", "plant", "cultivat", "organic farming", "manure", "inoculat", "pasture",
    "terrac", "contour", "drain", "sequestrat", "vermicompost", "biofertili",
)

SYSTEM_PROMPT = """You extract agronomy knowledge-graph triples from text.
Use ONLY these node types: """ + ", ".join(NODE_LABELS) + """.
Use ONLY these relations (subject_type -> object_type):
""" + "\n".join(
    f"- {r.value}: {s} -> {o}" for r, (s, o) in RELATION_ENDPOINTS.items()
) + """
Rules:
- Extract only relationships the text explicitly states. Do not use outside knowledge.
- Use short canonical names (e.g. 'Cover cropping', 'Soil organic carbon', 'Nitrogen').
- If the text contains no such relationships, return an empty list.
- Entity names must be short noun phrases (max 5 words). Never use whole clauses.
- 'Crop' means a cultivated plant (Maize, Soybean, Wheat). Organisms, microbes and
  farming systems are NOT crops: skip them.
- 'Practice' means a farmer-controlled management action (e.g. Cover cropping, No-till,
  Biochar application, Crop rotation). Soil properties, processes and organisms are NOT practices.
- 'Region' means a geographic or agro-ecological zone, not a concept.
- confidence reflects how explicit the statement is (0.9 explicit, 0.5 implied).

Example text: "Legume cover crops fix nitrogen and raise soil organic matter. Maize depletes nitrogen."
Example output: {"triples": [
 {"subject": "Legume cover cropping", "subject_type": "Practice", "relation": "fixesNutrient", "object": "Nitrogen", "object_type": "Nutrient", "confidence": 0.9},
 {"subject": "Legume cover cropping", "subject_type": "Practice", "relation": "improves", "object": "Soil organic matter", "object_type": "SoilProperty", "confidence": 0.9},
 {"subject": "Maize", "subject_type": "Crop", "relation": "depletes", "object": "Nitrogen", "object_type": "Nutrient", "confidence": 0.9}]}"""


def _client() -> instructor.Instructor:
    return instructor.from_openai(
        OpenAI(base_url=f"{OLLAMA_BASE_URL}/v1", api_key="ollama",
               timeout=REQUEST_TIMEOUT_S, max_retries=0),
        mode=instructor.Mode.JSON,
    )


@traced("extract_triples")
def extract_triples(client: instructor.Instructor, text: str) -> list[ExtractedTriple]:
    """Runs the LLM extractor on one chunk; returns schema-valid triples."""
    result = client.chat.completions.create(
        model=EXTRACTION_MODEL,
        response_model=ExtractionResult,
        max_retries=1,
        max_tokens=MAX_OUTPUT_TOKENS,
        temperature=0,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
    )
    valid = [t for t in result.triples if _is_valid(t, text)]
    for t in valid:
        if t.region and not _grounded(t.region, text):
            t.region = None
    return valid


def _name_ok(name: str, node_type: str) -> bool:
    n = " ".join(name.split())
    low = n.lower()
    words = low.replace("-", " ").split()
    if len(n) < 2 or len(n) > MAX_NAME_CHARS or len(words) > MAX_NAME_WORDS:
        return False
    if low in GENERIC_NAMES:
        return False
    if node_type == "Crop" and any(w in NON_CROP_WORDS for w in words):
        return False
    if node_type == "Practice" and not any(re.search(rf"\b{h}", low) for h in PRACTICE_HINTS):
        return False
    return True


def is_practice_name(name: str) -> bool:
    """True if the name reads like a farmer-controlled management action."""
    return _name_ok(name, "Practice")


def _grounded(name: str, text: str) -> bool:
    """True if the entity is actually in the source chunk (guards against
    the model inventing entities from outside knowledge). Matches on any
    significant word stem so 'Cover cropping' grounds against 'cover crops'."""
    low = text.lower()
    words = name.lower().replace("-", " ").split()
    return bool(words) and all(
        w[:5] in low if len(w) > 3 else re.search(rf"\b{re.escape(w)}\b", low) is not None
        for w in words)


def _is_valid(t: ExtractedTriple, text: str | None = None) -> bool:
    expected = RELATION_ENDPOINTS[RelationType(t.relation)]
    if (t.subject_type, t.object_type) != expected:
        return False
    if t.subject.strip().lower() == t.object.strip().lower():
        return False
    if not (_name_ok(t.subject, t.subject_type) and _name_ok(t.object, t.object_type)):
        return False
    if text is not None and not (_grounded(t.subject, text) and _grounded(t.object, text)):
        return False
    return True


def _canon(name: str) -> str:
    """Canonical node key: trimmed, single-spaced, sentence-cased."""
    n = " ".join(name.split())
    return n[:1].upper() + n[1:].lower()


def write_triples(
    driver: Driver, triples: list[ExtractedTriple], chunk: Chunk
) -> int:
    """MERGEs triples into Neo4j with provenance on nodes and relationships."""
    citation = f"{chunk.source_document}, p.{chunk.page_number}, {chunk.chunk_id}"
    today = date.today().isoformat()
    written = 0
    with driver.session() as session:
        for t in triples:
            rel = RelationType(t.relation).value  # validated enum -> safe to interpolate
            assert t.subject_type in NODE_LABELS and t.object_type in NODE_LABELS
            session.run(
                f"""
                MERGE (s:{t.subject_type} {{name: $s}})
                  ON CREATE SET s.source_citation = $cite, s.confidence_score = $conf,
                                s.extraction_date = date($today),
                                s.region_applicability = $region
                MERGE (o:{t.object_type} {{name: $o}})
                  ON CREATE SET o.source_citation = $cite, o.confidence_score = $conf,
                                o.extraction_date = date($today),
                                o.region_applicability = $region
                MERGE (s)-[r:{rel} {{source_citation: $cite}}]->(o)
                  ON CREATE SET r.confidence_score = $conf,
                                r.extraction_date = date($today),
                                r.chunk_id = $chunk_id,
                                r.region_applicability = $region
                """,
                s=_canon(t.subject), o=_canon(t.object), cite=citation,
                conf=t.confidence, today=today, chunk_id=chunk.chunk_id, region=t.region,
            )
            written += 1
    return written


def run_pipeline(raw_dir: str = "data/raw") -> None:
    from rag.chunking import chunk_elements
    from rag.ingestion import ElementKind, parse_corpus

    client = _client()
    driver = GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
    )
    try:
        driver.verify_connectivity()
        initialize_schema(driver)
        for filename, elements in parse_corpus(raw_dir).items():
            chunks = [c for c in chunk_elements(elements) if c.kind == ElementKind.NARRATIVE]
            print(f"{filename}: extracting from {len(chunks)} narrative chunks")
            total = 0
            for chunk in chunks:
                try:
                    triples = extract_triples(client, chunk.text)
                except Exception as e:  # one bad chunk shouldn't abort the document
                    print(f"  WARNING: extraction failed for {chunk.chunk_id}: {e}")
                    continue
                total += write_triples(driver, triples, chunk)
            print(f"  wrote {total} triples")
    finally:
        driver.close()


if __name__ == "__main__":
    run_pipeline()
