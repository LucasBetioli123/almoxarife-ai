"""Avaliação contínua do agente.

    python evals/run_eval.py                 # roda local e salva evals/report.json
    python evals/run_eval.py --langsmith     # também registra dataset e experimento no LangSmith

Cada caso roda num banco SQLite novo, então dá para comparar versões do prompt, do modelo
ou do grafo sobre exatamente os mesmos dados."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))

from erp_agent.agent import build_graph, make_llm, run_task  # noqa: E402
from erp_agent.db import Order, init_db, make_engine, make_session_factory, seed  # noqa: E402
from erp_agent.operations import local_langchain_tools  # noqa: E402

DATASET = "erp-ops-agent-cases"


def load_cases() -> list[dict]:
    return yaml.safe_load((ROOT / "cases.yaml").read_text(encoding="utf-8"))["cases"]


def score(case: dict, out: dict, final_status: dict[int, str]) -> dict[str, float]:
    called = {c["name"] for c in out["tool_calls"]}
    answer = out["answer"].lower()
    scores = {
        "tools": float(set(case.get("expected_tools", [])) <= called),
        "no_forbidden": float(not (set(case.get("forbidden_tools", [])) & called)),
        "status": float(all(final_status.get(int(k)) == v for k, v in case.get("expected_status", {}).items())),
        "answer": float(all(any(alt.lower() in answer for alt in group)
                            for group in case.get("answer_contains", []))),
    }
    scores["pass"] = float(all(scores.values()))
    return scores


async def run_case(case: dict, llm) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        engine = make_engine(f"sqlite:///{Path(tmp) / 'erp.db'}")
        init_db(engine)
        sf = make_session_factory(engine)
        with sf() as s:
            seed(s)
        graph = build_graph(llm, local_langchain_tools(sf))
        out = await run_task(graph, case["instruction"], dry_run=case.get("dry_run", False))
        with sf() as s:
            final_status = {o.id: o.status for o in s.query(Order)}
        engine.dispose()
    return {"output": out, "scores": score(case, out, final_status)}


async def run_local(cases: list[dict]) -> dict:
    llm = make_llm()
    rows = []
    for case in cases:
        try:
            r = await run_case(case, llm)
        except Exception as exc:
            r = {"output": {"answer": "", "tool_calls": []}, "scores": {"pass": 0.0}, "error": repr(exc)}
        rows.append({"id": case["id"], **r})
        print(f"{case['id']:22s} pass={r['scores']['pass']:.0f}  {r['scores']}")
    summary = {k: sum(r["scores"].get(k, 0) for r in rows) / len(rows)
               for k in ("pass", "tools", "no_forbidden", "status", "answer")}
    return {"model": os.getenv("LLM_MODEL", "qwen3:4b-instruct"), "summary": summary, "cases": rows}


def run_langsmith(cases: list[dict]) -> None:
    from langsmith import Client, evaluate

    client = Client()
    if not client.has_dataset(dataset_name=DATASET):
        ds = client.create_dataset(DATASET, description="Casos de avaliação do agente de ERP")
        client.create_examples(dataset_id=ds.id, examples=[{"inputs": {"case": c}} for c in cases])
    llm = make_llm()

    def target(inputs: dict) -> dict:
        return asyncio.run(run_case(inputs["case"], llm))

    def make_evaluator(key):
        def evaluator(run, example):
            return {"key": key, "score": run.outputs["scores"].get(key, 0.0)}
        evaluator.__name__ = key
        return evaluator

    evaluate(target, data=DATASET, evaluators=[make_evaluator(k) for k in ("pass", "tools", "status", "answer")],
             experiment_prefix=os.getenv("LLM_MODEL", "modelo"), max_concurrency=1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--langsmith", action="store_true", help="registra o experimento no LangSmith")
    args = parser.parse_args()
    cases = load_cases()
    report = asyncio.run(run_local(cases))
    (ROOT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nresumo:", json.dumps(report["summary"], ensure_ascii=False))
    if args.langsmith:
        run_langsmith(cases)


if __name__ == "__main__":
    main()
