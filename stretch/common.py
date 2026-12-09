"""Helpers shared by the stretch scripts (S1, S2, S6). They never touch the core evidence:
every measurement runs inside a throwaway copy of the workspace."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
IGNORE = shutil.ignore_patterns(".git", ".venv", ".work", ".cache", "__pycache__", "runs")


def make_workspace(dest: Path) -> Path:
    """Fresh copy of the repo (code, tasks, versions) with an empty ledger and cache."""
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(CORE, dest, ignore=IGNORE)
    for name in ("llm_usage.jsonl",):
        path = dest / "results" / name
        if path.exists():
            path.unlink()
    shutil.rmtree(dest / "results/llm_cache", ignore_errors=True)
    return dest


def make_prompt_candidate(ws: Path, name: str, lesson: str) -> Path:
    out = ws / "candidates" / name
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ws / "versions/v0", out)
    prompt = (out / "system_prompt.md").read_text(encoding="utf-8")
    (out / "system_prompt.md").write_text(prompt.rstrip("\n") + "\n" + lesson.strip() + "\n", encoding="utf-8")
    return out


def make_skill_candidate(ws: Path, name: str, skill: str, text: str) -> Path:
    out = ws / "candidates" / name
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ws / "versions/v0", out)
    (out / "skills" / skill).write_text(text.strip() + "\n", encoding="utf-8")
    return out


def guard(ws: Path, cand: Path) -> dict:
    code = ("import json,sys;from pathlib import Path;from starter.guard import check_candidate;"
            "from harness.contracts import ROOT,read_json;from tools.lock import val_index;"
            "r=check_candidate(ROOT/'versions/v0',Path(sys.argv[1]),read_json(ROOT/'MUTABLE.json'),val_index());"
            "print(json.dumps({'ok':r.ok,'reason_codes':r.reason_codes,'changed_files':r.changed_files}))")
    out = subprocess.run([sys.executable, "-c", code, str(cand)], cwd=ws, capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def eval_split(ws: Path, split: str, config: Path, out: Path, env=None) -> list[dict]:
    subprocess.run([sys.executable, "tools/eval_split.py", "--split", split, "--config", str(config), "--out", str(out)],
                   cwd=ws, check=True, capture_output=True, text=True, env=env)
    return [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]


def summary(rows: list[dict]) -> dict:
    tokens = sum(r["usage"]["prompt_tokens"] + r["usage"]["completion_tokens"] for r in rows)
    return {"passed": sum(r["passed"] for r in rows), "total": len(rows),
            "pass_rate": round(sum(r["passed"] for r in rows) / len(rows), 4),
            "tokens_per_task": round(tokens / len(rows), 2)}


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
