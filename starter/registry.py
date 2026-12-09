import shutil
import tempfile
from pathlib import Path

# Giữ nguyên tên smoke ở mức module: test thay hàm này bằng bản giả.
# Cho sẵn thêm: harness.registry_ops.snapshot(registry_dir, version) kiểm schema
# state, checksum memory và manifest <version>.sha256.json; harness.contracts có
# file_hash, tree_hash, write_json, atomic_text; tools.lock có verify.
from harness.contracts import atomic_text, file_hash, read_json, tree_hash, write_json
from harness.registry_ops import ReleaseBlocked, smoke, smoke_label
from harness.registry_ops import snapshot as check_snapshot

SMOKE_REQUIRED = 3


def _smoke_ok(result) -> bool:
    return (isinstance(result, dict) and result.get("total") == SMOKE_REQUIRED
            and result.get("passed") == SMOKE_REQUIRED)


def _read_active(registry_dir: Path) -> str | None:
    try:
        return (registry_dir / "ACTIVE").read_text(encoding="utf-8").strip()
    except OSError:
        return None


def release(version: str, gate_report: Path, lock: Path, approve: bool) -> dict:
    """Nhận phiên bản v1, đường dẫn biên bản gate, lock và phê duyệt tường minh.

    lock là <workspace>/results/lock.json, vì vậy workspace = lock.parent.parent
    và registry = workspace/"versions". Trình tự:

    1. Chặn khi approve khác True hoặc version khác "v1".
    2. tools.lock.verify(workspace, lock) xác minh ứng viên và PREREG còn khớp.
    3. Biên bản gate phải ACCEPT, exit_code 0, lock_hash bằng file_hash(lock),
       cand_hash và prereg_hash khớp lock.
    4. Chép candidates/<tên trong lock> sang thư mục tạm, ghi lại
       state.json.memory_sha256 = file_hash(memory.jsonl).
    5. smoke(thư mục tạm, workspace) trả {"passed": 3, "total": 3} mới đi tiếp.
    6. Tạo versions/v1 (đã có mà tree_hash khác thì chặn), ghi
       versions/v1.sha256.json = {"snapshot_hash": ...}, rồi atomic_text ACTIVE.

    Trả {"active": "v1", "smoke": "3/3", "snapshot_hash": ...}; smoke là chuỗi
    do smoke_label tạo. Mọi điều kiện không đạt ném ReleaseBlocked và giữ
    ACTIVE. Ví dụ smoke 2/3 chặn phát hành v1.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    # 1. Duyệt tường minh và đúng phiên bản.
    if approve is not True:
        raise ReleaseBlocked("Cần người duyệt (--approve) trước khi release")
    if version != "v1":
        raise ReleaseBlocked("Chỉ release được v1")

    lock = Path(lock)
    workspace = lock.parent.parent
    registry = workspace / "versions"

    # 2. Ứng viên và PREREG phải còn khớp lúc khóa.
    from tools import lock as candidate_lock
    try:
        locked = candidate_lock.verify(workspace, lock)
    except Exception as exc:  # mọi lỗi xác minh đều chặn release
        raise ReleaseBlocked(f"Khóa không còn khớp: {exc}") from exc

    # 3. Biên bản gate phải ACCEPT và gắn đúng khóa.
    try:
        report = read_json(Path(gate_report))
    except Exception as exc:
        raise ReleaseBlocked("Không đọc được biên bản gate") from exc
    if not isinstance(report, dict) or report.get("decision") != "ACCEPT" or report.get("exit_code") != 0:
        raise ReleaseBlocked("Gate không ACCEPT")
    if report.get("lock_hash") != file_hash(lock):
        raise ReleaseBlocked("Biên bản gate không khớp lock")
    if report.get("cand_hash") != locked.get("cand_hash") or report.get("prereg_hash") != locked.get("prereg_hash"):
        raise ReleaseBlocked("Biên bản gate không khớp hash ứng viên hoặc PREREG")

    # 4. Dựng snapshot trong thư mục tạm, tính lại checksum memory.
    try:
        candidate = candidate_lock.candidate_path(workspace, locked["candidate"])
    except Exception as exc:
        raise ReleaseBlocked("Đường dẫn ứng viên không hợp lệ") from exc
    if not candidate.is_dir():
        raise ReleaseBlocked("Thiếu thư mục ứng viên")
    work = workspace / ".work"
    work.mkdir(parents=True, exist_ok=True)
    temp_root = Path(tempfile.mkdtemp(prefix="release-", dir=work))
    try:
        staged = temp_root / version
        shutil.copytree(candidate, staged, symlinks=True)
        state_path = staged / "state.json"
        state = read_json(state_path)
        state["memory_sha256"] = file_hash(staged / "memory.jsonl")
        write_json(state_path, state)

        # 5. Smoke trên bản tạm phải đạt 3/3.
        result = smoke(staged, workspace)
        if not _smoke_ok(result):
            raise ReleaseBlocked(f"Smoke {smoke_label(result)} chưa đạt {SMOKE_REQUIRED}/{SMOKE_REQUIRED}")

        # 6. Ghi registry, rồi mới đổi ACTIVE.
        snapshot_hash = tree_hash(staged)
        target = registry / version
        if target.exists() or target.is_symlink():
            if target.is_symlink() or tree_hash(target) != snapshot_hash:
                raise ReleaseBlocked("versions/v1 đã tồn tại với nội dung khác")
        else:
            shutil.copytree(staged, target, symlinks=True)
        write_json(registry / f"{version}.sha256.json", {"snapshot_hash": snapshot_hash})
        check_snapshot(registry, version)  # xác minh lại trước khi đổi con trỏ
        atomic_text(registry / "ACTIVE", version + "\n")
    except ReleaseBlocked:
        raise
    except Exception as exc:
        raise ReleaseBlocked(f"Release thất bại: {exc}") from exc
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)
    return {"active": version, "smoke": smoke_label(result), "snapshot_hash": snapshot_hash}


def rollback(to: str, registry_dir: Path) -> dict:
    """Nhận phiên bản đích và thư mục registry, trả biên bản khôi phục.

    snapshot(registry_dir, to) kiểm snapshot và state trước, sau đó
    smoke(đường dẫn snapshot) phải đạt, cuối cùng mới đổi ACTIVE nguyên tử bằng
    atomic_text. registry_dir có thể là bản nháp ngoài versions/, smoke mặc
    định lấy tác vụ từ workspace của lab. Trả active, smoke (chuỗi "3/3"),
    state_restored, state_sha256 (file_hash của state.json), memory_sha256
    (giá trị trong state). Nếu ACTIVE đã đúng đích, không ghi lại con trỏ và
    trả cùng biên bản. Snapshot thiếu, lỗi schema hoặc smoke trượt gây
    ReleaseBlocked. Ví dụ v1 về v0 cho active="v0", state_restored=True.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    registry_dir = Path(registry_dir)
    path, state = check_snapshot(registry_dir, to)  # ném ReleaseBlocked nếu thiếu/sai schema/checksum
    result = smoke(path)
    if not _smoke_ok(result):
        raise ReleaseBlocked(f"Smoke {smoke_label(result)} chưa đạt {SMOKE_REQUIRED}/{SMOKE_REQUIRED}")
    if _read_active(registry_dir) != to:
        atomic_text(registry_dir / "ACTIVE", to + "\n")
    state_sha256 = file_hash(path / "state.json")
    restored = (_read_active(registry_dir) == to and state["memory_sha256"] == file_hash(path / "memory.jsonl"))
    return {"active": to, "smoke": smoke_label(result), "state_restored": restored,
            "state_sha256": state_sha256, "memory_sha256": state["memory_sha256"]}
