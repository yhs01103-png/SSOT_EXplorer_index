"""ssot_core_session_scheduler.py 테스트 — ssot_background_watchdog.py 테스트
(D-088)와 동일한 원칙: GUI/mcp 어느 쪽 픽스처도 필요 없다(PySide6/mcp SDK 둘
다 안 씀). 실제 schtasks/win11toast를 부르는 테스트는 없다(시스템 설정을
바꾸거나 실제 토스트를 띄우는 명령이라 부작용을 남기면 안 됨) — subprocess.run
/send_toast를 스파이·스텁으로 바꿔 "무슨 값으로 호출했는지"만 검증한다."""
from __future__ import annotations

import pytest

import router_registry as rr
import ssot_core_session_scheduler as sched

# --------------------------------------------------------- _wait_for_toast_response

def test_wait_for_toast_response_returns_yes_on_click(monkeypatch):
    def fake_send_toast(title, body, on_click=None, **kwargs):
        on_click({"arguments": "yes"})

    monkeypatch.setattr(sched, "send_toast", fake_send_toast)
    assert sched._wait_for_toast_response("C:\\core", timeout_seconds=5) == "yes"


def test_wait_for_toast_response_returns_no_on_click(monkeypatch):
    def fake_send_toast(title, body, on_click=None, **kwargs):
        on_click({"arguments": "no"})

    monkeypatch.setattr(sched, "send_toast", fake_send_toast)
    assert sched._wait_for_toast_response("C:\\core", timeout_seconds=5) == "no"


def test_wait_for_toast_response_timeout_when_unanswered(monkeypatch):
    def fake_send_toast(title, body, on_click=None, **kwargs):
        pass  # 클릭 콜백을 아예 안 부름 — join(timeout)이 만료돼야 함

    monkeypatch.setattr(sched, "send_toast", fake_send_toast)
    assert sched._wait_for_toast_response("C:\\core", timeout_seconds=0.2) == "timeout"


def test_wait_for_toast_response_no_toast_provider(monkeypatch):
    def fake_send_toast(title, body, on_click=None, **kwargs):
        raise sched.ToastProviderNotConfigured("no toast in test")

    monkeypatch.setattr(sched, "send_toast", fake_send_toast)
    assert sched._wait_for_toast_response("C:\\core", timeout_seconds=5) == "no_toast_provider"


# --------------------------------------------------------------- _resolve_claude_path

def test_resolve_claude_path_uses_shutil_which(monkeypatch):
    monkeypatch.setattr(sched.shutil, "which", lambda name: r"C:\Users\me\.local\bin\claude.exe" if name == "claude" else None)
    assert sched._resolve_claude_path() == r"C:\Users\me\.local\bin\claude.exe"


def test_resolve_claude_path_falls_back_to_bare_name(monkeypatch):
    monkeypatch.setattr(sched.shutil, "which", lambda name: None)
    assert sched._resolve_claude_path() == "claude"


# --------------------------------------------------------------- _open_core_session

def test_open_core_session_passes_core_path_via_cwd_not_command_string(monkeypatch):
    """2026-09-08 — 회귀 방지. core_path를 cmd 문자열에 f-string으로
    끼워넣던 예전 코드는 `"`가 섞인 값으로 임의 명령을 이어붙일 수 있었다
    (실측 재현 확인). cwd= 파라미터로 넘기면 셸 파싱을 안 거치므로, Popen에
    전달되는 명령 리스트 자체에 core_path 문자열이 아예 안 나타나야 한다."""
    monkeypatch.setattr(sched, "_resolve_claude_path", lambda: "claude")
    captured = {}

    def fake_popen(args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs

    monkeypatch.setattr(sched.subprocess, "Popen", fake_popen)

    malicious_core_path = 'C:\\proj" & calc.exe & "'
    sched._open_core_session(malicious_core_path)

    assert captured["kwargs"]["cwd"] == malicious_core_path
    assert all(malicious_core_path not in str(a) for a in captured["args"])
    assert captured["args"] == ["cmd.exe", "/K", "claude"]


# -------------------------------------------------------------------- main() 분기

def test_main_logs_no_core_path_when_registry_has_none(tmp_path, monkeypatch):
    registry_path = tmp_path / "ssot-roots.json"
    log_path = tmp_path / "sched-log.json"
    monkeypatch.setattr(sched, "resolve_registry_path", lambda: registry_path)
    monkeypatch.setattr(sched, "CORE_SESSION_SCHEDULER_LOG_PATH", log_path)

    sched.main()

    runs = sched.load_scheduler_log(log_path)
    assert len(runs) == 1
    assert runs[0]["answer"] == "no_core_path"
    assert runs[0]["sessionOpened"] is False


def test_main_logs_developer_mode_off_and_skips_toast(tmp_path, monkeypatch):
    registry_path = tmp_path / "ssot-roots.json"
    log_path = tmp_path / "sched-log.json"
    rr.save_core_path({"path": str(tmp_path)}, registry_path)
    import router_proposals as rp

    rp.set_developer_mode(False, registry_path)
    monkeypatch.setattr(sched, "resolve_registry_path", lambda: registry_path)
    monkeypatch.setattr(sched, "CORE_SESSION_SCHEDULER_LOG_PATH", log_path)

    called = {"toast": False}
    monkeypatch.setattr(sched, "_wait_for_toast_response", lambda *a, **k: called.__setitem__("toast", True) or "yes")

    sched.main()

    assert called["toast"] is False  # dev mode off면 토스트 시도 자체를 안 함
    runs = sched.load_scheduler_log(log_path)
    assert runs[0]["answer"] == "developer_mode_off"


def test_main_opens_session_only_when_yes(tmp_path, monkeypatch):
    registry_path = tmp_path / "ssot-roots.json"
    log_path = tmp_path / "sched-log.json"
    rr.save_core_path({"path": str(tmp_path)}, registry_path)
    monkeypatch.setattr(sched, "resolve_registry_path", lambda: registry_path)
    monkeypatch.setattr(sched, "CORE_SESSION_SCHEDULER_LOG_PATH", log_path)
    monkeypatch.setattr(sched, "_wait_for_toast_response", lambda core_path, **k: "yes")

    opened = {"called": False, "path": None}

    def fake_open(core_path):
        opened["called"] = True
        opened["path"] = core_path

    monkeypatch.setattr(sched, "_open_core_session", fake_open)

    sched.main()

    assert opened["called"] is True
    assert opened["path"] == str(tmp_path)
    runs = sched.load_scheduler_log(log_path)
    assert runs[0]["answer"] == "yes"
    assert runs[0]["sessionOpened"] is True


@pytest.mark.parametrize("answer", ["no", "timeout", "no_toast_provider"])
def test_main_does_not_open_session_when_not_yes(tmp_path, monkeypatch, answer):
    registry_path = tmp_path / "ssot-roots.json"
    log_path = tmp_path / "sched-log.json"
    rr.save_core_path({"path": str(tmp_path)}, registry_path)
    monkeypatch.setattr(sched, "resolve_registry_path", lambda: registry_path)
    monkeypatch.setattr(sched, "CORE_SESSION_SCHEDULER_LOG_PATH", log_path)
    monkeypatch.setattr(sched, "_wait_for_toast_response", lambda core_path, **k: answer)

    opened = {"called": False}
    monkeypatch.setattr(sched, "_open_core_session", lambda core_path: opened.__setitem__("called", True))

    sched.main()

    assert opened["called"] is False
    runs = sched.load_scheduler_log(log_path)
    assert runs[0]["answer"] == answer
    assert runs[0]["sessionOpened"] is False


def test_main_logs_error_instead_of_crashing_when_open_session_fails(tmp_path, monkeypatch):
    """D-096과 동일 원칙 — 무인 실행이라 main()이 여기서 죽으면 그 주기
    로그 자체가 안 남는다."""
    registry_path = tmp_path / "ssot-roots.json"
    log_path = tmp_path / "sched-log.json"
    rr.save_core_path({"path": str(tmp_path)}, registry_path)
    monkeypatch.setattr(sched, "resolve_registry_path", lambda: registry_path)
    monkeypatch.setattr(sched, "CORE_SESSION_SCHEDULER_LOG_PATH", log_path)
    monkeypatch.setattr(sched, "_wait_for_toast_response", lambda core_path, **k: "yes")

    def _boom(core_path):
        raise OSError("simulated Popen failure")

    monkeypatch.setattr(sched, "_open_core_session", _boom)

    sched.main()  # must not raise

    runs = sched.load_scheduler_log(log_path)
    assert runs[0]["sessionOpened"] is False
    assert "OSError" in runs[0]["error"]


# ------------------------------------------------------------ 작업 스케줄러 등록

def test_build_schtasks_command_uses_minute_trigger(monkeypatch):
    monkeypatch.setattr(sched, "resolve_scheduler_command", lambda: ["ssot-core-session-scheduler"])
    cmd = sched.build_schtasks_command()
    assert cmd == [
        "schtasks", "/create",
        "/tn", sched.DEFAULT_TASK_NAME,
        "/tr", "ssot-core-session-scheduler",
        "/sc", "MINUTE",
        "/mo", "60",
        "/f",
    ]


def test_build_schtasks_command_custom_interval():
    cmd = sched.build_schtasks_command(interval_minutes=15, command=["x"])
    assert cmd[cmd.index("/mo") + 1] == "15"


def test_build_schtasks_command_rejects_non_positive_interval():
    with pytest.raises(ValueError):
        sched.build_schtasks_command(interval_minutes=0, command=["x"])


def test_build_schtasks_command_quotes_parts_with_spaces():
    cmd = sched.build_schtasks_command(command=["C:\\Program Files\\python.exe", "C:\\a b\\sched.py"])
    tr_value = cmd[cmd.index("/tr") + 1]
    assert tr_value == '"C:\\Program Files\\python.exe" "C:\\a b\\sched.py"'


def test_build_schtasks_delete_and_query_commands():
    assert sched.build_schtasks_delete_command("MyTask") == ["schtasks", "/delete", "/tn", "MyTask", "/f"]
    assert sched.build_schtasks_query_command("MyTask") == ["schtasks", "/query", "/tn", "MyTask"]


def test_resolve_scheduler_command_prefers_installed_console_script(monkeypatch):
    monkeypatch.setattr(
        sched.shutil, "which",
        lambda name: r"C:\Scripts\ssot-core-session-scheduler.exe" if name == "ssot-core-session-scheduler" else None,
    )
    assert sched.resolve_scheduler_command() == [r"C:\Scripts\ssot-core-session-scheduler.exe"]


def test_resolve_scheduler_command_falls_back_to_interpreter(monkeypatch):
    monkeypatch.setattr(sched.shutil, "which", lambda name: None)
    cmd = sched.resolve_scheduler_command()
    assert cmd[0] == sched.sys.executable
    assert cmd[1].endswith("ssot_core_session_scheduler.py")


def test_is_scheduled_task_installed_true_on_zero_exit(monkeypatch):
    class _Result:
        returncode = 0
    monkeypatch.setattr(sched.subprocess, "run", lambda *a, **k: _Result())
    assert sched.is_scheduled_task_installed("x") is True


def test_is_scheduled_task_installed_false_when_schtasks_missing(monkeypatch):
    def _raise(*a, **k):
        raise FileNotFoundError("schtasks not found")
    monkeypatch.setattr(sched.subprocess, "run", _raise)
    assert sched.is_scheduled_task_installed("x") is False


def test_install_scheduled_task_calls_subprocess_with_built_command(monkeypatch):
    captured = {}

    class _Result:
        returncode = 0
        stdout = ""
        stderr = ""

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return _Result()

    monkeypatch.setattr(sched.subprocess, "run", _fake_run)
    result = sched.install_scheduled_task("MyTask", 15, command=["x"])
    assert result.returncode == 0
    assert captured["cmd"] == sched.build_schtasks_command("MyTask", 15, ["x"])


def test_uninstall_scheduled_task_calls_subprocess_with_delete_command(monkeypatch):
    captured = {}

    class _Result:
        returncode = 0

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return _Result()

    monkeypatch.setattr(sched.subprocess, "run", _fake_run)
    sched.uninstall_scheduled_task("MyTask")
    assert captured["cmd"] == ["schtasks", "/delete", "/tn", "MyTask", "/f"]
