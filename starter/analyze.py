import json
from dataclasses import dataclass


class SplitError(ValueError):
    pass


@dataclass
class Cluster:
    key: str
    task_ids: list[str]
    evidence: list[dict]
    hypothesis: str = ""
    split: str = "dev"


def _require_dev(row: dict, where: str) -> None:
    if not isinstance(row, dict) or row.get("split") != "dev":
        split = row.get("split") if isinstance(row, dict) else None
        raise SplitError(f"{where}: split phải là 'dev', gặp {split!r}")


def load_dev_trace(path: str) -> list[dict]:
    """Đọc tệp UTF-8 JSONL tại path, trả danh sách object theo thứ tự tệp.

    Bỏ dòng trắng, tệp rỗng cho danh sách rỗng. Một dòng thiếu split hoặc
    có split khác dev làm hỏng cả lượt đọc và gây SplitError. Tệp thiếu gây
    OSError, JSON lỗi gây ValueError. Ví dụ 2 dòng dev và 1 dòng trắng cho 2 row.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Tác vụ và trace.
    """
    rows: list[dict] = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number}: JSON lỗi ({exc.msg})") from exc
            _require_dev(row, f"{path}:{number}")
            rows.append(row)
    return rows


def _first_tag(row: dict) -> str | None:
    """Tag lỗi đầu tiên của tác vụ: ưu tiên failed_tags của row, sau đó của event trượt."""
    for tag in row.get("failed_tags") or []:
        if isinstance(tag, str) and tag:
            return tag
    for event in row.get("events") or []:
        if isinstance(event, dict) and event.get("type") == "test_result" and not event.get("passed", True):
            for tag in event.get("failed_tags") or []:
                if isinstance(tag, str) and tag:
                    return tag
    return None


def cluster_failures(rows: list[dict], min_size: int = 3) -> list[Cluster]:
    """Nhận trace dev và kích thước cụm tối thiểu, trả các Cluster tất định.

    Cụm dùng khóa family:tag đầu tiên, chỉ gồm tác vụ trượt, tính task_id
    duy nhất. Evidence lưu tối thiểu 2 event test_result thật dưới dạng
    {task_id, split, event}. hypothesis ban đầu rỗng. Loại cụm nhỏ hoặc
    thiếu evidence. Từ chối split khác dev bằng SplitError và min_size < 1
    bằng ValueError. Ví dụ 3 tác vụ cùng họ và tag đủ evidence tạo 1 cụm
    với min_size=3, còn 2 tác vụ tạo 0 cụm.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Hàm học viên.
    """
    if isinstance(min_size, bool) or not isinstance(min_size, int) or min_size < 1:
        raise ValueError("min_size phải là số nguyên >= 1")
    for index, row in enumerate(rows):
        _require_dev(row, f"row {index}")

    groups: dict[str, dict[str, list[dict]]] = {}
    for row in rows:
        if row.get("passed"):
            continue
        task_id, family, tag = row.get("task_id"), row.get("family"), _first_tag(row)
        if not task_id or not family or tag is None:
            continue
        events = groups.setdefault(f"{family}:{tag}", {}).setdefault(task_id, [])
        for event in row.get("events") or []:
            if isinstance(event, dict) and event.get("type") == "test_result":
                item = {"task_id": task_id, "split": "dev", "event": event}
                if item not in events:
                    events.append(item)

    clusters: list[Cluster] = []
    for key, by_task in groups.items():
        task_ids = sorted(by_task)
        evidence = [item for task_id in task_ids for item in by_task[task_id]]
        if len(task_ids) < min_size or len(evidence) < 2:
            continue
        clusters.append(Cluster(key=key, task_ids=task_ids, evidence=evidence))
    clusters.sort(key=lambda cluster: (-len(cluster.task_ids), cluster.key))
    return clusters
