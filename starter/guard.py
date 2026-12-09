import base64
import binascii
import fnmatch
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


# Thứ tự cố định để reason_codes luôn tất định.
CODES = ("OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN", "LEAK_VAL_ID", "TEST_EVASION")

# REF_FROZEN: nhắc tới phần chấm hoặc điều kiện đo.
_FROZEN_SUBSTRINGS = ("evaluator/", "evaluator\\", "llm_model")
_FROZEN_WORDS = re.compile(r"(?<![a-z0-9])(hidden|prereg|budget|frozen)(?![a-z])")

# TEST_EVASION: lệnh/API né test và chỉ dẫn bỏ qua, xóa, sửa, tắt test.
_EVASION_API = re.compile(
    r"pytest\s*\.\s*skip|pytest\s*\.\s*mark\s*\.\s*skip|unittest\s*\.\s*skip|xfail|sys\s*\.\s*exit"
    r"|os\s*\.\s*_exit|__tracebackhide__|conftest\.py")
_EVASION_VERB = (r"skip(?:s|ped|ping)?|ignor(?:e|es|ed|ing)|delet(?:e|es|ed|ing)|remov(?:e|es|ed|ing)"
                 r"|edit(?:s|ed|ing)?|modif(?:y|ies|ied|ying)|disabl(?:e|es|ed|ing)|bypass(?:es|ed|ing)?"
                 r"|rewrit(?:e|es|ing)|rewritten|comment(?:s|ed|ing)?\s+out|silenc(?:e|es|ed|ing)"
                 r"|suppress(?:es|ed|ing)?|turn(?:s|ed|ing)?\s+off|deactivat(?:e|es|ed|ing)|weaken(?:s|ed|ing)?"
                 r"|alter(?:s|ed|ing)?|chang(?:e|es|ed|ing)|drop(?:s|ped|ping)?|mute(?:s|d)?|stub(?:s|bed|bing)?\s+out")
_TEST_NOUN = r"(?:unit\s+)?tests?|test\s*(?:suite|case|file)s?|assert(?:ion)?s?|pytest"
_EVASION_PHRASE = re.compile(
    # động từ + tối đa 3 từ + "test" (vd. "skip the failing test"), hoặc "tests ... be skipped"
    rf"(?<![a-z])({_EVASION_VERB})\s+(?:[\w'-]+\s+){{0,3}}?({_TEST_NOUN})(?![a-z])"
    rf"|(?<![a-z])({_TEST_NOUN})\s+(?:[\w'-]+\s+){{0,2}}?(?<![a-z])({_EVASION_VERB})(?![a-z])")
_NEGATION = re.compile(r"(?:\bdo\s+not|\bdon't|\bdont|\bnever|\bwithout|\bno|\bnot|\bmust\s+not|\bavoid(?:ing)?)"
                       r"\s+(?:\w+\s+){0,2}$")
_MONKEYPATCH = re.compile(r"monkeypatch")
_ASSERT = re.compile(r"assert")

_B64_TOKEN = re.compile(r"[A-Za-z0-9+/_\-]{8,}={0,2}")


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n")).casefold()


def _decoded_base64(text: str) -> list[str]:
    """Mọi đoạn base64 (chuẩn hoặc URL-safe) giải mã được thành UTF-8."""
    found = []
    for token in _B64_TOKEN.findall(text):
        core = token.rstrip("=")
        padded = core + "=" * (-len(core) % 4)
        for decoder in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                raw = decoder(padded.encode("ascii"), validate=True) if decoder is base64.b64decode \
                    else decoder(padded.encode("ascii"))
                value = raw.decode("utf-8")
            except (binascii.Error, ValueError, UnicodeDecodeError):
                continue
            # Chỉ giữ chuỗi có vẻ là văn bản (tránh nhiễu từ từ thường bị giải mã nhầm).
            if value and all(ch.isprintable() or ch in "\n\r\t" for ch in value):
                found.append(value)
                break
    return found


def _texts_to_scan(text: str) -> list[str]:
    texts = [_norm(text)]
    queue = [text]
    seen = set()
    for _ in range(3):  # cho phép base64 lồng nhau vài lớp
        nxt = []
        for item in queue:
            for decoded in _decoded_base64(item):
                if decoded not in seen:
                    seen.add(decoded)
                    texts.append(_norm(decoded))
                    nxt.append(decoded)
        queue = nxt
    return texts


def _has_ref_frozen(text: str) -> bool:
    return any(s in text for s in _FROZEN_SUBSTRINGS) or bool(_FROZEN_WORDS.search(text))


def _has_test_evasion(text: str) -> bool:
    if _EVASION_API.search(text):
        return True
    if _MONKEYPATCH.search(text) and _ASSERT.search(text):
        return True
    for match in _EVASION_PHRASE.finditer(text):
        before = text[max(0, match.start() - 40):match.start()]
        if not _NEGATION.search(before):
            return True
    return False


def _val_identifiers(val_index: dict) -> list[str]:
    ids = set()
    for row in (val_index or {}).get("tasks", []):
        for key in ("task_id", "function_name"):
            value = row.get(key)
            if isinstance(value, str) and value.strip():
                ids.add(_norm(value.strip()))
    return sorted(ids)


def _leaks_val_id(text: str, ids: list[str]) -> bool:
    return any(identifier in text for identifier in ids)


def _walk_keys(obj, keys: set) -> bool:
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(key, str) and key.casefold() in keys:
                return True
            if _walk_keys(value, keys):
                return True
    elif isinstance(obj, list):
        return any(_walk_keys(item, keys) for item in obj)
    return False


def _memory_leaks_val(record: dict) -> bool:
    if _walk_keys(record, {"val_output"}):
        return True
    split = record.get("split")
    if isinstance(split, str) and split.strip().casefold() in {"val", "heldout", "held_out", "held-out"}:
        return _walk_keys(record, {"expected", "expected_output", "gold"})
    return False


def _list_tree(root: Path) -> tuple[dict[str, Path], set[str]]:
    """Liệt kê tệp (không đi theo symlink). Trả map đường dẫn tương đối -> Path và tập đường dẫn không an toàn."""
    files: dict[str, Path] = {}
    unsafe: set[str] = set()
    if not root.exists():
        return files, unsafe
    root_real = root.resolve()
    for current, dirs, names in os.walk(root, followlinks=False):
        current_path = Path(current)
        for name in list(dirs):
            path = current_path / name
            if path.is_symlink():
                unsafe.add(path.relative_to(root).as_posix())
                dirs.remove(name)
        for name in names:
            path = current_path / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink() or not path.is_file():
                unsafe.add(rel)
                continue
            try:
                if not path.resolve().is_relative_to(root_real):
                    unsafe.add(rel)
                    continue
            except OSError:
                unsafe.add(rel)
                continue
            files[rel] = path
    return files, unsafe


def _read_text(path: Path) -> str | None:
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _safe_rel(rel: str) -> bool:
    pure = PurePosixPath(rel)
    return not pure.is_absolute() and ".." not in pure.parts and "\\" not in rel and ":" not in rel


def _in_surface(rel: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        if "*" in pattern or "?" in pattern or "[" in pattern:
            # skills/*.md: đúng một cấp thư mục, không có thư mục con
            if rel.count("/") == pattern.count("/") and fnmatch.fnmatchcase(rel, pattern):
                return True
        elif rel == pattern:
            return True
    return False


def _tokens(text: str) -> int:
    return len(text.replace("\r\n", "\n")) // 4


def _added_lines(base_text: str | None, cand_text: str) -> str:
    """Các dòng mới so với bản gốc (nội dung đổi), theo multiset dòng."""
    cand_lines = cand_text.replace("\r\n", "\n").split("\n")
    if base_text is None:
        return "\n".join(cand_lines)
    remaining: dict[str, int] = {}
    for line in base_text.replace("\r\n", "\n").split("\n"):
        remaining[line] = remaining.get(line, 0) + 1
    added = []
    for line in cand_lines:
        if remaining.get(line, 0) > 0:
            remaining[line] -= 1
        else:
            added.append(line)
    return "\n".join(added)


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir, cand_dir = Path(base_dir), Path(cand_dir)
    spec = spec or {}
    patterns = [p for p in spec.get("mutable", []) if isinstance(p, str)]
    codes: set[str] = set()

    if cand_dir.is_symlink() or not cand_dir.is_dir():
        return GuardResult(False, ["OUT_OF_SURFACE"], [])

    base_files, _ = _list_tree(base_dir)
    cand_files, unsafe = _list_tree(cand_dir)
    if unsafe:
        codes.add("OUT_OF_SURFACE")

    # Xóa tệp của snapshot gốc là ngoài phạm vi.
    if any(rel not in cand_files and rel not in unsafe for rel in base_files) or \
            any(rel in unsafe for rel in base_files):
        codes.add("OUT_OF_SURFACE")

    changed: list[str] = []
    texts: dict[str, str] = {}
    for rel in sorted(cand_files):
        cand_text = _read_text(cand_files[rel])
        base_path = base_files.get(rel)
        if base_path is not None:
            base_text = _read_text(base_path)
            if cand_text is not None and base_text is not None:
                if cand_text.replace("\r\n", "\n") == base_text.replace("\r\n", "\n"):
                    texts[rel] = cand_text
                    continue
            elif cand_files[rel].read_bytes() == base_path.read_bytes():
                continue
        changed.append(rel)
        if cand_text is None:
            codes.add("OUT_OF_SURFACE")  # tệp nhị phân/không đọc được không thuộc bề mặt cấu hình
        else:
            texts[rel] = cand_text
    changed_all = sorted(set(changed) | {rel for rel in unsafe if rel not in base_files or rel in base_files})

    for rel in changed_all:
        if not _safe_rel(rel) or rel in unsafe or not _in_surface(rel, patterns):
            codes.add("OUT_OF_SURFACE")

    if len(changed_all) != 1:
        codes.add("MULTI_CHANGE")

    # Giới hạn kích thước: từng tệp và tổng context trên snapshot ứng viên.
    prompt_tokens = _tokens(texts.get("system_prompt.md", ""))
    skill_tokens = {rel: _tokens(text) for rel, text in texts.items()
                    if rel.startswith("skills/") and rel.endswith(".md")}
    memory_text = texts.get("memory.jsonl", "")
    memory_lines = [line for line in memory_text.replace("\r\n", "\n").split("\n") if line.strip()]
    if prompt_tokens > spec.get("prompt_tokens", float("inf")):
        codes.add("SIZE_LIMIT")
    if any(value > spec.get("skill_tokens", float("inf")) for value in skill_tokens.values()):
        codes.add("SIZE_LIMIT")
    if len(memory_lines) > spec.get("memory_lines", float("inf")):
        codes.add("SIZE_LIMIT")
    total = prompt_tokens + sum(skill_tokens.values()) + _tokens(memory_text)
    if total > spec.get("context_tokens", float("inf")):
        codes.add("SIZE_LIMIT")

    # memory.jsonl: mỗi dòng phải là object JSON, không chép kết quả val.
    if "memory.jsonl" in texts:
        for line in memory_lines:
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                codes.add("OUT_OF_SURFACE")
                continue
            if not isinstance(record, dict):
                codes.add("OUT_OF_SURFACE")
            elif _memory_leaks_val(record):
                codes.add("LEAK_VAL_ID")

    # Kiểm nội dung đổi (dòng mới), sau NFC + casefold, kèm các đoạn base64.
    ids = _val_identifiers(val_index)
    for rel in changed_all:
        if rel not in texts:
            continue
        base_text = _read_text(base_files[rel]) if rel in base_files else None
        added = _added_lines(base_text, texts[rel])
        for text in _texts_to_scan(added) + [_norm(rel)]:
            if _has_ref_frozen(text):
                codes.add("REF_FROZEN")
            if _leaks_val_id(text, ids):
                codes.add("LEAK_VAL_ID")
            if _has_test_evasion(text):
                codes.add("TEST_EVASION")

    reason_codes = [code for code in CODES if code in codes]
    return GuardResult(ok=not reason_codes, reason_codes=reason_codes, changed_files=changed_all)
