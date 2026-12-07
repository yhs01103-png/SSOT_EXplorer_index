import json

import doc_check


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_limits_come_from_registry_rules_first_match_wins(tmp_path):
    claude = (tmp_path / ".claude").as_posix()
    rules = [
        {"glob": f"{claude}/*.md", "limit": 10, "exclude": ["마스터.md"]},
        {"glob": "**/인수인계/*.md", "limit": 20},
        {"glob": "**/server/CLAUDE.md", "limit": 5},
    ]
    over = _write(tmp_path / ".claude" / "정책.md", "가" * 11)
    master = _write(tmp_path / ".claude" / "마스터.md", "가" * 11)
    nested = _write(tmp_path / ".claude" / "sub" / "x.md", "가" * 11)  # *는 폴더를 넘지 않는다
    handover = _write(tmp_path / "a" / "b" / "인수인계" / "인수인계.md", "가" * 20)
    server = _write(tmp_path / "p" / "server" / "CLAUDE.md", "가" * 6)
    plain = _write(tmp_path / "설계도" / "결정이력.md", "가" * 999)

    assert doc_check.limit_for(over, rules) == 10 and doc_check.limit_for(handover, rules) == 20
    assert [doc_check.limit_for(p, rules) for p in (master, nested, plain)] == [None, None, None]
    assert [i.kind for i in doc_check.check_file(over, rules)] == ["limit"]
    assert [i.kind for i in doc_check.check_file(server, rules)] == ["limit"]
    assert doc_check.check_file(handover, rules) == [] and doc_check.check_file(plain, rules) == []


def test_load_rules_reads_doc_check_key_and_tolerates_missing(tmp_path):
    reg = tmp_path / "ssot-roots.json"
    reg.write_text(json.dumps({"roots": [], "docCheck": {"rules": [{"glob": "**/x.md", "limit": 1}]}}), encoding="utf-8")
    assert doc_check.load_rules(reg) == [{"glob": "**/x.md", "limit": 1}]
    assert doc_check.load_rules(tmp_path / "없음.json") == []


def test_path_tokens_skip_placeholders_urls_routes_and_strip_line_numbers():
    text = (
        "`server/app/config.py:47` `<프로젝트>\\설계도\\` `{문서명}_부록.md` `https://x.io/a.md` "
        "`/rvs/simulate/check` `POST /rvs/x` `P-01` `구현_프롬프트_완료_<NN-MM>.md` `에셋_목록.md` "
        "`설계도\\인수인계\\` `git status` `venv\\Scripts\\python.exe server\\server.py` `scripts/a.ps1 -Pack` "
        "`.../chain/extend` `결정이력...txt` `\\\\n` `\\C`"
    )
    # 이름만 적힌 것(`에셋_목록.md`)은 다른 프로젝트 파일의 언급일 수 있어 보지 않는다
    assert doc_check.path_tokens(text) == ["server/app/config.py", "설계도\\인수인계\\"]


def test_paths_resolve_against_any_ancestor_and_hint_moved_files(tmp_path):
    (tmp_path / ".git").mkdir()
    _write(tmp_path / "server" / "app" / "config.py", "")
    _write(tmp_path / "docs" / "deep" / "에셋_목록.md", "")
    doc = _write(
        tmp_path / "docs" / "a" / "인수인계.md",
        "`server/app/config.py:3` `deep/에셋_목록.md` `docs/deep/` `docs/없는파일.md` `server/old/에셋_목록.md`",
    )
    issues = doc_check.check_file(doc, [])
    assert [(i.kind, i.target) for i in issues] == [("path", "docs/없는파일.md"), ("path", "server/old/에셋_목록.md")]
    assert issues[0].hint is None
    assert issues[1].hint == "docs/deep/에셋_목록.md"  # 옮겨진 곳 후보


def test_example_paths_whose_first_folder_exists_nowhere_are_ignored(tmp_path):
    (tmp_path / ".git").mkdir()
    doc = _write(tmp_path / "정책.md", "`api/` `client/.gitignore` `hooks/x.py` `최근 대조: YYYY-MM-DD / commit X`")
    assert doc_check.check_file(doc, []) == []


def test_git_ignored_local_files_may_be_absent(tmp_path):
    import subprocess

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("key.properties\n", encoding="utf-8")
    (tmp_path / "android").mkdir()
    doc = _write(tmp_path / "a.md", "`android/key.properties` `android/없음.gradle`")
    assert [i.target for i in doc_check.check_file(doc, [])] == ["android/없음.gradle"]
    # 하위 폴더 문서는 그 폴더 기준 경로로 적는다(client/CLAUDE.md의 `env/x.local.json`)
    (tmp_path / ".gitignore").write_text("key.properties\nclient/env/*.local.json\n", encoding="utf-8")
    (tmp_path / "client" / "env").mkdir(parents=True)
    sub = _write(tmp_path / "client" / "CLAUDE.md", "`env/common.local.json`")
    assert doc_check.check_file(sub, []) == []


def test_check_paths_walks_md_files_and_skips_archive_folders(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / "sub").mkdir()
    _write(tmp_path / "a.md", "`sub/없음.md`")
    _write(tmp_path / "b.txt", "`sub/없음.md`")  # .md만 본다
    _write(tmp_path / "레거시_이관" / "옛.md", "`sub/없음.md`")  # 보관본은 고치지 않으니 보지 않는다
    issues = doc_check.check_paths([tmp_path], [])
    assert len(issues) == 1
    line = doc_check.format_issue(issues[0])
    assert "a.md" in line and "sub/없음.md" in line
    assert doc_check.is_archived(tmp_path / "레거시_이관" / "옛.md")


def test_discover_finds_rule_matched_docs_once_across_nested_roots(tmp_path):
    rules = [{"glob": "**/인수인계/*.md", "limit": 100}]
    a = _write(tmp_path / "p1" / "설계도" / "인수인계" / "인수인계.md", "x")
    b = _write(tmp_path / "p1" / "sub" / "인수인계" / "구현_프롬프트.md", "x")
    _write(tmp_path / "p1" / "설계도" / "결정이력.md", "x")  # 규칙 밖
    _write(tmp_path / "p1" / "node_modules" / "인수인계" / "x.md", "x")  # 무거운 폴더
    _write(tmp_path / "p1" / "레거시_이관" / "인수인계" / "옛.md", "x")  # 보관본
    found = doc_check.discover([tmp_path / "p1", tmp_path / "p1" / "sub", tmp_path / "없는루트"], rules)
    assert sorted(found) == sorted([a, b])


def test_doc_inside_ignored_folder_still_reports_missing_paths(tmp_path):
    """문서 자체가 git 무시 폴더(설계 문서 폴더 등)에 있으면, 문서 폴더 기준 경로가 전부 '무시됨'으로
    보여 깨진 경로를 하나도 못 잡던 결함(2026-12-07 doc-watch 실측에서 발견)."""
    import subprocess

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("설계도/\n", encoding="utf-8")
    (tmp_path / "scripts").mkdir()
    doc = _write(tmp_path / "설계도" / "인수인계" / "a.md", "`scripts/없는파일.py`")
    assert [i.target for i in doc_check.check_file(doc, [])] == ["scripts/없는파일.py"]
