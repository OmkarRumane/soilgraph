# Demo walkthrough

Set up the services, models and data with the README quick start first. A plan
takes about 3 minutes on a CPU-only machine.

## 1. Check the services

```bash
curl http://localhost:8000/health
```

All three values should be `true`.

## 2. Request a plan

Open http://localhost:8000/docs, choose `POST /plans` and send:

```json
{
  "goal": "Restore soil organic carbon with cover crops",
  "farm_profile": {"region": "semi-arid", "soc_percent": 1.1, "ph": 6.2, "area_ha": 12},
  "horizon_years": 5,
  "require_human_for_carbon": true
}
```

The response pauses with `paused_for_human_review: true`. Point out:

- `plan`: the four stages and their state.
- `results`: the year-by-year `schedule`, the chosen practice with its graph paths and citations, and the soil
  figures computed in Python rather than by the model.
- `escalation_reason`: why a person has to decide.

## 3. Approve or reject

Send `{"approved": true}` to `POST /plans/{thread_id}/resume`. The last stage
lists every carbon rule with the inputs it used. A second resume returns 409.

## 4. Show the graph

Open the Neo4j Browser at http://localhost:7474 and run:

```cypher
MATCH (s)-[r]->(o) RETURN s, r, o LIMIT 100
```

Click a relationship to show its source citation and confidence.

## 5. Show why the graph matters

```bash
python -m eval.graph_retrieval_precision --fixture
```

This compares vector-only with vector plus graph on a synthetic fixture. Say that
it shows the harness works and is not a measurement of real retrieval quality.
