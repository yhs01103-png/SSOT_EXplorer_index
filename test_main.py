"""SSOT_Explorer 회귀 테스트 스위트 (pytest).

Lazzy_App_OS_Monorepo/server의 "모듈 1개당 test_*.py 1개, conftest.py 없이
파일 하나로" 컨벤션을 이식(2026-08-13, D-024) — SSOT_Explorer는 지금까지
검증할 때마다 스크래치 폴더에 테스트를 새로 써서 한 번 돌리고 지웠는데,
그래서는 다음에 같은 함수를 건드리다 실수해도 아무것도 안 잡아준다. 이
파일이 그 회귀 방지막.

실행: pip install -r requirements-dev.txt
      pytest -q
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QMessageBox, QStyle

import main as m
import management_panel
import router_proposals
import sync_formats_dialog

# ------------------------------------------------------------------ fixtures

@pytest.fixture(scope="session", autouse=True)
def qapp():
    """QApplication은 프로세스당 하나만 만들 수 있다 — 세션 스코프로 한 번만."""
    app = QApplication.instance() or QApplication(sys.argv)
    yield app


@pytest.fixture(autouse=True)
def isolated_registry(tmp_path, monkeypatch):
    """모든 테스트가 실제 사용자 레지스트리
    (flutter_App\\.claude\\ssot-roots.json)를 절대 안 건드리게 REGISTRY_PATH를
    임시 경로로 스왑 + 매 테스트 시작 전 _LAST_KNOWN_HASH를 리셋(테스트 간
    상태 누수 방지, D-021 낙관적 동시성 기준선이 이전 테스트 값으로 새는 걸
    막는다).

    2026-09-04(D-106, O-021 Stage 4-3) — SyncFormatsDialog가
    sync_formats_dialog.py로 이관되며 자기만의 REGISTRY_PATH 사본을 갖는다
    (ssot_mcp_server.py와 동일한 "여러 최상위 모듈이 각자 캐싱" 패턴, 그
    파일 docstring 참고) — m.REGISTRY_PATH만 patch하면 그 모듈은 여전히
    실제 사용자 레지스트리를 본다. 같은 값으로 같이 patch.

    2026-09-04(D-108, O-021 Stage 4-4) — ManagementPanel도
    management_panel.py로 이관되며 동일한 이유로 자기만의 REGISTRY_PATH
    사본을 갖는다 — 같이 patch."""
    reg_path = tmp_path / "ssot-roots.json"
    monkeypatch.setattr(m, "REGISTRY_PATH", reg_path)
    monkeypatch.setattr(sync_formats_dialog, "REGISTRY_PATH", reg_path)
    monkeypatch.setattr(management_panel, "REGISTRY_PATH", reg_path)
    m._LAST_KNOWN_HASH = ""
    yield reg_path


@pytest.fixture(autouse=True)
def isolated_router_proposals(tmp_path, monkeypatch):
    """D-029/D-030 — SaveDocumentDialog가 승인/취소 시 router_proposals.
    record_decision을 실제로 호출하는데(내부적으로 신뢰상태 파일도 같이
    씀), 실제 사용자 로그(~/.claude/scripts/ssot_router_proposals.json,
    ssot_router_trust.json)를 절대 안 건드리게 격리. main.py가
    `import router_proposals`로 모듈 자체를 참조하므로 여기서 patch하면
    main.py 쪽 호출에도 그대로 반영된다."""
    monkeypatch.setattr(router_proposals, "PROPOSALS_LOG_PATH", tmp_path / "proposals.json")
    monkeypatch.setattr(router_proposals, "TRUST_STATE_PATH", tmp_path / "trust.json")
    yield


@pytest.fixture(autouse=True)
def isolated_folder_snapshot(tmp_path, monkeypatch):
    """2026-09-04 — add_root()가 이제 router_registry.save_folder_snapshot()도
    호출한다(하위 폴더 README 추적 기준점, D-0XX). 실제 사용자 파일
    (~/.claude/scripts/ssot_folder_snapshots.json)을 절대 안 건드리게 격리
    — 다른 isolated_* 픽스처와 동일 원칙."""
    import router_registry
    monkeypatch.setattr(router_registry, "FOLDER_SNAPSHOT_PATH", tmp_path / "folder-snapshots.json")
    yield


@pytest.fixture(autouse=True)
def isolated_watcher_log(tmp_path, monkeypatch):
    """D-042 — InboxWatcherThread가 새 파일을 감지하면 router_watcher.
    record_new_file_event()를 호출해 실제 사용자 로그(~/.claude/scripts/
    ssot_watcher_log.json)에 쓸 수 있다 — 항상 격리."""
    import router_watcher
    monkeypatch.setattr(router_watcher, "WATCHER_LOG_PATH", tmp_path / "watcher-log.json")
    yield


@pytest.fixture(autouse=True)
def isolated_orchestrator_state(tmp_path, monkeypatch):
    """[실수 발견+수정, D-044] SaveDocumentDialog.run_classification()이
    router_orchestrator.orchestrate()를 log_path 없이 호출하고 있어서,
    이 파일의 기존 테스트들이 그동안 계속 실제 사용자 로그(~/.claude/
    scripts/ssot_orchestrator_log.json)에 "플러터 앱 개발 메모" 같은 테스트
    문자열을 남기고 있었다(D-032 이후 누적 131건 확인, 이번에 D-044 작업
    중 키워드 레지스트리를 같이 격리하다가 발견). 둘 다 여기서 한 번에
    격리."""
    import router_embeddings
    import router_keyword_registry
    import router_orchestrator
    monkeypatch.setattr(router_orchestrator, "ORCHESTRATION_LOG_PATH", tmp_path / "orch-log.json")
    monkeypatch.setattr(router_keyword_registry, "KEYWORD_REGISTRY_PATH", tmp_path / "keywords.json")
    # D-067 — embed_query_text가 이제 진짜 로컬 모델(fastembed)을 돈다.
    # GUI 분류 테스트가 모델을 실제로 띄울 필요는 없음(D-024) — 다른
    # 테스트 파일들과 동일하게 기본은 "미연결" 경로로 되돌림.
    monkeypatch.setattr(
        router_embeddings,
        "embed_query_text",
        lambda text: (_ for _ in ()).throw(router_embeddings.EmbeddingProviderNotConfigured("test stub")),
    )
    # D-045 — ManagementPanel(D-047 전 이름 ManagementDialog)이
    # SESSION_CONTEXT_LOG_PATH를 읽는다(이 앱은 안 쓰지만, 격리 안 하면
    # 테스트가 실제 사용자 로그 내용에 따라 결과가 갈리는 비결정적
    # 테스트가 된다). 2026-09-04(D-103, O-021 Stage 4-1) —
    # load_session_context_log()가 main_view.py로 이관되며 SESSION_CONTEXT_
    # LOG_PATH의 bare name도 그쪽 모듈 네임스페이스에서 resolve된다 — 패치
    # 대상을 main_view로 변경(main.py는 이제 이 이름을 아예 재노출 안 함).
    import main_view
    monkeypatch.setattr(main_view, "SESSION_CONTEXT_LOG_PATH", tmp_path / "session-context-log.json")
    # D-088 후속 — ManagementPanel이 이제 워치독 로그도 읽는다. 같은 이유로
    # 격리(실제 사용자 로그 내용에 따라 결과가 갈리는 비결정적 테스트 방지).
    import ssot_background_watchdog
    monkeypatch.setattr(ssot_background_watchdog, "WATCHDOG_LOG_PATH", tmp_path / "watchdog-log.json")
    yield


@pytest.fixture
def isolated_qsettings(tmp_path, monkeypatch):
    """SSOTExplorer 인스턴스화 테스트가 실제 Windows 레지스트리
    (HKCU\\Software\\SSOT_Explorer\\SSOT_Explorer)를 오염시키지 않도록,
    main.QSettings 호출을 임시 ini 파일로 리다이렉트한다."""
    ini_path = str(tmp_path / "settings.ini")

    def fake_qsettings(*_args, **_kwargs):
        return QSettings(ini_path, QSettings.IniFormat)

    monkeypatch.setattr(m, "QSettings", fake_qsettings)
    yield


# --------------------------------------------------- D-039: 레지스트리 경로 해석

def test_resolve_registry_path_uses_env_var_when_set(monkeypatch, tmp_path):
    custom = tmp_path / "custom-roots.json"
    monkeypatch.setenv("SSOT_REGISTRY_PATH", str(custom))
    assert m.resolve_registry_path() == custom


def test_resolve_registry_path_falls_back_to_generic_default(monkeypatch):
    monkeypatch.delenv("SSOT_REGISTRY_PATH", raising=False)
    assert m.resolve_registry_path() == Path.home() / ".claude" / "ssot-roots.json"


def test_router_classifier_default_registry_path_matches_main(monkeypatch, tmp_path):
    import router_classifier
    monkeypatch.delenv("SSOT_REGISTRY_PATH", raising=False)
    assert router_classifier._default_registry_path() == m.resolve_registry_path()
    custom = tmp_path / "custom-roots.json"
    monkeypatch.setenv("SSOT_REGISTRY_PATH", str(custom))
    assert router_classifier._default_registry_path() == custom


# --------------------------------------------------------- load/save 기본 동작

def test_load_roots_missing_file_returns_empty(isolated_registry):
    assert m.load_roots() == []


def test_save_then_load_roundtrip(isolated_registry):
    m.save_roots([{"label": "a", "path": "C:\\a", "referenceCondition": "x"}])
    roots = m.load_roots()
    assert len(roots) == 1
    assert roots[0]["label"] == "a"
    assert roots[0]["primarySource"] == "local"  # D-023 기본값
    assert roots[0]["actions"] == []  # D-058 기본값


def test_save_preserves_shared_docs_and_comment(isolated_registry):
    """D-020 버그수정 회귀 테스트 — save_roots가 roots만 담아 파일 전체를
    덮어써서 sharedDocs가 저장할 때마다 사라지던 문제."""
    isolated_registry.write_text(
        json.dumps({
            "$comment": "커스텀 코멘트",
            "roots": [],
            "sharedDocs": [{"label": "doc", "path": "C:\\doc.md"}],
        }),
        encoding="utf-8",
    )
    m.load_roots()  # D-069 이전에는 해시를 직접 셔드했는데, 이제 해시 추적은 router_registry 내부에 있어 실제 load_roots() 호출로 기준선을 잡는다(실제 사용과 동일한 경로).
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    payload = json.loads(isolated_registry.read_text(encoding="utf-8"))
    assert payload["sharedDocs"] == [{"label": "doc", "path": "C:\\doc.md"}]
    assert payload["$comment"] == "커스텀 코멘트"


# --------------------------------------------------- D-021: 원자적 쓰기 + 동시성

def test_save_roots_no_conflict_on_first_write(isolated_registry):
    m.save_roots([{"label": "a", "path": "C:\\a"}])  # 예외 없어야 함


def test_save_roots_normal_roundtrip_no_conflict(isolated_registry):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    roots = m.load_roots()
    roots.append({"label": "b", "path": "C:\\b"})
    m.save_roots(roots)  # 예외 없어야 함


def test_save_roots_detects_external_write_conflict(isolated_registry):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    roots = m.load_roots()
    roots.append({"label": "c", "path": "C:\\c"})

    # "다른 기기"가 그 사이 파일을 직접 바꿨다고 시뮬레이션
    external = json.loads(isolated_registry.read_text(encoding="utf-8-sig"))
    external["roots"].append({"label": "external", "path": "C:\\ext"})
    isolated_registry.write_text(json.dumps(external), encoding="utf-8")

    with pytest.raises(m.RegistryConflictError):
        m.save_roots(roots)


def test_conflict_does_not_overwrite_external_write(isolated_registry):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    roots = m.load_roots()
    roots.append({"label": "c", "path": "C:\\c"})

    external = json.loads(isolated_registry.read_text(encoding="utf-8-sig"))
    external["roots"].append({"label": "external", "path": "C:\\ext"})
    isolated_registry.write_text(json.dumps(external), encoding="utf-8")

    with pytest.raises(m.RegistryConflictError):
        m.save_roots(roots)

    final = json.loads(isolated_registry.read_text(encoding="utf-8"))
    labels = [r["label"] for r in final["roots"]]
    assert "external" in labels
    assert "c" not in labels


def test_save_roots_leaves_no_tmp_file(isolated_registry):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    leftovers = list(isolated_registry.parent.glob(isolated_registry.name + ".tmp*"))
    assert leftovers == []


def test_save_roots_delegates_low_level_write_to_router_proposals(isolated_registry, monkeypatch):
    """D-055(H-011) 핵심 회귀 — save_roots()의 temp+os.replace() 저수준
    쓰기가 router_proposals.atomic_write_json()으로 위임됐는지 잠가둔다.
    이게 없으면 나중에 실수로 main.py 안에 같은 로직을 다시 인라인으로
    베껴 넣어도(H-011 재발) 다른 테스트들은 결과 파일만 보고 통과시켜서
    못 잡는다."""
    calls = []
    original = router_proposals.atomic_write_json

    def spy(path, data):
        calls.append(path)
        return original(path, data)

    monkeypatch.setattr(router_proposals, "atomic_write_json", spy)
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    assert calls == [m.REGISTRY_PATH]


# ---------------------------------------------------------- D-023: primarySource

def test_primary_source_defaults_to_local(isolated_registry):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    assert m.load_roots()[0]["primarySource"] == "local"


def test_primary_source_web_is_preserved(isolated_registry):
    m.save_roots([{"label": "a", "path": "C:\\a", "primarySource": "web"}])
    assert m.load_roots()[0]["primarySource"] == "web"


def test_format_registry_text_tags_web_primary():
    entry = {"label": "a", "path": "C:\\a", "primarySource": "web"}
    text = m.format_registry_text([entry])
    assert "🌐웹정본" in text.split("\n\n")[0]


def test_format_registry_text_tags_missing_path(tmp_path):
    """D-052 — 폴더가 삭제/이동됐는데 레지스트리엔 남아있는 경우 개발자
    탭에서 한눈에 보이게(자동 등록해제는 안 함, 감지→알림만)."""
    missing = {"label": "gone", "path": str(tmp_path / "does-not-exist")}
    present = {"label": "here", "path": str(tmp_path)}
    text = m.format_registry_text([missing, present])
    blocks = text.split("\n\n")
    assert "⚠️경로없음" in blocks[0]
    assert "⚠️경로없음" not in blocks[1]


def test_sync_dialog_warns_only_when_web_primary():
    entry_web = {"label": "a", "webArtifactUrl": "https://x", "primarySource": "web"}
    entry_local = {"label": "b", "webArtifactUrl": "https://x", "primarySource": "local"}

    def has_warning(dlg):
        for i in range(dlg.layout().count()):
            w = dlg.layout().itemAt(i).widget()
            if w is not None and hasattr(w, "text") and "정본입니다" in w.text():
                return True
        return False

    assert has_warning(m.SyncFormatsDialog(Path("C:\\a"), entry_web))
    assert not has_warning(m.SyncFormatsDialog(Path("C:\\b"), entry_local))


# ------------------------------------------- D-036/H-006: 디렉토리 포맷 + 레거시 처리

def test_format_targets_includes_new_directory_formats():
    assert ".cursor/rules/ssot-index.mdc" in m.FORMAT_TARGETS
    assert ".windsurf/rules/ssot-index.md" in m.FORMAT_TARGETS
    assert not m.FORMAT_TARGETS[".cursor/rules/ssot-index.mdc"].get("legacy")
    assert not m.FORMAT_TARGETS[".windsurf/rules/ssot-index.md"].get("legacy")


def test_format_targets_flat_legacy_files_marked_legacy():
    assert m.FORMAT_TARGETS[".cursorrules"]["legacy"] is True
    assert m.FORMAT_TARGETS[".windsurfrules"]["legacy"] is True


def test_resolve_format_target_directory_formats():
    root = Path("C:\\proj")
    assert m.resolve_format_target(root, ".cursor/rules/ssot-index.mdc") == (
        root / ".cursor" / "rules" / "ssot-index.mdc"
    )
    assert m.resolve_format_target(root, ".windsurf/rules/ssot-index.md") == (
        root / ".windsurf" / "rules" / "ssot-index.md"
    )


def test_sync_dialog_confirms_before_overwriting_hand_edited_file(monkeypatch, tmp_path):
    """D-068 — router_sync.sync_root()가 "needs-confirmation"을 반환하면
    다이얼로그가 QMessageBox로 물어보고, Yes면 force=True로 재호출해
    실제로 덮어써야 한다."""
    entry = {"label": "a", "path": str(tmp_path)}
    (tmp_path / "CLAUDE.md").write_text("손으로 쓴 내용", encoding="utf-8")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    dlg = m.SyncFormatsDialog(tmp_path, entry)
    dlg.sync_one("CLAUDE.md")
    # 2026-09-04(D-106, O-021 Stage 4-3) — main.py가 더 이상 router_sync를
    # 직접 import 안 함(SyncFormatsDialog가 sync_formats_dialog.py로 옮겨감).
    # m.SYNC_MARKER(재노출, main.py 상단 import 참고)로 대체.
    assert m.SYNC_MARKER in (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
    assert "ok" in dlg.status_label.text()


def test_sync_dialog_skips_when_user_declines_overwrite(monkeypatch, tmp_path):
    entry = {"label": "a", "path": str(tmp_path)}
    (tmp_path / "CLAUDE.md").write_text("손으로 쓴 내용", encoding="utf-8")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.No))
    dlg = m.SyncFormatsDialog(tmp_path, entry)
    dlg.sync_one("CLAUDE.md")
    assert (tmp_path / "CLAUDE.md").read_text(encoding="utf-8") == "손으로 쓴 내용"
    assert "skip" in dlg.status_label.text()


def test_sync_all_reports_every_format(tmp_path):
    entry = {"label": "a", "path": str(tmp_path)}
    dlg = m.SyncFormatsDialog(tmp_path, entry)
    dlg.sync_all()
    text = dlg.status_label.text()
    for fmt in m.FORMAT_TARGETS:
        assert fmt in text
    # 레거시 2개는 아직 없으니 건너뜀으로, 나머지 4개는 새로 생성돼 ok로 보고돼야 함
    assert text.count("✅") == 4
    assert "레거시" in text


# ---------------------------------------------------------- 기타 순수 로직 함수

def test_review_age_days_handles_missing_and_bad_format():
    assert m.review_age_days({}) is None
    assert m.review_age_days({"lastReviewed": "not-a-date"}) is None
    assert m.review_age_days({"lastReviewed": "2020-01-01"}) is not None


# --------------------------------------------------- D-038: 레지스트리 스키마 검증

def test_validate_registry_accepts_well_formed_data():
    data = {
        "roots": [{"label": "a", "path": "C:\\a", "primarySource": "local",
                   "lastReviewed": "2026-08-14", "dependsOnDocs": ["x"]}],
        "sharedDocs": [{"label": "doc", "path": "C:\\doc.md"}],
        "relations": [{"fromPath": "C:\\a", "toPath": "C:\\b", "bidirectional": True}],
    }
    assert m.validate_registry(data) == []


def test_validate_registry_flags_missing_required_fields():
    errors = m.validate_registry({"roots": [{"label": "a"}]})  # path 없음
    assert any("path" in e for e in errors)


def test_validate_registry_flags_wrong_type():
    errors = m.validate_registry({"roots": [{"label": "a", "path": "C:\\a", "dependsOnDocs": "not-a-list"}]})
    assert errors  # dependsOnDocs는 배열이어야 함


def test_validate_registry_flags_bad_enum_and_date_format():
    errors = m.validate_registry({
        "roots": [{"label": "a", "path": "C:\\a", "primarySource": "cloud", "lastReviewed": "2026/08/14"}]
    })
    assert len(errors) == 2  # primarySource enum 위반 + lastReviewed 날짜형식 위반


def test_validate_registry_allows_unknown_extra_fields():
    # 실측: matchToken처럼 main.py가 안 읽는 필드를 외부 스크립트가 쓸 수 있음 — 막지 않는다
    errors = m.validate_registry({"roots": [{"label": "a", "path": "C:\\a", "matchToken": "C:\\a"}]})
    assert errors == []


def test_validate_registry_accepts_well_formed_actions():
    """D-058(O-013) — actions 배열이 스키마를 통과하는지."""
    errors = m.validate_registry({
        "roots": [{
            "label": "a", "path": "C:\\a",
            "actions": [{"trigger": "*.py", "scriptPath": "check.py", "policy": "approve"}],
        }],
    })
    assert errors == []


def test_validate_registry_flags_bad_action_policy_enum():
    errors = m.validate_registry({
        "roots": [{
            "label": "a", "path": "C:\\a",
            "actions": [{"trigger": "*.py", "scriptPath": "check.py", "policy": "sometimes"}],
        }],
    })
    assert errors  # policy는 "auto"|"approve"만 허용


def test_validate_registry_flags_action_missing_required_field():
    errors = m.validate_registry({
        "roots": [{"label": "a", "path": "C:\\a", "actions": [{"trigger": "*.py"}]}],  # scriptPath/prompt/policy 없음
    })
    assert errors


def test_validate_registry_accepts_prompt_only_action():
    """D-061 — scriptPath 없이 prompt만 있는 순수 규칙 action도 유효해야 한다."""
    errors = m.validate_registry({
        "roots": [{
            "label": "a", "path": "C:\\a",
            "actions": [{"trigger": "*.py", "prompt": "이 조건이면 이렇게 판단해라", "policy": "approve"}],
        }],
    })
    assert errors == []


def test_validate_registry_flags_action_with_neither_script_nor_prompt():
    """D-061 — scriptPath도 prompt도 없으면 호출한 에이전트가 뭘 해야
    할지 알 수 없는 빈 액션이라 무효."""
    errors = m.validate_registry({
        "roots": [{"label": "a", "path": "C:\\a", "actions": [{"trigger": "*.py", "policy": "auto"}]}],
    })
    assert errors


def test_validate_registry_flags_duplicate_labels():
    """D-043(code-review 발견) — label이 중복되면 router_orchestrator에서
    한쪽 루트가 조용히 사라지는 실제 버그로 이어짐, 스키마 검증이 잡아야 함."""
    errors = m.validate_registry({
        "roots": [
            {"label": "dup", "path": "C:\\a"},
            {"label": "dup", "path": "C:\\b"},
            {"label": "unique", "path": "C:\\c"},
        ]
    })
    assert any("dup" in e and "중복" in e for e in errors)
    assert not any("unique" in e for e in errors)


def test_validate_registry_accepts_labeled_folder_previous_labels():
    """D-086(O-020) — previousLabels가 문자열 배열이면 통과."""
    errors = m.validate_registry({
        "labeledFolders": [
            {"label": "New_Name", "path": "C:\\a", "previousLabels": ["Old_Name"]},
        ],
    })
    assert errors == []


def test_validate_registry_flags_labeled_folder_previous_labels_wrong_type():
    errors = m.validate_registry({
        "labeledFolders": [
            {"label": "New_Name", "path": "C:\\a", "previousLabels": "Old_Name"},
        ],
    })
    assert errors


def test_validate_registry_accepts_root_audit_fields():
    """D-087, O-020 확장 — roots[]에도 lastAudited/previousLabels 허용."""
    errors = m.validate_registry({
        "roots": [
            {"label": "a", "path": "C:\\a", "lastAudited": "2026-08-28", "previousLabels": ["Old"]},
        ],
    })
    assert errors == []


def test_validate_registry_accepts_well_formed_pending_action():
    errors = m.validate_registry({
        "pendingActions": [
            {
                "requestId": "abc123",
                "targetType": "root",
                "targetLabel": "a",
                "actionType": "create_readme",
                "requestedAt": "2026-08-28",
            },
        ],
    })
    assert errors == []


def test_validate_registry_flags_pending_action_bad_target_type_enum():
    errors = m.validate_registry({
        "pendingActions": [
            {
                "requestId": "abc123",
                "targetType": "not-a-type",
                "targetLabel": "a",
                "actionType": "create_readme",
                "requestedAt": "2026-08-28",
            },
        ],
    })
    assert errors


def test_validate_registry_flags_pending_action_missing_required_field():
    errors = m.validate_registry({
        "pendingActions": [
            {"targetType": "root", "targetLabel": "a", "actionType": "create_readme"},
        ],
    })
    assert errors


def test_format_schema_validation_text_ok_and_errors():
    assert "통과" in m.format_schema_validation_text([])
    text = m.format_schema_validation_text(["roots/0: 'path' is a required property"])
    assert "1건" in text and "roots/0" in text


def test_load_registry_raw_missing_file_returns_empty_dict(isolated_registry):
    assert m.load_registry_raw() == {}


def test_load_registry_raw_roundtrips_actual_content(isolated_registry):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    raw = m.load_registry_raw()
    assert raw["roots"][0]["label"] == "a"
    # load_registry_raw는 setdefault로 채우지 않은 원본 — primarySource 같은
    # load_roots() 전용 기본값이 여기엔 없어야 함(검증이 "빠진 필드"를 봐야 하므로)
    assert "primarySource" not in raw["roots"][0]


def test_management_panel_shows_schema_validation(isolated_registry, isolated_qsettings):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    panel = m.ManagementPanel()
    assert "통과" in panel.schema_view.toPlainText()


# --------------------------------------------------- D-109 후속: corePath 등록 UI

def test_format_core_path_text_unregistered():
    assert "미등록" in m.format_core_path_text(None)
    assert "미등록" in m.format_core_path_text({})


def test_format_core_path_text_shows_shortcuts_and_snippets():
    core = {
        "path": "C:\\core",
        "shortcuts": [{"name": "build", "path": "C:\\proj", "command": "npm run build", "description": "빌드"}],
        "snippets": [{"name": "analyze", "prompt": "이 경로를 정밀 분석해줘"}],
    }
    text = m.format_core_path_text(core)
    assert "C:\\core" in text
    assert "build" in text and "npm run build" in text and "빌드" in text
    assert "analyze" in text and "이 경로를 정밀 분석해줘" in text


def test_management_panel_shows_core_path_unregistered(isolated_registry, isolated_qsettings):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    panel = m.ManagementPanel()
    assert "미등록" in panel.core_path_view.toPlainText()


def test_management_panel_save_anchor_sets_path(isolated_registry, isolated_qsettings):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    panel = m.ManagementPanel()
    panel.anchor_path_input.setText("C:\\core")
    panel.save_anchor()
    assert "C:\\core" in panel.core_path_view.toPlainText()
    assert panel.anchor_path_input.text() == ""  # 저장 후 입력칸 비움


def test_management_panel_save_anchor_requires_path(isolated_registry, isolated_qsettings, monkeypatch):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: shown.append(a)))
    panel = m.ManagementPanel()
    panel.save_anchor()  # 빈 채로
    assert shown
    assert "미등록" in panel.core_path_view.toPlainText()  # 아무것도 저장 안 됐어야 함


def test_management_panel_save_anchor_rejects_injection_characters(isolated_registry, isolated_qsettings, monkeypatch):
    """2026-09-08 — corePath.path→cmd.exe 명령 인젝션 실측 재현(정밀분석)의
    저장 시점 방어선. GUI 폼에서 위험문자가 든 값을 넣으면 등록 자체가
    막혀야 한다(실행 시점 cwd= 방어와 별개의 두 번째 방어선)."""
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: shown.append(a)))
    panel = m.ManagementPanel()
    panel.anchor_path_input.setText('C:\\proj" & calc.exe & "')
    panel.save_anchor()
    assert shown
    assert "미등록" in panel.core_path_view.toPlainText()


def test_management_panel_save_anchor_preserves_existing_shortcuts(isolated_registry, isolated_qsettings):
    """save_core_path는 corePath 필드 전체를 통째로 교체하는 계약이라(D-109
    router_registry.py 주석), 앵커만 저장하다가 이미 등록된 shortcuts를
    날려버리는 회귀를 막는 테스트."""
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    panel = m.ManagementPanel()
    panel.shortcut_name_input.setText("build")
    panel.shortcut_command_input.setText("npm run build")
    panel.add_shortcut()
    panel.anchor_path_input.setText("C:\\core")
    panel.save_anchor()
    text = panel.core_path_view.toPlainText()
    assert "C:\\core" in text
    assert "■ build" in text  # 앵커 저장 뒤에도 shortcut이 그대로 남아있어야 함


def test_management_panel_browse_anchor_path_fills_input(isolated_registry, isolated_qsettings, monkeypatch, tmp_path):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    monkeypatch.setattr(management_panel.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path)))
    panel = m.ManagementPanel()
    panel.browse_anchor_path()
    assert panel.anchor_path_input.text() == str(tmp_path)


def test_management_panel_browse_anchor_path_cancelled_leaves_input(isolated_registry, isolated_qsettings, monkeypatch):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    monkeypatch.setattr(management_panel.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: ""))
    panel = m.ManagementPanel()
    panel.anchor_path_input.setText("남아있어야 함")
    panel.browse_anchor_path()
    assert panel.anchor_path_input.text() == "남아있어야 함"


def test_management_panel_add_shortcut_appends_and_refreshes(isolated_registry, isolated_qsettings):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    panel = m.ManagementPanel()
    panel.shortcut_name_input.setText("build")
    panel.shortcut_command_input.setText("npm run build")
    panel.add_shortcut()
    assert "build" in panel.core_path_view.toPlainText()
    assert panel.shortcut_name_input.text() == ""  # 등록 후 입력칸 비움


def test_management_panel_add_shortcut_requires_name_and_command(isolated_registry, isolated_qsettings, monkeypatch):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: shown.append(a)))
    panel = m.ManagementPanel()
    panel.add_shortcut()  # 둘 다 빈 채로
    assert shown
    assert "미등록" in panel.core_path_view.toPlainText()


def test_management_panel_add_shortcut_rejects_duplicate_name(isolated_registry, isolated_qsettings, monkeypatch):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: shown.append(a)))
    panel = m.ManagementPanel()
    panel.shortcut_name_input.setText("build")
    panel.shortcut_command_input.setText("npm run build")
    panel.add_shortcut()
    panel.shortcut_name_input.setText("build")
    panel.shortcut_command_input.setText("다른 명령")
    panel.add_shortcut()
    assert shown  # 두 번째 등록에서 경고
    assert panel.core_path_view.toPlainText().count("■ build") == 1  # "npm run build"에도
    # "build"가 들어있어 그냥 count("build")로는 단일 등록도 2로 세므로 마커까지 비교


def test_management_panel_add_snippet_appends_and_refreshes(isolated_registry, isolated_qsettings):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    panel = m.ManagementPanel()
    panel.snippet_name_input.setText("analyze")
    panel.snippet_prompt_input.setText("이 경로를 정밀 분석해줘")
    panel.add_snippet()
    assert "analyze" in panel.core_path_view.toPlainText()
    assert panel.snippet_name_input.text() == ""


def test_management_panel_add_snippet_requires_name_and_prompt(isolated_registry, isolated_qsettings, monkeypatch):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: shown.append(a)))
    panel = m.ManagementPanel()
    panel.add_snippet()  # 둘 다 빈 채로
    assert shown
    assert "미등록" in panel.core_path_view.toPlainText()


def test_management_panel_shows_keyword_registry(isolated_registry, isolated_qsettings):
    """D-044 — 빈 상태에서도 안내 문구가 뜨는지(크래시 없이)만 확인, 채워진
    상태 렌더링은 test_router_keyword_registry.py의 format 함수 테스트가 커버."""
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    panel = m.ManagementPanel()
    assert "없음" in panel.keyword_registry_view.toPlainText()


# --------------------------------------------------- D-045: 세션 컨텍스트 로그

def test_load_session_context_log_missing_file_returns_empty(tmp_path):
    assert m.load_session_context_log(tmp_path / "no-such.json") == []


def test_format_session_context_log_text_empty_and_recent_first():
    assert "없음" in m.format_session_context_log_text([])
    entries = [
        {"timestamp": "2026-08-14 10:00:00", "matchedLabel": "a", "relatedCount": 0, "otherRootsCount": 4},
        {"timestamp": "2026-08-14 10:05:00", "matchedLabel": "b", "relatedCount": 1, "otherRootsCount": 4},
    ]
    text = m.format_session_context_log_text(entries)
    assert text.index("b") < text.index("a")  # 최신이 위로


def test_management_panel_shows_session_context_log(isolated_registry, isolated_qsettings):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    panel = m.ManagementPanel()
    assert "없음" in panel.session_context_log_view.toPlainText()


# --------------------------------------------- D-076: 분류 파이프라인 벤치마크

def test_format_orchestration_log_text_empty_and_recent_first():
    assert "없음" in m.format_orchestration_log_text([])
    runs = [
        {"ranAt": "2026-08-23 10:00:00", "queryPreview": "첫번째", "totalElapsedMs": 1.0,
         "topCandidate": {"rootLabel": "a", "score": 0.5}},
        {"ranAt": "2026-08-23 10:05:00", "queryPreview": "두번째", "totalElapsedMs": 2.0,
         "topCandidate": {"rootLabel": "b", "score": 0.7}},
    ]
    text = m.format_orchestration_log_text(runs)
    assert text.index("두번째") < text.index("첫번째")  # 최신이 위로
    assert "2.0ms" in text and "b(0.7)" in text


def test_format_orchestration_log_text_handles_no_top_candidate():
    runs = [{"ranAt": "2026-08-23 10:00:00", "queryPreview": "x", "totalElapsedMs": 0.5, "topCandidate": None}]
    assert "후보 없음" in m.format_orchestration_log_text(runs)


def test_management_panel_shows_empty_orchestration_log(isolated_registry, isolated_qsettings):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    panel = m.ManagementPanel()
    assert "없음" in panel.orchestration_log_view.toPlainText()


# --------------------------------------------- D-093: 분류 피드백 이력(O-012)

def test_format_proposals_text_empty():
    assert "없음" in m.format_proposals_text([], {})


def test_format_proposals_text_shows_decision_and_trust_badge_recent_first():
    proposals = [
        {"decidedAt": "2026-09-04 10:00:00", "rootLabel": "a", "score": 0.5,
         "decision": "approved", "contentPreview": "첫번째 내용"},
        {"decidedAt": "2026-09-04 10:05:00", "rootLabel": "b", "score": 0.7,
         "decision": "cancelled", "contentPreview": "두번째 내용"},
    ]
    trust_state = {"a": {"trusted": True, "streak": 5}}
    text = m.format_proposals_text(proposals, trust_state)
    assert text.index("두번째") < text.index("첫번째")  # 최신이 위로
    assert "✔승인" in text and "a(0.5)" in text and "✅신뢰됨" in text
    assert "✘취소" in text and "b(0.7)" in text


def test_management_panel_shows_empty_proposals(isolated_registry, isolated_qsettings):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    panel = m.ManagementPanel()
    assert "없음" in panel.proposals_view.toPlainText()


def test_management_panel_shows_proposals_after_record_decision(isolated_registry, isolated_qsettings):
    """GUI 승인 버튼이 부르는 것과 같은 함수(router_proposals.record_decision)를
    직접 호출한 뒤 refresh()가 반영하는지 — MCP record_classification_feedback
    (D-092)도 내부적으로 이 함수를 그대로 위임하므로 같은 경로가 검증된다."""
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    router_proposals.record_decision(
        {"rootLabel": "a", "rootPath": "C:\\a", "score": 0.5, "reason": "테스트"}, "내용", "approved"
    )
    panel = m.ManagementPanel()
    text = panel.proposals_view.toPlainText()
    assert "없음" not in text
    assert "a(0.5)" in text


def test_format_watchdog_log_text_empty():
    assert "없음" in m.format_watchdog_log_text([])


def test_format_watchdog_log_text_shows_findings_with_evidence():
    runs = [{
        "ranAt": "2026-08-28 09:00:00",
        "checkedRoots": 7,
        "checkedLabeledFolders": 2,
        "newFindingsCount": 1,
        "toastFired": True,
        "findings": [{
            "targetType": "root",
            "targetLabel": "flutter_App",
            "actionType": "create_readme",
            "note": "README.md 없음",
            "evidence": {"searchedPaths": ["a", "b"]},
        }],
    }]
    text = m.format_watchdog_log_text(runs)
    assert "flutter_App" in text
    assert "README.md 없음" in text
    assert "searchedPaths" in text  # 근거가 그대로 노출됨
    assert "🔔" in text  # 토스트 발생 표시


def test_format_watchdog_log_text_recent_first():
    runs = [
        {"ranAt": "2026-08-28 09:00:00", "checkedRoots": 1, "checkedLabeledFolders": 0,
         "newFindingsCount": 0, "toastFired": False, "findings": []},
        {"ranAt": "2026-08-28 10:00:00", "checkedRoots": 1, "checkedLabeledFolders": 0,
         "newFindingsCount": 0, "toastFired": False, "findings": []},
    ]
    text = m.format_watchdog_log_text(runs)
    assert text.index("10:00:00") < text.index("09:00:00")  # 최신이 위로


def test_format_watchdog_log_text_shows_error(tmp_path):
    """D-096 — 스캔이 예외로 실패해도(findings/toast 없이) error 필드가
    있으면 그 사실이 로그 텍스트에 드러나야 한다 — 전엔 이 경우 로그
    자체가 안 남아 무인 실행 실패가 조용히 사라졌음."""
    runs = [{
        "ranAt": "2026-09-04 09:00:00",
        "checkedRoots": 0,
        "checkedLabeledFolders": 0,
        "newFindingsCount": 0,
        "toastFired": False,
        "findings": [],
        "error": "RegistryConflictError: 레지스트리가 마지막으로 읽은 이후 다른 곳에서 바뀌었습니다.",
    }]
    text = m.format_watchdog_log_text(runs)
    assert "❌" in text
    assert "RegistryConflictError" in text


def test_management_panel_shows_empty_watchdog_log(isolated_registry, isolated_qsettings):
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    panel = m.ManagementPanel()
    assert "없음" in panel.watchdog_log_view.toPlainText()


def test_management_panel_shows_watchdog_log_after_run(isolated_registry, isolated_qsettings, tmp_path, monkeypatch):
    """실제로 ssot_background_watchdog.main()을 한 번 돌리고, refresh()가
    그 결과를 워치독 로그 뷰에 반영하는지 확인 — 다른 로그뷰들과 동일한
    "실제 코드 실행 후 화면 반영" 검증 기준(D-076). send_toast는 몽키패치
    (실제 OS 토스트가 테스트 중 뜨는 걸 방지)."""
    import ssot_background_watchdog as watchdog

    missing_root = tmp_path / "gone"
    m.save_roots([{"label": "a", "path": str(missing_root)}])
    monkeypatch.setenv("SSOT_REGISTRY_PATH", str(isolated_registry))
    monkeypatch.setattr(watchdog, "send_toast", lambda title, body: None)

    watchdog.main()

    panel = m.ManagementPanel()
    text = panel.watchdog_log_view.toPlainText()
    assert "없음" not in text
    assert "a" in text


def test_run_benchmark_empty_input_shows_hint_without_starting_worker(isolated_registry, isolated_qsettings):
    panel = m.ManagementPanel()
    panel.bench_input.setText("   ")
    panel.run_benchmark()
    assert "입력" in panel.bench_result_view.toPlainText()
    assert panel.classification_worker is None


def test_run_benchmark_runs_real_pipeline_and_shows_timings(tmp_path, isolated_registry, isolated_qsettings):
    """2026-08-23(D-076) — "샌드박스가 아니라 실제 등록 데이터로 실행"이
    핵심 설계 판단이라, 이 테스트도 진짜 orchestrate()를 QThread로 돌리고
    (SaveDocumentDialog와 동일한 wait()+processEvents() 패턴, D-051) 결과가
    실제로 화면과 로그 뷰 둘 다에 반영되는지 확인한다."""
    root_dir = tmp_path / "flutter_App"
    root_dir.mkdir()
    m.save_roots([{"label": "flutter_App", "path": str(root_dir), "scope": "플러터 앱 개발", "referenceCondition": ""}])

    panel = m.ManagementPanel()
    panel.bench_input.setText("플러터 앱 개발 관련 메모")
    panel.run_benchmark()
    assert panel.classification_worker is not None
    assert not panel.bench_run_btn.isEnabled()  # 실행 중엔 버튼 비활성화
    panel.classification_worker.wait()
    QApplication.processEvents()

    result_text = panel.bench_result_view.toPlainText()
    assert "structured" in result_text  # 스테이지 이름
    assert "ms" in result_text
    assert panel.bench_run_btn.isEnabled()
    assert panel.classification_worker is None
    # refresh()가 오케스트레이션 로그 뷰도 같이 새로고침했는지
    assert "없음" not in panel.orchestration_log_view.toPlainText()


# find_index_files/pick_canonical_index_file 테스트는 router_registry.py로
# 이관됨(D-071) — test_router_registry.py 참고.


# -------------------------------------------------------------------- D-022: UI

def test_toolbar_icons_resolve(qapp):
    style = qapp.style()
    for sp in (
        QStyle.SP_FileDialogNewFolder, QStyle.SP_TrashIcon, QStyle.SP_BrowserReload,
        QStyle.SP_DialogApplyButton, QStyle.SP_DriveFDIcon, QStyle.SP_FileDialogDetailedView,
    ):
        assert not style.standardIcon(sp).isNull()


def test_ssot_explorer_instantiates_with_expected_shortcuts(isolated_registry, isolated_qsettings):
    win = m.SSOTExplorer()
    try:
        assert win.windowTitle() == "SSOT Explorer"
        assert hasattr(win, "_remove_root_at")
        assert hasattr(win, "on_delete_key")
        shortcuts = [a.shortcut() for a in win.actions()]
        assert QKeySequence("Ctrl+F") in shortcuts
        tree_shortcuts = [a.shortcut() for a in win.tree.actions()]
        from PySide6.QtCore import Qt
        assert QKeySequence(Qt.Key_Delete) in tree_shortcuts
        win.refresh_tree()  # 예외 없어야 함
    finally:
        win.close()  # closeEvent가 isolated_qsettings로 저장 — 실제 레지스트리 안 건드림


# ------------------------------------------------------- D-047: 개발자 탭 승격

def test_management_panel_is_a_persistent_tab(isolated_registry, isolated_qsettings):
    """모달 다이얼로그였다가 상시 탭으로 승격(D-047, 사용자 요청) — 탭
    2개("탐색기"/"개발자")가 항상 존재하고, 개발자 탭 내용이 ManagementPanel
    인스턴스인지 확인."""
    win = m.SSOTExplorer()
    try:
        assert win.tabs.count() == 2
        assert win.tabs.tabText(0) == "탐색기"
        assert win.tabs.tabText(1) == "개발자"
        assert win.tabs.widget(1) is win.management_panel
    finally:
        win.close()


def test_switching_to_developer_tab_refreshes_panel(isolated_registry, isolated_qsettings, monkeypatch):
    """탭을 볼 때마다 최신 상태를 보여줘야 한다(뒤에서 Inbox 감시/라우터가
    계속 데이터를 쌓을 수 있으므로) — refresh()가 실제로 호출되는지."""
    win = m.SSOTExplorer()
    try:
        calls = []
        monkeypatch.setattr(win.management_panel, "refresh", lambda: calls.append(1))
        win.tabs.setCurrentIndex(1)
        assert calls == [1]
    finally:
        win.close()


def test_open_management_switches_to_developer_tab(isolated_registry, isolated_qsettings):
    """툴바 버튼 하위호환 — 이제 모달을 안 열고 탭 전환만 한다."""
    win = m.SSOTExplorer()
    try:
        win.tabs.setCurrentIndex(0)
        win.open_management()
        assert win.tabs.currentWidget() is win.management_panel
    finally:
        win.close()


# --------------------------------------------------- D-057: 개발자 모드 토글

def test_developer_tab_hidden_when_registry_says_off(isolated_registry, isolated_qsettings):
    """레지스트리에 developerMode: false가 이미 있으면 시작부터 탭이 안
    붙어야 한다(O-010 재논의 — 웹서빙 대신 이 토글로 대체)."""
    router_proposals.set_developer_mode(False, isolated_registry)
    win = m.SSOTExplorer()
    try:
        assert win.tabs.count() == 1
        assert win.tabs.tabText(0) == "탐색기"
        assert win.dev_mode_action.isChecked() is False
        assert win.manage_action.isEnabled() is False
    finally:
        win.close()


def test_toggling_developer_mode_off_removes_tab_and_persists(isolated_registry, isolated_qsettings):
    win = m.SSOTExplorer()
    try:
        assert win.tabs.count() == 2  # 기본값 True로 시작
        win.dev_mode_action.setChecked(False)
        assert win.tabs.count() == 1
        assert win.tabs.tabText(0) == "탐색기"
        assert win.manage_action.isEnabled() is False
        assert router_proposals.is_developer_mode(m.REGISTRY_PATH) is False  # 레지스트리에도 반영
    finally:
        win.close()


def test_toggling_developer_mode_back_on_restores_same_panel_instance(isolated_registry, isolated_qsettings):
    """탭을 뗐다 다시 붙여도 ManagementPanel 인스턴스는 그대로라 상태(예:
    스크롤 위치 등)를 안 잃는다."""
    win = m.SSOTExplorer()
    try:
        panel = win.management_panel
        win.dev_mode_action.setChecked(False)
        win.dev_mode_action.setChecked(True)
        assert win.tabs.count() == 2
        assert win.tabs.widget(1) is panel
        assert win.manage_action.isEnabled() is True
    finally:
        win.close()


# ------------------------------------------------------------- D-042: Inbox 감시

def test_toggle_inbox_watcher_starts_and_stops(isolated_registry, isolated_qsettings, tmp_path, monkeypatch):
    win = m.SSOTExplorer()
    try:
        monkeypatch.setattr(m.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path)))
        win.toggle_inbox_watcher()
        assert win.inbox_watcher_thread is not None
        assert win.inbox_watch_action.text() == "Inbox 감시 중지"

        win.toggle_inbox_watcher()
        assert win.inbox_watcher_thread is None
        assert win.inbox_watch_action.text() == "Inbox 감시 시작"
    finally:
        win.close()


def test_toggle_inbox_watcher_cancelled_dialog_does_nothing(isolated_registry, isolated_qsettings, monkeypatch):
    win = m.SSOTExplorer()
    try:
        monkeypatch.setattr(m.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: ""))
        win.toggle_inbox_watcher()
        assert win.inbox_watcher_thread is None
    finally:
        win.close()


def test_on_inbox_file_detected_shows_status_message(isolated_registry, isolated_qsettings):
    win = m.SSOTExplorer()
    try:
        win._on_inbox_file_detected("C:\\inbox", "new.md")
        assert "new.md" in win.statusBar().currentMessage()
    finally:
        win.close()


def test_format_watcher_log_text_empty_and_recent_first():
    assert "없음" in m.format_watcher_log_text([])
    events = [
        {"timestamp": "2026-08-14 10:00:00", "watchDir": "C:\\in", "fileName": "a.md"},
        {"timestamp": "2026-08-14 10:00:05", "watchDir": "C:\\in", "fileName": "b.md"},
    ]
    text = m.format_watcher_log_text(events)
    assert text.index("b.md") < text.index("a.md")  # 최신이 위로


# ----------------------------------------------------------- O-002: 컨텍스트메뉴

def test_context_menu_has_claude_code_launcher_action():
    """정적 소스 확인 — QMenu는 실제로 우클릭 이벤트를 흉내내기보다, 액션과
    커맨드가 소스에 실제로 존재하는지 확인하는 쪽이 이 케이스에선 더 안정적."""
    src = Path(__file__).with_name("main.py").read_text(encoding="utf-8")
    assert 'act_claude = menu.addAction("여기서 Claude Code 실행")' in src
    assert '"cd /d {folder} && claude"' in src


# ------------------------------------------------------------- D-025: 로깅 인프라

def test_logger_is_configured():
    assert isinstance(m.log, logging.Logger)
    assert m.log.name == "ssot_explorer"
    # StreamHandler + FileHandler 둘 다 붙어있어야 함(파일 로그 없인
    # --windowed exe에서 사후진단이 안 됨)
    handler_types = {type(h).__name__ for h in m.log.handlers}
    assert "StreamHandler" in handler_types


def test_install_crash_logging_sets_custom_excepthook():
    original = sys.excepthook
    try:
        m._install_crash_logging()
        assert sys.excepthook is not original
    finally:
        sys.excepthook = original


def test_excepthook_logs_and_shows_dialog_without_blocking(monkeypatch):
    """QMessageBox.critical은 실제로 부르면 모달로 블로킹되므로 mock으로
    대체 — 훅이 로그 기록 + 다이얼로그 호출 둘 다 실제로 하는지만 확인."""
    logged = []
    monkeypatch.setattr(m.log, "error", lambda *a, **k: logged.append((a, k)))
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *a, **k: shown.append((a, k))))

    original = sys.excepthook
    try:
        m._install_crash_logging()
        try:
            raise ValueError("test-boom")
        except ValueError:
            sys.excepthook(*sys.exc_info())
        assert logged, "미처리 예외가 log.error로 기록돼야 함"
        assert shown, "미처리 예외가 QMessageBox.critical로 사용자에게 보여야 함"
    finally:
        sys.excepthook = original


# ------------------------------------------------------- D-028: 관계 + 전체탐색기

# 2026-08-21(D-072) — 아래 5개는 Windows 드라이브 문자(`C:\` 등)를 하드
# 코딩으로 가정한다(get_available_drives 자체가 Windows 전용, main.py:511
# 참고) — POSIX(Linux CI)에서는 `Path("C:\\a\\b")`가 백슬래시를 구분자로
# 안 취급해서 완전히 다르게 파싱되므로, 실제 제품 버그가 아니라 테스트가
# 애초에 이 앱의 배포 대상(Windows 데스크톱)만 가정하고 짜여 있는 것 —
# GitHub Actions(ubuntu-latest)에서 처음 pytest를 끝까지 돌려보고서야
# 드러남(그 전엔 CI가 libEGL 부재로 이 지점까지 못 갔음).
_WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows 드라이브 문자(C:\\ 등)를 하드코딩으로 가정 — POSIX에서는 의미 없음",
)


@_WINDOWS_ONLY
def test_get_available_drives_includes_current_drive():
    drives = m.get_available_drives()
    current_drive = Path(__file__).drive + "\\"  # 예: "C:\\"
    assert current_drive in drives


@_WINDOWS_ONLY
def test_is_or_under_matches_equal_and_descendant_but_not_unrelated():
    base = Path("C:\\a\\b")
    assert m._is_or_under(base, base)  # 자기 자신
    assert m._is_or_under(Path("C:\\a\\b\\c"), base)  # 하위
    assert not m._is_or_under(Path("C:\\a\\x"), base)  # 무관
    assert not m._is_or_under(Path("C:\\a"), base)  # 상위(반대 방향은 매치 안 함)


@_WINDOWS_ONLY
def test_find_relations_for_path_matches_from_side():
    relations = [{"fromPath": "C:\\x", "toPath": "C:\\y", "reason": "테스트", "bidirectional": True}]
    matches = m.find_relations_for_path(Path("C:\\x\\sub"), relations)
    assert len(matches) == 1
    assert matches[0]["otherPath"] == "C:\\y"
    assert matches[0]["direction"] == "from"


def test_find_relations_for_path_matches_to_side_when_bidirectional():
    relations = [{"fromPath": "C:\\x", "toPath": "C:\\y", "reason": "테스트", "bidirectional": True}]
    matches = m.find_relations_for_path(Path("C:\\y"), relations)
    assert len(matches) == 1
    assert matches[0]["otherPath"] == "C:\\x"
    assert matches[0]["direction"] == "to"


def test_find_relations_for_path_ignores_to_side_when_not_bidirectional():
    relations = [{"fromPath": "C:\\x", "toPath": "C:\\y", "reason": "단방향", "bidirectional": False}]
    assert m.find_relations_for_path(Path("C:\\y"), relations) == []
    assert len(m.find_relations_for_path(Path("C:\\x"), relations)) == 1


def test_find_relations_for_path_no_match_returns_empty():
    relations = [{"fromPath": "C:\\x", "toPath": "C:\\y", "reason": "테스트", "bidirectional": True}]
    assert m.find_relations_for_path(Path("C:\\completely\\unrelated"), relations) == []


def test_load_relations_defaults_bidirectional_true(isolated_registry):
    isolated_registry.write_text(
        json.dumps({
            "roots": [],
            "relations": [{"fromPath": "C:\\x", "toPath": "C:\\y", "reason": "필드 생략 테스트"}],
        }),
        encoding="utf-8",
    )
    m.load_roots()  # D-069 이전에는 해시를 직접 셔드했는데, 이제 해시 추적은 router_registry 내부에 있어 실제 load_roots() 호출로 기준선을 잡는다(실제 사용과 동일한 경로).
    relations = m.load_relations()
    assert relations[0]["bidirectional"] is True


def test_save_roots_preserves_relations(isolated_registry):
    """D-020 sharedDocs 보존 회귀와 같은 패턴 — relations도 roots만 저장할 때
    같이 사라지면 안 됨."""
    isolated_registry.write_text(
        json.dumps({
            "roots": [],
            "relations": [{"fromPath": "C:\\x", "toPath": "C:\\y", "reason": "보존 확인용"}],
        }),
        encoding="utf-8",
    )
    m.load_roots()  # D-069 이전에는 해시를 직접 셔드했는데, 이제 해시 추적은 router_registry 내부에 있어 실제 load_roots() 호출로 기준선을 잡는다(실제 사용과 동일한 경로).
    m.save_roots([{"label": "a", "path": "C:\\a"}])
    payload = json.loads(isolated_registry.read_text(encoding="utf-8"))
    assert payload["relations"] == [{"fromPath": "C:\\x", "toPath": "C:\\y", "reason": "보존 확인용"}]


@_WINDOWS_ONLY
def test_populate_roots_adds_drive_section_without_crashing_reveal(isolated_registry, isolated_qsettings):
    """구분선(경로데이터 없음)이 섞여도 reveal_path가 안 죽는지 — D-028 도입
    중 실제로 발견해서 고친 버그의 회귀 테스트."""
    win = m.SSOTExplorer()
    try:
        # 등록된 루트 0개 + 구분선 1개 + 드라이브 N개가 최상위에 있어야 함
        assert win.tree.topLevelItemCount() >= 2
        # 존재하지 않는 경로라 실제로 못 찾지만, 예외 없이 조용히 리턴돼야 함
        win.reveal_path("C:\\definitely-does-not-exist-xyz")
    finally:
        win.close()


@_WINDOWS_ONLY
def test_populate_labeled_folders_adds_separator_and_items(isolated_registry, isolated_qsettings, tmp_path):
    """D-073 후속(유기적 확장) — labeledFolders[]가 트리에 실제로 보이는지.
    빈 경우엔 구분선조차 없어야 한다(불필요한 빈 섹션 노출 방지)."""
    folder = tmp_path / "labeled-a"
    folder.mkdir()
    import router_registry as rr
    rr.add_labeled_folder({"label": "labeled-a", "path": str(folder)}, m.REGISTRY_PATH)

    win = m.SSOTExplorer()
    try:
        labels = [win.tree.topLevelItem(i).text(0) for i in range(win.tree.topLevelItemCount())]
        assert any("라벨 폴더" in label for label in labels)
        assert "labeled-a" in labels
    finally:
        win.close()


@_WINDOWS_ONLY
def test_populate_labeled_folders_skipped_when_empty(isolated_registry, isolated_qsettings):
    win = m.SSOTExplorer()
    try:
        labels = [win.tree.topLevelItem(i).text(0) for i in range(win.tree.topLevelItemCount())]
        assert not any("라벨 폴더" in label for label in labels)
    finally:
        win.close()


@_WINDOWS_ONLY
def test_labeled_folder_item_flags_due_audit_with_warning_color(isolated_registry, isolated_qsettings, tmp_path):
    from datetime import date, timedelta

    from PySide6.QtGui import QColor

    folder = tmp_path / "labeled-b"
    folder.mkdir()
    import router_registry as rr
    old = (date.today() - timedelta(days=40)).strftime("%Y-%m-%d")
    rr.add_labeled_folder({"label": "labeled-b", "path": str(folder), "lastAudited": old}, m.REGISTRY_PATH)

    win = m.SSOTExplorer()
    try:
        item = next(
            win.tree.topLevelItem(i) for i in range(win.tree.topLevelItemCount())
            if win.tree.topLevelItem(i).text(0) == "labeled-b"
        )
        assert item.foreground(0).color() == QColor("#C6631A")
        assert "감사" in item.toolTip(0)
    finally:
        win.close()


@_WINDOWS_ONLY
def test_labeled_folder_item_reports_missing_path(isolated_registry, isolated_qsettings, tmp_path):
    missing = tmp_path / "does-not-exist"
    import router_registry as rr
    rr.add_labeled_folder({"label": "gone", "path": str(missing)}, m.REGISTRY_PATH)

    win = m.SSOTExplorer()
    try:
        item = next(
            win.tree.topLevelItem(i) for i in range(win.tree.topLevelItemCount())
            if win.tree.topLevelItem(i).text(0) == "gone"
        )
        assert "경로가 존재하지 않음" in item.toolTip(0)
    finally:
        win.close()


@_WINDOWS_ONLY
def test_update_relations_panel_shows_and_hides(isolated_registry, isolated_qsettings, monkeypatch):
    monkeypatch.setattr(
        m, "load_relations",
        lambda: [{"fromPath": "C:\\x", "toPath": "C:\\y", "reason": "패널 테스트", "bidirectional": True}],
    )
    win = m.SSOTExplorer()
    win.show()  # isVisible()은 실제로 show()된 창이어야 의미 있게 반영됨
    try:
        win.update_relations_panel(Path("C:\\x\\sub"))
        assert win.relations_list.isVisible()
        assert win.relations_list.count() == 1
        assert win.relations_list.item(0).data(Qt.UserRole) == "C:\\y"

        win.update_relations_panel(Path("C:\\completely\\unrelated"))
        assert not win.relations_list.isVisible()
        assert win.relations_list.count() == 0
    finally:
        win.close()


# ------------------------------------------------- D-066: 뷰어 렌더링(on_selection_changed)
#
# D-001부터 "트리 뷰 + CLAUDE.md/README.md 뷰어"가 이 앱의 존재 이유였는데,
# 그 뷰어가 실제로 뭘 보여주는지(on_selection_changed)는 지금까지 테스트가
# 0개였다(2026-08-19, Part1 진단 아티팩트에서 지적받은 "Qt 렌더링 자체를
# 겨냥한 테스트가 구조적으로 없다"는 약점의 가장 핵심적인 사례). 픽셀
# 스크린샷 diff는 폰트 렌더링 차이로 환경마다 깨지기 쉬워서(false positive
# 위험) 이 프로젝트의 "낮은 비용/결정적 테스트" 원칙(D-024)에 안 맞는다 —
# 대신 뷰어에 실제로 어떤 텍스트가 들어갔는지(toPlainText/toMarkdown)를
# 확인하는 속성 기반 테스트로 커버한다.

def _find_tree_item(tree, target: Path):
    for i in range(tree.topLevelItemCount()):
        item = tree.topLevelItem(i)
        data = item.data(0, Qt.UserRole)
        if data and Path(data) == target:
            return item
    return None


def test_on_selection_changed_hints_when_registered_root_has_no_index_files(isolated_registry, isolated_qsettings, tmp_path):
    """등록된 루트는 앱 시작 시 _ensure_all_roots_initialized()(D-031,
    RootInitWorker)가 자동으로 init CLAUDE.md를 만든다 — "아예 없는 상태"를
    보려면 그 배경 작업이 끝나길 기다린 뒤(_wait_for_root_init) 일부러
    지워서 재현해야 한다(안 그러면 타이밍에 따라 있다/없다가 갈리는
    비결정적 테스트가 됨 — 처음 버전이 실제로 이렇게 flaky했다)."""
    root_dir = tmp_path / "empty_root"
    root_dir.mkdir()
    m.save_roots([{"label": "empty_root", "path": str(root_dir), "referenceCondition": ""}])
    win = m.SSOTExplorer()
    try:
        win.root_init_worker.wait()
        QApplication.processEvents()
        (root_dir / "CLAUDE.md").unlink(missing_ok=True)  # 자동 init 결과 되돌려서 "없음" 상태 재현
        item = _find_tree_item(win.tree, root_dir)
        assert item is not None
        win.tree.setCurrentItem(item)
        win.on_selection_changed()
        text = win.viewer.toPlainText()
        assert "CLAUDE.md/README.md가 없습니다" in text
        assert "선택 루트 CLAUDE.md 동기화" in text  # 등록된 루트 전용 힌트(D-001 뷰어 계약)
    finally:
        win.close()


def test_on_selection_changed_hints_differently_for_unregistered_folder(isolated_registry, isolated_qsettings, tmp_path):
    """등록 안 된 폴더는 다른 힌트(자동 생성 대상 아님)를 보여줘야 한다 —
    on_selection_changed의 is_root 분기 회귀 테스트."""
    root_dir = tmp_path / "registered_root"
    root_dir.mkdir()
    sub_dir = root_dir / "unregistered_sub"
    sub_dir.mkdir()
    m.save_roots([{"label": "registered_root", "path": str(root_dir), "referenceCondition": ""}])
    win = m.SSOTExplorer()
    try:
        win.on_item_expanded(_find_tree_item(win.tree, root_dir))
        item = _find_tree_item_recursive(win.tree, sub_dir)
        assert item is not None
        win.tree.setCurrentItem(item)
        win.on_selection_changed()
        text = win.viewer.toPlainText()
        assert "직접 작성하거나 Claude Code에게 요청하세요" in text
        assert "선택 루트 CLAUDE.md 동기화" not in text
    finally:
        win.close()


def test_on_selection_changed_renders_single_index_file_as_markdown(isolated_registry, isolated_qsettings, tmp_path):
    root_dir = tmp_path / "doc_root"
    root_dir.mkdir()
    (root_dir / "CLAUDE.md").write_text("# 이 루트 인덱스\n\n인덱싱 전용 문서.", encoding="utf-8")
    m.save_roots([{"label": "doc_root", "path": str(root_dir), "referenceCondition": ""}])
    win = m.SSOTExplorer()
    try:
        item = _find_tree_item(win.tree, root_dir)
        win.tree.setCurrentItem(item)
        win.on_selection_changed()
        text = win.viewer.toPlainText()
        assert "CLAUDE.md" in text
        assert "이 루트 인덱스" in text
        assert "인덱싱 전용 문서" in text
        assert "---" not in text  # 파일 하나뿐이면 구분선 없어야 함
    finally:
        win.close()


def test_on_selection_changed_shows_both_index_files_separated(isolated_registry, isolated_qsettings, tmp_path):
    root_dir = tmp_path / "doc_root2"
    root_dir.mkdir()
    (root_dir / "CLAUDE.md").write_text("클로드용 인덱스 내용", encoding="utf-8")
    (root_dir / "README.md").write_text("리드미 실제 규칙 내용", encoding="utf-8")
    m.save_roots([{"label": "doc_root2", "path": str(root_dir), "referenceCondition": ""}])
    win = m.SSOTExplorer()
    try:
        item = _find_tree_item(win.tree, root_dir)
        win.tree.setCurrentItem(item)
        win.on_selection_changed()
        text = win.viewer.toPlainText()
        assert "클로드용 인덱스 내용" in text
        assert "리드미 실제 규칙 내용" in text
        # "---"는 마크다운 수평선이라 렌더링되면 평문에는 안 남는다(정상
        # 동작 — 렌더러가 실제로 수평선으로 바꿨다는 뜻) — 원본 마크다운
        # 소스로 왕복하는 toMarkdown()에서 구분선 존재를 확인한다(Qt가
        # "---"를 "- - -"로 정규화해서 왕복시킴 — 실측 확인).
        assert "- - -" in win.viewer.toMarkdown()
    finally:
        win.close()


def test_on_selection_changed_for_file_shows_double_click_hint(isolated_registry, isolated_qsettings, tmp_path):
    root_dir = tmp_path / "file_root"
    root_dir.mkdir()
    (root_dir / "CLAUDE.md").write_text("인덱스", encoding="utf-8")
    plain_file = root_dir / "notes.txt"
    plain_file.write_text("아무 파일", encoding="utf-8")
    m.save_roots([{"label": "file_root", "path": str(root_dir), "referenceCondition": ""}])
    win = m.SSOTExplorer()
    try:
        win.on_item_expanded(_find_tree_item(win.tree, root_dir))
        item = _find_tree_item_recursive(win.tree, plain_file)
        assert item is not None
        win.tree.setCurrentItem(item)
        win.on_selection_changed()
        text = win.viewer.toPlainText()
        assert "더블클릭하면 기본 프로그램으로 엽니다" in text
        assert win.current_folder is None  # 파일 선택 시 current_folder는 클리어돼야 함(동기화 대상 판단 기준)
    finally:
        win.close()


def _find_tree_item_recursive(tree, target: Path):
    for i in range(tree.topLevelItemCount()):
        found = _search_item_recursive(tree.topLevelItem(i), target)
        if found is not None:
            return found
    return None


def _search_item_recursive(item, target: Path):
    data = item.data(0, Qt.UserRole)
    if data and Path(data) == target:
        return item
    for i in range(item.childCount()):
        found = _search_item_recursive(item.child(i), target)
        if found is not None:
            return found
    return None


# --------------------------------------------------- D-029: 새 문서 저장(라우터)

def _run_classification_sync(dlg):
    """D-051(H-008) — run_classification()이 이제 QThread 배경작업(D-013
    SearchWorker와 같은 패턴)이라, 테스트에서는 워커가 끝나길 기다린 뒤
    큐잉된 result_ready 신호를 processEvents()로 직접 배달해야 dlg.
    candidates에 결과가 반영된다(그래야 기존 동기 호출 시절과 같은
    어서션을 그대로 쓸 수 있음)."""
    dlg.run_classification()
    dlg.worker.wait()
    QApplication.processEvents()


def test_save_document_dialog_run_classification_populates_candidates(tmp_path):
    root_dir = tmp_path / "flutter_App"
    root_dir.mkdir()
    roots = [{"label": "flutter_App", "path": str(root_dir), "scope": "플러터 앱 개발", "referenceCondition": ""}]
    dlg = m.SaveDocumentDialog(roots)
    try:
        dlg.content_edit.setPlainText("플러터 앱 개발 관련 메모")
        _run_classification_sync(dlg)
        assert dlg.candidates_list.count() == 1
        assert dlg.candidates[0]["rootLabel"] == "flutter_App"
    finally:
        dlg.close()


def test_run_classification_does_not_block_ui_thread(tmp_path):
    """D-051(H-008) 핵심 회귀 — run_classification() 호출 직후(워커가 아직
    안 끝났을 시점)엔 결과가 비어있고 버튼이 비활성화 상태여야 진짜로
    배경 스레드에서 도는 것. 이 어서션이 없으면 실수로 다시 동기 호출로
    되돌려도(H-008 재발) 다른 테스트들은 processEvents()가 어차피 결과를
    채워줘서 못 잡는다."""
    root_dir = tmp_path / "flutter_App"
    root_dir.mkdir()
    roots = [{"label": "flutter_App", "path": str(root_dir), "scope": "플러터 앱 개발", "referenceCondition": ""}]
    dlg = m.SaveDocumentDialog(roots)
    try:
        dlg.content_edit.setPlainText("플러터 앱 개발 관련 메모")
        dlg.run_classification()
        assert dlg.worker is not None
        assert dlg.candidates == []  # 워커가 아직 결과를 emit 안 함
        assert dlg.classify_btn.isEnabled() is False
        assert "분류 중" in dlg.status_label.text()

        dlg.worker.wait()
        QApplication.processEvents()
        assert dlg.candidates_list.count() == 1
        assert dlg.classify_btn.isEnabled() is True
    finally:
        dlg.close()


def test_reject_while_classification_running_does_not_crash(tmp_path):
    """워커가 아직 도는 중에 다이얼로그를 닫아도(X버튼/취소) 이미 파괴된
    위젯에 신호가 배달되며 죽지 않아야 한다 — _stop_worker()가 신호를
    먼저 끊고 기다리는지 실측."""
    root_dir = tmp_path / "flutter_App"
    root_dir.mkdir()
    roots = [{"label": "flutter_App", "path": str(root_dir), "scope": "플러터 앱 개발", "referenceCondition": ""}]
    dlg = m.SaveDocumentDialog(roots)
    dlg.content_edit.setPlainText("플러터 앱 개발 관련 메모")
    dlg.run_classification()
    dlg.reject()  # 워커가 아직 도는 중일 가능성 높음(kiwipiepy 콜드인잇 ~1.4초)
    assert dlg.worker.isRunning() is False  # _stop_worker()가 끝날 때까지 기다렸어야 함


def test_save_document_dialog_no_candidates_shows_hint(tmp_path):
    root_dir = tmp_path / "x"
    root_dir.mkdir()
    roots = [{"label": "x", "path": str(root_dir), "scope": "전혀다른주제", "referenceCondition": ""}]
    dlg = m.SaveDocumentDialog(roots)
    try:
        # D-033/D-034: 명사가 4개 이상은 있어야 needs_clarification(너무
        # 짧음) 분기로 안 새고, 등록 루트와는 진짜 무관한 실제 단어 문장.
        dlg.content_edit.setPlainText("고양이와 강아지와 물고기와 새와 토끼 이야기")
        _run_classification_sync(dlg)
        assert dlg.candidates_list.count() == 0
        assert "후보가 없습니다" in dlg.status_label.text()
    finally:
        dlg.close()


def test_save_document_dialog_save_writes_file_and_records_approved(tmp_path, monkeypatch):
    # QMessageBox.information은 실제로 부르면 모달로 블로킹된다 — mock 필수
    # (D-025에서 이미 겪은 것과 같은 함정, 여기서도 빠뜨렸다가 테스트가
    # 멈춰서 발견하고 고침).
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    root_dir = tmp_path / "flutter_App"
    root_dir.mkdir()
    roots = [{"label": "flutter_App", "path": str(root_dir), "scope": "플러터 앱 개발", "referenceCondition": ""}]
    dlg = m.SaveDocumentDialog(roots)
    try:
        dlg.content_edit.setPlainText("플러터 앱 개발 메모 내용")
        _run_classification_sync(dlg)
        dlg.candidates_list.setCurrentRow(0)
        dlg.filename_edit.setText("메모.md")
        dlg.save_to_selected()

        saved_file = root_dir / "메모.md"
        assert saved_file.exists()
        assert saved_file.read_text(encoding="utf-8") == "플러터 앱 개발 메모 내용"

        proposals = router_proposals.load_proposals()
        assert len(proposals) == 1
        assert proposals[0]["decision"] == "approved"
        assert proposals[0]["rootLabel"] == "flutter_App"
    finally:
        dlg.close()


def test_save_document_dialog_save_uses_live_text_after_edit(tmp_path, monkeypatch):
    """D-043(code-review 발견) — 분류 제안을 본 뒤 내용을 더 고치면, 저장은
    화면에 지금 보이는 내용을 써야 한다(예전엔 분류 시점 스냅샷을 써서
    수정분이 조용히 사라졌음)."""
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    root_dir = tmp_path / "flutter_App"
    root_dir.mkdir()
    roots = [{"label": "flutter_App", "path": str(root_dir), "scope": "플러터 앱 개발", "referenceCondition": ""}]
    dlg = m.SaveDocumentDialog(roots)
    try:
        dlg.content_edit.setPlainText("플러터 앱 개발 메모 초안")
        _run_classification_sync(dlg)
        dlg.candidates_list.setCurrentRow(0)
        dlg.content_edit.setPlainText("플러터 앱 개발 메모 — 수정된 최종본")  # 분류 후 추가 편집
        dlg.filename_edit.setText("메모.md")
        dlg.save_to_selected()

        saved_file = root_dir / "메모.md"
        assert saved_file.read_text(encoding="utf-8") == "플러터 앱 개발 메모 — 수정된 최종본"
    finally:
        dlg.close()


def test_save_document_dialog_rejects_path_traversal_filename(tmp_path):
    """D-043(code-review 발견) — 파일명에 '..'나 절대경로가 섞이면 등록된
    루트 밖에 쓰기가 새는 결함이었음(Path(root)/filename이 절대경로 우변을
    그대로 채택). 지금은 거절하고 아무것도 안 써야 한다."""
    root_dir = tmp_path / "flutter_App"
    root_dir.mkdir()
    outside_target = tmp_path / "evil.md"
    roots = [{"label": "flutter_App", "path": str(root_dir), "scope": "플러터 앱 개발", "referenceCondition": ""}]
    dlg = m.SaveDocumentDialog(roots)
    try:
        dlg.content_edit.setPlainText("플러터 앱 개발 메모")
        _run_classification_sync(dlg)
        dlg.candidates_list.setCurrentRow(0)

        dlg.filename_edit.setText("../evil.md")
        dlg.save_to_selected()
        assert not outside_target.exists()
        assert "루트" in dlg.status_label.text() or "절대경로" in dlg.status_label.text()

        dlg.filename_edit.setText(str(outside_target))  # 절대경로 자체
        dlg.save_to_selected()
        assert not outside_target.exists()
    finally:
        dlg.close()


def test_save_document_dialog_save_asks_confirmation_when_file_exists(tmp_path, monkeypatch):
    """D-100(O-021 Stage 3) 전엔 커버되지 않았던 경로 — 파일이 이미 있으면
    main_pipeline.save_new_document()가 "needs_confirmation"을 돌려주고,
    다이얼로그는 QMessageBox.question으로 물어본 뒤 No면 안 덮어써야 한다."""
    root_dir = tmp_path / "flutter_App"
    root_dir.mkdir()
    existing = root_dir / "메모.md"
    existing.write_text("기존 내용", encoding="utf-8")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.No))
    roots = [{"label": "flutter_App", "path": str(root_dir), "scope": "플러터 앱 개발", "referenceCondition": ""}]
    dlg = m.SaveDocumentDialog(roots)
    try:
        dlg.content_edit.setPlainText("플러터 앱 개발 새 내용")
        _run_classification_sync(dlg)
        dlg.candidates_list.setCurrentRow(0)
        dlg.filename_edit.setText("메모.md")
        dlg.save_to_selected()

        assert existing.read_text(encoding="utf-8") == "기존 내용"  # No라서 안 덮어씀
        assert router_proposals.load_proposals() == []
    finally:
        dlg.close()


def test_save_document_dialog_save_overwrites_on_confirmation(tmp_path, monkeypatch):
    root_dir = tmp_path / "flutter_App"
    root_dir.mkdir()
    existing = root_dir / "메모.md"
    existing.write_text("기존 내용", encoding="utf-8")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    roots = [{"label": "flutter_App", "path": str(root_dir), "scope": "플러터 앱 개발", "referenceCondition": ""}]
    dlg = m.SaveDocumentDialog(roots)
    try:
        dlg.content_edit.setPlainText("플러터 앱 개발 새 내용")
        _run_classification_sync(dlg)
        dlg.candidates_list.setCurrentRow(0)
        dlg.filename_edit.setText("메모.md")
        dlg.save_to_selected()

        assert existing.read_text(encoding="utf-8") == "플러터 앱 개발 새 내용"
        assert len(router_proposals.load_proposals()) == 1
    finally:
        dlg.close()


def test_save_document_dialog_save_without_selection_shows_warning(tmp_path):
    roots = [{"label": "x", "path": str(tmp_path), "scope": "", "referenceCondition": ""}]
    dlg = m.SaveDocumentDialog(roots)
    try:
        dlg.save_to_selected()
        assert "먼저" in dlg.status_label.text()
        assert router_proposals.load_proposals() == []
    finally:
        dlg.close()


def test_save_document_dialog_cancel_after_classification_records_cancelled(tmp_path):
    root_dir = tmp_path / "flutter_App"
    root_dir.mkdir()
    roots = [{"label": "flutter_App", "path": str(root_dir), "scope": "플러터 앱 개발", "referenceCondition": ""}]
    dlg = m.SaveDocumentDialog(roots)
    dlg.content_edit.setPlainText("플러터 앱 개발 메모")
    _run_classification_sync(dlg)
    dlg.cancel_and_close()  # reject() 호출 — 다이얼로그는 이 시점에 이미 닫힘

    proposals = router_proposals.load_proposals()
    assert len(proposals) == 1
    assert proposals[0]["decision"] == "cancelled"
    assert (root_dir / "메모.md").exists() is False  # 파일은 절대 안 써짐


def test_save_document_dialog_cancel_without_classification_records_nothing():
    roots = [{"label": "x", "path": "C:\\x", "scope": "", "referenceCondition": ""}]
    dlg = m.SaveDocumentDialog(roots)
    dlg.cancel_and_close()
    assert router_proposals.load_proposals() == []


def test_toolbar_has_save_document_action(isolated_qsettings):
    win = m.SSOTExplorer()
    try:
        assert hasattr(win, "open_save_document_dialog")
        toolbar_actions = [a for tb in win.findChildren(m.QToolBar) for a in tb.actions()]
        assert any(a.text() == "새 문서 저장" for a in toolbar_actions)
    finally:
        win.close()


# --------------------------------------------------- D-031: 루트 자동 init

def _wait_for_root_init(win):
    """H-009 — _ensure_all_roots_initialized()가 이제 RootInitWorker
    (QThread) 배경작업이라(run_classification과 동일 패턴, D-051 참고),
    __init__ 직후엔 아직 파일이 안 써져 있을 수 있다. 워커가 끝나길
    기다린 뒤 큐잉된 done 신호를 processEvents()로 배달해야 기존 동기
    호출 시절과 같은 어서션을 그대로 쓸 수 있다."""
    win.root_init_worker.wait()
    QApplication.processEvents()


def test_ensure_all_roots_initialized_creates_missing_claude_md(tmp_path, isolated_registry, isolated_qsettings):
    root_dir = tmp_path / "missing_init_root"
    root_dir.mkdir()
    m.save_roots([{"label": "missing_init_root", "path": str(root_dir), "referenceCondition": ""}])

    win = m.SSOTExplorer()  # __init__이 _ensure_all_roots_initialized()를 호출
    try:
        _wait_for_root_init(win)
        claude_path = root_dir / "CLAUDE.md"
        assert claude_path.exists()
        assert m.SYNC_MARKER in claude_path.read_text(encoding="utf-8")
    finally:
        win.close()


def test_ensure_all_roots_initialized_does_not_touch_existing_file(tmp_path, isolated_registry, isolated_qsettings):
    root_dir = tmp_path / "already_has_init"
    root_dir.mkdir()
    existing_content = "# 손으로 쓴 내용 — 절대 안 건드려야 함"
    (root_dir / "CLAUDE.md").write_text(existing_content, encoding="utf-8")
    m.save_roots([{"label": "already_has_init", "path": str(root_dir), "referenceCondition": ""}])

    win = m.SSOTExplorer()
    try:
        _wait_for_root_init(win)
        assert (root_dir / "CLAUDE.md").read_text(encoding="utf-8") == existing_content
    finally:
        win.close()


def test_ensure_all_roots_initialized_skips_nonexistent_path(isolated_registry, isolated_qsettings):
    m.save_roots([{"label": "gone", "path": "C:\\definitely-does-not-exist-xyz", "referenceCondition": ""}])
    win = m.SSOTExplorer()  # 예외 없이 조용히 건너뛰어야 함
    _wait_for_root_init(win)
    win.close()


def test_ensure_all_roots_initialized_does_not_block_ui_thread(tmp_path, isolated_registry, isolated_qsettings):
    """H-009 핵심 회귀 — __init__ 반환 직후(워커가 아직 안 끝났을 수 있는
    시점)엔 root_init_worker가 QThread 인스턴스로 존재해야 진짜로 배경
    스레드에서 도는 것(H-008의 run_classification 회귀 테스트와 동일한
    발상). 이 어서션이 없으면 실수로 다시 동기 호출로 되돌려도 다른
    테스트들은 processEvents()가 어차피 결과를 채워줘서 못 잡는다."""
    root_dir = tmp_path / "missing_init_root"
    root_dir.mkdir()
    m.save_roots([{"label": "missing_init_root", "path": str(root_dir), "referenceCondition": ""}])

    win = m.SSOTExplorer()
    try:
        assert isinstance(win.root_init_worker, m.RootInitWorker)
        _wait_for_root_init(win)
        assert (root_dir / "CLAUDE.md").exists()
    finally:
        win.close()


# ---------------------------------------------------- add_root 중첩루트 경고 (2026-09-03)

def test_add_root_warns_when_covering_existing_subroot_and_cancel_skips(tmp_path, monkeypatch):
    """SSOT_Coding_File을 flutter_App/Local_APP보다 먼저 등록해서 하위
    세션이 잘못 매치됐던 실제 사고(레지스트리 배열 순서 함정)의 재발
    방지 — 등록하려는 폴더 밑에 이미 등록된 루트가 있으면 경고하고,
    취소하면 아무 것도 등록 안 된다."""
    parent = tmp_path / "workspace"
    child = parent / "sub_project"
    child.mkdir(parents=True)
    m.save_roots([{"label": "sub_project", "path": str(child), "referenceCondition": ""}])

    win = m.SSOTExplorer()
    try:
        monkeypatch.setattr(m.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(parent)))
        monkeypatch.setattr(m.QMessageBox, "question", staticmethod(lambda *a, **k: m.QMessageBox.No))
        win.add_root()

        assert [r["label"] for r in m.load_roots()] == ["sub_project"]
    finally:
        win.close()


def test_add_root_proceeds_when_user_confirms_despite_subroot_overlap(tmp_path, monkeypatch):
    parent = tmp_path / "workspace"
    child = parent / "sub_project"
    child.mkdir(parents=True)
    m.save_roots([{"label": "sub_project", "path": str(child), "referenceCondition": ""}])

    win = m.SSOTExplorer()
    try:
        monkeypatch.setattr(m.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(parent)))
        monkeypatch.setattr(m.QMessageBox, "question", staticmethod(lambda *a, **k: m.QMessageBox.Yes))
        monkeypatch.setattr(m.QInputDialog, "getText", staticmethod(lambda *a, **k: ("workspace", True)))
        win.add_root()

        labels = {r["label"] for r in m.load_roots()}
        assert labels == {"sub_project", "workspace"}
    finally:
        win.close()


def test_add_root_no_dialog_when_no_existing_subroot(tmp_path, monkeypatch):
    """겹치는 하위 루트가 없으면 경고 없이 기존과 동일하게 바로 진행돼야
    한다 — QMessageBox.question이 아예 호출되지 않는 것으로 확인."""
    folder = tmp_path / "solo_project"
    folder.mkdir()

    win = m.SSOTExplorer()
    try:
        monkeypatch.setattr(m.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(folder)))
        called = []
        monkeypatch.setattr(
            m.QMessageBox, "question",
            staticmethod(lambda *a, **k: called.append(1) or m.QMessageBox.No),
        )
        monkeypatch.setattr(m.QInputDialog, "getText", staticmethod(lambda *a, **k: ("solo_project", True)))
        win.add_root()

        assert called == []
        assert [r["label"] for r in m.load_roots()] == ["solo_project"]
    finally:
        win.close()
