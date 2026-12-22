# flight-watch ✈️

주말 가족여행 항공권을 네이버 항공권에서 4시간마다 찾아보고, 조건에 맞는 게 나오면 텔레그램으로 알려줍니다.

## 조건 (config.yaml)
- 출발: 인천(ICN), 청주(CJJ)
- 1박2일: 토요일 출국 → 일요일 귀국
- 2박3일: 금요일 출국 → 일요일 귀국, 또는 토요일 출국 → 월요일 귀국 (출발 시간 제한 없음)
- 성인 2 + 어린이 1, **3명 왕복 합계 100만 원 이하**
- 가는 편·오는 편 같은 항공사 (`same_airline: false`로 끄면 항공사 섞어서 최저가 조합)
- 직항, 편도 4시간 이내 / 일본 우선 (대만·홍콩·마카오·중국 일부 포함)
- 2027-03-01까지 (지난 날짜는 자동 제외, 이후엔 검색 안 함)

가는 편과 오는 편을 편도로 각각 검색해서 가장 싼 조합을 합산합니다. 노선·주말·일정별로 가장 싼 조합 하나만 알리고, 한 번 알린 건 **5% 이상 더 싸졌을 때만** 다시 알립니다 (`state/notified.json`).

## 항공사 특가 소식
같은 실행 때 Google 뉴스에서 국내외 항공사(제주항공·진에어·트리니티·에어서울·에어부산·이스타·에어로케이·피치 등)의 특가·세일 기사를 찾아 텔레그램으로 보냅니다.
- 항공사 사이트는 봇 차단이 많아서 뉴스 기사로 대신 찾습니다. 특가 공지 후 기사가 나오기까지 보통 반나절~하루 걸립니다.
- 같은 행사 기사는 항공사별로 묶어서 한 번만 보내고, 한 항공사 소식을 보낸 뒤 3일(`cooldown_days`)은 그 항공사 기사를 건너뜁니다.
- 일본·청주·인천이 제목에 있으면 ⭐ 표시와 함께 위쪽에 나옵니다.
- `config.yaml`의 `sales_news`에서 항공사·키워드·제외어를 바꾸거나 `enabled: false`로 끌 수 있습니다.
- 기록: `state/sales_seen.json`

### 특가 소식 전체 목록 보기
- **웹페이지:** 아래 [웹페이지](#웹페이지) 의 '특가 소식' 탭
- **텔레그램으로 받기:** 아래 [목록을 텔레그램으로 받기](#목록을-텔레그램으로-받기) 참고
- **PC에서:** `python -m flightwatch.sales --list` (`--send`를 붙이면 텔레그램으로)

## 목록을 텔레그램으로 받기
Actions 탭 → **항공권 검색** → Run workflow → `send_list`에서 고르고 Run (검색은 하지 않아 1분 안에 옵니다)
- **항공권 목록:** 마지막 검색에서 예산 안에 든 항공권 전체 (알림 보낸 것 포함, 날짜순)
- **특가 소식 목록:** 최근 21일 항공사 특가 기사
- **둘 다**
- PC에서는 `python -m flightwatch.main --list`, `python -m flightwatch.sales --list` (`--send`를 붙이면 텔레그램으로)

## 웹페이지
**https://itemize.github.io/flight-watch/** — 실행할 때마다 갱신
- **항공권:** 지금 예산 안에 드는 항공권 전체 (알림을 이미 보낸 것 포함). 출발지·일정·일본만 필터, 가격순/날짜순. 이번 실행에서 처음 알린 건 NEW 표시
- **특가 소식:** 최근 21일 항공사 특가 기사 (알림 = 텔레그램으로 보낸 기사)
- 데이터: `docs/data/deals.json`, `docs/data/sales.json` / 페이지: `docs/index.html`
- 주소를 아는 사람은 누구나 볼 수 있습니다 (무료 GitHub Pages는 공개)

## 설정 방법

### 1. 텔레그램 봇 만들기
1. 텔레그램에서 **@BotFather** → `/newbot` → 이름 정하기 → **토큰** 받기
2. 새 봇과 대화를 열고 아무 메시지나 보내기
3. 브라우저에서 `https://api.telegram.org/bot<토큰>/getUpdates` 열기 → `"chat":{"id":123456789` 의 숫자가 **chat_id**

### 2. GitHub 시크릿 등록
저장소 → Settings → Secrets and variables → Actions → New repository secret
- `TELEGRAM_BOT_TOKEN` : 봇 토큰
- `TELEGRAM_CHAT_ID` : chat_id

### 3. 웹페이지 켜기 (한 번만)
저장소 → Settings → Pages → Build and deployment → Source를 **GitHub Actions**로 선택

### 4. 테스트 실행
Actions 탭 → **항공권 검색** → Run workflow. `budget`에 `3000000`처럼 큰 값을 넣으면 알림이 오는지 바로 확인할 수 있습니다.
(테스트로 보낸 항목도 기록되므로, 테스트 후 `state/notified.json`을 `{}`로 되돌리면 깨끗하게 시작합니다.)

이후에는 4시간마다 자동 실행됩니다 (KST 1·5·9·13·17·21시 무렵, GitHub 사정으로 몇 분~수십 분 늦을 수 있음).

## 조건 바꾸기
`config.yaml`만 고치면 됩니다: 예산, 인원, 목적지, 일정(출발 요일·박 수·최소 출발 시각), 검색 종료일 등.
한 번 검색에 노선 수 × 일정 수만큼 요청이 가므로(현재 가는 편 약 850건, 25분 안팎), 차단되거나 30분(`time_budget_min`)을 자주 넘기면 `shards: 2`로 나눠 검색하세요. 노선을 절반씩 번갈아 검색하고(같은 노선은 8시간마다), 웹페이지는 이번에 검색하지 않은 노선의 이전 결과를 그대로 보여줍니다.

## 로컬 실행
```bash
pip install -r requirements.txt
python -m flightwatch.main --dry-run --dest KIX --limit-weekends 2
python -m flightwatch.sales --dry-run
pytest
```

## 참고
- 네이버 항공권 사이트가 쓰는 비공식 검색 API를 부르기 때문에 네이버 쪽이 바뀌거나 차단되면 실패할 수 있습니다 (`flightwatch/naver.py`만 고치면 됨). 조회가 절반 넘게 실패하거나 결과가 전부 비면 텔레그램으로 경고를 보냅니다(하루 한 번).
- 2026년 12월 Google 항공편 페이지가 바뀌어 기존 Google 방식(`flightwatch/google.py`)은 더 이상 쓰지 않습니다.
- 가격은 네이버 항공권에 나온 왕복 직항 운임으로, 성인 운임×2 + 어린이 운임입니다. 특정 카드 할인 운임은 빼고 계산합니다.
