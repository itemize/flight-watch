# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

주말 가족여행 항공권(3인 왕복 직항)을 1시간마다 찾아 조건에 맞으면 텔레그램으로 알리고, GitHub Pages 에 목록을 보여주는 개인 프로젝트. 검색 조건·예산·노선은 모두 `config.yaml` 에 있다. 사용자용 설명은 `README.md`.

코드 주석, 로그, 커밋 메시지, 테스트 이름 설명은 한국어로 쓴다.

## 명령

```bash
pip install -r requirements.txt        # Actions 와 같은 환경
pip install -r requirements-pc.txt     # + Playwright (구글을 Chrome 으로 확인할 때만)
pip install -r requirements-naver.txt  # + baenggipyo (네이버 확인. 그다음 python -m baenggipyo install-browser)
pip install -r requirements-dev.txt    # + pytest

pytest                                 # 전체 (네트워크를 쓰지 않음)
pytest tests/test_fallback.py          # 파일 하나
pytest tests/test_health.py::test_parse_rpc_uses_last_complete_chunk   # 테스트 하나

python -m flightwatch.main --dry-run --dest KIX --limit-weekends 2   # 실제 검색, 알림·기록 저장 없음
python -m flightwatch.sales --dry-run
python -m flightwatch.gcheck --no-push --limit 5                     # 구글 확인 시험, 저장소에 올리지 않음
python -m flightwatch.naver --limit 3                                # 네이버 확인 시험, 아무것도 저장하지 않음
python -m http.server 8765 -d docs                                   # 웹페이지 로컬 확인
```

- 로컬 가상환경은 `.venv` (Windows: `.venv/Scripts/python`). 린터·빌드 단계는 없다.
- Windows 콘솔(cp949)에서는 `₩` 등을 찍다 죽으므로 `PYTHONIOENCODING=utf-8` 을 붙인다.
- `--dry-run` 이어도 Kiwi.com·AviaSeek 에는 실제로 묻는다. AviaSeek 은 IP 당 하루 50건 제한이 있다.
- `gcheck` 를 `--no-push` 없이 돌리면 `main` 에 커밋·푸시까지 한다. 이 폴더가 아니라 `.git/gcheck-main` 에 풀어 둔 `origin/main` 사본(`gcheck.main_copy`, git worktree)에서 읽고 고치고 올리므로, 이 폴더의 브랜치·푸시 안 한 커밋·고치던 파일은 건드리지 않는다. `--no-push` 는 이 폴더의 파일을 고친다.

## 구조

### 두 곳에서 돈다

Google 은 GitHub Actions 같은 서버의 조회를 거절한다. 그래서 검색이 둘로 나뉘어 있고, 서로 `state/` 파일을 저장소에 올려 주고받는다.

- **GitHub Actions** (`.github/workflows/search.yml`, 매시 17분): `flightwatch.sales` → `flightwatch.main` → `state/`, `docs/` 커밋 → Pages 배포. `naver.yml` 은 네이버만 물어 로그에 찍는 수동 시험이다 (저장 안 함. `naver.py`·워크플로를 고친 PR 에서도 돈다).
- **집 PC** (`flightwatch.gcheck`, 수동 또는 작업 스케줄러): Actions 가 남긴 후보를 구글 왕복 검색으로 확인해 올린다.

`main.py` 의 흐름:

1. `kiwi.sweep` 으로 전체 노선×주말을 훑는다. 여기서 받은 항공편이 목록의 바탕이고, 예산×`kiwi.price_margin` 이하 가격은 `state/candidates.json` 에 후보로 남긴다. `health.problem` 이 훑기를 못 믿겠다고 하면 이전 목록을 그대로 두고 하루 한 번 경고만 보낸다.
2. `state/google_deals.json` 에서 `google.fresh_hours` 안에 PC 가 확인한 구글 가격을 읽는다 (Actions 는 구글에 직접 묻지 않는다).
3. AviaSeek 에 실행마다 몇 건만 묻는다. 목록에 있는 AviaSeek 가격 중 오래돼 가는 것(`site.stale`)을 먼저, 나머지는 물어본 지 오래된 후보 순(`aviaseek.pick`). 달러로만 받으므로 Kiwi.com 의 같은 항공편 가격으로 환율을 구하고, 편명이 없어 알려진 항공편과 맞는 것만 쓴다.
4. 네이버 항공권에 실행마다 `naver.max_per_run` 건만 묻는다 (`naver.py` 가 baenggipyo CLI 를 돌린다. 한 건에 15~20초). baenggipyo 가 없으면 건너뛴다. 판매처가 비어 있는 가격은 항공사 광고 칸의 가격이라, 최저가로 뽑히면 상세 조회로 실시간 최저가를 받아 바꾸고 확인 못 한 것은 버린다 (`naver.settle`).
5. 조합마다 가장 싼 출처의 가격을 고르고(`offer`), `site.blend`/`merge_deals` 로 이전 목록과 합친다. 이번에 확인하지 못한 가격은 지우지 않고 `site.KEEP_HOURS` 가 지나면 웹페이지에서 흐리게 보인다. 다만 같은 출처가 그 뒤에 다시 답했으면(`blend` 의 `reasked`: AviaSeek·네이버는 이번 실행의 답, 구글은 Chrome 으로 끝까지 확인해 `full` 로 적힌 것) 이전 가격을 바꾸거나 뺀다. fast-flights 로만 본 구글 답은 일부만 보이므로 여기에 넣지 않는다. 가는 편이 이미 떠난 조합(`match.departed`)은 알림·목록·웹페이지 모두에서 뺀다.
6. `state.select_new` 로 처음이거나 `renotify_drop_ratio` 이상 싸진 것만 텔레그램으로 보낸다.

### 공통 자료 모양

- `aviaseek.json`, `naver.json`, `google.json` 의 물어본 시각에는 실패한 조회도 적는다. 성공한 것만 적으면 늘 실패하는 조합이 매번 맨 앞에 와서 다른 조합을 막는다.
- 조합 키는 `"출발-도착-가는날-오는날"` (`schedule.key`). `state/` 의 `candidates.json`, `google.json`, `aviaseek.json`, `naver.json`, `google_deals.json` 이 모두 `{키: 값}` 이다.
- `google.Leg` (편도 한 편) → `match.RoundTrip` (출처가 준 왕복 조합, `source` 는 `kiwi`/`google`/`aviaseek`/`naver`) → `match.best_round_trip` 이 조건(직항 시간, 같은 항공사, 최소 체류, 예산)을 걸러 `match.Deal` 로 만든다. 출처를 더하려면 `RoundTrip` 목록을 만들어 `offer` 에 넘기면 된다.
- `Leg` 는 이름과 달리 모든 출처가 함께 쓰므로 `google.py` 에서 옮기거나 바꿀 때 `kiwi.py`, `aviaseek.py`, `match.py` 를 같이 본다.

### 누가 어떤 파일을 고치는가

| 파일 | 고치는 쪽 |
|---|---|
| `state/notified.json`, `candidates.json`, `aviaseek.json`, `naver.json`, `alert.json`, `sales_seen.json` | Actions |
| `state/google.json`, `state/google_deals.json` | PC (`gcheck`) 만 |
| `docs/data/deals.json` | 둘 다. 겹치면 Actions 쪽이 남는다 (`git pull --rebase -X theirs`), 빠진 구글 가격은 다음 Actions 검색이 다시 넣는다 |

Actions 가 1시간마다 `main` 에 "알림 기록 갱신" 커밋을 올리므로, 푸시 전에는 `git pull --rebase origin main` 이 필요하다. `state/` 와 `docs/data/` 를 손으로 고치면 이 커밋들과 충돌한다.

### 구글 (`google.py`)

읽는 방법이 셋이고 `config.yaml` 의 `google.method` 로 고른다. 파일 머리말에 각 방법의 한계가 적혀 있다.

- `fast-flights`: 검색 페이지를 내려받아 안에 든 결과를 읽는다. 빠르지만 일부 항공편만 보인다. 찾은 것은 진짜, 못 찾았다고 없는 것은 아니다.
- `browser`: 실제 Chrome(Playwright, 창이 뜸)으로 열어 `GetShoppingResults` 응답을 읽는다. 전부 보이지만 느리고 절반쯤 거절된다.
- `auto`: fast-flights 로 먼저 묻고 예산 안 조합이 없을 때만 browser.

왕복은 두 단계다. 왕복 주소로 가는 편 목록(가격 = 그 가는 편의 왕복 최저 총액)을 받고, 예산 안인 가는 편 몇 개만 골라 `with_outbound` 로 주소에 넣어 오는 편과 최종 총액을 받는다.

예외의 뜻이 다르다: `EmptyResult` 는 항공편이 없다는 답(재시도 안 함), `FetchError` 는 거절(재시도), `Blocked` 는 확인 페이지에 막힘(바로 중단). `gcheck.try_google` 은 `PROBE` 번 연달아 실패하면 그만둔다.

Playwright 는 `requirements.txt` 에 넣지 않는다 (Actions 는 Chrome 을 띄우지 않는다). 자동화 표시를 숨기거나 UA 를 바꾸는 식의 차단 우회는 넣지 않는다.

### 웹페이지 (`docs/`)

- `docs/index.html` 하나에 CSS·JS 가 다 들어 있고 빌드가 없다. `docs/data/deals.json`, `sales.json` 을 읽어 그린다 (`site.py` 가 씀).
- `docs/**` 를 `main` 에 올리면 `pages.yml` 이 바로 배포한다. Actions 검색의 커밋은 워크플로를 깨우지 않아서 `search.yml` 이 직접 배포한다.
- `config.yaml` 의 `airports` 에 공항을 더하면 `docs/index.html` 의 `ART` 에 그 공항 그림도 넣어야 한다 (`tests/test_page.py` 가 검사).
- 출처 표기는 두 곳에 있다: 웹페이지는 `index.html` 의 `from`, 텔레그램은 `notify.SOURCES`.
- `docs/sw.js` 가 파일을 캐시한다. 캐시할 파일 목록을 바꾸면 `CACHE` 이름의 버전을 올린다.

### 테스트

네트워크를 쓰는 함수는 `ask=` 인자나 `monkeypatch` 로 바꿔 끼울 수 있게 되어 있다 (`kiwi.sweep`, `aviaseek.check`, `aviaseek.usd_rate`, `google.search_round_trip` 등). 새 조회 코드를 넣을 때도 같은 방식으로 테스트한다.
