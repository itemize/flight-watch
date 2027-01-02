# flight-watch ✈️

주말 가족여행 항공권을 하루에 몇 번씩 자동으로 찾아보고, 조건에 맞는 게 나오면 텔레그램으로 알려줍니다. 가격은 Kiwi.com·AviaSeek·구글 항공권·네이버 항공권에서 찾아 가장 싼 값을 씁니다.

## 조건 (config.yaml)
- 출발: 인천(ICN), 청주(CJJ)
- 2박3일: 금요일 출국 → 일요일 귀국, 또는 토요일 출국 → 월요일 귀국 (출발 시간 제한 없음)
- 3박4일: 목요일 출국 → 일요일 귀국, 금요일 출국 → 월요일 귀국, 또는 토요일 출국 → 화요일 귀국
- 성인 2 + 어린이 1, **3명 왕복 합계 110만 원 이하**
- 가는 편·오는 편 같은 항공사 (`same_airline: false`로 끄면 항공사 섞어서 최저가 조합)
- 현지 체류 12시간 이상 (`min_stay_hours`, 새벽에 도착해 바로 돌아오는 편 제외)
- 직항, 편도 7시간 이내 / 일본 우선 (중국·대만·홍콩·마카오·몽골·동남아·괌·사이판 포함, 인천 89곳·청주 17곳)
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
- **항공권:** 지금 예산 안에 드는 항공권 전체 (알림을 이미 보낸 것 포함). 가격순/날짜순 정렬, 출발지·일정 필터
  - **골라보기:** 주말 달력과 취항지를 눌러 좁혀 봅니다 (칸마다 3인 왕복 최저가)
  - **목록보기:** 지금 가장 싼 항공권과 전체 목록
  - 이번 실행에서 처음 알린 건 NEW, 일본은 "일본", 가격을 찾은 곳은 "Kiwi"·"AviaSeek"·"Google"·"Naver" 로 표시합니다
  - 가격마다 확인한 시각이 나오고, 확인한 지 48시간이 넘은 가격은 흐리게 보입니다
  - 가는 편이 이미 떠난 항공권은 보이지 않습니다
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

이후에는 자동으로 실행됩니다. 1시간마다(매시 17분) 돌도록 예약해 두었지만 GitHub 가 예약 실행을 자주 건너뛰어서, 실제로는 5~9시간에 한 번(하루 3~4번) 돕니다 (2026년 12월 기준). 한 번 실행에 40~70분이 걸립니다. 노선이 많아 Kiwi.com 훑기가 50분 안에 다 못 본 묶음은 이전 가격과 후보를 그대로 두고 다음 실행에서 다시 봅니다.

실행마다 Kiwi.com 공개 MCP 서버로 전체 노선×주말을 훑어 조건에 맞는 항공편으로 목록을 만들고, AviaSeek·구글 항공권·네이버 항공권에서 더 싼 가격을 찾은 조합은 그 가격으로 바꿉니다. 어디서 찾은 가격인지는 웹페이지와 텔레그램에 "Kiwi"·"AviaSeek"·"Google"·"Naver" 로 표시합니다.

### 목록에 남는 가격, 빠지는 가격
- Kiwi.com 가격은 실행마다 새로 받습니다. 이번에 답을 받았는데 없으면 목록에서 뺍니다.
- AviaSeek·구글·네이버 가격은 매번 다시 묻지 못하므로, 이번 가격보다 비싸지 않으면 그대로 둡니다. 확인한 지 48시간이 넘으면 이번 가격으로 바꾸고, 이번 가격이 없으면 지우지 않고 남깁니다 (웹페이지에서 흐리게 표시).
- 같은 곳에 다시 물었는데 그 가격이 더는 없으면 목록에서 뺍니다. 구글은 Chrome 으로 확인했을 때만 이렇게 합니다 (fast-flights 방식은 일부 항공편만 보여서, 못 찾았다고 없는 것이 아닙니다).
- 가는 편이 이미 떠난 항공권은 알리지 않고 목록에서도 뺍니다.

## 조건 바꾸기
`config.yaml`만 고치면 됩니다: 예산, 인원, 목적지, 일정(출발 요일·박 수·최소 출발 시각), 검색 종료일 등.
AviaSeek(하루 50건 무료, 달러 가격을 환산)은 실행마다 18건씩 확인합니다. 목록에 있는 AviaSeek 가격 중 확인한 지 36시간이 넘은 것을 먼저 다시 묻고(한 번에 12건까지), 나머지는 Kiwi.com 가격이 예산의 1.2배 이하인 후보를 물어본 지 오래된 순서로 묻습니다(`config.yaml`의 `aviaseek:`, `kiwi.price_margin`). 조회에 실패한 후보도 물어본 것으로 쳐서 뒤로 보냅니다. 후보가 200개쯤이면 한 바퀴 도는 데 엿새쯤 걸립니다. 구글 가격은 집 PC 가 확인해 올린 것을 씁니다(아래).

네이버 항공권은 실행마다 60건씩(최대 15분) 같은 후보를 같은 순서로 확인합니다(`config.yaml`의 `naver:`). 공개 API 가 없어서 [baenggipyo](https://github.com/Rukkakka/baenggipyo)가 Chromium 으로 네이버 항공권을 열어 조회하고, 한 건에 15~20초가 걸립니다. 후보가 200개쯤이면 한 바퀴 도는 데 하루쯤 걸립니다. 판매처 없이 나오는 항공사 광고 가격은 실시간 가격이 아니라서, 상세 조회로 실제 판매처의 최저가를 확인한 것만 씁니다. 네이버만 따로 물어보려면 Actions 탭 → **네이버 확인 시험** → Run workflow (아무것도 저장하지 않고 결과만 로그에 찍습니다).

## 구글 가격 확인 (집 PC)
Actions 검색이 Kiwi.com 으로 추린 후보(`state/candidates.json`)를 PC 가 구글 왕복 검색으로 확인해 `state/google_deals.json` 에 올립니다. 기존 목록보다 싸거나 새로 찾은 조합은 이때 웹페이지 목록에도 바로 넣어 올려서 1~2분 뒤 웹페이지에 보입니다("Google" 표시). Chrome 으로 확인했는데 조건에 맞는 조합이 없으면 목록에 있던 이전 구글 가격을 뺍니다. 텔레그램 알림은 다음 Actions 검색이 보내고, 그 검색은 12시간(`google.fresh_hours`) 안에 확인된 구글 가격을 Kiwi.com·AviaSeek 과 비교해 싼 쪽을 씁니다. 저장소 폴더가 어느 브랜치에 있든, 고치던 파일이 있든 상관없이 `main` 의 기록을 읽고 `main` 에 올립니다. 올리는 일은 `.git` 안에 따로 풀어 둔 `main` 사본에서 하므로 작업 중인 브랜치와 파일은 건드리지 않고, 푸시 안 한 커밋이 딸려 올라가지도 않습니다. 그래서 올린 가격을 이 폴더에서 보려면 `git pull` 을 해야 합니다.
```bash
pip install -r requirements-pc.txt     # 한 번만. Chrome 이 설치돼 있어야 함
python -m flightwatch.gcheck           # main 받기 → 확인 → commit → push
python -m flightwatch.gcheck --method fast-flights --limit 200   # Chrome 없이 전체 후보 (2~3분)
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
pip install -r requirements-dev.txt     # requirements.txt + pytest
python -m flightwatch.main --dry-run --dest KIX --limit-weekends 2   # 실제로 검색하고, 알림·기록 저장은 안 함
python -m flightwatch.sales --dry-run
pytest                                                                # 네트워크를 쓰지 않음
python -m http.server 8765 -d docs                                    # 웹페이지를 http://localhost:8765 에서 확인
```
`--dry-run` 이어도 Kiwi.com·AviaSeek 에는 실제로 묻습니다 (AviaSeek 은 IP 당 하루 50건). 네이버는 `pip install -r requirements-naver.txt` 와 `python -m baenggipyo install-browser` 를 해 둔 곳에서만 묻고, 없으면 건너뜁니다.

## 참고
- Kiwi.com 훑기가 절반 넘게 실패하거나 결과가 전부 비면 목록을 그대로 두고 텔레그램으로 경고를 보냅니다(하루 한 번).
- 구글 항공권(`flightwatch/google.py`): 2026년 12월부터 Google 이 결과를 페이지에 넣어 보내지 않고 브라우저 확인을 거친 뒤 따로 받아 오게 바뀌어서, 실제 Chrome 을 띄워(Playwright) 왕복 검색 페이지를 열고 결과를 읽습니다. 가는 편 목록을 받은 뒤 왕복 최저가가 예산 안인 가는 편 2개까지만 오는 편과 왕복 총액을 받아 옵니다. **GitHub Actions 같은 서버에서는 Google 이 조회를 매번 거절해서, 구글 가격은 집 PC 에서만 확인할 수 있습니다** (위 '구글 가격 확인' 참고).
- 가격은 성인 2 + 어린이 1 기준 왕복 직항 합계입니다. 찾은 곳마다 수하물 포함 여부나 결제 조건이 달라 실제 예약가와 다를 수 있습니다.
