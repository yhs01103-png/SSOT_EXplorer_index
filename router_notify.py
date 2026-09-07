"""SSOT_Explorer — 토스트 알림 레이어(2026-09-07, corePath 세션 스케줄러 도입 후속).

`ssot_background_watchdog.py`가 `win11toast`를 직접 감싸 쓰고 있던
`ToastProviderNotConfigured`/`send_toast()`를 여기로 뽑았다 — 새 코어 세션
스케줄러(`ssot_core_session_scheduler.py`)는 단순 fire-and-forget 토스트가
아니라 버튼+`on_click`+블로킹 대기가 필요해서, `send_toast()`에 `**kwargs`를
그대로 `win11toast.toast()`에 전달하게 확장했다 — 기존 워치독 호출부(제목+
본문만 주는 단순 호출)는 인자 그대로 호환된다.

`router_paths.py`와 같은 이유로 Qt 미의존 — 어느 진입점(GUI/CLI/헤드리스
스크립트)에서 임포트해도 PySide6를 끌고 오지 않는다."""
from __future__ import annotations


class ToastProviderNotConfigured(Exception):
    """win11toast(선택적 의존성, `notify` extra)가 설치 안 됐을 때 — 호출부는
    이 예외를 잡아 토스트만 건너뛰고 나머지 로직은 계속 진행한다
    (router_embeddings.EmbeddingProviderNotConfigured와 동일한 스켈레톤 패턴)."""


def send_toast(title: str, body: str, **kwargs) -> None:
    """win11toast.toast()를 그대로 감싼다 — kwargs로 buttons/on_click/scenario
    등을 그대로 전달할 수 있어 단순 알림(워치독)과 버튼+대기(코어 세션
    스케줄러) 양쪽을 하나의 진입점으로 지원한다."""
    try:
        from win11toast import toast
    except ImportError as e:
        raise ToastProviderNotConfigured(
            "win11toast가 설치돼 있지 않습니다 — `pip install ssot-explorer[notify]`"
        ) from e
    toast(title, body, **kwargs)
