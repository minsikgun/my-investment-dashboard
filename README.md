# my-investment-dashboard
My AI Investment Dashboard

관심종목 주가·뉴스·투자 브리핑을 매일 아침 자동으로 업데이트하는 개인 투자 홈페이지입니다.

## 파일 구성
| 파일 | 역할 |
|---|---|
| `index.html` | 홈페이지 화면 (6단계) |
| `watchlist.json` | 관심종목 목록 — 종목을 바꾸려면 이 파일만 고치세요 |
| `scripts/update.py` | 주가(Yahoo Finance)·뉴스(Google 뉴스) 수집 + 브리핑 생성 (7단계) |
| `.github/workflows/daily-update.yml` | 매일 오전 7시(한국시간) 자동 실행 (7단계) |
| `research.html` | 투자 리서치 페이지 — 날짜별 브리핑, 종목별 주가 차트, SEC 공시·애널리스트 동향(대형 투자은행·Seeking Alpha·Investing.com), 분기 실적·재무, 애널리스트 컨센서스 |
| `data/market.json` | 자동으로 만들어지는 최신 데이터 파일 (직접 수정 X) |
| `data/financials.json` | 종목별 최근 12분기 매출·영업이익·순이익·EPS (SEC XBRL) |
| `data/estimates.json` | 종목별 분기·연간 애널리스트 예상치 (Alpha Vantage, '계획') |
| `data/targets.json` | 목표주가: 전체 애널리스트(FMP) 최저·중간·최고, 없으면 Alpha Vantage 평균 / Top 애널리스트(TipRanks, 유료 시) |
| `data/research.json` | 종목별 SEC 공시 목록 + 목표주가 관련 뉴스 |
| `data/history/` | 종목별 1년 주가 (`TSLA.json` 등, 차트용) |
| `data/archive/` | 날짜별로 보관되는 브리핑 (`YYYY-MM-DD.json`, 목록은 `index.json`) |

## 관심종목 바꾸기
`watchlist.json`의 `stocks`에 항목을 추가·삭제합니다. `symbol`은 야후 파이낸스 기호입니다
(미국: `AAPL`, 코스피: `005930.KS`, 코스닥: `xxxxxx.KQ`).

## 바로 업데이트하기
Actions 탭 → "매일 투자정보 업데이트" → Run workflow

## SEC 연락처 (공시·재무 데이터용)
SEC는 자동 수집 시 "이름 이메일" 형식의 연락처를 요구합니다. 저장소 Settings → Secrets and variables → Actions의 `SEC_USER_AGENT` 비밀값에 저장되어 있습니다.

## Finnhub API 키 (애널리스트 컨센서스용)
`FINNHUB_API_KEY` 비밀값에 finnhub.io 무료 API 키를 넣으면 목표주가·투자의견 분포·등급 변경 기록이 수집됩니다. 없으면 이 부분만 건너뜁니다.

## Alpha Vantage API 키 (계획 대비 실적용)
`ALPHAVANTAGE_API_KEY` 비밀값에 무료 키를 넣으면 분기·연간 예상 매출·EPS를 받아 '계획 대비 실적 · 향후 계획'에 표시합니다. 무료 플랜은 하루 25회 제한이라 수동 실행은 하루 3~4번 이내로 하세요.

## FMP API 키 (목표주가용)
`FMP_API_KEY` 비밀값에 무료 키를 넣으면 전체 애널리스트 목표주가(최저·중간·최고)를 받습니다. 무료는 정해진 종목 목록만 지원하며, Top 애널리스트(TipRanks 별 5개) 기준은 FMP의 'TipRanks data boost' 유료 추가 기능이 있으면 자동으로 채워집니다.
