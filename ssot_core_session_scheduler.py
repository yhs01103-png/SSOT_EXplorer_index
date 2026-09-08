"""SSOT_Explorer — 코어 세션 스케줄러(2026-09-07).

`ssot_background_watchdog.py`(D-088/D-095)와 같은 발상의 세 번째 무인 진입점 —
GUI도 Claude Code 세션도 안 열려 있을 때 Windows 작업 스케줄러가 이 스크립트를
주기 실행한다. 다만 워치독과 목적이 다르다: 워치독은 "문제를 찾아 큐잉"하고
사람은 다음 세션에서 그 큐를 본다(지연 소비). 이건 "레지스트리의 `corePath`
에서 Claude Code 세션 자체를 열지 말지"를 그 자리에서 바로 묻는다 — 그래서
2단계 게이트를 둔다:

1. (싸게) 토스트로 "열까요?"만 물음 — 5분 안에 응답 없으면 아무 것도 안 하고
   끝(세션 기동 비용 0).
2. "예"를 누른 경우에만 실제로 `corePath.path`에서 새 콘솔 창에 `claude` CLI를
   띄운다.

이 스크립트 자신은 여전히 아무 명령도 실행하지 않는다(P-01) — 여는 건 항상
"Claude Code 세션"이지 임의 명령이 아니고, 실제 명령 실행은 그 세션 안에서
Claude Code(호출한 에이전트) 자신이 판단한다.

**작업 스케줄러가 bare `claude`를 못 찾을 수 있다는 점(D-088과 같은 클래스
문제)**: D-088에서 bare `"python"`이 작업 스케줄러 프로세스 생성 컨텍스트에서
조용히 실패한 걸 실측으로 발견했다(대화형 셸 PATH와 다른 해석). `claude.exe`도
이 사용자 PATH(Machine PATH 아님)에만 있어 같은 위험이 있다 — 그래서
`shutil.which("claude")`로 절대경로를 미리 구해 커맨드에 직접 박는다.

**GUI/MCP 어느 쪽에도 안 묶임**: router_registry.py/router_notify.py/
router_proposals.py만 쓴다 — PySide6도 mcp SDK도 임포트 안 해서 core 설치만
으로 동작한다. 토스트(win11toast, `notify` extra)가 없으면 이번 주기는 조용히
건너뛴다(워치독과 동일한 낙관적 폴백).

사용법(단독 실행):
    python ssot_core_session_scheduler.py

작업 스케줄러 등록(Windows, 사람 확인 필요):
    ssot schedule-core-session
"""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import router_proposals
import router_registry
from router_notify import ToastProviderNotConfigured, send_toast
from router_paths import (
    CORE_SESSION_SCHEDULER_LOG_PATH,  # 이 스크립트 전용 실행 이력
)
from router_proposals import is_developer_mode, resolve_registry_path

log = logging.getLogger("ssot_explorer")

DEFAULT_TASK_NAME = "SSOT_Core_Session_Scheduler"
DEFAULT_INTERVAL_MINUTES = 60
TOAST_TIMEOUT_SECONDS = 300  # 5분 — 무응답이면 그냥 사라짐(세션 기동 비용 0)

SCHEDULER_LOG_MAX_ENTRIES = 500  # 진단용 — 세션 컨텍스트 로그(D-045)와 동일 상한


def load_scheduler_log(log_path: Path | None = None) -> list[dict]:
    path = log_path or CORE_SESSION_SCHEDULER_LOG_PATH
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return []


def _log_run(answer: str, session_opened: bool, log_path: Path, error: str | None = None) -> None:
    """매 실행을 원자적 쓰기로 기록(ssot_background_watchdog._log_run과 동일
    패턴) — 무인 실행이라 이 로그가 "그 주기에 뭐가 있었는지"를 알 수 있는
    유일한 흔적이다(D-096과 동일 이유)."""
    runs = load_scheduler_log(log_path)
    runs.append({
        "id": len(runs) + 1,
        "ranAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "answer": answer,  # "yes" | "no" | "timeout" | "no_toast_provider" | "no_core_path" | "error"
        "sessionOpened": session_opened,
        "error": error,
    })
    runs = runs[-SCHEDULER_LOG_MAX_ENTRIES:]
    router_proposals.atomic_write_json(log_path, runs)


def _wait_for_toast_response(core_path: str, timeout_seconds: int = TOAST_TIMEOUT_SECONDS) -> str:
    """win11toast.toast()는 블로킹이고 자체 타임아웃이 없다(activated/
    dismissed/failed 중 하나가 끝날 때까지 기다림, 실측 확인) — 별도 스레드
    에서 돌리고 메인 스레드가 join(timeout=...)으로 기다린다. timeout 안에
    응답이 없으면 "timeout"을 반환하고 이 프로세스는 곧 종료한다 — 프로토콜
    핸들러를 따로 등록하지 않았으므로(레포 전체에 activationType/protocol
    사용처가 win11toast 라이브러리 자신 말고는 없음, 실측 확인) 프로세스
    종료 후 토스트를 나중에 클릭해도 반응이 없다(알려진 제약, 문서화만
    하고 받아들임 — 5분이면 충분하다는 게 이번 세션 결정)."""
    result = {"value": "timeout"}

    def on_click(args):
        result["value"] = (args or {}).get("arguments", "no")

    def run():
        try:
            send_toast(
                "SSOT_Explorer — Core 세션을 열까요?",
                f"{core_path}에서 Claude Code 세션을 새로 엽니다.",
                buttons=[
                    {"activationType": "protocol", "arguments": "yes", "content": "열기"},
                    {"activationType": "protocol", "arguments": "no", "content": "닫기"},
                ],
                on_click=on_click,
                scenario="reminder",
            )
        except ToastProviderNotConfigured as e:
            log.info(f"토스트 알림 생략({e}) — 이번 주기는 건너뜀")
            result["value"] = "no_toast_provider"

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout=timeout_seconds)
    return result["value"]


def _resolve_claude_path() -> str:
    """resolve_watchdog_command()와 동일 기법(shutil.which) — 절대경로
    해석에 실패하면 bare "claude"로 폴백(그래도 안 죽게, 대신 D-088과 같은
    실패가 재현될 수 있다는 걸 알고 받아들이는 최후 폴백)."""
    found = shutil.which("claude")
    return found or "claude"


def _open_core_session(core_path: str) -> None:
    """main.py:1128(`cmd /K "cd /d ... && claude"`, O-002)과 같은 패턴이되,
    `claude`를 bare 이름이 아니라 절대경로로 박는다 — 작업 스케줄러가 띄운
    프로세스는 대화형 셸의 PATH를 그대로 물려받는다는 보장이 없다(D-088의
    bare `python` 실패와 같은 클래스 문제, claude.exe는 Machine PATH가
    아니라 User PATH에만 있는 것도 확인됨).

    2026-09-08 — `core_path`를 cmd 문자열에 f-string으로 끼워넣지 않는다
    (이전엔 `f'cd /d "{core_path}" && ...'`였음 — `corePath.path`에
    `"` 한 글자만 섞여 있어도 뒤에 임의 명령을 이어붙일 수 있는 명령
    인젝션이었다, 실측 재현 확인). `cwd=core_path`는 CreateProcess의
    lpCurrentDirectory 파라미터로 전달돼 셸 파싱을 거치지 않으므로 벡터
    자체가 사라진다 — 알려진 위험문자를 걸러내는 방식이 아니라 구조적 제거."""
    claude_path = _resolve_claude_path()
    subprocess.Popen(["cmd.exe", "/K", claude_path], cwd=core_path)


def main() -> None:
    """작업 스케줄러가 주기 실행하는 진입점. 워치독의 `is_developer_mode`
    게이팅과 동일 원칙 — 개발자 모드가 꺼져 있으면 토스트조차 안 띄운다."""
    registry_path = resolve_registry_path()
    if not is_developer_mode(registry_path):
        _log_run("developer_mode_off", False, CORE_SESSION_SCHEDULER_LOG_PATH)
        return

    core = router_registry.load_core_path(registry_path)
    if not core or not core.get("path"):
        log.info("corePath가 레지스트리에 없어 코어 세션 스케줄러를 건너뜀")
        _log_run("no_core_path", False, CORE_SESSION_SCHEDULER_LOG_PATH)
        return

    core_path = core["path"]
    error_message: str | None = None
    try:
        answer = _wait_for_toast_response(core_path)
    except Exception as e:
        log.error("코어 세션 스케줄러 토스트 대기 실패: %s", e, exc_info=True)
        answer = "error"
        error_message = f"{type(e).__name__}: {e}"

    session_opened = False
    if answer == "yes":
        try:
            _open_core_session(core_path)
            session_opened = True
        except Exception as e:
            log.error("코어 세션 오픈 실패: %s", e, exc_info=True)
            error_message = f"{type(e).__name__}: {e}"

    _log_run(answer, session_opened, CORE_SESSION_SCHEDULER_LOG_PATH, error=error_message)


# ---------------------------------------------------- 작업 스케줄러 등록(D-095와 동일 패턴)

def resolve_scheduler_command() -> list[str]:
    """resolve_watchdog_command()와 동일 원칙 — 설치된 콘솔 스크립트가
    있으면 최우선, 없으면 현재 인터프리터+파일 경로로 폴백."""
    installed = shutil.which("ssot-core-session-scheduler")
    if installed:
        return [installed]
    return [sys.executable, str(Path(__file__).resolve())]


def build_schtasks_command(
    task_name: str = DEFAULT_TASK_NAME,
    interval_minutes: int = DEFAULT_INTERVAL_MINUTES,
    command: list[str] | None = None,
) -> list[str]:
    """워치독의 build_schtasks_command()와 달리 `/sc daily`가 아니라
    `/sc MINUTE /mo N`을 쓴다 — "매일 한 번"이 아니라 "N분마다"가 이
    스케줄러의 실제 요구사항(60분 기본)이라 워치독 빌더를 그대로 못
    재사용한다(다른 스크립트, 다른 태스크라 워치독 쪽 빌더는 안 건드림)."""
    if interval_minutes < 1:
        raise ValueError(f"interval_minutes는 1 이상이어야 함: {interval_minutes!r}")
    cmd = command or resolve_scheduler_command()
    task_run = " ".join(f'"{part}"' if " " in part else part for part in cmd)
    return [
        "schtasks", "/create",
        "/tn", task_name,
        "/tr", task_run,
        "/sc", "MINUTE",
        "/mo", str(interval_minutes),
        "/f",
    ]


def build_schtasks_delete_command(task_name: str = DEFAULT_TASK_NAME) -> list[str]:
    return ["schtasks", "/delete", "/tn", task_name, "/f"]


def build_schtasks_query_command(task_name: str = DEFAULT_TASK_NAME) -> list[str]:
    return ["schtasks", "/query", "/tn", task_name]


def is_scheduled_task_installed(task_name: str = DEFAULT_TASK_NAME) -> bool:
    try:
        result = subprocess.run(
            build_schtasks_query_command(task_name),
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def install_scheduled_task(
    task_name: str = DEFAULT_TASK_NAME,
    interval_minutes: int = DEFAULT_INTERVAL_MINUTES,
    command: list[str] | None = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        build_schtasks_command(task_name, interval_minutes, command),
        capture_output=True, text=True, timeout=15,
    )


def uninstall_scheduled_task(task_name: str = DEFAULT_TASK_NAME) -> subprocess.CompletedProcess:
    return subprocess.run(
        build_schtasks_delete_command(task_name),
        capture_output=True, text=True, timeout=15,
    )


if __name__ == "__main__":
    main()
