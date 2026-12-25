# SoilGraph

Knowledge-graph-augmented multi-agent system for soil degradation reversal and
carbon credit compliance planning. Hybrid GraphRAG (Neo4j + Qdrant) driven by a
LangGraph Plan-Execute-Reflect agent loop, built only on free and open-source
tools (Ollama, Neo4j Community, Qdrant, FastAPI, LangGraph).

The full design is in [docs/DESIGN.md](docs/DESIGN.md). A demo script is in [docs/DEMO.md](docs/DEMO.md).

## Architecture

### Dual-representation ingestion

Every source document is processed twice: once for the vector layer, once for
the graph layer. The two are linked through `source_citation`, not chunk offsets.

```mermaid
flowchart LR
    PDF[Source PDFs<br/>data/raw] --> ING[rag/ingestion.py<br/>Unstructured, table-aware]
    ING --> CH[rag/chunking.py<br/>token-aware chunks,<br/>tables kept whole]
    CH --> VS[rag/vector_store.py<br/>Ollama embeddings] --> Q[(Qdrant)]
    CH --> EX[graph/extraction_pipeline.py<br/>Instructor + Ollama triples<br/>validated against schema] --> N[(Neo4j<br/>nodes + relations<br/>with provenance)]
```

### Hybrid retrieval and agent loop

```mermaid
flowchart TD
    Q1[Subtask query] --> V[1. Vector search<br/>Qdrant]
    V --> L[2. Entity linking<br/>query + chunks to Neo4j nodes]
    L --> T[3. 1-2 hop traversal<br/>graph/traversal.py]
    T --> F[4. Context fusion<br/>passages + triples with citations]

    P[Planner] --> E[Execute subtask<br/>retrieve, recommend,<br/>soil chemistry, carbon rules]
    E --> R{Reflect}
    R -->|continue| E
    R -->|replan: changes approach| P
    R -->|escalate| H[Human review<br/>interrupt]
    R -->|all done| FIN[Finalize: cited plan]
```

Design rules enforced in code:

- **LLMs orchestrate, Python computes.** Soil chemistry and carbon-credit math live in
  `agents/soil_chemistry.py` and `agents/carbon_eligibility.py`; the LLM never does arithmetic.
- **Replan, not retry.** A replan must change the subtask; an identical one escalates. After
  3 replans on one subtask the run escalates to a human.
- **Provenance everywhere.** Graph nodes and relationships carry `source_citation`,
  `confidence_score` and `extraction_date`; recommendations keep their graph paths and citations.
- **Durable state.** Runs are checkpointed in SQLite and can be paused and resumed.

## Status

| Phase | Deliverable | State |
|---|---|---|
| 1 | Ingestion, chunking, vector store, graph schema, triple extraction | Done (extraction quality depends on the local model, see Limitations) |
| 2 | Hybrid retrieval (`rag/hybrid_retrieval.py`, `graph/traversal.py`) | Done |
| 3 | Plan-Execute-Reflect state machine and agents | Done (tested with stubs and a fake retriever) |
| 4 | Deterministic soil chemistry and carbon eligibility | Done (illustrative parameters) |
| 5 | Evaluation harness | Retrieval harness and RAGAS suite written; live gold set (30-40 queries) not yet, RAGAS not yet run |
| 6 | CI gate and Langfuse | CI runs on pull requests; opt-in Langfuse tracing added (not yet verified against a live Langfuse) |
| 7 | Deployment | API run end to end against live services; demo walkthrough written; Docker image built and serves the web app |

## Quick start

Requirements: Python 3.11, Docker Desktop.

```bash
python -m venv .venv && .venv/Scripts/activate      # or: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                                  # then set NEO4J_PASSWORD
docker compose up -d neo4j qdrant ollama      # add `langfuse` for tracing (UI on :3000, needs the LANGFUSE_* secrets)
docker exec soilgraph-ollama ollama pull nomic-embed-text
docker exec soilgraph-ollama ollama pull llama3.2:3b

python -m graph.schema                                # Neo4j constraints
python -m rag.vector_store                            # parse, chunk, embed -> Qdrant
python -m graph.extraction_pipeline                   # triples -> Neo4j (slow on CPU)
python -m rag.hybrid_retrieval "How does cover cropping affect nitrogen?"
uvicorn api.main:app --reload                         # POST /plans, GET /plans/{id}, /health
```

A run paused for sign-off is finished with `POST /plans/{id}/resume` and
`{"approved": true}` or `{"approved": false}`. Set `SOILGRAPH_API_KEY` to require
an `X-API-Key` header on `/plans`. Compose publishes ports on `127.0.0.1` only.

### Web app

```bash
cd web && npm install && npm run build               # then open http://localhost:8000
npm run dev                                          # or live reload on http://localhost:5173
```

The API serves the built app from `web/dist`. It has a home page, a step-by-step
new plan form, a searchable list of saved plans, a plan page with forecast charts,
carbon checks, sources and approve/reject, and a help page.

Put source PDFs in `data/raw/` (see [data/README.md](data/README.md)), or fetch
open-access ones with `python -m rag.semantic_scholar "cover crop soil carbon" --limit 5`.
PDFs in `data/raw/methodologies/` are searched during carbon scoring, and each
rule lists related passages for a reviewer; they do not change pass or fail.
Set `METHODOLOGY_FILE` to a JSON file to replace the illustrative carbon methodology.

## Tests and evaluation

```bash
python -m pytest tests -q                             # service-dependent tests skip if services are down
python -m eval.graph_retrieval_precision --fixture    # vector-only vs vector+graph on a synthetic fixture
pip install -r requirements.txt -r requirements-eval.txt
python -m eval.ragas_suite --limit 5                  # needs live services and a non-empty gold set
```

## Limitations (read before trusting outputs)

- **Illustrative science parameters.** Practice carbon-input uplifts and the bundled carbon
  methodology are placeholders, labelled as such in every output. They are not registry-certified.
- **Small local model.** `llama3.2:3b` makes extraction mistakes; the pipeline filters them with
  schema, grounding and name checks, but recall is limited. Use a larger free model if hardware allows.
- **Eval fixture is synthetic.** The fixture shows the harness works; it is not a measurement of
  real retrieval quality. The live gold set still needs to be labelled.
- **Sample corpus is too thin.** The bundled sample PDF yields almost no graph triples with
  `llama3.2:3b`; add agronomy papers before judging plans or retrieval.
- **Slow on CPU.** One plan took about 3 minutes and ingesting the sample much longer.
- **Substring entity linking.** It handles simple plurals but not synonyms.
- **Embeddings** use `nomic-embed-text` via Ollama rather than the design's `bge-large-en-v1.5`.
- **Synchronous API.** `/plans` blocks until the run completes.
