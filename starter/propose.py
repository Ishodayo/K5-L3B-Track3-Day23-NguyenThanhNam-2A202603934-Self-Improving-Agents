import json
import shutil
from pathlib import Path

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.contracts import canonical
from harness.proposals import Proposal, parse_proposal, write_candidate_record

SYSTEM_MESSAGE = (
    "You improve the configuration of a Python bugfix agent. You receive summaries of its recurring "
    "failures on the dev split and its current configuration (system prompt, skills, memory). "
    "Propose exactly one small change that addresses one failure cluster. Answer with exactly one JSON "
    "object with the fields change_type (edit_prompt, add_skill or add_memory), target_file, content, "
    "target_cluster, hypothesis, predicted_delta_pp and predicted_token_change_pct."
)
EVENT_FIELDS = ("suite", "passed", "attempt", "failed_tags")


def _require_dev_cluster(cluster) -> None:
    if not isinstance(cluster, dict) or cluster.get("split") != "dev":
        raise ValueError("Proposer chỉ nhận cụm của split dev")
    for item in cluster.get("evidence") or []:
        if not isinstance(item, dict) or item.get("split", "dev") != "dev":
            raise ValueError("Evidence ngoài split dev")


def _summarize_event(event) -> dict:
    """Chỉ giữ các trường tóm tắt; bỏ mọi nội dung khác (vd. văn bản test của evaluator)."""
    if not isinstance(event, dict):
        return {}
    return {key: event[key] for key in EVENT_FIELDS if key in event}


def _read_config(config_dir: Path) -> dict[str, str]:
    config_dir = Path(config_dir)
    config: dict[str, str] = {}
    prompt = config_dir / "system_prompt.md"
    if prompt.is_file():
        config["system_prompt.md"] = prompt.read_text(encoding="utf-8")
    skills = config_dir / "skills"
    if skills.is_dir():
        for path in sorted(skills.glob("*.md")):
            if path.is_file() and not path.is_symlink():
                config[f"skills/{path.name}"] = path.read_text(encoding="utf-8")
    memory = config_dir / "memory.jsonl"
    if memory.is_file():
        config["memory.jsonl"] = memory.read_text(encoding="utf-8")
    return config


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if not isinstance(clusters, list):
        raise ValueError("clusters phải là danh sách")
    for cluster in clusters:
        _require_dev_cluster(cluster)
    limit = max(0, min(3, int(max_cards)))
    cards = []
    for cluster in clusters[:limit]:
        events = [_summarize_event(item.get("event")) for item in cluster.get("evidence") or []
                  if isinstance(item, dict)]
        cards.append({"key": cluster.get("key"), "count": len(cluster.get("task_ids") or []),
                      "events": [event for event in events if event]})
    payload = {"split": "dev", "cards": cards, "config": _read_config(config_dir)}
    return [{"role": "system", "content": SYSTEM_MESSAGE},
            {"role": "user", "content": canonical(payload)}]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir, out_dir = Path(base_dir), Path(out_dir)
    # Kiểm lại schema bằng bộ đọc nghiêm ngặt có sẵn (đường dẫn, loại thay đổi, memory).
    from dataclasses import asdict
    proposal = parse_proposal(json.dumps(asdict(proposal), ensure_ascii=False))
    if out_dir.exists() or out_dir.is_symlink():
        raise ValueError(f"Thư mục ứng viên đã tồn tại: {out_dir}")
    if not base_dir.is_dir():
        raise ValueError(f"Không có snapshot gốc: {base_dir}")

    target = base_dir / proposal.target_file
    before = target.read_text(encoding="utf-8") if target.is_file() else ""
    if proposal.change_type == "edit_prompt":
        after = proposal.content
    elif proposal.change_type == "add_skill":
        if target.exists():
            raise ValueError(f"Skill đã tồn tại: {proposal.target_file}")
        after = proposal.content
    elif proposal.change_type == "add_memory":
        lines = [line.strip() for line in proposal.content.strip().splitlines() if line.strip()]
        if not lines:
            raise ValueError("Memory rỗng")
        prefix = before if (not before or before.endswith("\n")) else before + "\n"
        after = prefix + "\n".join(lines) + "\n"
    else:
        raise ValueError(f"change_type không hợp lệ: {proposal.change_type}")
    if not after.strip() or after.replace("\r\n", "\n") == before.replace("\r\n", "\n"):
        raise ValueError("Thay đổi rỗng")

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    temp = out_dir.with_name(out_dir.name + ".tmp")
    if temp.exists():
        shutil.rmtree(temp)
    try:
        shutil.copytree(base_dir, temp, symlinks=True)
        destination = temp / proposal.target_file
        destination.parent.mkdir(parents=True, exist_ok=True)
        with open(destination, "w", encoding="utf-8", newline="") as stream:
            stream.write(after)
        temp.rename(out_dir)
    except BaseException:
        shutil.rmtree(temp, ignore_errors=True)
        raise
    write_candidate_record(out_dir, proposal, before, after)
    return out_dir
