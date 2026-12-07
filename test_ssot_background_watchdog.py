"""D-088 — ssot_background_watchdog.py 테스트. GUI/mcp 어느 쪽 픽스처도
필요 없다(PySide6/mcp SDK 둘 다 안 씀) — tmp_path 격리 레지스트리로 순수하게
검증."""
from __future__ import annotations

import pytest

import router_registry as rr
import ssot_background_watchdog as watchdog
import ssot_state


@pytest.fixture(autouse=True)
def isolated_folder_snapshot(tmp_path, monkeypatch):
    """2026-09-04 — `_scan()`이 루트마다 매번 router_registry.
    save_folder_snapshot()을 호출한다(D-0XX, 하위 폴더 README 추적).
    실제 사용자 파일(~/.claude/scripts/ssot_folder_snapshots.json)을 절대
    안 건드리게 이 파일의 모든 테스트에 기본 격리 — 개별 테스트가 다시
    patch해도 같은 tmp_path 기반이라 무해하다."""
    monkeypatch.setattr(rr, "FOLDER_SNAPSHOT_PATH", tmp_path / "folder-snapshots.json")
    # 2026-10-08 — main()은 동시 실행 잠금과 상태 DB를 쓴다. 실제 사용자 파일(~/.claude/scripts)을
    # 절대 건드리지 않게 이 파일의 모든 테스트에 기본 격리.
    monkeypatch.setattr(watchdog, "WATCHDOG_LOCK_PATH", tmp_path / "watchdog.lock")
    monkeypatch.setattr(ssot_state, "STATE_DB_PATH", tmp_path / "state.db")


def test_scan_and_queue_flags_missing_root_path(tmp_path):
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(tmp_path / "does-not-exist")}, registry_path)

    notices = watchdog.scan_and_queue(registry_path)

    assert len(notices) == 1
    assert "a" in notices[0]
    pending = rr.load_pending_actions(registry_path)
    assert pending[0]["targetType"] == "root"
    assert pending[0]["targetLabel"] == "a"
    assert pending[0]["actionType"] == "fix_path"


def test_scan_and_queue_flags_root_missing_readme(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)

    watchdog.scan_and_queue(registry_path)

    pending = rr.load_pending_actions(registry_path)
    assert pending[0]["actionType"] == "create_readme"


def test_scan_and_queue_flags_stale_root_readme(tmp_path):
    import os
    import time

    root = tmp_path / "root"
    root.mkdir()
    readme = root / "README.md"
    readme.write_text("old", encoding="utf-8")
    other = root / "other.txt"
    other.write_text("new", encoding="utf-8")
    old_time = time.time() - 40 * 86400
    os.utime(readme, (old_time, old_time))
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)

    watchdog.scan_and_queue(registry_path)

    pending = rr.load_pending_actions(registry_path)
    assert pending[0]["actionType"] == "modify_readme"


def test_scan_and_queue_fresh_root_queues_nothing(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    # 2026-09-03 — roots[]도 SSOT-LABEL 마커까지 검사하도록 확장됐으므로
    # (labeledFolders[]와 동일 검사), "아무 문제도 없는" fixture는 마커도
    # 라벨과 일치해야 한다.
    (root / "README.md").write_text("<!-- SSOT-LABEL: a -->\n\nfresh", encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)

    notices = watchdog.scan_and_queue(registry_path)

    assert notices == []
    assert rr.load_pending_actions(registry_path) == []


def test_scan_and_queue_root_label_marker_mismatch_queues_modify_readme(tmp_path):
    """roots[]도 labeledFolders[]와 동일하게 SSOT-LABEL 마커 불일치를
    잡아야 한다(2026-09-03 확장) — README가 "수정"돼 다른 라벨을 자기선언
    하게 된 경우의 재현."""
    root = tmp_path / "root"
    root.mkdir()
    (root / "README.md").write_text("<!-- SSOT-LABEL: wrong-label -->\n\nbody", encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)

    notices = watchdog.scan_and_queue(registry_path)

    assert len(notices) == 1
    assert "SSOT-LABEL" in notices[0]
    pending = rr.load_pending_actions(registry_path)
    assert len(pending) == 1
    assert pending[0]["targetType"] == "root"
    assert pending[0]["actionType"] == "modify_readme"


def test_scan_and_queue_flags_labeled_folder_missing_path(tmp_path):
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_labeled_folder({"label": "b", "path": str(tmp_path / "gone")}, registry_path)

    watchdog.scan_and_queue(registry_path)

    pending = rr.load_pending_actions(registry_path)
    assert pending[0]["targetType"] == "labeledFolder"
    assert pending[0]["actionType"] == "fix_path"


def test_scan_and_queue_flags_labeled_folder_missing_readme(tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_labeled_folder({"label": "b", "path": str(folder)}, registry_path)

    watchdog.scan_and_queue(registry_path)

    pending = rr.load_pending_actions(registry_path)
    assert pending[0]["actionType"] == "create_readme"


def test_scan_and_queue_flags_labeled_folder_marker_mismatch(tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "README.md").write_text("<!-- SSOT-LABEL: wrong -->\n", encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_labeled_folder({"label": "b", "path": str(folder)}, registry_path)

    watchdog.scan_and_queue(registry_path)

    pending = rr.load_pending_actions(registry_path)
    assert pending[0]["actionType"] == "modify_readme"
    assert "wrong" in pending[0]["note"]


def test_scan_and_queue_matching_marker_queues_nothing(tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "README.md").write_text("<!-- SSOT-LABEL: b -->\n", encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_labeled_folder({"label": "b", "path": str(folder)}, registry_path)

    notices = watchdog.scan_and_queue(registry_path)

    assert notices == []


def test_scan_and_queue_does_not_duplicate_already_queued_request(tmp_path):
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(tmp_path / "gone")}, registry_path)

    first = watchdog.scan_and_queue(registry_path)
    second = watchdog.scan_and_queue(registry_path)

    assert len(first) == 1
    assert second == []  # 이미 큐에 있으니 두 번째 스캔은 새로 안 쌓음
    assert len(rr.load_pending_actions(registry_path)) == 1


def test_scan_and_queue_skips_when_developer_mode_off(tmp_path):
    import router_proposals as rp

    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(tmp_path / "gone")}, registry_path)
    rp.set_developer_mode(False, registry_path)

    notices = watchdog.scan_and_queue(registry_path)

    assert notices == []
    assert rr.load_pending_actions(registry_path) == []


def test_send_toast_raises_clear_error_when_win11toast_missing(monkeypatch):
    """win11toast는 선택적 의존성 - 미설치 환경(이 테스트 환경 포함)에서
    ImportError를 감춰서 명확한 예외로 재던지는지 확인(EmbeddingProvider
    NotConfigured와 동일한 스켈레톤 패턴)."""
    try:
        import win11toast  # noqa: F401
    except ImportError:
        pass
    else:
        pytest.skip("win11toast가 설치돼 있어 이 회귀 테스트 대상이 아님")
    try:
        watchdog.send_toast("t", "b")
        raise AssertionError("should have raised")
    except watchdog.ToastProviderNotConfigured:
        pass


def test_main_skips_toast_gracefully_when_nothing_found(tmp_path, monkeypatch):
    """main()이 새로 발견된 문제가 없을 때 토스트 시도 자체를 안 하는지 —
    빈 레지스트리(등록된 것 없음)로 스모크."""
    registry_path = tmp_path / "ssot-roots.json"
    log_path = tmp_path / "ssot_watchdog_log.json"
    monkeypatch.setenv("SSOT_REGISTRY_PATH", str(registry_path))
    monkeypatch.setattr(watchdog, "WATCHDOG_LOG_PATH", log_path)
    watchdog.main()  # 예외 없이 종료되면 통과


# --------------------------------------------------- 근거(evidence) + 실행 로그

def test_scan_records_evidence_for_missing_path(tmp_path):
    registry_path = tmp_path / "ssot-roots.json"
    missing = tmp_path / "gone"
    rr.add_root({"label": "a", "path": str(missing)}, registry_path)

    findings = watchdog._scan(registry_path)

    assert findings[0]["evidence"] == {"checkedPath": str(missing)}
    assert findings[0]["requestId"]  # add_pending_action이 실제로 발급한 id


def test_scan_records_evidence_for_stale_readme(tmp_path):
    import os
    import time

    root = tmp_path / "root"
    root.mkdir()
    readme = root / "README.md"
    readme.write_text("old", encoding="utf-8")
    (root / "other.txt").write_text("new", encoding="utf-8")
    old_time = time.time() - 40 * 86400
    os.utime(readme, (old_time, old_time))
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)

    findings = watchdog._scan(registry_path)

    ev = findings[0]["evidence"]
    assert ev["staleThresholdDays"] == watchdog.README_STALE_DAYS
    assert ev["gapDays"] > watchdog.README_STALE_DAYS
    assert ev["readmePath"] == str(readme)


def test_scan_records_evidence_for_marker_mismatch(tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "README.md").write_text("<!-- SSOT-LABEL: wrong -->\n", encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_labeled_folder({"label": "b", "path": str(folder)}, registry_path)

    findings = watchdog._scan(registry_path)

    ev = findings[0]["evidence"]
    assert ev == {
        "readmePath": str(folder / "README.md"),
        "expectedLabel": "b",
        "markerFound": "wrong",
    }


def test_scan_and_queue_does_not_write_watchdog_log(tmp_path, monkeypatch):
    """scan_and_queue()는 요약 문자열만 반환 — 로그는 main() 경로에서만
    쌓인다(단독 호출/테스트마다 로그 파일이 안 늘어나야 함)."""
    log_path = tmp_path / "ssot_watchdog_log.json"
    monkeypatch.setattr(watchdog, "WATCHDOG_LOG_PATH", log_path)
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(tmp_path / "gone")}, registry_path)

    watchdog.scan_and_queue(registry_path)

    assert not log_path.exists()


def test_main_logs_run_with_findings_and_evidence(tmp_path, monkeypatch):
    """send_toast 자체를 몽키패치해서(no-op) 실제 OS 토스트가 안 뜨게 하고,
    toastFired=True가 로그에 정확히 기록되는지 확인 — 이 테스트 환경에
    win11toast가 실제로 설치돼 있는지 여부와 무관하게 결정적이어야 함."""
    registry_path = tmp_path / "ssot-roots.json"
    log_path = tmp_path / "ssot_watchdog_log.json"
    missing = tmp_path / "gone"
    rr.add_root({"label": "a", "path": str(missing)}, registry_path)
    monkeypatch.setenv("SSOT_REGISTRY_PATH", str(registry_path))
    monkeypatch.setattr(watchdog, "WATCHDOG_LOG_PATH", log_path)
    monkeypatch.setattr(watchdog, "send_toast", lambda title, body: None)

    watchdog.main()

    runs = watchdog.load_watchdog_log(log_path)
    assert len(runs) == 1
    run = runs[0]
    assert run["checkedRoots"] == 1
    assert run["checkedLabeledFolders"] == 0
    assert run["newFindingsCount"] == 1
    assert run["findings"][0]["evidence"] == {"checkedPath": str(missing)}
    assert run["toastFired"] is True


def test_main_logs_toast_fired_false_when_toast_provider_missing(tmp_path, monkeypatch):
    registry_path = tmp_path / "ssot-roots.json"
    log_path = tmp_path / "ssot_watchdog_log.json"
    rr.add_root({"label": "a", "path": str(tmp_path / "gone")}, registry_path)
    monkeypatch.setenv("SSOT_REGISTRY_PATH", str(registry_path))
    monkeypatch.setattr(watchdog, "WATCHDOG_LOG_PATH", log_path)

    def _raise(title, body):
        raise watchdog.ToastProviderNotConfigured("test")

    monkeypatch.setattr(watchdog, "send_toast", _raise)

    watchdog.main()

    runs = watchdog.load_watchdog_log(log_path)
    assert runs[0]["toastFired"] is False
    assert runs[0]["newFindingsCount"] == 1


def test_main_logs_run_even_when_nothing_found(tmp_path, monkeypatch):
    """알림이 안 뜨는 조용한 실행도 로그에는 남아야 한다 — "워치독이 최근에
    실제로 돌긴 했다"를 확인할 유일한 방법."""
    registry_path = tmp_path / "ssot-roots.json"
    log_path = tmp_path / "ssot_watchdog_log.json"
    monkeypatch.setenv("SSOT_REGISTRY_PATH", str(registry_path))
    monkeypatch.setattr(watchdog, "WATCHDOG_LOG_PATH", log_path)

    watchdog.main()

    runs = watchdog.load_watchdog_log(log_path)
    assert len(runs) == 1
    assert runs[0]["findings"] == []
    assert runs[0]["toastFired"] is False


def test_load_watchdog_log_empty_when_missing_file(tmp_path):
    assert watchdog.load_watchdog_log(tmp_path / "no-such-file.json") == []


# ------------------------------------- 하위 폴더 README 추적(2026-09-04, D-0XX → D-114 선언형)
# D-114 — 전수 재귀 스캔 폐지. 루트 README의 SSOT-TRACK 블록에 선언된 하위
# 폴더만 추적한다(선언 없는 폴더는 README가 없어도 큐잉 안 함).

def _root_readme(*declared: str) -> str:
    lines = ["<!-- SSOT-LABEL: a -->", "", rr.TRACK_START]
    lines += [f"- `{d}`" for d in declared]
    lines += [rr.TRACK_END, ""]
    return "\n".join(lines)


def test_scan_and_queue_ignores_undeclared_subfolder(tmp_path, monkeypatch):
    monkeypatch.setattr(rr, "FOLDER_SNAPSHOT_PATH", tmp_path / "snapshots.json")
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "README.md").write_text(_root_readme(), encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)

    watchdog.scan_and_queue(registry_path)

    pending = rr.load_pending_actions(registry_path)
    assert [p for p in pending if p["targetType"] == "subfolder"] == []


def test_scan_and_queue_flags_subfolder_missing_readme(tmp_path, monkeypatch):
    snapshot_path = tmp_path / "snapshots.json"
    monkeypatch.setattr(rr, "FOLDER_SNAPSHOT_PATH", snapshot_path)
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "other").mkdir()
    (root / "README.md").write_text(_root_readme("sub"), encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)

    notices = watchdog.scan_and_queue(registry_path)

    pending = rr.load_pending_actions(registry_path)
    subfolder_actions = [p for p in pending if p["targetType"] == "subfolder"]
    assert len(subfolder_actions) == 1
    assert subfolder_actions[0]["targetLabel"] == "a:sub"
    assert subfolder_actions[0]["actionType"] == "create_readme"
    assert any("sub" in n for n in notices)


def test_scan_and_queue_flags_declared_subfolder_missing_path(tmp_path, monkeypatch):
    monkeypatch.setattr(rr, "FOLDER_SNAPSHOT_PATH", tmp_path / "snapshots.json")
    root = tmp_path / "root"
    root.mkdir()
    (root / "README.md").write_text(_root_readme("renamed_away"), encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)

    watchdog.scan_and_queue(registry_path)

    pending = rr.load_pending_actions(registry_path)
    subfolder_actions = [p for p in pending if p["targetType"] == "subfolder"]
    assert len(subfolder_actions) == 1
    assert subfolder_actions[0]["targetLabel"] == "a:renamed_away"
    assert subfolder_actions[0]["actionType"] == "fix_path"


def test_scan_and_queue_flags_subfolder_readme_deleted(tmp_path, monkeypatch):
    snapshot_path = tmp_path / "snapshots.json"
    monkeypatch.setattr(rr, "FOLDER_SNAPSHOT_PATH", snapshot_path)
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "README.md").write_text("x", encoding="utf-8")
    (root / "README.md").write_text(_root_readme("sub"), encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)

    # 첫 스캔 — 정상, 스냅샷에 sub=True로 기록됨
    first = watchdog.scan_and_queue(registry_path)
    assert first == []

    # sub의 README가 사라짐
    (root / "sub" / "README.md").unlink()
    second = watchdog.scan_and_queue(registry_path)

    pending = rr.load_pending_actions(registry_path)
    subfolder_actions = [p for p in pending if p["targetType"] == "subfolder"]
    assert len(subfolder_actions) == 1
    assert subfolder_actions[0]["actionType"] == "readme_deleted"
    assert any("사라짐" in n for n in second)


def test_scan_and_queue_subfolder_with_readme_queues_nothing(tmp_path, monkeypatch):
    snapshot_path = tmp_path / "snapshots.json"
    monkeypatch.setattr(rr, "FOLDER_SNAPSHOT_PATH", snapshot_path)
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "README.md").write_text("x", encoding="utf-8")
    (root / "README.md").write_text(_root_readme("sub"), encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)

    notices = watchdog.scan_and_queue(registry_path)

    assert notices == []


def test_scan_and_queue_updates_snapshot_after_scan(tmp_path, monkeypatch):
    snapshot_path = tmp_path / "snapshots.json"
    monkeypatch.setattr(rr, "FOLDER_SNAPSHOT_PATH", snapshot_path)
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "undeclared").mkdir()
    (root / "README.md").write_text(_root_readme("sub"), encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)

    watchdog.scan_and_queue(registry_path)

    # 선언된 폴더만 스냅샷에 남는다(undeclared 없음)
    assert rr.load_folder_snapshot("a", snapshot_path) == {"sub": False}


# ---------------------------------------------------- D-095: 작업 스케줄러 등록
#
# 실제 schtasks를 실행하는 테스트는 없다(시스템 설정을 바꾸는 명령이라
# CI/로컬 어디서도 부작용을 남기면 안 됨) — subprocess.run을 스파이로
# 바꿔 "무슨 명령으로 호출했는지"만 검증한다.

def test_build_schtasks_command_uses_resolved_command_by_default(monkeypatch):
    monkeypatch.setattr(watchdog, "resolve_watchdog_command", lambda: ["ssot-watchdog"])
    cmd = watchdog.build_schtasks_command()
    assert cmd == [
        "schtasks", "/create",
        "/tn", watchdog.DEFAULT_TASK_NAME,
        "/tr", "ssot-watchdog",
        "/sc", "daily",
        "/st", watchdog.DEFAULT_SCHEDULE_TIME,
        "/f",
    ]


def test_build_schtasks_command_quotes_parts_with_spaces():
    cmd = watchdog.build_schtasks_command(command=["C:\\Program Files\\python.exe", "C:\\a b\\watchdog.py"])
    tr_value = cmd[cmd.index("/tr") + 1]
    assert tr_value == '"C:\\Program Files\\python.exe" "C:\\a b\\watchdog.py"'


def test_build_schtasks_command_rejects_bad_time_format():
    with pytest.raises(ValueError):
        watchdog.build_schtasks_command(time_str="9am")


def test_build_schtasks_command_custom_task_name_and_time():
    cmd = watchdog.build_schtasks_command(task_name="MyTask", time_str="23:30", command=["x"])
    assert cmd[cmd.index("/tn") + 1] == "MyTask"
    assert cmd[cmd.index("/st") + 1] == "23:30"


def test_build_schtasks_delete_and_query_commands():
    assert watchdog.build_schtasks_delete_command("MyTask") == ["schtasks", "/delete", "/tn", "MyTask", "/f"]
    assert watchdog.build_schtasks_query_command("MyTask") == ["schtasks", "/query", "/tn", "MyTask"]


def test_resolve_watchdog_command_prefers_installed_console_script(monkeypatch):
    monkeypatch.setattr(watchdog.shutil, "which", lambda name: r"C:\Scripts\ssot-watchdog.exe" if name == "ssot-watchdog" else None)
    assert watchdog.resolve_watchdog_command() == [r"C:\Scripts\ssot-watchdog.exe"]


def test_resolve_watchdog_command_falls_back_to_interpreter(monkeypatch):
    monkeypatch.setattr(watchdog.shutil, "which", lambda name: None)
    cmd = watchdog.resolve_watchdog_command()
    assert cmd[0] == watchdog.sys.executable
    assert cmd[1].endswith("ssot_background_watchdog.py")


def test_is_scheduled_task_installed_true_on_zero_exit(monkeypatch):
    class _Result:
        returncode = 0
    monkeypatch.setattr(watchdog.subprocess, "run", lambda *a, **k: _Result())
    assert watchdog.is_scheduled_task_installed("x") is True


def test_is_scheduled_task_installed_false_on_nonzero_exit(monkeypatch):
    class _Result:
        returncode = 1
    monkeypatch.setattr(watchdog.subprocess, "run", lambda *a, **k: _Result())
    assert watchdog.is_scheduled_task_installed("x") is False


def test_is_scheduled_task_installed_false_when_schtasks_missing(monkeypatch):
    def _raise(*a, **k):
        raise FileNotFoundError("schtasks not found")
    monkeypatch.setattr(watchdog.subprocess, "run", _raise)
    assert watchdog.is_scheduled_task_installed("x") is False


def test_install_scheduled_task_calls_subprocess_with_built_command(monkeypatch):
    captured = {}

    class _Result:
        returncode = 0
        stdout = ""
        stderr = ""

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return _Result()

    monkeypatch.setattr(watchdog.subprocess, "run", _fake_run)
    result = watchdog.install_scheduled_task("MyTask", "10:15", command=["x"])
    assert result.returncode == 0
    assert captured["cmd"] == watchdog.build_schtasks_command("MyTask", "10:15", ["x"])


# -------------------------------------------------- D-096: main() 예외 방어

def test_main_logs_error_instead_of_crashing_when_scan_fails(tmp_path, monkeypatch):
    """무인 실행(작업 스케줄러)이라 main()이 여기서 죽으면 그날 로그 자체가
    안 남는다 — _scan()이 뭘 던지든 잡아서 error 필드로 남기고 계속
    진행해야 한다."""
    log_path = tmp_path / "watchdog-log.json"
    monkeypatch.setattr(watchdog, "WATCHDOG_LOG_PATH", log_path)
    monkeypatch.setattr(watchdog, "resolve_registry_path", lambda: tmp_path / "ssot-roots.json")

    def _boom(registry_path):
        raise watchdog.router_registry.RegistryConflictError("simulated exhausted retries")

    monkeypatch.setattr(watchdog, "_scan", _boom)
    monkeypatch.setattr(
        watchdog, "send_toast",
        lambda title, body: (_ for _ in ()).throw(watchdog.ToastProviderNotConfigured("no toast in test")),
    )

    watchdog.main()  # must not raise

    runs = watchdog.load_watchdog_log(log_path)
    assert len(runs) == 1
    assert runs[0]["findings"] == []
    assert "RegistryConflictError" in runs[0]["error"]


def test_main_leaves_error_none_on_success(tmp_path, monkeypatch):
    log_path = tmp_path / "watchdog-log.json"
    monkeypatch.setattr(watchdog, "WATCHDOG_LOG_PATH", log_path)
    monkeypatch.setattr(watchdog, "resolve_registry_path", lambda: tmp_path / "ssot-roots.json")
    monkeypatch.setattr(watchdog, "_scan", lambda registry_path: [])

    watchdog.main()

    runs = watchdog.load_watchdog_log(log_path)
    assert runs[0]["error"] is None


def test_uninstall_scheduled_task_calls_subprocess_with_delete_command(monkeypatch):
    captured = {}

    class _Result:
        returncode = 0

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return _Result()

    monkeypatch.setattr(watchdog.subprocess, "run", _fake_run)
    watchdog.uninstall_scheduled_task("MyTask")
    assert captured["cmd"] == watchdog.build_schtasks_delete_command("MyTask")


# ------------------------------------------- CLAUDE.md 포인터 검증(2026-10-07, 1단계)

def _write_pointer(root, label, registry_path):
    import router_sync

    (root / "CLAUDE.md").write_text(
        router_sync.generate_init_pointer({"label": label}, "CLAUDE.md", registry_path), encoding="utf-8"
    )


def test_scan_flags_claude_md_pointing_to_stale_registry(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "README.md").write_text("<!-- SSOT-LABEL: a -->\n\nbody", encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)
    _write_pointer(root, "a", tmp_path / "old-location" / "ssot-roots.json")

    watchdog.scan_and_queue(registry_path)

    pending = rr.load_pending_actions(registry_path)
    assert [p["actionType"] for p in pending] == ["modify_claude_md"]


def test_scan_claude_md_with_correct_path_and_label_queues_nothing(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "README.md").write_text("<!-- SSOT-LABEL: a -->\n\nbody", encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)
    _write_pointer(root, "a", registry_path)

    assert watchdog.scan_and_queue(registry_path) == []


def test_scan_flags_claude_md_label_marker_mismatch(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "README.md").write_text("<!-- SSOT-LABEL: a -->\n\nbody", encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)
    _write_pointer(root, "other-label", registry_path)

    watchdog.scan_and_queue(registry_path)

    pending = rr.load_pending_actions(registry_path)
    assert [p["actionType"] for p in pending] == ["modify_claude_md"]


def test_scan_ignores_legacy_claude_md_without_label_marker(tmp_path):
    """구판 포인터(마커 없음)는 재동기화 전이라 큐잉하지 않는다 — 전 루트 동시 큐 폭증 방지."""
    import router_sync

    root = tmp_path / "root"
    root.mkdir()
    (root / "README.md").write_text("<!-- SSOT-LABEL: a -->\n\nbody", encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)
    legacy = router_sync.generate_init_pointer({"label": "a"}, "CLAUDE.md", registry_path).split("\n", 1)[1]
    (root / "CLAUDE.md").write_text(legacy, encoding="utf-8")

    assert watchdog.scan_and_queue(registry_path) == []


def test_scan_ignores_hand_written_claude_md(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "README.md").write_text("<!-- SSOT-LABEL: a -->\n\nbody", encoding="utf-8")
    (root / "CLAUDE.md").write_text("레지스트리: `C:\\old.json`", encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)

    assert watchdog.scan_and_queue(registry_path) == []


def test_scan_flags_stale_neighbors_block_once(tmp_path):
    """2단계 — 이웃 블록이 있는 CLAUDE.md는 하위 폴더가 늘면 modify_claude_md 1건만 큐잉."""
    import router_sync

    root = tmp_path / "root"
    root.mkdir()
    (root / "README.md").write_text("<!-- SSOT-LABEL: a -->\n\nbody", encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)
    entry = rr.load_roots(registry_path)[0]
    router_sync.sync_root(root, entry, registry_path, formats=["CLAUDE.md"])
    assert watchdog.scan_and_queue(registry_path) == []

    (root / "sub").mkdir()
    (root / "sub" / "CLAUDE.md").write_text("# Sub\n", encoding="utf-8")
    watchdog.scan_and_queue(registry_path)
    watchdog.scan_and_queue(registry_path)  # 두 번째 스캔은 중복 큐잉 안 함

    pending = rr.load_pending_actions(registry_path)
    assert [p["actionType"] for p in pending] == ["modify_claude_md"]


# ------------------------------------------------ 동시 실행 잠금 + 상태 DB(2026-10-08)

def test_acquire_lock_blocks_second_runner_until_released(tmp_path):
    lock = tmp_path / "w.lock"
    assert watchdog._acquire_lock(lock) is True
    assert watchdog._acquire_lock(lock) is False
    watchdog._release_lock(lock)
    assert watchdog._acquire_lock(lock) is True


def test_acquire_lock_takes_over_stale_lock(tmp_path):
    import os

    lock = tmp_path / "w.lock"
    lock.write_text("dead", encoding="utf-8")
    old = lock.stat().st_mtime - 3600
    os.utime(lock, (old, old))
    assert watchdog._acquire_lock(lock, stale_sec=600) is True


def test_main_skips_entirely_when_another_watchdog_holds_the_lock(tmp_path, monkeypatch):
    registry_path = tmp_path / "ssot-roots.json"
    log_path = tmp_path / "ssot_watchdog_log.json"
    rr.add_root({"label": "a", "path": str(tmp_path / "gone")}, registry_path)
    monkeypatch.setenv("SSOT_REGISTRY_PATH", str(registry_path))
    monkeypatch.setattr(watchdog, "WATCHDOG_LOG_PATH", log_path)
    monkeypatch.setattr(watchdog, "send_toast", lambda title, body: None)
    assert watchdog._acquire_lock(watchdog.WATCHDOG_LOCK_PATH) is True

    watchdog.main()

    assert not log_path.exists()
    assert rr.load_pending_actions(registry_path) == []


def test_main_releases_lock_even_when_run_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "_run", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        watchdog.main()
    assert not watchdog.WATCHDOG_LOCK_PATH.exists()


def test_main_records_state_changes_in_log_and_toast(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "README.md").write_text("<!-- SSOT-LABEL: a -->\n본문\n", encoding="utf-8")
    registry_path = tmp_path / "ssot-roots.json"
    log_path = tmp_path / "ssot_watchdog_log.json"
    rr.add_root({"label": "a", "path": str(root)}, registry_path)
    monkeypatch.setenv("SSOT_REGISTRY_PATH", str(registry_path))
    monkeypatch.setattr(watchdog, "WATCHDOG_LOG_PATH", log_path)
    toasts = []
    monkeypatch.setattr(watchdog, "send_toast", lambda title, body: toasts.append(body))

    watchdog.main()  # 첫 실행은 기준선 — 변경 없음
    assert watchdog.load_watchdog_log(log_path)[-1]["stateChanges"] == 0
    assert toasts == []

    rr.add_root({"label": "b", "path": str(root)}, registry_path)  # 레지스트리가 바뀜
    watchdog.main()

    last = watchdog.load_watchdog_log(log_path)[-1]
    assert last["stateChanges"] == 1
    assert any("레지스트리/문서 변경 1건" in b for b in toasts)


def test_main_refreshes_doc_watch_list_but_does_not_check(tmp_path, monkeypatch):
    """D-123 — 워치독은 감시 목록만 갱신한다(전체 탐색은 하루 1회). 검사는 세션 시작 훅 몫이라
    여기서 check_doc_watch를 부르면 바뀐 문서가 세션에서 안 보이게 된다."""
    registry_path = tmp_path / "ssot-roots.json"
    rr.add_root({"label": "a", "path": str(tmp_path)}, registry_path)
    monkeypatch.setenv("SSOT_REGISTRY_PATH", str(registry_path))
    monkeypatch.setattr(watchdog, "WATCHDOG_LOG_PATH", tmp_path / "log.json")
    monkeypatch.setattr(watchdog, "send_toast", lambda title, body: None)
    calls = []
    monkeypatch.setattr(ssot_state, "check_all", lambda *a, **k: {"count": 0})
    monkeypatch.setattr(ssot_state, "refresh_doc_watch", lambda reg, *a, **k: calls.append(("refresh", reg)) or 3)
    monkeypatch.setattr(ssot_state, "check_doc_watch", lambda *a, **k: calls.append(("check",)) or [])

    watchdog.main()

    assert calls == [("refresh", registry_path)]
