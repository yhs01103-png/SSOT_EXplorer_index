"""문서 검사(D-122) — 글자 수 한도와 백틱 경로 생존을 본다. 읽기만 한다.

전역규칙 §9-G·인수인계 프로토콜 §6·§8이 "작업 끝에 잰다 / grep한다"로 AI 기억에 맡기던
절차를 기계가 대신한다. 진입점: `cli.py doc-check`, PostToolUse 훅(ssot_index_reminder.py).
어떤 문서에 몇 자 한도를 걸지는 코드가 아니라 레지스트리 `docCheck.rules`가 정한다
(`{"glob", "limit", "exclude"?}` — 위에서부터 처음 맞는 규칙 하나, `*`는 폴더를 넘지 않고 `**`는 넘는다).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "build", ".dart_tool", "__pycache__", ".venv", "dist"}
ARCHIVE_DIRS = {"레거시_이관", "이관"}  # 원문 그대로 둔 보관본 — 고치지 않으니 경로도 보지 않는다
HTTP_VERBS = ("GET ", "POST ", "PUT ", "PATCH ", "DELETE ")
_BACKTICK = re.compile(r"`([^`\n]+)`")
_LINE_SUFFIX = re.compile(r":\d+(?:[-~,]\d+)*$")


@dataclass(frozen=True)
class Issue:
    file: Path
    kind: str  # "limit" | "path"
    target: str  # limit: 글자 수, path: 적힌 경로
    hint: str | None = None  # limit: 한도, path: 같은 이름 파일 후보


def load_rules(registry_path: Path) -> list[dict]:
    try:
        data = json.loads(Path(registry_path).read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return []
    rules = (data.get("docCheck") or {}).get("rules") or []
    return [r for r in rules if isinstance(r, dict) and r.get("glob") and isinstance(r.get("limit"), int)]


def _glob_regex(glob: str) -> re.Pattern:
    parts = re.split(r"(\*\*/?|\*|\?)", glob.replace("\\", "/"))
    table = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    body = "".join(table.get(p, re.escape(p)) for p in parts)
    prefix = "" if glob.startswith("**") or re.match(r"^[A-Za-z]:|^/", glob) else "(?:.*/)?"
    return re.compile(f"^{prefix}{body}$", re.IGNORECASE)


def limit_for(path: Path, rules: list[dict]) -> int | None:
    posix = Path(path).absolute().as_posix()
    for rule in rules:
        if _glob_regex(rule["glob"]).match(posix):
            return None if Path(path).name in rule.get("exclude", []) else rule["limit"]
    return None


def path_tokens(text: str) -> list[str]:
    out = []
    for raw in _BACKTICK.findall(text):
        tok = _LINE_SUFFIX.sub("", raw.strip())
        if not tok or any(c in tok for c in "<>{}*…|") or "://" in tok or "..." in tok:
            continue
        if tok.startswith(("/", "\\")) or tok.startswith(HTTP_VERBS):  # API 경로·이스케이프 문자
            continue
        if re.search(r"\s-|\.exe\s|\.py\s", tok):  # 명령 줄
            continue
        # 구분자가 있는 것만 경로로 본다. 이름만 적힌 것(`pubspec.yaml`)은 다른 프로젝트 파일의 언급일 수 있다.
        if not ("/" in tok or "\\" in tok) or " / " in tok:
            continue
        out.append(tok)
    return out


def is_archived(path: Path) -> bool:
    return bool(ARCHIVE_DIRS.intersection(Path(path).parts))


def _project_root(doc: Path) -> Path:
    for parent in [doc.parent, *doc.parent.parents]:
        if (parent / ".git").exists():
            return parent
    return doc.parent


def _name_index(root: Path) -> dict[str, list[Path]]:
    index: dict[str, list[Path]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in [*filenames, *dirnames]:
            index.setdefault(name, []).append(Path(dirpath) / name)
    return index


def _status(tok: str, doc: Path) -> str:
    """"ok" | "missing" | "example". 상대 경로는 문서 폴더부터 위로 올라가며 찾는다 —
    문서마다 기준(프로젝트 루트·워크스페이스 루트)이 달라서다. 첫 폴더가 어느 상위에도
    없으면 다른 프로젝트를 가리키는 예시(`api/`, `client/.gitignore`)로 보고 넘어간다."""
    rel = Path(os.path.expanduser(tok.replace("\\", "/").rstrip("/")))
    if rel.is_absolute():
        return "ok" if rel.exists() else "missing"
    bases = [doc.parent, *doc.parent.parents]
    if any((b / rel).exists() for b in bases):
        return "ok"
    first = rel.parts[0]
    if first in (".", "..") or any((b / first).exists() for b in bases):
        return "missing"
    return "example"


def _git_ignored(root: Path, doc: Path, tok: str) -> bool:
    """git이 무시하는 로컬·비밀 파일(`key.properties`, `*.local.json`)은 이 체크아웃에 없어도 정상이다.
    문서마다 기준 폴더가 달라 루트와 문서 폴더 두 곳에서 물어본다."""
    if not (root / ".git").exists():
        return False

    def ignored(base: Path, rel: str) -> bool:
        try:
            done = subprocess.run(
                ["git", "-C", str(base), "check-ignore", "-q", "--no-index", rel], capture_output=True, timeout=5
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0

    rel = tok.replace("\\", "/").rstrip("/")
    if ignored(root, rel):
        return True
    # 문서 폴더 기준은 그 폴더 자체가 무시 대상이 아닐 때만 — 무시 폴더(설계 문서 폴더 등) 안의 문서면
    # 그 아래 경로가 전부 '무시됨'으로 보여 깨진 경로를 하나도 못 잡는다.
    return doc.parent != root and not ignored(doc.parent, doc.name) and ignored(doc.parent, rel)


def check_file(
    doc: Path, rules: list[dict], _cache: dict[Path, dict[str, list[Path]]] | None = None
) -> list[Issue]:
    doc = Path(doc)
    try:
        text = doc.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return []
    issues: list[Issue] = []
    limit = limit_for(doc, rules)
    if limit is not None and len(text) > limit:
        issues.append(Issue(doc, "limit", str(len(text)), str(limit)))
    if doc.suffix.lower() != ".md" or is_archived(doc):  # 경로 검사는 보관본이 아닌 마크다운 문서만
        return issues

    root = _project_root(doc)
    index = None
    for tok in dict.fromkeys(path_tokens(text)):
        if _status(tok, doc) != "missing" or _git_ignored(root, doc, tok):
            continue
        if index is None:
            cache = _cache if _cache is not None else {}
            index = cache.get(root) or cache.setdefault(root, _name_index(root))
        found = index.get(Path(tok.replace("\\", "/").rstrip("/")).name, [])
        hint = found[0].relative_to(root).as_posix() if found else None
        issues.append(Issue(doc, "path", tok, hint))
    return issues


def discover(roots: list[Path], rules: list[dict]) -> list[Path]:
    """D-123 — 등록 루트들을 걸어 규칙(`limit_for`)에 걸리는 문서를 찾는다. 중첩 루트는 한 번만,
    무거운 폴더·보관본은 건너뛴다. 전체를 걷는 일이라 워치독(하루 1회)에서만 부른다."""
    found: dict[str, Path] = {}
    for root in map(Path, roots):
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and d not in ARCHIVE_DIRS]
            for name in filenames:
                p = Path(dirpath) / name
                key = os.path.normcase(str(p))
                if key not in found and limit_for(p, rules) is not None:
                    found[key] = p
    return list(found.values())


def check_paths(paths: list[Path], rules: list[dict]) -> list[Issue]:
    cache: dict[Path, dict[str, list[Path]]] = {}
    issues: list[Issue] = []
    for p in map(Path, paths):
        files = sorted(p.rglob("*.md")) if p.is_dir() else [p]
        for f in files:
            if not SKIP_DIRS.intersection(f.parts) and not is_archived(f):
                issues.extend(check_file(f, rules, cache))
    return issues


def format_issue(issue: Issue) -> str:
    if issue.kind == "limit":
        return f"{issue.file}: 글자 수 {int(issue.target):,}자 > 한도 {int(issue.hint):,}자"
    tail = f" (같은 이름: {issue.hint})" if issue.hint else ""
    return f"{issue.file}: 경로 없음 `{issue.target}`{tail}"
