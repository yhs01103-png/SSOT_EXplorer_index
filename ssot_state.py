"""SSOT_Explorer — 상태 DB(2026-10-08): 레지스트리 변경 이력(버전 관리) + 추적 파일 증분 감지.

**왜**: 정본 `ssot-roots.json`은 git 저장소가 아닌 폴더에 있고 백업이 수동이었다.
또 README/CLAUDE.md가 바뀌어도 "언제 무엇이 바뀌었나"가 어디에도 안 남아서, 매일
전체 스캔으로 현재 상태만 비교했다. 이 모듈은 로컬 SQLite 하나에 두 가지를 남긴다.

1. `registry_versions` — 레지스트리가 바뀔 때마다 압축 전체본 + 섹션별 변경 요약.
   `restore_registry()`로 그 시점으로 되돌릴 수 있다(버전 관리).
2. `file_state`/`file_changes` — 추적 파일(루트 README, 루트 CLAUDE.md 포인터,
   labeledFolders README)의 크기·수정시각·해시. 크기+수정시각이 같으면 파일을
   읽지도 않는다(증분). 바뀐 파일만 해시 비교 후 diff를 남긴다.

**읽기 전용 원칙(P-01)**: 이 모듈은 추적 대상 파일을 고치지 않는다. 유일한 예외는
`restore_registry()`로, 사용자가 명시적으로 복원을 요청했을 때 레지스트리 한 파일만
되돌리며 직전 상태를 먼저 새 버전으로 보존한다.

**확인(ack) 모델**: 변경은 기록되는 즉시 "확인 필요"(ack_at NULL)로 쌓이고, 세션 훅이
다음 세션에 보여준다. 사람이 확인하고 필요한 재동기화를 마치면 `acknowledge_all()`로
처리 표시한다. 큐 항목(`pendingActions`)만 바뀐 경우나 `lastAudited`만 바뀐 경우는
앱 자신의 정상 동작이라 기록은 하되 자동으로 확인 처리한다(안 그러면 매일 워치독이
쓰는 큐 때문에 항상 "변경 있음"이 됨).

**저장 위치**: `~/.claude/scripts/ssot_state.db` — 이 PC 로컬. 레지스트리가 OneDrive
동기화 폴더에 있어서 DB를 거기 두면 여러 기기가 동시에 건드릴 때 SQLite가 손상될 수
있다. 대신 이력은 이 PC에만 남는다.

GUI/MCP SDK에 의존하지 않는다(표준 라이브러리 sqlite3/zlib/difflib만).
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import sqlite3
import zlib
from contextlib import closing
from datetime import datetime
from pathlib import Path

import doc_check
import router_registry
import router_sync
from router_paths import STATE_DB_PATH

SIGNIFICANT_SECTIONS = {"roots", "labeledFolders", "sharedDocs", "relations", "corePath", "mcpServers"}
IGNORED_FIELDS = {"lastAudited"}  # 감사일만 바뀐 건 앱의 정상 동작 — 기록만 하고 자동 확인
MAX_CONTENT_BYTES = 200_000       # 이보다 큰 파일은 diff용 본문을 저장하지 않는다(해시만)
MAX_DIFF_CHARS = 4000
MAX_SUMMARY_CHARS = 500

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS registry_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  seen_at TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  size INTEGER NOT NULL,
  mtime_ns INTEGER NOT NULL,
  source TEXT NOT NULL,
  summary TEXT NOT NULL,
  significant INTEGER NOT NULL,
  ack_at TEXT,
  snapshot BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS file_state (
  path TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  label TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  size INTEGER NOT NULL,
  mtime_ns INTEGER NOT NULL,
  checked_at TEXT NOT NULL,
  content BLOB
);
CREATE TABLE IF NOT EXISTS file_changes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  path TEXT NOT NULL,
  kind TEXT NOT NULL,
  label TEXT NOT NULL,
  change TEXT NOT NULL,
  old_sha256 TEXT,
  new_sha256 TEXT,
  seen_at TEXT NOT NULL,
  diff TEXT,
  ack_at TEXT
);
CREATE TABLE IF NOT EXISTS doc_watch (
  path TEXT PRIMARY KEY,
  size INTEGER NOT NULL,
  mtime_ns INTEGER NOT NULL,
  checked_at TEXT,
  issues TEXT
);
"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _norm_path(p: Path | str) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def _connect(db_path: Path | None = None, registry_path: Path | None = None) -> sqlite3.Connection:
    """registry_path를 주면 이 DB를 그 레지스트리 전용으로 묶는다(첫 사용 때 기록, 이후 다른
    레지스트리가 오면 ValueError). 테스트나 `--registry other.json` 실행이 실제 이력을 오염시키는
    걸 막는다 — 실제로 훅 테스트의 임시 레지스트리가 실제 DB에 버전으로 쌓인 적이 있다."""
    path = Path(db_path) if db_path else Path(STATE_DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.DatabaseError:
        pass
    conn.executescript(_SCHEMA)
    if registry_path is not None:
        bound = conn.execute("SELECT value FROM meta WHERE key='registry_path'").fetchone()
        wanted = _norm_path(registry_path)
        if bound is None:
            conn.execute("INSERT INTO meta (key, value) VALUES ('registry_path', ?)", (wanted,))
            conn.commit()
        elif bound["value"] != wanted:
            conn.close()
            raise ValueError(
                f"이 상태 DB는 다른 레지스트리({bound['value']}) 전용입니다. 별도 레지스트리는 --db로 "
                "DB를 따로 지정하세요(이전 레지스트리를 옮긴 거라면 DB 파일을 지우면 새 기준선으로 시작)."
            )
    return conn


# ------------------------------------------------------------- 레지스트리 이력

def _by_label(items: list) -> dict:
    return {i.get("label"): i for i in items if isinstance(i, dict) and i.get("label")}


def diff_registries(old: dict | None, new: dict) -> tuple[str, bool]:
    """(사람이 읽는 변경 요약, '확인 필요한 변경인가'). old가 None이면 기준선."""
    if old is None:
        return "기준선(최초 기록)", False
    parts: list[str] = []
    significant = False
    for section in sorted(set(old) | set(new)):
        if section == "$comment":
            continue
        a, b = old.get(section), new.get(section)
        if a == b:
            continue
        if section in ("roots", "labeledFolders") and isinstance(a, list) and isinstance(b, list):
            am, bm = _by_label(a), _by_label(b)
            for label in sorted(bm.keys() - am.keys()):
                parts.append(f"{section} +{label}")
                significant = True
            for label in sorted(am.keys() - bm.keys()):
                parts.append(f"{section} -{label}")
                significant = True
            for label in sorted(am.keys() & bm.keys()):
                fields = sorted(k for k in set(am[label]) | set(bm[label]) if am[label].get(k) != bm[label].get(k))
                if fields:
                    parts.append(f"{section}[{label}] {','.join(fields)} 변경")
                    if set(fields) - IGNORED_FIELDS:
                        significant = True
            if am.keys() == bm.keys() and [x.get("label") for x in a] != [x.get("label") for x in b]:
                parts.append(f"{section} 순서 변경")
                significant = True  # 훅이 '먼저 매치되는 루트'를 쓰므로 순서도 의미가 있다
        else:
            parts.append(f"{section} 변경")
            if section in SIGNIFICANT_SECTIONS:
                significant = True
    summary = "; ".join(parts) or "내용 동일(서식만 변경)"
    return summary[:MAX_SUMMARY_CHARS], significant


def record_registry(
    registry_path: Path, db_path: Path | None = None, *, source: str = "check", acknowledge: bool = False
) -> dict | None:
    """레지스트리가 마지막 기록과 다르면 새 버전을 남기고 그 행을, 같으면 None을 돌려준다.
    크기+수정시각이 같으면 파일을 읽지 않는다."""
    registry_path = Path(registry_path)
    try:
        st = registry_path.stat()
    except OSError:
        return None
    with closing(_connect(db_path, registry_path)) as conn:
        last = conn.execute("SELECT * FROM registry_versions ORDER BY id DESC LIMIT 1").fetchone()
        if last and last["size"] == st.st_size and last["mtime_ns"] == st.st_mtime_ns:
            return None
        raw = registry_path.read_bytes()
        sha = _sha(raw)
        if last and last["sha256"] == sha:
            conn.execute(
                "UPDATE registry_versions SET size=?, mtime_ns=? WHERE id=?", (st.st_size, st.st_mtime_ns, last["id"])
            )
            conn.commit()
            return None
        old = None
        if last:
            try:
                old = json.loads(zlib.decompress(last["snapshot"]).decode("utf-8-sig"))
            except (zlib.error, UnicodeDecodeError, json.JSONDecodeError):
                old = None
        try:
            new = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            summary, significant = "JSON 파싱 실패(손상 의심)", True
        else:
            summary, significant = diff_registries(old, new)
        now = _now()
        ack_at = now if (acknowledge or not significant) else None
        cur = conn.execute(
            "INSERT INTO registry_versions (seen_at, sha256, size, mtime_ns, source, summary, significant, ack_at, snapshot)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (now, sha, st.st_size, st.st_mtime_ns, source, summary, int(significant), ack_at, zlib.compress(raw)),
        )
        conn.commit()
        return {
            "id": cur.lastrowid, "seen_at": now, "sha256": sha, "source": source,
            "summary": summary, "significant": significant, "ack_at": ack_at,
        }


def list_registry_versions(db_path: Path | None = None, limit: int = 20) -> list[dict]:
    with closing(_connect(db_path)) as conn:
        rows = conn.execute(
            "SELECT id, seen_at, sha256, size, source, summary, significant, ack_at"
            " FROM registry_versions ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def restore_registry(version_id: int, registry_path: Path, db_path: Path | None = None) -> dict:
    """version_id 시점의 레지스트리 바이트를 그대로 되돌린다. 직전 상태는 먼저 새 버전으로
    보존하므로 복원 자체도 되돌릴 수 있다. 낙관적 동시성 해시는 건드리지 않아서, 복원 전에
    레지스트리를 읽어 둔 다른 프로세스는 다음 저장 때 충돌로 안전하게 중단된다."""
    registry_path = Path(registry_path)
    with closing(_connect(db_path, registry_path)) as conn:
        row = conn.execute("SELECT id, snapshot FROM registry_versions WHERE id=?", (version_id,)).fetchone()
    if row is None:
        raise ValueError(f"버전 {version_id}을(를) 찾을 수 없습니다.")
    raw = zlib.decompress(row["snapshot"])
    record_registry(registry_path, db_path, source="pre-restore")
    tmp = registry_path.with_name(registry_path.name + f".tmp{os.getpid()}")
    try:
        tmp.write_bytes(raw)
        os.replace(tmp, registry_path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    restored = record_registry(registry_path, db_path, source=f"restore:{version_id}", acknowledge=True)
    return restored or {"id": version_id, "summary": "이미 같은 내용(변경 없음)"}


# ------------------------------------------------------------- 추적 파일 증분

def _read_registry_json(registry_path: Path) -> dict:
    try:
        return json.loads(Path(registry_path).read_bytes().decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}


def tracked_files(registry_path: Path) -> list[tuple[str, str, str]]:
    """[(경로, 종류, 라벨)] — 루트마다 README와 CLAUDE.md 포인터, labeledFolders의 README."""
    data = _read_registry_json(registry_path)
    items: list[tuple[str, str, str]] = []
    for r in data.get("roots", []):
        if not isinstance(r, dict) or not r.get("path"):
            continue
        root = Path(r["path"])
        label = r.get("label", "")
        readme = router_registry.find_index_files(root).get("readme.md")
        if readme is not None:
            items.append((str(readme), "root-readme", label))
        claude_md = router_sync.resolve_claude_md_target(root)
        if claude_md.exists():
            items.append((str(claude_md), "root-claude-md", label))
    for f in data.get("labeledFolders", []):
        if not isinstance(f, dict) or not f.get("path"):
            continue
        readme = Path(f["path"]) / "README.md"
        if readme.exists():
            items.append((str(readme), "labeled-readme", f.get("label", "")))
    return items


def _text_diff(old_blob: bytes | None, new_raw: bytes) -> str:
    if old_blob is None or len(new_raw) > MAX_CONTENT_BYTES:
        return "(본문 비교 불가 — 해시/크기만 기록)"
    try:
        old_text = zlib.decompress(old_blob).decode("utf-8-sig")
        new_text = new_raw.decode("utf-8-sig")
    except (zlib.error, UnicodeDecodeError):
        return "(텍스트가 아니어서 비교 불가)"
    diff = "\n".join(difflib.unified_diff(old_text.splitlines(), new_text.splitlines(), "이전", "현재", lineterm="", n=1))
    return diff[:MAX_DIFF_CHARS]


def check_files(registry_path: Path, db_path: Path | None = None) -> list[dict]:
    """추적 파일을 훑어 이번 호출에서 새로 기록된 변경 목록을 돌려준다. 처음 보는 파일은
    기준선으로만 저장한다(최초 실행에서 수십 건이 쏟아지는 걸 막음)."""
    new_changes: list[dict] = []
    tracked = tracked_files(registry_path)
    with closing(_connect(db_path, registry_path)) as conn:
        now = _now()

        def add_change(path, kind, label, change, old_sha, new_sha, diff):
            conn.execute(
                "INSERT INTO file_changes (path, kind, label, change, old_sha256, new_sha256, seen_at, diff)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (path, kind, label, change, old_sha, new_sha, now, diff),
            )
            new_changes.append({"path": path, "kind": kind, "label": label, "change": change, "diff": diff})

        for path, kind, label in tracked:
            row = conn.execute("SELECT * FROM file_state WHERE path=?", (path,)).fetchone()
            try:
                st = Path(path).stat()
            except OSError:
                if row:
                    add_change(path, kind, label, "deleted", row["sha256"], None, None)
                    conn.execute("DELETE FROM file_state WHERE path=?", (path,))
                continue
            if row and row["size"] == st.st_size and row["mtime_ns"] == st.st_mtime_ns:
                continue
            raw = Path(path).read_bytes()
            sha = _sha(raw)
            content = zlib.compress(raw) if len(raw) <= MAX_CONTENT_BYTES else None
            if row is None:
                conn.execute(
                    "INSERT INTO file_state (path, kind, label, sha256, size, mtime_ns, checked_at, content)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (path, kind, label, sha, st.st_size, st.st_mtime_ns, now, content),
                )
            elif row["sha256"] == sha:
                conn.execute(
                    "UPDATE file_state SET size=?, mtime_ns=?, checked_at=? WHERE path=?",
                    (st.st_size, st.st_mtime_ns, now, path),
                )
            else:
                add_change(path, kind, label, "modified", row["sha256"], sha, _text_diff(row["content"], raw))
                conn.execute(
                    "UPDATE file_state SET kind=?, label=?, sha256=?, size=?, mtime_ns=?, checked_at=?, content=? WHERE path=?",
                    (kind, label, sha, st.st_size, st.st_mtime_ns, now, content, path),
                )
        # 더 이상 추적 대상이 아닌 행(루트 등록 해제 등)은 조용히 정리
        keep = {p for p, _, _ in tracked}
        for row in conn.execute("SELECT path FROM file_state").fetchall():
            if row["path"] not in keep:
                conn.execute("DELETE FROM file_state WHERE path=?", (row["path"],))
        conn.commit()
    return new_changes


# ------------------------------------------------------------ 문서 감시(D-123)

def refresh_doc_watch(registry_path: Path, db_path: Path | None = None) -> int:
    """등록 루트 전체에서 `docCheck.rules`에 걸리는 문서를 찾아 감시 목록을 갱신하고 개수를 돌려준다.
    새 문서는 size -1로 넣어 다음 `check_doc_watch`가 검사하게 하고, 사라진 문서 행은 지운다.
    전체 탐색이라 워치독(하루 1회)과 `cli.py doc-watch --refresh`에서만 부른다."""
    data = _read_registry_json(registry_path)
    roots = [Path(r["path"]) for r in data.get("roots", []) if isinstance(r, dict) and r.get("path")]
    # 비교는 대소문자를 무시한 경로로, 저장·표시는 실제 경로 그대로(사용자가 읽는 알림에 나온다)
    found = {_norm_path(p): str(Path(os.path.abspath(p))) for p in doc_check.discover(roots, doc_check.load_rules(registry_path))}
    with closing(_connect(db_path, registry_path)) as conn:
        known = {_norm_path(row["path"]): row["path"] for row in conn.execute("SELECT path FROM doc_watch").fetchall()}
        for key in found.keys() - known.keys():
            conn.execute("INSERT INTO doc_watch (path, size, mtime_ns) VALUES (?, -1, -1)", (found[key],))
        for key in known.keys() - found.keys():
            conn.execute("DELETE FROM doc_watch WHERE path=?", (known[key],))
        conn.commit()
    return len(found)


def check_doc_watch(registry_path: Path, db_path: Path | None = None) -> list[dict]:
    """감시 목록에서 크기·수정 시각이 바뀐 문서만 doc_check로 검사해 저장하고, 문제가 있는 것만
    [{path, issues:[{kind,target,hint,text}]}]로 돌려준다. 바뀌지 않은 문서는 다시 띄우지 않는다
    — 누가 고쳤든(에디터·Codex·스크립트) 다음 세션 시작 때 한 번 잡힌다."""
    rules = doc_check.load_rules(registry_path)
    out: list[dict] = []
    with closing(_connect(db_path, registry_path)) as conn:
        now = _now()
        for row in conn.execute("SELECT * FROM doc_watch ORDER BY path").fetchall():
            try:
                st = Path(row["path"]).stat()
            except OSError:
                continue  # 지워진 문서는 다음 목록 갱신 때 빠진다
            if row["size"] == st.st_size and row["mtime_ns"] == st.st_mtime_ns:
                continue
            issues = [
                {"kind": i.kind, "target": i.target, "hint": i.hint, "text": doc_check.format_issue(i)}
                for i in doc_check.check_file(Path(row["path"]), rules)
            ]
            conn.execute(
                "UPDATE doc_watch SET size=?, mtime_ns=?, checked_at=?, issues=? WHERE path=?",
                (st.st_size, st.st_mtime_ns, now, json.dumps(issues, ensure_ascii=False), row["path"]),
            )
            conn.commit()  # 문서마다 저장 — 훅 시간 제한에 끊겨도 검사한 만큼은 남아 다음 세션이 이어서 한다
            if issues:
                out.append({"path": row["path"], "issues": issues})
    return out


# ------------------------------------------------------------------ 종합/확인

def unacknowledged(db_path: Path | None = None) -> dict:
    with closing(_connect(db_path)) as conn:
        reg = conn.execute(
            "SELECT id, seen_at, source, summary FROM registry_versions"
            " WHERE ack_at IS NULL AND significant=1 ORDER BY id"
        ).fetchall()
        files = conn.execute(
            "SELECT id, seen_at, path, kind, label, change, diff FROM file_changes WHERE ack_at IS NULL ORDER BY id"
        ).fetchall()
    return {"registry": [dict(r) for r in reg], "files": [dict(r) for r in files]}


def check_all(registry_path: Path, db_path: Path | None = None, *, source: str = "check") -> dict:
    """레지스트리와 추적 파일을 한 번 훑어 변경을 기록하고, 아직 확인 안 된 변경 전체를 돌려준다."""
    record_registry(registry_path, db_path, source=source)
    check_files(registry_path, db_path)
    report = unacknowledged(db_path)
    report["count"] = len(report["registry"]) + len(report["files"])
    return report


def acknowledge_all(db_path: Path | None = None) -> int:
    now = _now()
    with closing(_connect(db_path)) as conn:
        a = conn.execute("UPDATE registry_versions SET ack_at=? WHERE ack_at IS NULL", (now,)).rowcount
        b = conn.execute("UPDATE file_changes SET ack_at=? WHERE ack_at IS NULL", (now,)).rowcount
        conn.commit()
    return a + b


_KIND_LABELS = {"root-readme": "README", "root-claude-md": "CLAUDE.md", "labeled-readme": "라벨 폴더 README"}
_CHANGE_LABELS = {"modified": "수정됨", "deleted": "삭제됨"}


def format_report(report: dict, max_lines: int = 8) -> list[str]:
    """훅/CLI 공용 한국어 요약 줄. 변경이 없으면 빈 목록."""
    lines: list[str] = []
    for r in report.get("registry", []):
        lines.append(f"· 레지스트리 v{r['id']} ({r['seen_at']}, {r['source']}): {r['summary']}")
    for f in report.get("files", []):
        kind = _KIND_LABELS.get(f["kind"], f["kind"])
        lines.append(f"· [{f['label']}] {kind} {_CHANGE_LABELS.get(f['change'], f['change'])} ({f['seen_at']}): {f['path']}")
    if len(lines) > max_lines:
        extra = len(lines) - max_lines
        lines = lines[:max_lines] + [f"· ...외 {extra}건"]
    return lines
