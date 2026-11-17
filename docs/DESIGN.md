# SoilGraph — Technical Design Document (v1.0, reference copy)

Knowledge-graph-augmented multi-agent system for soil degradation reversal and carbon credit compliance planning. GraphRAG + Plan-Execute-Reflect agents + open-source stack. Portfolio system-design artifact for Principal/Senior AI-ML review.

## 1. Summary
Hybrid GraphRAG: Neo4j knowledge graph + Qdrant vector retrieval, orchestrated by a LangGraph Plan-Execute-Reflect architecture. Given a farm soil profile and a multi-year goal, the system decomposes the goal into subtasks, retrieves causally linked practices via graph traversal, computes soil-chemistry and carbon estimates with deterministic tools (never LLM arithmetic), and outputs an auditable, citation-traceable regenerative transition plan with carbon-credit eligibility scoring. Built on free/open-source infra: Ollama, Neo4j Community, Qdrant, Langfuse.

Principles: explicit state machines; replan (not blind retry); LLMs orchestrate, deterministic Python computes; full provenance; custom graph-retrieval eval harness.

## 2. Problem
- Agronomic knowledge is relational, not flat (soil type, crop history, climate, nutrient deficits) — similarity search misses it.
- Recommendations lack provenance; auditors need an evidence chain for carbon credits.
- Carbon eligibility rules are deterministic and jurisdiction-specific; generative systems are bad at auditable arithmetic.

Users: agronomists/extension officers; carbon credit project developers (MRV-aligned estimates); AgTech platforms.

## 3. Agentic architecture
- **LangGraph only** (no CrewAI): explicit control flow, conditional replanning, durable checkpointed state, `interrupt()` for human review before high-stakes claims.
- **Plan-Execute-Reflect, not ReAct**: full plan up front; execute each subtask with specialists; Reflect compares results to the goal and triggers a *targeted replan* (changes approach after diagnosing failure) rather than retry.

| Agent | Responsibility | Technique |
|---|---|---|
| Planner | Decompose goal into ordered subtasks (assessment, practice selection, sequencing, carbon estimation) | Pydantic plan schema; durable LangGraph state |
| GraphRAG Retriever | Causally linked knowledge for the subtask | Hybrid vector + graph traversal (4.3) |
| Practice Recommender | Ranked, region-appropriate recommendation | Grounded generation, mandatory citation to graph path |
| Soil Chemistry Calculator | Nutrient balance, pH trajectory, organic-matter change | Tool-calling into deterministic Python, no LLM arithmetic |
| Carbon Credit Eligibility | Score plan vs sequestration thresholds and MRV docs | Rule engine + RAG over registry methodologies |
| Reflect | Evaluate subtask vs Planner intent; continue / replan / escalate | Structured critique feeding Planner state |

Control flow: Planner → Executor loop per subtask (Retriever → Recommender; Soil Chemistry tool; Carbon Eligibility) → Reflect → {continue to next subtask | replan (back to Planner) | escalate to human (`interrupt()`) | finalize when all subtasks complete}.

**State/checkpointing**: single Pydantic/TypedDict persisted via LangGraph `SqliteSaver`: goal, plan (subtasks with status), farm_profile, retrieved_evidence (with provenance), subtask_results, reflection_history, replan_count (capped; escalate to human past 3 replans on the same subtask). Supports pause/resume of multi-day workflows.

## 4. GraphRAG pipeline
**4.1 Ingestion**: sources = FAO soil DBs, USDA NRCS guides, Semantic Scholar papers, carbon registry methodologies (Verra VM0042-style). Unstructured.io table-aware PDF parsing. **Dual representation**: each doc processed twice — chunked prose for vectors, entity/relation triples for the graph. Diagram this in the README.

**4.2 Graph construction (Neo4j Community, Docker)**: LLM extraction (LangChain `LLMGraphTransformer` or custom Instructor extractor for tighter schema control).

Core schema:

| Node | Examples | Key relationships |
|---|---|---|
| Practice | Cover Cropping, No-Till, Biochar | improves→SoilProperty, requiresClimate→Region, fixesNutrient→Nutrient |
| SoilProperty | Organic Matter %, pH, CEC | affectedBy→Practice, dependsOn→SoilType |
| Crop | Maize, Soybean, Wheat | depletes→Nutrient, precedesWell→Crop |
| Nutrient | N, P, K | fixedBy→Practice, depletedBy→Crop |
| Region | Agro-ecological zones | hasClimate→ClimateType, hasSoilType→SoilType |
| CarbonMethodology | Registry methodologies | appliesTo→Practice, requiresEvidence→DocumentType |

**4.2.2 Provenance (mandatory)**: every node and relationship carries `{source_citation, confidence_score, region_applicability, extraction_date}`.

**4.3 Hybrid retrieval (centerpiece)**:
1. Vector search (Qdrant), BAAI/bge-large-en-v1.5 embeddings.
2. Entity linking: entities in query and retrieved chunks → Neo4j nodes.
3. Graph traversal, 1–2 hops (e.g., nitrogen depletion → cover cropping via fixesNutrient).
4. Context fusion: chunks + subgraph as compact triple list → one grounded context.

**4.4 Chunking**: vector layer = recursive/semantic chunking (LangChain SemanticChunker) for prose. Graph layer = triples extracted independently of chunk boundaries; the two are linked via shared `source_citation`, not chunk offset.

**4.5 Retrieval evaluation**: RAGAS (faithfulness, context precision/recall) is necessary but not sufficient. Custom set of 30–40 queries with hand-labeled "gold path" traversals; compare vector-only vs vector+graph on the same queries.

## 5. Stack
LangGraph (SqliteSaver) · Llama-3.1-8B-Instruct or Qwen2.5-14B via Ollama · Neo4j Community · LLMGraphTransformer / Instructor · Qdrant · bge-large-en-v1.5 · Semantic Scholar API · Instructor + Pydantic · custom Python rule engine · RAGAS + custom graph-retrieval precision harness · Langfuse · FastAPI · Docker Compose.

## 6. Production features
- **Eval pipeline**: RAGAS on a golden dataset in CI for every PR touching retrieval/prompts; regressions block merge. Graph-retrieval precision tracked separately from generation quality.
- **Tool-use discipline**: LLM selects which function to call and interprets the result; never does arithmetic.
- **Provenance**: every recommendation traces to `(source_document, graph_path, confidence_score)`; supports MRV.
- **Replanning test case** (must be in test suite): Reflect detects a practice not viable for the region (requiresClimate conflict) → Planner produces a materially different subtask.
- **Observability**: every LLM call, tool call, retrieval step traced in Langfuse (cost, latency, replan history).

## 7. Deployment
- Single Docker Compose: api (FastAPI) · neo4j · qdrant · ollama · langfuse (`docker compose up -d`).
- Free tier: FastAPI on Render/Railway; Neo4j + Qdrant self-hosted; Neo4j Browser for demo visualization.
- CI/CD: GitHub Actions runs RAGAS + graph-retrieval evals on every PR; merge blocked on regression vs golden dataset.

## 8. Target repo structure
```
soilgraph/
├── agents/        planner.py graphrag_retriever.py recommender.py soil_chemistry.py carbon_eligibility.py reflect.py
├── graph/         schema.py extraction_pipeline.py traversal.py
├── rag/           ingestion.py chunking.py hybrid_retrieval.py
├── orchestration/ graph_state_machine.py
├── eval/          ragas_suite.py graph_retrieval_precision.py
├── api/           main.py
├── docker-compose.yml
├── .github/workflows/eval.yml
└── README.md
```

## 9. Roadmap
1. Ingestion + dual-representation pipeline (parsing, chunking, triple extraction into Neo4j)
2. Hybrid retrieval (Qdrant + Neo4j traversal, context fusion)
3. Plan-Execute-Reflect state machine (LangGraph, checkpointing, replanning test)
4. Deterministic tool layer (soil chemistry + carbon eligibility)
5. Evaluation harness (RAGAS + graph-retrieval precision, golden dataset)
6. Observability + CI gate (Langfuse, GitHub Actions)
7. Deployment + demo (Compose, Neo4j Browser, README diagrams)
