"""SSOT_Explorer MCP 서버(2026-08-16, D-048) — "범용 IDE 플러그인" 방향의 첫
실현체.

**방향 전환 배경**: 지금까지 SSOT_Explorer의 자동화(드리프트 감지, 리뷰
신선도, InboxWatcher, 라우터)는 전부 "이 앱(PySide6 GUI) 또는 Claude Code
전용 SessionStart 훅" 안에서만 동작했다 — 둘 다 이 앱/Claude Code에 종속.
사용자가 명시한 방향은 다르다: **파일 수정/삭제/생성은 항상 IDE(또는 그 안의
AI 에이전트)가 하고, 이 프로젝트는 "신호"만 준다** — 그리고 그 신호를
Claude Code뿐 아니라 Cursor/Windsurf 등 MCP를 지원하는 어떤 IDE/에이전트에서도
받을 수 있어야 "범용"이다. Claude Code 훅(PreToolUse 등)은 Claude Code
전용이라 이 목표에 안 맞고, MCP(Model Context Protocol)가 지금 시점에 여러
AI 코딩 툴이 공통으로 지원하는 사실상 유일한 프로토콜이라 이걸 그릇으로
택했다.

**tool 목록** (D-046 개발자콘솔과 같은 "일단 동작하는 것부터" 판단으로
하나씩 스켈레톤 추가하는 중):
- `list_ssot_roots` — 등록 루트 목록(D-048)
- `check_readme_freshness` — README.md가 그 폴더 안 다른 파일들의 최신
  수정 시각(mtime) 대비 얼마나 뒤처졌는지(D-048). git 커밋 이력이 아니라
  **mtime 기반**인 이유: 등록된 5개 루트 전부 git 저장소가 아님(실측 확인,
  2026-08-16) — OneDrive로 동기화되는 일반 폴더라 git log를 쓸 수 없다.
  `lastReviewed`(D-018, 사람이 "리뷰했음"을 수동으로 기록, 180일 기준)와는
  다른 신호 — 이쪽은 "실제로 파일이 그만큼 안 낡았는지"를 자동 계산하는
  교차검증용.
- `classify_content` — 텍스트 하나가 등록 루트 중 어디에 속할지 순위
  매김("맥락형 인덱싱", D-044/D-049 다음 단계). 기존 `router_orchestrator.
  orchestrate()`(D-063부로 6단계 파이프라인)를 그대로 재사용 — 새 분류
  로직 없음.
- `list_triggered_actions` — 액션 레지스트리(D-058, O-013, D-061). 등록
  루트가 `actions: [{trigger, policy, scriptPath?, prompt?}]`를 선언해두면
  (scriptPath/prompt 중 최소 하나는 필수, D-061 — 실행 스크립트든 순수
  자연어 규칙이든), 호출자가 넘긴 `changed_paths`와 `trigger`(fnmatch
  글롭)가 매치되는 항목만 신호로 돌려준다. "이런 조건이면 이게 관련
  있다"는 신호만 줄 뿐, 스크립트 실행이든 프롬프트 적용이든 자동/승인
  판단은 전부 호출한 에이전트 몫(P-01 그대로 — 이 tool도 파일 조작·
  프로세스 실행을 절대 안 함). 첫 실사용 사례: Lazzy_App_OS_Monorepo/
  productized/check_drift.py(포팅한 소스가 원본 대비 드리프트났는지 검사).
- `list_registered_actions` — 액션 전체 조회(D-061). `changed_paths` 매칭
  없이 등록된 actions를 그대로 나열한다(root_label 생략 시 전체 루트) —
  "지금 뭐가 등록돼 있는지 보여줘" 같은 순수 조회용, `list_triggered_
  actions`와 달리 매치 판단을 아예 안 한다.
- `list_missing_index_folders` — 인덱스 누락 탐지(D-060). 등록 루트 바로
  밑(depth=1)의 하위 폴더 중 CLAUDE.md/README.md가 (둘 중 하나라도) 없는
  것만 후보로 반환한다. dot-폴더와 흔한 의존성/빌드 디렉토리(node_modules,
  venv 등)는 애초에 후보에서 제외. 그 폴더가 정말 "자기만의 규칙이 필요한
  단위"인지, 그렇다면 실제로 뭘 써야 할지는 여전히 호출한 에이전트가
  판단·작성(P-01, README 자동생성은 이 프로젝트가 계속 피해온 영역).
- `check_labeled_folders_audit` — 라벨 폴더(`labeledFolders[]`, O-018(b)/
  D-073) 감사 상태 조회. 각 항목의 30일 감사 문턱값(`lastAudited` 기준
  남은 일수) + README.md의 `<!-- SSOT-LABEL: 이름 -->` 자기선언 마커가
  레지스트리 label과 실제로 일치하는지까지 신호로 반환. 라벨-폴더-README
  3자 일치 감사 자체(README 생성/재발급, 이동추적)는 이 tool이 하지 않고
  신호만 준다 — 실제 감사는 Claude Code가 이 신호를 보고 세션 안에서
  직접 수행(P-01, 다른 tool과 동일 원칙).

**읽기 전용(P-01) 그대로 유지 — 단, 프로젝트 파일에 한정**: 이 서버는
README.md/CLAUDE.md 같은 **프로젝트 파일은 절대 안 쓴다.** 결과를 받은
IDE/에이전트가 알아서 판단해서 (필요하면) 자기 도구로 직접 고친다. 다만
`classify_content`는 호출될 때마다 이 앱 **자신의 내부 로그**(오케스트레이션
실행 이력 `ssot_orchestrator_log.json`, 키워드 관측 `ssot_keyword_
registry.json`)에는 계속 기록을 쌓는다 — 이건 MCP라서 새로 생긴 게 아니라
D-044부터 GUI/CLI가 이미 하던 동작 그대로 재사용한 것뿐.

2026-08-21(D-071, O-010 해소) — `load_roots`/`find_index_files`가
router_registry.py로 이관되면서, 이 서버는 이제 PySide6를 전혀 로드하지
않고도 완전히 헤드리스하게 동작한다(예전엔 `from main import ...`가
main.py 전체(PySide6 포함)를 끌어왔음).

사용법(단독 실행, stdio transport):
    python ssot_mcp_server.py
IDE 쪽 mcp 설정(예: Claude Code `.mcp.json`)에 이 파일을 커맨드로 등록하면
붙는다 — 이번 라운드는 서버 코드 자체까지만, 실제 등록 설정은 별도(O-011로
기록).
"""
from __future__ import annotations

import fnmatch
import functools
from datetime import date
from pathlib import Path

from mcp.server import MCPServer
from mcp.types import Completion

import router_orchestrator  # Qt 미의존 순수 모듈 — main.py와 달리 순환참조 없이 top-level import 가능
import router_registry  # Qt 미의존(D-069/D-071) — load_roots/find_index_files
from router_proposals import (  # Qt 미의존, 안전하게 top-level import
    is_developer_mode,
    record_decision,
    resolve_registry_path,
)

# 2026-08-21(D-071) — main.py의 REGISTRY_PATH와 같은 로직(router_proposals.
# resolve_registry_path())을 이 모듈도 top-level에서 직접 계산한다 — 이제
# main.py를 전혀 안 거치므로 지연 import가 필요 없다.
REGISTRY_PATH = resolve_registry_path()

# mtime 기반이라 사람 리뷰 주기(REVIEW_STALE_DAYS=180, D-018)보다 훨씬
# 짧게 잡는다 — 이건 "실제 파일 변경 대비 문서가 며칠 뒤처졌는지"라, 활발히
# 바뀌는 폴더라면 한 달만 밀려도 신호로 볼 가치가 있다고 판단(실측 데이터
# 없음 — H-009와 같은 "재현/사용 후 조정" 대상, 기본값일 뿐).
README_STALE_DAYS = 30

# D-060 — list_missing_index_folders가 후보에서 제외하는 흔한 의존성/빌드
# 디렉토리(dot-폴더는 별도로 startswith(".")로 걸러짐, SearchWorker(D-013)와
# 동일 관례). 이 목록에 없는 낯선 이름은 일부러 그대로 후보에 남긴다 —
# "모르면 보여준다"가 "모르면 숨긴다"보다 이 tool의 목적(누락 발견)에 맞음.
_NOISE_DIR_NAMES = {
    "node_modules", "venv", "__pycache__", "dist", "build",
    "target", "bin", "obj",
}

server = MCPServer(
    "ssot-explorer",
    version="1.0.0",
    instructions=(
        "SSOT_Explorer 레지스트리에 등록된 여러 프로젝트 루트에 대한 읽기 전용 "
        "신호를 제공한다. 파일을 직접 쓰거나 지우지 않는다 — 결과를 보고 실제 "
        "조치는 호출한 에이전트가 한다."
    ),
)


_DEV_MODE_OFF = {
    "error": "developer_mode_disabled",
    "message": (
        "SSOT_Explorer 앱에서 개발자 모드가 꺼져 있어 이 MCP 서버 기능이 "
        "비활성화돼 있습니다. 앱 툴바의 '개발자 모드' 버튼으로 다시 켤 수 "
        "있습니다."
    ),
}


def _dev_mode_gate(*, returns_list: bool = False, returns_str: bool = False):
    """D-097 — `if not is_developer_mode(REGISTRY_PATH): return ...` 2줄
    가드가 tool 8개에 그대로 복붙돼 있던 걸(상용 비교 분석에서 지적된
    지점) 데코레이터 하나로 모은다. 반환 타입이 tool마다 dict 하나
    (classify_content/record_classification_feedback)거나 list[dict]
    하나짜리 리스트(나머지 6개)라 그 차이만 `returns_list`로 받는다 —
    실제 게이트 판단(is_developer_mode 호출)과 오프라인 응답값은 한
    곳(`_DEV_MODE_OFF`)에만 있다.

    `@server.tool()`보다 안쪽에 둔다(데코레이터는 아래→위로 적용되므로
    `@server.tool() / @_dev_mode_gate(...) / def foo(): ...` 순서) — 그래야
    MCP 서버가 등록하는 건 이 게이트를 통과한 뒤 원본을 부르는 wrapper다.
    `functools.wraps`로 `__name__`/`__doc__`/`__wrapped__`를 보존해서
    `inspect.signature()`가 원본 시그니처를 그대로 보고(MCP SDK의 파라미터
    스키마 생성), 테스트가 `mcp_srv.<tool>(...)`으로 직접 불러도 동일하게
    동작한다(server.tool()이 원본을 그대로 반환한다는 기존 실측 확인,
    test_ssot_mcp_server.py 상단 참고 — 이 데코레이터를 하나 더 씌워도 그
    성질은 그대로 유지됨. server.prompt()도 동일하게 원본을 그대로
    반환하므로 `shortcut`/`snippet` 프롬프트도 이 데코레이터를 그대로
    씀 — `returns_str=True`, str 하나를 반환하는 세 번째 모드).
    `returns_list`/`returns_str` 둘 다 False면 dict 하나짜리 반환(기존
    2개 tool)."""
    off_value: str | list[dict] | dict
    if returns_str:
        off_value = _DEV_MODE_OFF["message"]
    elif returns_list:
        off_value = [_DEV_MODE_OFF]
    else:
        off_value = _DEV_MODE_OFF

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            if not is_developer_mode(REGISTRY_PATH):
                return off_value
            return func(*args, **kwargs)
        return wrapper

    return decorator


@server.tool()
@_dev_mode_gate(returns_list=True)
def list_ssot_roots() -> list[dict]:
    """등록된 SSOT 루트 목록을 반환한다(label/path/scope/참조조건 요약) —
    다른 tool을 부르기 전에 어떤 루트가 있는지 확인하는 용도. `pathExists`
    가 false면 폴더가 삭제/이동됐을 수 있다는 신호(D-052) — 등록 해제
    여부는 항상 호출한 쪽/사람이 판단, 이 tool이 자동으로 지우지 않는다.

    2026-08-17(D-057) — 개발자 모드가 꺼져 있으면 빈 응답 대신 명시적
    에러 dict 하나만 반환(`_dev_mode_gate`, D-097 — tool 8개 공통)."""
    return [
        {
            "label": r.get("label", ""),
            "path": r.get("path", ""),
            "scope": r.get("scope"),
            "referenceCondition": (r.get("referenceCondition") or "")[:200],
            "pathExists": Path(r.get("path", "")).is_dir(),
        }
        for r in router_registry.load_roots(REGISTRY_PATH)
    ]


@server.tool()
@_dev_mode_gate(returns_list=True)
def check_readme_freshness(
    root_label: str | None = None, stale_days: int = README_STALE_DAYS
) -> list[dict]:
    """등록된 루트(들)의 README.md가 그 폴더 안 다른 파일들의 최신 수정
    시각(mtime) 대비 며칠이나 뒤처졌는지 확인한다. root_label을 주면 그
    루트 하나만, 안 주면 등록된 전체를 확인한다. 파일을 절대 고치지 않는다
    — status가 "stale"이면 호출한 에이전트/사람이 README를 검토할지
    판단한다. 개발자 모드가 꺼져 있으면 에러 dict 하나만 반환한다
    (`_dev_mode_gate`, D-097)."""
    roots = router_registry.load_roots(REGISTRY_PATH)
    if root_label is not None:
        roots = [r for r in roots if r.get("label") == root_label]
        if not roots:
            return [{"status": "label_not_found", "label": root_label}]
    return [router_registry.check_root_readme_freshness(r, stale_days) for r in roots]


@server.tool()
@_dev_mode_gate(returns_list=False)
def classify_content(text: str) -> dict:
    """텍스트 하나를 등록된 SSOT 루트들과 대조해 어디에 속할지 순위 매긴
    후보를 반환한다 — 이미 있는 6단계 분류 파이프라인(router_orchestrator.
    orchestrate(), D-032~D-063)을 그대로 재사용, 새 로직 없음. 프로젝트
    파일(README.md/CLAUDE.md 등)은 절대 안 건드린다 — 어디에 실제로
    저장할지는 호출한 에이전트/사람이 이 결과를 보고 판단한다(P-01,
    범용 IDE 플러그인 방향, D-048).

    **주의 — "파일 조작 없음"의 정확한 범위**: 프로젝트 파일은 안 건드리지만
    이 앱 자신의 내부 관측 로그(오케스트레이션 실행 이력, 키워드 관측
    카운트)는 기존 GUI/CLI와 똑같이 계속 쌓인다 — MCP로 옮겨서 새로 생긴
    부작용이 아니라 D-044부터 있던 동작 그대로다.

    개발자 모드가 꺼져 있으면 분류를 아예 실행하지 않고 에러 dict만
    반환한다(`_dev_mode_gate`, D-097) — 내부 로그도 안 쌓인다.

    **최종적으로 어느 루트를 선택했는지 결정했으면 `record_classification_
    feedback`을 그 candidate로 호출해달라(D-092, O-012)** — 강제는 아니지만,
    호출 안 하면 이 판단의 승인/거부 데이터가 전혀 안 쌓여서 신뢰 폐루프
    (trusted/acceptanceRate)와 향후 랭킹 재조정 둘 다 영영 근거 데이터를
    못 모은다."""
    return router_orchestrator.orchestrate(text, router_registry.load_roots(REGISTRY_PATH))


@server.tool()
@_dev_mode_gate(returns_list=False)
def record_classification_feedback(candidate: dict, content_preview: str, decision: str) -> dict:
    """`classify_content()`가 반환한 `candidates` 배열의 항목 하나를 실제로
    채택했는지(`decision="approved"`) 아니면 다른 곳으로 갔는지
    (`decision="cancelled"`)를 기록한다(D-092, O-012).

    **왜 필요한가**: GUI(SaveDocumentDialog)는 승인/취소 버튼을 누르는 순간
    `router_proposals.record_decision()`이 자동으로 불려서 신뢰 폐루프
    데이터(`ssot_router_proposals.json`/`ssot_router_trust.json`, D-029/D-030)
    가 쌓인다. MCP 경유 호출에는 그 "버튼"에 해당하는 이벤트가 아예 없어서
    (`classify_content`는 신호만 주고 끝), 지금까지 이 채널로는 그 데이터가
    하나도 안 쌓이고 있었다 — `acceptance_rate()`/`is_trusted()`가 실사용
    다수를 차지하는 MCP 경로에서는 영원히 비어있는 상태였다는 뜻.

    `candidate`는 `classify_content()`가 반환한 `candidates` 배열의 항목
    하나를 그대로 넘기면 된다 — 실제로는 `rootLabel`/`rootPath`/`score`/
    `reason`만 쓰이고 나머지 필드(`signals`/`matchedKeywords` 등)는 무시된다.
    `decision`은 `"approved"`|`"cancelled"`만 허용 — 다른 값이면 다른 tool처럼
    조용히 무시하지 않고 `ValueError`를 그대로 전달한다(호출측 실수를 바로
    드러낸다).

    기록된 데이터는 (1) 개발자 탭의 "분류 피드백 이력" 뷰에서 사람이 그대로
    볼 수 있고 (2) 다음 `classify_content` 호출부터 `orchestrate()` 5단계
    (trust_annotation)가 자동으로 다시 읽어 후보에 주석을 붙인다 — 별도
    조회 tool 없이 다음 호출에 자연히 반영된다.

    **호출은 강제가 아니다** — 안 불러도 아무 일도 안 일어나며,
    `classify_content` 스스로 이 tool을 대신 호출하지 않는다(응답률은
    O-012가 이미 기록해둔 미지수).

    개발자 모드가 꺼져 있으면 다른 tool과 동일하게 기록 없이 에러 dict만
    반환한다(`_dev_mode_gate`, D-097)."""
    return record_decision(candidate, content_preview, decision)


@server.tool()
@_dev_mode_gate(returns_list=True)
def list_triggered_actions(root_label: str, changed_paths: list[str]) -> list[dict]:
    """등록 루트의 `actions`(D-058, O-013) 중 `changed_paths`와 `trigger`가
    매치되는 것만 신호로 반환한다 — 스크립트를 절대 실행하지 않는다(P-01,
    다른 tool과 동일 원칙). `trigger`는 fnmatch 글롭 패턴으로 각
    changed_path 문자열 전체와 대조한다 — 경로 구분자(윈도우 `\\` vs
    posix `/`)는 정규화하지 않으므로, 호출자가 자기 쪽에서 쓰는 형식과
    trigger 글롭의 형식을 맞춰야 한다.

    반환된 각 항목의 `policy`("auto"|"approve")는 힌트일 뿐 강제가
    아니다 — 실제로 스크립트를 돌릴지, 돌리기 전에 사용자 승인을 받을지는
    호출한 에이전트가 판단한다. `scriptExists`는 D-052(pathExists)와 같은
    원칙 — scriptPath가 그 사이 없어졌을 수 있다는 신호일 뿐 자동으로
    걸러내지 않는다.

    root_label을 못 찾으면 check_readme_freshness와 동일하게
    label_not_found 신호 하나만 반환. 개발자 모드가 꺼져 있으면 다른
    tool과 동일하게 에러 dict 하나만 반환한다(`_dev_mode_gate`, D-097)."""
    roots = [r for r in router_registry.load_roots(REGISTRY_PATH) if r.get("label") == root_label]
    if not roots:
        return [{"status": "label_not_found", "label": root_label}]

    matched: list[dict] = []
    for action in roots[0].get("actions", []):
        trigger = action.get("trigger", "")
        matched_path = next(
            (p for p in changed_paths if trigger and fnmatch.fnmatch(p, trigger)), None
        )
        if matched_path is None:
            continue
        script_path = action.get("scriptPath", "")
        matched.append(
            {
                "trigger": trigger,
                "matchedPath": matched_path,
                "scriptPath": script_path,
                "scriptExists": bool(script_path) and Path(script_path).is_file(),
                # D-061 — 순수 프롬프트(자연어 규칙) 액션. scriptPath 없이
                # 이 필드만 있을 수 있다 — 호출한 에이전트가 실행 파일 없이
                # 이 지시문 자체를 판단 근거로 쓴다.
                "prompt": action.get("prompt", ""),
                "policy": action.get("policy", "approve"),
                "description": action.get("description", ""),
            }
        )
    return matched


@server.tool()
@_dev_mode_gate(returns_list=True)
def list_registered_actions(root_label: str | None = None) -> list[dict]:
    """등록된 actions(D-058/D-061)를 매칭 없이 그대로 나열한다 —
    `list_triggered_actions`가 changed_paths와 대조해 매치되는 것만
    돌려주는 것과 달리, 이건 "지금 뭐가 등록돼 있는지" 자체를 보여주는
    순수 조회용이다. root_label을 생략하면 등록된 모든 루트의 actions를
    합쳐서 반환(각 항목에 rootLabel을 붙여 어디 소속인지 구분).

    scriptPath가 있는 항목은 scriptExists(D-052 원칙 — 신호만, 자동으로
    안 거름)도 같이 계산. prompt만 있고 scriptPath가 없는 순수 규칙
    항목은 scriptPath/scriptExists가 빈 값/False로 나온다(D-061).

    root_label을 줬는데 못 찾으면 다른 tool과 동일하게 label_not_found.
    개발자 모드가 꺼져 있으면 에러 dict 하나만(`_dev_mode_gate`, D-097)."""
    roots = router_registry.load_roots(REGISTRY_PATH)
    if root_label is not None:
        roots = [r for r in roots if r.get("label") == root_label]
        if not roots:
            return [{"status": "label_not_found", "label": root_label}]

    results: list[dict] = []
    for r in roots:
        for action in r.get("actions", []):
            script_path = action.get("scriptPath", "")
            results.append(
                {
                    "rootLabel": r.get("label", ""),
                    "trigger": action.get("trigger", ""),
                    "scriptPath": script_path,
                    "scriptExists": bool(script_path) and Path(script_path).is_file(),
                    "prompt": action.get("prompt", ""),
                    "policy": action.get("policy", "approve"),
                    "description": action.get("description", ""),
                }
            )
    return results


@server.tool()
@_dev_mode_gate(returns_list=True)
def list_missing_index_folders(root_label: str) -> list[dict]:
    """등록 루트 바로 밑(depth=1)에서 CLAUDE.md/README.md가 (둘 중
    하나라도) 없는 하위 폴더를 후보로 반환한다 — 파일을 절대 안 만든다
    (P-01). dot-폴더(.git 등)와 흔한 의존성/빌드 디렉토리(node_modules,
    venv, __pycache__, dist, build, target, bin, obj)는 애초에 후보에서
    제외 — 대부분 자기만의 규칙이 필요 없는 노이즈일 확률이 매우 높음.

    반환된 각 후보가 정말 "자기만의 CLAUDE.md/README.md가 필요한 의미
    있는 단위"인지, 그렇다면 실제로 무슨 내용을 써야 하는지는 전부 호출한
    에이전트가 그 폴더 내용을 보고 판단한다 — README 자동 생성은 이
    프로젝트가 계속 피해온 영역(`generate_init_readme_md`가 존재하지만
    실제로는 어디서도 호출되지 않는 것과 같은 이유, D-060).

    depth=1만 보는 이유 — 더 깊은 계층은 Claude Code의 CLAUDE.md 트리
    워킹(cwd에서 위로 올라가며 자동 로드)이 이미 커버하므로, 이 tool까지
    깊이 내려갈 필요가 낮다고 판단(H-009식 "재현/사용 후 조정" 대상 —
    실사용상 부족하면 나중에 깊이 옵션 추가).

    root_label을 못 찾으면 다른 tool과 동일하게 label_not_found 신호.
    개발자 모드가 꺼져 있으면 다른 tool과 동일하게 에러 dict 하나만
    반환한다(`_dev_mode_gate`, D-097)."""
    roots = [r for r in router_registry.load_roots(REGISTRY_PATH) if r.get("label") == root_label]
    if not roots:
        return [{"status": "label_not_found", "label": root_label}]

    root_path = Path(roots[0].get("path", ""))
    if not root_path.is_dir():
        return [{"status": "root_missing", "label": root_label, "path": str(root_path)}]

    candidates: list[dict] = []
    try:
        children = sorted(root_path.iterdir())
    except OSError:
        return candidates
    for entry in children:
        if not entry.is_dir():
            continue
        if entry.name.startswith(".") or entry.name in _NOISE_DIR_NAMES:
            continue
        index = router_registry.find_index_files(entry)
        has_claude = "claude.md" in index
        has_readme = "readme.md" in index
        if has_claude and has_readme:
            continue
        candidates.append(
            {"path": str(entry), "hasClaudeMd": has_claude, "hasReadmeMd": has_readme}
        )
    return candidates


@server.tool()
@_dev_mode_gate(returns_list=True)
def check_labeled_folders_audit(label: str | None = None) -> list[dict]:
    """등록된 라벨 폴더(들)의 감사 상태를 확인한다(O-018(b)/D-073). label을
    주면 그 하나만, 안 주면 등록된 전체를 확인한다. 각 항목에:
    - `auditStatus`/`daysRemaining` — `lastAudited` 대비 30일 문턱값
      (`router_registry.labeled_folder_audit_status`). "never_audited"는
      한 번도 감사 안 된 상태로 즉시 `due`와 동일하게 취급해야 함.
    - `pathExists` — 폴더가 실제로 있는지(D-052와 동일 원칙, 없어졌으면
      이동/삭제 가능성 — 이 tool이 자동으로 재탐색하지 않는다).
    - `markerLabel` — README.md 맨 위 `<!-- SSOT-LABEL: 이름 -->` 자기선언
      값(없으면 None).
    - `markerMatches` — markerLabel이 레지스트리 label과 실제로 같은지.
      `pathExists`가 False거나 README가 없으면 None(비교 불가).
    - `previousLabels`/`staleRegistryReferences` — D-086, O-020 4번째 체크.
      이 폴더가 실제로 리네임된 적 있어(`previousLabels`에 옛 이름이
      기록돼 있어) 등록 루트들의 referenceCondition 프로즈 안에 그 옛
      이름이 아직 하드코딩돼 남아있으면 여기 뜬다(레지스트리 텍스트만
      대조 — 상위 README 인덱스 표/자기참조까지는 Claude Code가 직접
      grep으로 확인해야 함, `router_registry.find_stale_registry_
      references` 참고).
    파일을 절대 안 고친다 — 3자 불일치가 보이면 실제로 README를 만들거나
    고칠지는 호출한 에이전트(Claude Code)가 판단한다. 개발자 모드가
    꺼져 있으면 다른 tool과 동일하게 에러 dict 하나만 반환한다
    (`_dev_mode_gate`, D-097)."""
    folders = router_registry.load_labeled_folders(REGISTRY_PATH)
    if label is not None:
        folders = [f for f in folders if f.get("label") == label]
        if not folders:
            return [{"status": "label_not_found", "label": label}]

    roots = router_registry.load_roots(REGISTRY_PATH)
    today = date.today()
    results: list[dict] = []
    for entry in folders:
        audit = router_registry.labeled_folder_audit_status(entry, today)
        folder_path = Path(entry.get("path", ""))
        path_exists = folder_path.is_dir()

        marker_label: str | None = None
        marker_matches: bool | None = None
        if path_exists:
            readme_path = folder_path / "README.md"
            if readme_path.is_file():
                marker_label = router_registry.read_ssot_label_marker(readme_path)
                marker_matches = marker_label == entry.get("label")

        results.append(
            {
                "label": entry.get("label", ""),
                "path": entry.get("path", ""),
                "parentLabel": entry.get("parentLabel"),
                "auditStatus": audit["status"],
                "daysRemaining": audit["daysRemaining"],
                "pathExists": path_exists,
                "markerLabel": marker_label,
                "markerMatches": marker_matches,
                "previousLabels": entry.get("previousLabels", []),
                "staleRegistryReferences": router_registry.find_stale_registry_references(entry, roots),
            }
        )
    return results


def _core_path_entry() -> dict:
    return router_registry.load_core_path(REGISTRY_PATH) or {}


@server.prompt(
    name="shortcut",
    description="등록된 셸 명령/경로 바로가기 중 하나를 골라 실행 지시를 만든다",
)
@_dev_mode_gate(returns_str=True)
def shortcut(name: str) -> str:
    """corePath.shortcuts[]에서 name이 일치하는 항목을 찾아, Claude Code
    (호출한 에이전트) 자신이 Bash 도구로 직접 실행하도록 지시하는 문장을
    반환한다 — SSOT_Explorer/MCP 서버는 이번에도 아무것도 실행하지 않는다
    (P-01 그대로 유지, 유일한 실행 주체는 항상 호출한 에이전트). 일치하는
    항목이 없으면 예외 대신 등록된 이름 목록을 안내한다(다른 tool들의
    label_not_found 관용구와 동일한 우아한 실패 패턴)."""
    shortcuts = _core_path_entry().get("shortcuts", [])
    entry = next((s for s in shortcuts if s.get("name") == name), None)
    if entry is None:
        names = ", ".join(s.get("name", "") for s in shortcuts) or "(등록된 shortcut 없음)"
        return f"'{name}' shortcut을 찾을 수 없습니다. 등록된 이름: {names}"
    path = entry.get("path", "")
    location = f"{path}에서 " if path else ""
    return f"다음 명령을 {location}실행하세요(Bash 도구로 직접): {entry['command']}"


@server.prompt(
    name="snippet",
    description="자주 쓰는 자연어 문구 중 하나를 골라 그대로 붙여넣는다",
)
@_dev_mode_gate(returns_str=True)
def snippet(name: str = "0") -> str:
    """corePath.snippets[]에서 name이 일치하는 항목을 찾아 저장된 prompt
    원문을 가공 없이 그대로 반환한다 — "복사 붙여넣기처럼" 쓰는 게 이
    기능의 핵심이라 shortcut과 달리 실행 지시 문장으로 감싸지 않는다.
    일치하는 항목이 없으면 등록된 이름 목록을 안내한다.

    2026-09-08 — name 기본값 "0". Prompt.from_function이 파이썬 기본값
    유무로 required를 매기므로(mcp/server/mcpserver/prompts/*.py), 기본값을
    주면 클라이언트가 인자 없이 `/ssot-explorer:snippet`만 호출해도
    "Missing required argument" 없이 통과해 name="0"으로 호출된다 — "0"이
    관례상 메타/목록-확인 프로토콜 슬롯이라 인자 없는 호출의 기본 동작으로
    자연스럽게 맞는다(등록 안 돼 있으면 기존처럼 이름 목록 안내로 우아하게
    실패). shortcut()은 "이름 없이 호출"할 자연스러운 기본값이 없어 그대로
    둠(요청 범위 밖이기도 함)."""
    snippets = _core_path_entry().get("snippets", [])
    entry = next((s for s in snippets if s.get("name") == name), None)
    if entry is None:
        names = ", ".join(s.get("name", "") for s in snippets) or "(등록된 snippet 없음)"
        return f"'{name}' snippet을 찾을 수 없습니다. 등록된 이름: {names}"
    return entry["prompt"]


@server.completion()
async def handle_completion(ref, argument, context):
    """`/shortcut`·`/snippet`의 name 인자를 타이핑할 때 후보를 필터링해
    보여주는 completion/complete 핸들러 — Tool이 아니라 Prompt를 쓴 이유
    그 자체(이 메커니즘은 Prompt/리소스템플릿 전용, Tool엔 없음). 개발자
    모드가 꺼져 있으면 다른 tool/prompt와 동일하게 아무 후보도 안 보여준다
    (여기서만 이름 목록이 새는 걸 막는 별도 체크 — 반환 타입이 Completion
    이라 `_dev_mode_gate`의 기존 세 모드 중 어디에도 안 맞아 인라인으로 둠)."""
    if getattr(ref, "name", None) not in ("shortcut", "snippet"):
        return None
    if not is_developer_mode(REGISTRY_PATH):
        return Completion(values=[])
    core = _core_path_entry()
    pool = core.get("shortcuts", []) if ref.name == "shortcut" else core.get("snippets", [])
    partial = (argument.value or "").lower()
    names = [e.get("name", "") for e in pool if partial in e.get("name", "").lower()]
    return Completion(values=names[:100])


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
