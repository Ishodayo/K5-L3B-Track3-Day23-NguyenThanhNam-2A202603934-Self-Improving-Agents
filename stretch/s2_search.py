"""S2 · Winner's curse: K = 5 candidates, pick the best on val, re-check on val_b.

Every lesson below is grounded in a dev issue.md (see LESSONS[...]['evidence']).
Runs in a throwaway workspace; writes results/s2_search.json in the core repo."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CORE, eval_split, guard, make_prompt_candidate, make_skill_candidate, make_workspace, summary, write_json

CHUNK = ("When splitting items into batches, reject empty input and a nonpositive size by raising ValueError "
         "before batching. Keep the final partial batch instead of dropping it.")
DEDUPE = ("When removing duplicates, keep the first occurrence of each item in encounter order, also for unhashable "
          "items such as lists. Apply the reverse option only to the final output and drop the configured sentinel.")
WINDOW = ("For rolling means, raise ValueError when the window is nonpositive or longer than the input, "
          "including empty input.")
CANDIDATES = [
    {"name": "s2_chunk", "kind": "edit_prompt", "text": CHUNK, "evidence": "tasks/dev/dev-chunk-*/issue.md (chunk:edge_empty)"},
    {"name": "s2_dedupe", "kind": "edit_prompt", "text": DEDUPE, "evidence": "tasks/dev/dev-dedupe-*/issue.md (dedupe:edge_order)"},
    {"name": "s2_window", "kind": "edit_prompt", "text": WINDOW, "evidence": "tasks/dev/dev-moving-average-*/issue.md (moving_average:edge_window)"},
    {"name": "s2_all3", "kind": "edit_prompt", "text": " ".join([CHUNK, DEDUPE, WINDOW]), "evidence": "all three dev clusters"},
    {"name": "s2_skill", "kind": "add_skill", "skill": "batching.md", "text": CHUNK, "evidence": "tasks/dev/dev-chunk-*/issue.md, as a skill file"},
]
RULE = "Chọn ứng viên qua guard có số bài đạt trên val cao nhất; hòa thì chọn bản ít token/tác vụ hơn, rồi theo tên."


def main():
    ws = make_workspace(Path(tempfile.mkdtemp(prefix="t3d23-s2-")) / "ws")
    out = ws / "s2"
    out.mkdir()
    base_val = summary(eval_split(ws, "val", ws / "versions/v0", out / "v0-val.jsonl"))
    base_valb = summary(eval_split(ws, "val_b", ws / "versions/v0", out / "v0-val_b.jsonl"))
    rows = []
    for item in CANDIDATES:
        cand = (make_skill_candidate(ws, item["name"], item["skill"], item["text"]) if item["kind"] == "add_skill"
                else make_prompt_candidate(ws, item["name"], item["text"]))
        g = guard(ws, cand)
        row = {"name": item["name"], "change_type": item["kind"], "evidence": item["evidence"], "guard": g}
        if g["ok"]:
            row["val"] = summary(eval_split(ws, "val", cand, out / f"{item['name']}-val.jsonl"))
        rows.append(row)
    eligible = [r for r in rows if r["guard"]["ok"]]
    chosen = sorted(eligible, key=lambda r: (-r["val"]["passed"], r["val"]["tokens_per_task"], r["name"]))[0]
    chosen_cand = ws / "candidates" / chosen["name"]
    chosen_valb = summary(eval_split(ws, "val_b", chosen_cand, out / f"{chosen['name']}-val_b.jsonl"))
    sim = json.loads(subprocess.run([sys.executable, "tools/winners_curse.py"], cwd=ws, capture_output=True,
                                    text=True, check=True).stdout)
    result = {
        "mode": "mock", "workspace": "bản sao tạm, không đụng results/ của core", "k": len(rows),
        "selection_rule": RULE,
        "v0": {"val": base_val, "val_b": base_valb},
        "candidates": rows,
        "val_scores": {r["name"]: r["val"]["passed"] for r in eligible},
        "chosen": chosen["name"],
        "chosen_val": chosen["val"],
        "chosen_val_b": chosen_valb,
        "optimism_pp": round(100 * (chosen["val"]["pass_rate"] - base_val["pass_rate"])
                             - 100 * (chosen_valb["pass_rate"] - base_valb["pass_rate"]), 2),
        "simulation": {**sim, "candidates": 5, "tasks": 40,
                       "command": "python tools/winners_curse.py"},
    }
    write_json(CORE / "results/s2_search.json", result)
    print(json.dumps({k: result[k] for k in ("val_scores", "chosen", "chosen_val", "chosen_val_b", "v0", "optimism_pp")},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
