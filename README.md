# flight-watch ✈️

주말 가족여행 항공권을 네이버 항공권에서 1시간마다 찾아보고, 조건에 맞는 게 나오면 텔레그램으로 알려줍니다.

## 조건 (config.yaml)
- 출발: 인천(ICN), 청주(CJJ)
- 1박2일: 토요일 출국 → 일요일 귀국
- 2박3일: 금요일 출국 → 일요일 귀국, 또는 토요일 출국 → 월요일 귀국 (출발 시간 제한 없음)
- 3박4일: 금요일 출국 → 월요일 귀국
- 성인 2 + 어린이 1, **3명 왕복 합계 100만 원 이하**
- 가는 편·오는 편 같은 항공사 (`same_airline: false`로 끄면 항공사 섞어서 최저가 조합)
- 현지 체류 12시간 이상 (`min_stay_hours`, 새벽에 도착해 바로 돌아오는 편 제외)
- 직항, 편도 4시간 이내 / 일본 우선 (대만·홍콩·마카오·중국 일부 포함)
- 2027-03-01까지 (지난 날짜는 자동 제외, 이후엔 검색 안 함)

왕복 직항으로 검색해서 왕복 총액으로 비교합니다. 노선·주말·일정별로 가장 싼 조합 하나만 알리고, 한 번 알린 건 **5% 이상 더 싸졌을 때만** 다시 알립니다 (`state/notified.json`).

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

이후에는 1시간마다(매시 17분 무렵) 자동 실행됩니다. GitHub 사정으로 몇 분~수십 분 늦을 수 있습니다. 실행마다 Kiwi.com 공개 MCP 서버로 전체 노선×주말을 훑어 예산의 1.2배 이하 후보를 고르고, 그중 45건까지만 네이버 항공권에서 확인합니다(네이버는 실행당 50건까지만 답함).

## 조건 바꾸기
`config.yaml`만 고치면 됩니다: 예산, 인원, 목적지, 일정(출발 요일·박 수·최소 출발 시각), 검색 종료일 등.
훑기 범위와 재확인 간격은 `kiwi:` 항목에서 조절합니다. 네이버 조회가 안 되면(먼저 물어본 3건이 모두 실패) 훑으면서 받은 Kiwi.com 항공편으로 목록과 알림을 대신 만들고 "Kiwi 가격"이라고 표시합니다. 이때 AviaSeek(하루 50건 무료, 달러 가격을 환산)으로도 실행마다 9건씩 확인해 더 싼 쪽을 씁니다(`config.yaml`의 `aviaseek:`). 네이버가 다시 되면 저절로 돌아옵니다. Kiwi.com 훑기가 절반 넘게 실패하면 오래전에 본 조합부터 네이버로 45건씩 순환 조회합니다.

## 구글 가격 확인 (집 PC)
Actions 검색이 Kiwi.com 으로 추린 후보(`state/candidates.json`)를 PC 가 구글 왕복 검색으로 확인해 `state/google_deals.json` 에 올리면, 다음 Actions 검색이 12시간(`google.fresh_hours`) 안에 확인된 구글 가격을 Kiwi.com·AviaSeek 과 비교해 싼 쪽을 목록과 알림에 씁니다("구글 가격" 표시).
```bash
pip install -r requirements-pc.txt     # 한 번만. Chrome 이 설치돼 있어야 함
python -m flightwatch.gcheck           # git pull → 확인 → commit → push
python -m flightwatch.gcheck --no-push --limit 5   # 시험: 저장소에 올리지 않음
```
- 실행하면 Chrome 창이 떴다 닫힙니다. 조회의 절반쯤은 Google 이 거절해서 다시 묻기 때문에 왕복 한 건에 10~60초가 걸리고, 한 번에 30건·12분(`config.yaml`의 `google:`)까지만 확인합니다. 3건 연달아 실패하면 그만둡니다.
- 읽는 방법은 `config.yaml`의 `google.method`로 고릅니다. 기본 `auto`는 [fast-flights](https://github.com/AWeirdDev/flights) 방식(검색 페이지를 내려받아 페이지 안의 결과를 읽음, 왕복 한 건에 2~10초)으로 먼저 찾고, 예산 안 조합을 못 찾았을 때만 Chrome 으로 다시 확인합니다. fast-flights 가 받는 페이지에는 첫 화면용 일부 항공편만 들어 있어서(항공사가 빠지거나, 항공편이 있는데 비어 오거나, 최종 가격보다 높게 나옴) 찾은 가격은 진짜지만 더 싼 조합이 있을 수 있습니다. 전부 Chrome 으로 확인하려면 `browser`, Chrome 없이 쓰려면 `fast-flights`(이때는 `pip install -r requirements.txt`만으로 됨).
- 자주·많이 돌릴수록 거절이 늘어납니다. 하루 몇 번 정도가 적당합니다.
- 정해진 시각에 자동으로 돌리려면 Windows 작업 스케줄러에 등록합니다 (예: 매일 8시·14시·20시). 저장소 폴더에서 PowerShell 로:
  ```powershell
  schtasks /Create /TN "flight-watch 구글 가격" /SC DAILY /ST 08:00 /RI 360 /DU 12:01 /TR "cmd /c cd /d $PWD && .venv\Scripts\python -m flightwatch.gcheck"
  ```

## 로컬 실행
```bash
pip install -r requirements.txt
python -m flightwatch.main --dry-run --dest KIX --limit-weekends 2
python -m flightwatch.sales --dry-run
pytest
```

## 참고
- 네이버 항공권 사이트가 쓰는 비공식 검색 API를 부르기 때문에 네이버 쪽이 바뀌거나 차단되면 실패할 수 있습니다 (`flightwatch/naver.py`만 고치면 됨). 조회가 절반 넘게 실패하거나 결과가 전부 비면 텔레그램으로 경고를 보냅니다(하루 한 번).
- 구글 항공권(`flightwatch/google.py`)은 네이버 조회가 안 될 때 씁니다. 2026년 12월부터 Google 이 결과를 페이지에 넣어 보내지 않고 브라우저 확인을 거친 뒤 따로 받아 오게 바뀌어서, 실제 Chrome 을 띄워(Playwright) 왕복 검색 페이지를 열고 결과를 읽습니다. 가는 편 목록을 받은 뒤 왕복 최저가가 예산 안인 가는 편 2개까지만 오는 편과 왕복 총액을 받아 옵니다. **GitHub Actions 같은 서버에서는 Google 이 조회를 매번 거절해서, 구글 가격은 집 PC 에서만 확인할 수 있습니다** (아래 '구글 가격 확인' 참고).
- 네이버 항공권은 2026-12-30부터 검색 API(`flight-api.naver.com`)가 프로그램이 보낸 요청에는 내용과 상관없이 500 오류만 돌려줍니다(브라우저의 사전 확인 요청까지 포함). 요청 형식 문제가 아니라 네이버가 자동 조회를 막은 것이라 고칠 수 있는 부분이 없고, 실행마다 3건씩 물어보다가 다시 답하면 저절로 네이버 가격으로 돌아옵니다.
- 가격은 네이버 항공권에 나온 왕복 직항 운임으로, 성인 운임×2 + 어린이 운임입니다. 특정 카드 할인 운임은 빼고 계산합니다.
