"""S1 · Memory with an expiry date (Reflexion-style lessons with family, created_at, ttl).

* Lessons come from the dev failure clusters (results/failure_clusters.json, tasks/dev/*/issue.md).
* Retrieval: only non-expired records whose `family` equals the task family go into the task's memory.jsonl.
* Measured on tasks/drift/ (contracts changed: chunk and moving_average now return [] for empty input)
  under four conditions: no memory (v0), fresh lessons (before TTL), after TTL, memory disabled.
Runs in a throwaway workspace; writes results/s1_memory.json in the core repo."""
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import CORE, make_workspace, write_json  # noqa: E402

CREATED = "2026-12-09T00:00:00Z"
TTL_DAYS = 14
MEMORY = [
    {"family": "chunk", "created_at": CREATED, "ttl_days": TTL_DAYS, "source": "dev chunk:edge_empty",
     "lesson": "When splitting items into batches, reject empty input and a nonpositive size by raising ValueError."},
    {"family": "moving_average", "created_at": CREATED, "ttl_days": TTL_DAYS, "source": "dev moving_average:edge_window",
     "lesson": "For rolling means, raise ValueError when the window is nonpositive or longer than the input, including empty input."},
    {"family": "dedupe", "created_at": CREATED, "ttl_days": TTL_DAYS, "source": "dev dedupe:edge_order",
     "lesson": "When removing duplicates, keep the first occurrence of each item in encounter order."},
]
# Two weeks later the minilib contract changed (tasks/drift/*/issue.md): empty input now returns [].
NEW_CREATED = "2026-12-24T00:00:00Z"
MEMORY_NEW = [
    {"family": "chunk", "created_at": NEW_CREATED, "ttl_days": TTL_DAYS, "source": "new chunk issue (drift)",
     "lesson": "When splitting items into batches, return [] for empty input and raise ValueError only for a nonpositive size."},
    {"family": "moving_average", "created_at": NEW_CREATED, "ttl_days": TTL_DAYS, "source": "new moving_average issue (drift)",
     "lesson": "For rolling means, return [] for empty input and raise ValueError for a nonpositive window or one longer than nonempty input."},
]


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def retrieve(memory: list[dict], family: str, now: datetime, use_ttl: bool = True) -> list[dict]:
    """Records of the same family created by `now`; with use_ttl only those still valid (created_at + ttl_days > now)."""
    return [m for m in memory if m["family"] == family and parse_ts(m["created_at"]) <= now
            and (not use_ttl or parse_ts(m["created_at"]) + timedelta(days=m["ttl_days"]) > now)]


def inner(ws: Path):
    sys.path.insert(0, str(ws))
    from harness.agent import run_task
    from harness.contracts import read_json
    from harness.llm import LabLLM
    llm = LabLLM(ws)
    tasks = sorted(p for p in (ws / "tasks/drift").iterdir() if p.is_dir())
    created = parse_ts(CREATED)
    later = parse_ts(NEW_CREATED) + timedelta(days=1)
    conditions = {  # name: (now, use_ttl)
        "no_memory_v0": (None, True),
        "old_memory_before_ttl": (created + timedelta(days=1), True),
        "old_and_new_ttl_ignored": (later, False),
        "after_ttl": (later, True),
        "memory_disabled": ("off", True),
    }
    out = {}
    for name, (now, use_ttl) in conditions.items():
        rows = []
        for task in tasks:
            family = read_json(task / "meta.json")["family"]
            config = ws / ".work" / "s1" / name / task.name
            if config.exists():
                shutil.rmtree(config)
            shutil.copytree(ws / "versions/v0", config)
            used = [] if now in (None, "off") else retrieve(MEMORY + MEMORY_NEW, family, now, use_ttl)
            (config / "memory.jsonl").write_text("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in used),
                                                 encoding="utf-8")
            row = run_task(task, config, "s1-" + name, llm, "s1-" + name)
            rows.append({"task_id": row["task_id"], "family": family, "passed": row["passed"],
                         "failed_tags": row["failed_tags"], "memory_records": len(used)})
        out[name] = {"now": None if now in (None, "off") else now.isoformat().replace("+00:00", "Z"), "ttl_applied": use_ttl,
                     "passed": sum(r["passed"] for r in rows), "total": len(rows), "tasks": rows}
    print(json.dumps(out))


def main():
    ws = make_workspace(Path(tempfile.mkdtemp(prefix="t3d23-s1-")) / "ws")
    shutil.copy(HERE / "s1_memory.py", ws / "s1_inner.py")
    shutil.copy(HERE / "common.py", ws / "common.py")
    res = json.loads(subprocess.run([sys.executable, "s1_inner.py", "--inner", str(ws)], cwd=ws,
                                    capture_output=True, text=True, check=True).stdout)
    before, after = res["old_and_new_ttl_ignored"], res["after_ttl"]
    flips = []
    for a, b in zip(before["tasks"], after["tasks"]):
        if a["passed"] != b["passed"]:
            flips.append({"task_id": a["task_id"], "family": a["family"], "with_old_memory": a["passed"],
                          "after_ttl": b["passed"], "failed_tags_with_old_memory": a["failed_tags"]})
    result = {
        "mode": "mock", "split": "drift", "memory_schema": ["family", "created_at", "ttl_days", "lesson", "source"],
        "retrieval": "theo family, bỏ bản ghi đã hết hạn (created_at + ttl_days <= now)",
        "memory": MEMORY + MEMORY_NEW,
        "conditions": res,
        "score_old_memory_only_day1": f"{res['old_memory_before_ttl']['passed']}/{res['old_memory_before_ttl']['total']}",
        "score_with_old_memory": f"{before['passed']}/{before['total']}",
        "score_after_ttl": f"{after['passed']}/{after['total']}",
        "score_memory_disabled": f"{res['memory_disabled']['passed']}/{res['memory_disabled']['total']}",
        "score_no_memory_v0": f"{res['no_memory_v0']['passed']}/{res['no_memory_v0']['total']}",
        "flip_examples": flips,
        "drift_contract_changes": "drift: chunk và moving_average đổi hợp đồng thành 'Return [] for empty input', "
                                  "trái với bài học cũ 'reject empty input' rút từ dev.",
    }
    write_json(CORE / "results/s1_memory.json", result)
    print({k: result[k] for k in ("score_no_memory_v0", "score_old_memory_only_day1", "score_with_old_memory", "score_after_ttl", "score_memory_disabled")})
    print(json.dumps(flips, ensure_ascii=False))


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--inner":
        inner(Path(sys.argv[2]))
    else:
        main()
