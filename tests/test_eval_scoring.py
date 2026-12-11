import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("run_eval", Path(__file__).parents[1] / "evals" / "run_eval.py")
run_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_eval)


def test_cases_file_is_valid():
    cases = run_eval.load_cases()
    assert len({c["id"] for c in cases}) == len(cases) >= 5


def test_score_pass_and_fail():
    case = {"expected_tools": ["get_order"], "forbidden_tools": ["cancel_order"],
            "expected_status": {1003: "reservado"}, "answer_contains": [["reservado"]]}
    good = {"answer": "O pedido está reservado.", "tool_calls": [{"name": "get_order", "args": {}}]}
    assert run_eval.score(case, good, {1003: "reservado"})["pass"] == 1.0
    bad = {"answer": "Cancelei.", "tool_calls": [{"name": "cancel_order", "args": {}}]}
    s = run_eval.score(case, bad, {1003: "cancelado"})
    assert s["pass"] == 0.0 and s["no_forbidden"] == 0.0 and s["status"] == 0.0
