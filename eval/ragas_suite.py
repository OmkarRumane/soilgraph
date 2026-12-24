"""
eval/ragas_suite.py

RAGAS generation-quality metrics (design doc 4.5 / 6) over the golden queries,
judged by the local Ollama model. Needs live services and
`pip install -r requirements.txt -r requirements-eval.txt`.

Usage:  python -m eval.ragas_suite --golden eval/golden_set.json --limit 5
"""

import argparse
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv


def answer(question: str, context: str) -> str:
    r = requests.post(
        f"{os.environ.get('OLLAMA_BASE_URL', 'http://localhost:11434')}/api/chat", timeout=600,
        json={"model": os.environ.get("OLLAMA_MODEL", "llama3.2:3b"), "stream": False,
              "options": {"temperature": 0},
              "messages": [{"role": "system", "content": "Answer using ONLY the context."},
                           {"role": "user", "content": f"{context}\n\nQuestion: {question}"}]})
    r.raise_for_status()
    return r.json()["message"]["content"].strip()


def reference_of(gold: dict) -> str:
    return ". ".join(" ".join(t) for t in gold["gold_triples"])


def build_samples(golden: list[dict], retrieve_fn, answer_fn=answer) -> list[dict]:
    samples = []
    for gold in golden:
        res = retrieve_fn(gold["query"])
        samples.append({"user_input": gold["query"], "response": answer_fn(gold["query"], res.context),
                        "retrieved_contexts": [c.text for c in res.chunks] + [t.as_line() for t in res.triples],
                        "reference": reference_of(gold)})
    return samples


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("--golden", default="eval/golden_set.json")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--min-faithfulness", type=float, default=0.0)
    args = ap.parse_args(argv)

    from langchain_ollama import ChatOllama
    from ragas import EvaluationDataset, RunConfig, evaluate
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics import Faithfulness, LLMContextPrecisionWithReference, LLMContextRecall

    from rag.hybrid_retrieval import retrieve

    golden = json.loads(Path(args.golden).read_text(encoding="utf-8"))[: args.limit]
    judge = LangchainLLMWrapper(ChatOllama(
        model=os.environ.get("OLLAMA_MODEL", "llama3.2:3b"), temperature=0, format="json",
        base_url=os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")))
    result = evaluate(EvaluationDataset.from_list(build_samples(golden, retrieve)),
                      metrics=[Faithfulness(), LLMContextPrecisionWithReference(), LLMContextRecall()],
                      llm=judge, run_config=RunConfig(timeout=900, max_workers=1))
    frame = result.to_pandas()
    scores = frame.select_dtypes("number").mean().round(3).to_dict()
    print(json.dumps({"queries": len(golden), "scores": scores}))
    return 0 if scores.get("faithfulness", 0.0) >= args.min_faithfulness else 1


if __name__ == "__main__":
    sys.exit(main())
