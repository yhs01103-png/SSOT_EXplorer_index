"""ssot_state.py 테스트 — 레지스트리 변경 이력(버전 관리)과 추적 파일 증분 감지.
GUI/mcp 의존 없음, tmp_path로 레지스트리와 DB를 전부 격리한다."""
from __future__ import annotations

import json
import os

import pytest

import cli
import ssot_state as st


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "README.md").write_text("<!-- SSOT-LABEL: a -->\n\n본문\n", encoding="utf-8")
    labeled = tmp_path / "lab"
    labeled.mkdir()
    (labeled / "README.md").write_text("<!-- SSOT-LABEL: lab -->\n", encoding="utf-8")
    reg = tmp_path / "ssot-roots.json"
    db = tmp_path / "state.db"

    def write_registry(data):
        reg.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        # 같은 크기+같은 mtime이면 증분 검사가 건너뛰므로, 테스트에서는 mtime을 확실히 다르게 만든다
        t = reg.stat().st_mtime_ns + write_registry.tick
        write_registry.tick += 1_000_000_000
        os.utime(reg, ns=(t, t))

    write_registry.tick = 1_000_000_000
    base = {
        "roots": [{"label": "a", "path": str(root), "whenCondition": ""}],
        "labeledFolders": [{"label": "lab", "path": str(labeled), "lastAudited": ""}],
        "sharedDocs": [], "relations": [], "pendingActions": [],
    }
    write_registry(base)
    return {"root": root, "labeled": labeled, "reg": reg, "db": db, "base": base, "write": write_registry}


# ------------------------------------------------------------- 레지스트리 이력

def test_first_record_is_silent_baseline(env):
    row = st.record_registry(env["reg"], env["db"])
    assert row["summary"].startswith("기준선")
    assert row["ack_at"] is not None
    assert st.unacknowledged(env["db"]) == {"registry": [], "files": []}


def test_unchanged_registry_records_nothing(env):
    st.record_registry(env["reg"], env["db"])
    assert st.record_registry(env["reg"], env["db"]) is None
    assert len(st.list_registry_versions(env["db"])) == 1


def test_adding_a_root_is_significant_and_summarized(env):
    st.record_registry(env["reg"], env["db"])
    data = json.loads(env["reg"].read_text(encoding="utf-8"))
    data["roots"].append({"label": "b", "path": str(env["root"])})
    env["write"](data)

    row = st.record_registry(env["reg"], env["db"])

    assert row["significant"] is True
    assert "roots +b" in row["summary"]
    assert [r["id"] for r in st.unacknowledged(env["db"])["registry"]] == [row["id"]]


def test_field_change_names_label_and_field(env):
    st.record_registry(env["reg"], env["db"])
    data = json.loads(env["reg"].read_text(encoding="utf-8"))
    data["roots"][0]["whenCondition"] = "새 조건"
    env["write"](data)
    row = st.record_registry(env["reg"], env["db"])
    assert "roots[a] whenCondition 변경" in row["summary"]


def test_queue_only_and_audit_only_changes_are_auto_acknowledged(env):
    st.record_registry(env["reg"], env["db"])
    data = json.loads(env["reg"].read_text(encoding="utf-8"))
    data["pendingActions"].append({"requestId": "x"})
    env["write"](data)
    queue_row = st.record_registry(env["reg"], env["db"])
    assert queue_row["significant"] is False and queue_row["ack_at"] is not None

    data["labeledFolders"][0]["lastAudited"] = "2026-10-08"
    env["write"](data)
    audit_row = st.record_registry(env["reg"], env["db"])
    assert audit_row["significant"] is False
    assert st.unacknowledged(env["db"])["registry"] == []


def test_root_order_change_is_significant(env):
    data = json.loads(env["reg"].read_text(encoding="utf-8"))
    data["roots"].append({"label": "b", "path": str(env["root"])})
    env["write"](data)
    st.record_registry(env["reg"], env["db"])
    data["roots"].reverse()
    env["write"](data)
    row = st.record_registry(env["reg"], env["db"])
    assert row["significant"] is True and "순서 변경" in row["summary"]


def test_corrupt_json_is_flagged(env):
    st.record_registry(env["reg"], env["db"])
    env["reg"].write_text("{ not json", encoding="utf-8")
    os.utime(env["reg"], ns=(5_000_000_000_000_000_000, 5_000_000_000_000_000_000))
    row = st.record_registry(env["reg"], env["db"])
    assert row["significant"] is True and "손상" in row["summary"]


def test_restore_returns_exact_bytes_and_preserves_current_state(env):
    first = st.record_registry(env["reg"], env["db"])
    original = env["reg"].read_bytes()
    data = json.loads(original.decode("utf-8"))
    data["roots"].append({"label": "b", "path": str(env["root"])})
    env["write"](data)  # 아직 기록하지 않은 상태에서 복원 → 직전 상태가 pre-restore로 보존돼야 한다

    result = st.restore_registry(first["id"], env["reg"], env["db"])

    assert env["reg"].read_bytes() == original
    sources = [v["source"] for v in st.list_registry_versions(env["db"])]
    assert "pre-restore" in sources and f"restore:{first['id']}" in sources
    assert result["id"] > first["id"]
    # 복원 직전 상태(roots +b 포함)는 새 버전으로 남아 있어 복원도 되돌릴 수 있다
    pre = next(v for v in st.list_registry_versions(env["db"]) if v["source"] == "pre-restore")
    restored_again = st.restore_registry(pre["id"], env["reg"], env["db"])
    assert "b" in [r["label"] for r in json.loads(env["reg"].read_text(encoding="utf-8"))["roots"]]
    assert restored_again["id"] > result["id"]


def test_restore_unknown_version_raises(env):
    st.record_registry(env["reg"], env["db"])
    with pytest.raises(ValueError):
        st.restore_registry(999, env["reg"], env["db"])


# ------------------------------------------------------------- 추적 파일 증분

def test_tracked_files_cover_readme_pointer_and_labeled_readme(env):
    (env["root"] / "CLAUDE.md").write_text("x", encoding="utf-8")
    kinds = sorted(k for _, k, _ in st.tracked_files(env["reg"]))
    assert kinds == ["labeled-readme", "root-claude-md", "root-readme"]


def test_first_file_check_is_baseline_not_a_flood(env):
    assert st.check_files(env["reg"], env["db"]) == []
    assert st.unacknowledged(env["db"])["files"] == []


def test_modified_file_is_recorded_once_with_diff(env):
    st.check_files(env["reg"], env["db"])
    readme = env["root"] / "README.md"
    readme.write_text("<!-- SSOT-LABEL: a -->\n\n본문\n새 줄\n", encoding="utf-8")
    os.utime(readme, ns=(9_000_000_000_000_000_000, 9_000_000_000_000_000_000))

    changes = st.check_files(env["reg"], env["db"])

    assert [(c["label"], c["change"]) for c in changes] == [("a", "modified")]
    assert "+새 줄" in changes[0]["diff"]
    assert st.check_files(env["reg"], env["db"]) == []  # 같은 변경을 두 번 기록하지 않는다


def test_touch_without_content_change_is_not_a_change(env):
    st.check_files(env["reg"], env["db"])
    readme = env["root"] / "README.md"
    os.utime(readme, ns=(9_000_000_000_000_000_000, 9_000_000_000_000_000_000))
    assert st.check_files(env["reg"], env["db"]) == []


def test_deleted_file_is_recorded(env):
    st.check_files(env["reg"], env["db"])
    (env["root"] / "README.md").unlink()
    changes = st.check_files(env["reg"], env["db"])
    # 파일이 사라지면 tracked_files에서도 빠지므로 '조용한 정리'가 되어야 한다(루트 해제와 구분 불가)
    assert changes == []


def test_unregistered_root_state_is_dropped_silently(env):
    st.check_files(env["reg"], env["db"])
    data = json.loads(env["reg"].read_text(encoding="utf-8"))
    data["roots"] = []
    env["write"](data)
    assert st.check_files(env["reg"], env["db"]) == []


# ----------------------------------------------------------------- 종합/확인

def test_check_all_reports_then_ack_clears(env):
    assert st.check_all(env["reg"], env["db"])["count"] == 0
    data = json.loads(env["reg"].read_text(encoding="utf-8"))
    data["roots"][0]["whenCondition"] = "조건"
    env["write"](data)
    readme = env["root"] / "README.md"
    readme.write_text("바뀜\n", encoding="utf-8")
    os.utime(readme, ns=(9_000_000_000_000_000_000, 9_000_000_000_000_000_000))

    report = st.check_all(env["reg"], env["db"])
    assert report["count"] == 2
    lines = st.format_report(report)
    assert any("레지스트리" in l and "whenCondition" in l for l in lines)
    assert any("README 수정됨" in l for l in lines)

    assert st.acknowledge_all(env["db"]) == 2
    assert st.check_all(env["reg"], env["db"])["count"] == 0


def test_format_report_truncates(env):
    report = {"registry": [], "files": [
        {"id": i, "seen_at": "t", "path": f"p{i}", "kind": "root-readme", "label": "a", "change": "modified", "diff": ""}
        for i in range(12)
    ]}
    lines = st.format_report(report, max_lines=5)
    assert len(lines) == 6 and lines[-1] == "· ...외 7건"


# ------------------------------------------------------------------------ CLI

def test_cli_state_check_history_restore_roundtrip(env, capsys):
    argv_base = ["--registry", str(env["reg"]), "--db", str(env["db"])]
    assert cli.main(["state-check", *argv_base]) == 0
    assert "변경 없음" in capsys.readouterr().out

    original = env["reg"].read_bytes()
    data = json.loads(original.decode("utf-8"))
    data["roots"][0]["whenCondition"] = "조건"
    env["write"](data)
    assert cli.main(["state-check", *argv_base]) == 0
    assert "whenCondition" in capsys.readouterr().out

    assert cli.main(["state-ack", *argv_base]) == 0
    assert cli.main(["registry-history", *argv_base]) == 0
    assert "v1" in capsys.readouterr().out

    assert cli.main(["registry-restore", "1", "--yes", *argv_base]) == 0
    assert env["reg"].read_bytes() == original


def test_cli_restore_requires_yes_when_not_interactive(env, capsys, monkeypatch):
    st.record_registry(env["reg"], env["db"])
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert cli.main(["registry-restore", "1", "--registry", str(env["reg"]), "--db", str(env["db"])]) == 1


# ------------------------------------------------- DB는 하나의 레지스트리에만 묶인다

def test_db_rejects_a_different_registry(env, tmp_path):
    st.record_registry(env["reg"], env["db"])
    other = tmp_path / "other-roots.json"
    other.write_text(json.dumps({"roots": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="다른 레지스트리"):
        st.record_registry(other, env["db"])
    with pytest.raises(ValueError):
        st.check_files(other, env["db"])
    assert len(st.list_registry_versions(env["db"])) == 1  # 오염 없음


def test_same_registry_path_spelled_differently_is_accepted(env):
    st.record_registry(env["reg"], env["db"])
    assert st.record_registry(str(env["reg"]).upper() if os.name == "nt" else env["reg"], env["db"]) is None


def test_cli_reports_binding_error_without_traceback(env, tmp_path, capsys):
    st.record_registry(env["reg"], env["db"])
    other = tmp_path / "other-roots.json"
    other.write_text(json.dumps({"roots": []}), encoding="utf-8")
    assert cli.main(["state-check", "--registry", str(other), "--db", str(env["db"])]) == 1
    assert "다른 레지스트리" in capsys.readouterr().err


# ---------------------------------------------------------------- 문서 감시(D-123)

def _doc_env(env):
    hand = env["root"] / "인수인계" / "인수인계.md"
    hand.parent.mkdir()
    hand.write_text("짧음", encoding="utf-8")
    data = dict(env["base"], docCheck={"rules": [{"glob": "**/인수인계/*.md", "limit": 5}]})
    env["write"](data)
    return hand


def _bump(path, text):
    path.write_text(text, encoding="utf-8")
    t = path.stat().st_mtime_ns + 2_000_000_000
    os.utime(path, ns=(t, t))


def test_doc_watch_checks_only_changed_docs_and_reports_each_problem_once(env):
    hand = _doc_env(env)
    assert st.refresh_doc_watch(env["reg"], env["db"]) == 1
    assert st.check_doc_watch(env["reg"], env["db"]) == []  # 처음 검사: 문제 없음
    _bump(hand, "아주 긴 본문")  # 에디터로 고친 것처럼(훅 없이)
    found = st.check_doc_watch(env["reg"], env["db"])
    assert [(f["path"], f["issues"][0]["kind"]) for f in found] == [(str(hand), "limit")]
    assert st.check_doc_watch(env["reg"], env["db"]) == []  # 다시 바뀌기 전엔 다시 안 띄움


def test_doc_watch_refresh_drops_deleted_docs(env):
    hand = _doc_env(env)
    st.refresh_doc_watch(env["reg"], env["db"])
    hand.unlink()
    assert st.refresh_doc_watch(env["reg"], env["db"]) == 0
    assert st.check_doc_watch(env["reg"], env["db"]) == []


def test_cli_doc_watch_refresh_then_reports(env, capsys):
    hand = _doc_env(env)
    _bump(hand, "아주 긴 본문")
    args = ["doc-watch", "--registry", str(env["reg"]), "--db", str(env["db"])]
    assert cli.main(args) == 0
    assert "문제 없음" in capsys.readouterr().out  # 목록이 비어 있으면 검사할 것이 없다(세션 훅은 탐색하지 않음)
    assert cli.main(args + ["--refresh"]) == 0
    out = capsys.readouterr().out
    assert "인수인계.md" in out and "한도 5자" in out


def test_cli_state_check_with_doc_watch_reports_both_in_one_run(env, capsys):
    """P-04 — 세션 훅이 프로세스 하나로 상태 변경과 문서 검사를 함께 받는다(구분 줄로 나뉨)."""
    hand = _doc_env(env)
    st.refresh_doc_watch(env["reg"], env["db"])
    _bump(hand, "아주 긴 본문")
    assert cli.main(["state-check", "--doc-watch", "--registry", str(env["reg"]), "--db", str(env["db"])]) == 0
    state_part, sep, doc_part = capsys.readouterr().out.partition(cli.DOC_WATCH_SEPARATOR)
    assert sep and "인수인계.md" in doc_part and "한도 5자" in doc_part
    assert "인수인계.md" not in state_part
    # 플래그가 없으면 예전 출력 그대로(구분 줄 없음)
    cli.main(["state-check", "--registry", str(env["reg"]), "--db", str(env["db"])])
    assert cli.DOC_WATCH_SEPARATOR not in capsys.readouterr().out
