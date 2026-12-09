"""S6 · Reliability: run val three times (fresh workspace each run, so no shared LLM cache),
compute pass@3 / pass^3 per configuration, and show the weekly drift alerts.
Writes results/s6_reliability.json in the core repo."""
import os
import platform
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CORE, eval_split, make_workspace, summary, write_json

sys.path.insert(0, str(CORE))
from tools.drift_series import alerts, reliability  # noqa: E402

RUNS = 3


def main():
    mode = os.environ.get("LLM_MODE", "mock")
    configs = {"v0": "versions/v0", "v1": "candidates/v1"}
    per_run, outcomes = [], {name: {} for name in configs}
    for k in range(1, RUNS + 1):
        ws = make_workspace(Path(tempfile.mkdtemp(prefix=f"t3d23-s6-run{k}-")) / "ws")
        run = {"run": k, "mode": mode, "fresh_workspace": True, "python": platform.python_version()}
        for name, rel in configs.items():
            rows = eval_split(ws, "val", ws / rel, ws / f"s6-{name}-val.jsonl")
            run[name] = summary(rows)
            run["model"] = rows[0]["model"]
            for row in rows:
                outcomes[name].setdefault(row["task_id"], []).append(row["passed"])
        per_run.append(run)
    result = {"mode": mode, "split": "val", "runs": per_run}
    for name in configs:
        matrix = [outcomes[name][task] for task in sorted(outcomes[name])]
        rel = reliability(matrix)
        result[name] = {**rel, "pass_at_3": rel["pass_at_k"], "pass_pow_3": rel["pass_all_k"],
                        "unstable_tasks": [t for t in sorted(outcomes[name]) if len(set(outcomes[name][t])) > 1]}
    weekly = alerts()
    result["drift"] = {"threshold": 0.85, "series": weekly, "alert_weeks": [w["week"] for w in weekly if w["alert"]],
                       "command": "python tools/drift_series.py"}
    result["note"] = ("Mock tất định: cùng đầu vào luôn ra cùng kết quả, nên pass@3 = pass^3 và không có tác vụ dao động. "
                      "Muốn thấy chênh lệch phải chạy LLM_MODE=live, mỗi lượt một workspace mới.") if mode == "mock" else ""
    write_json(CORE / "results/s6_reliability.json", result)
    for name in configs:
        print(name, result[name]["pass_at_3"], result[name]["pass_pow_3"], len(result[name]["unstable_tasks"]))
    print("alert weeks", result["drift"]["alert_weeks"])


if __name__ == "__main__":
    main()
