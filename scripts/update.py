"""
7단계 – 매일 자동 업데이트 스크립트
- 관심종목 주가(야후 파이낸스 공개 차트 API)와 뉴스(구글 뉴스 RSS)를 모아
  data/market.json 파일로 저장합니다.
- 파이썬 기본 라이브러리만 사용하므로 별도 설치(pip)가 필요 없습니다.
- API 키도 필요 없습니다.
"""
import gzip
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (my-invest-home updater)"}


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def fetch_price(symbol):
    """최근 1년 일별 종가를 받아, 현재가·전일 대비 등락률과 차트용 데이터를 만듭니다."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(symbol) + "?range=1y&interval=1d")
    data = json.loads(get(url))
    res = data["chart"]["result"][0]
    raw = res["indicators"]["quote"][0]["close"]
    stamps = res.get("timestamp", [])
    # [날짜, 종가] 쌍 (값이 비어 있는 날은 제외). 날짜는 미국 동부 시간 기준 거래일.
    tz = timedelta(seconds=res["meta"].get("gmtoffset", -18000))
    points = [[datetime.fromtimestamp(t, timezone(tz)).strftime("%Y-%m-%d"), round(c, 2)]
              for t, c in zip(stamps, raw) if c is not None]
    closes = [p[1] for p in points]
    meta = res["meta"]
    price = meta.get("regularMarketPrice", closes[-1])
    prev = closes[-2] if len(closes) >= 2 else price
    change = price - prev
    return {
        "price": round(price, 2),
        "change": round(change, 2),
        "change_pct": round(change / prev * 100, 2) if prev else 0,
        "currency": meta.get("currency", ""),
        "history": closes[-22:],   # 홈 카드의 작은 그래프용 (약 1개월)
        "_points": points,         # 2단계 차트용 1년 치 (market.json에는 저장하지 않음)
    }


def save_history(item):
    """2단계 – 종목별 1년 주가를 data/history/<기호>.json으로 저장합니다."""
    points = item.pop("_points", None)
    if not points:
        return
    folder = ROOT / "data" / "history"
    folder.mkdir(parents=True, exist_ok=True)
    out = {"symbol": item["symbol"], "name": item["name"],
           "currency": item.get("currency", ""), "points": points}
    (folder / f"{item['symbol']}.json").write_text(
        json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def fetch_news(query, limit, lang="ko"):
    """구글 뉴스 RSS에서 최신 기사 제목과 링크를 가져옵니다. lang: ko(한국어) / en(영어)"""
    locale = "&hl=ko&gl=KR&ceid=KR:ko" if lang == "ko" else "&hl=en-US&gl=US&ceid=US:en"
    url = ("https://news.google.com/rss/search?q="
           + urllib.parse.quote(query) + locale)
    root = ET.fromstring(get(url))
    items = []
    for it in root.iter("item"):
        title = it.findtext("title", "")
        source = it.findtext("source", "")
        # 제목 끝의 " - 언론사" 부분은 따로 표시하므로 잘라냅니다.
        if source and title.endswith(" - " + source):
            title = title[: -len(" - " + source)]
        try:
            date = parsedate_to_datetime(it.findtext("pubDate")).astimezone(KST)
            date = date.strftime("%m/%d %H:%M")
        except Exception:
            date = ""
        items.append({"title": title, "link": it.findtext("link", ""),
                      "source": source, "date": date})
        if len(items) >= limit:
            break
    return items


# ---------- 3단계: SEC 공시 ----------
# SEC는 요청마다 "이름 이메일" 형식의 연락처(User-Agent)를 요구합니다.
# 이메일이 공개 저장소에 드러나지 않도록 GitHub 비밀값(SEC_USER_AGENT)에서 읽습니다.
SEC_UA = {"User-Agent": os.environ.get("SEC_USER_AGENT", "").strip()}

FORM_KO = {
    "10-K": "연간 사업보고서", "10-K/A": "연간 사업보고서(정정)",
    "10-Q": "분기 보고서", "10-Q/A": "분기 보고서(정정)",
    "8-K": "주요 사건 보고서", "8-K/A": "주요 사건 보고서(정정)",
    "S-1": "상장 신고서", "S-1/A": "상장 신고서(정정)", "424B4": "최종 투자설명서",
    "DEF 14A": "주주총회 위임장 설명서", "SC 13G": "5% 이상 지분 보유 신고",
    "SC 13G/A": "5% 이상 지분 보유 신고(정정)", "SC 13D": "5% 이상 지분 보유 신고(경영참여)",
    "S-8": "임직원 주식보상 등록", "S-3": "증권 발행 등록", "S-3ASR": "증권 발행 등록(자동)",
    "SCHEDULE 13G": "5% 이상 지분 보유 신고", "SCHEDULE 13G/A": "5% 이상 지분 보유 신고(정정)",
    "SCHEDULE 13D": "5% 이상 지분 보유 신고(경영참여)", "SCHEDULE 13D/A": "5% 이상 지분 보유 신고(경영참여, 정정)",
    "424B7": "추가 주식 매각 투자설명서", "424B5": "추가 발행 투자설명서", "20-F": "외국기업 연간 보고서",
    "ARS": "주주용 연차 보고서", "N-PX": "의결권 행사 내역", "S-1MEF": "상장 신고서(공모 규모 증액)",
    "10-12B": "증권 등록 신고서", "PRE 14A": "주주총회 위임장 설명서(예비)",
    "6-K": "외국기업 수시 보고서", "11-K": "임직원 저축제도 연간 보고서", "SD": "분쟁광물 보고서",
}
ITEM_KO = {
    "1.01": "주요 계약 체결", "1.02": "주요 계약 종료", "2.01": "자산 인수·처분",
    "2.02": "실적 발표", "2.03": "채무 발생", "2.05": "구조조정", "2.06": "자산 손상",
    "3.01": "상장 요건 관련 통지", "3.02": "주식 발행", "3.03": "주주 권리 변경",
    "4.01": "감사인 변경", "5.01": "지배구조 변경", "5.02": "임원·이사 변동", "5.03": "정관 변경",
    "5.07": "주주총회 결과", "7.01": "공정 공시", "8.01": "기타 주요 사항", "9.01": "재무제표·첨부 자료",
}
# 너무 잦고 정보가 적은 서류는 제외합니다.
# (내부자 거래 보고, 내부자 매도 예정 신고, 주총 홍보자료, 공모 광고, 기관 보유 내역, SEC와의 서신 등)
SKIP_FORMS = {"3", "4", "5", "3/A", "4/A", "5/A", "144", "144/A", "DEFA14A", "FWP",
              "13F-HR", "13F-HR/A", "13F-NT", "CORRESP", "UPLOAD", "EFFECT", "CERT", "8-A12B", "25-NSE"}


def sec_get(url):
    """SEC 권장 형식(연락처 User-Agent, gzip 압축)으로 요청합니다."""
    host = urllib.parse.urlparse(url).netloc
    headers = dict(SEC_UA, **{"Accept-Encoding": "gzip, deflate", "Host": host})
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            return json.loads(body)
    except urllib.error.HTTPError as e:
        body = e.read()
        try:
            body = gzip.decompress(body)
        except Exception:
            pass
        text = re.sub(r"<[^>]+>", " ", body.decode("utf-8", "replace"))
        text = re.sub(r"\s+", " ", text).strip()
        raise RuntimeError(f"HTTP {e.code} {url} :: {text[:400]}")


def fetch_filings(stocks, limit):
    """종목별 SEC 고유번호(CIK)로 최근 공시 목록을 만듭니다.
    CIK는 watchlist.json의 값을 쓰고, 없으면 SEC 종목 목록에서 찾습니다."""
    cik_of = {s["symbol"].upper(): s["cik"] for s in stocks if s.get("cik")}
    if len(cik_of) < len(stocks):
        try:
            tickers = sec_get("https://www.sec.gov/files/company_tickers.json")
            for v in tickers.values():
                cik_of.setdefault(v["ticker"].upper(), int(v["cik_str"]))
        except Exception as e:
            print(f"[공시] SEC 종목 목록 실패: {e}")
    result = {}
    for sym in [s["symbol"] for s in stocks]:
        cik = cik_of.get(sym.upper())
        if not cik:
            print(f"[공시] {sym}: SEC 고유번호를 찾지 못했습니다.")
            continue
        try:
            sub = sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
        except Exception as e:
            print(f"[공시 실패] {sym}: {e}")
            if "HTTP 403" in str(e):
                print("[공시] SEC가 요청을 거부해 나머지 종목도 건너뜁니다. SEC_USER_AGENT 값을 확인하세요.")
                break
            continue
        r = sub["filings"]["recent"]
        items = []
        for i, form in enumerate(r["form"]):
            if form in SKIP_FORMS:
                continue
            acc = r["accessionNumber"][i]
            doc = r["primaryDocument"][i]
            base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}"
            codes = [c for c in (r.get("items", [""] * len(r["form"]))[i] or "").split(",") if c]
            items.append({
                "date": r["filingDate"][i],
                "form": form,
                "form_ko": FORM_KO.get(form, ""),
                "items": [ITEM_KO.get(c, c) for c in codes if c != "9.01"],
                "desc": r.get("primaryDocDescription", [""] * len(r["form"]))[i] or "",
                "link": f"{base}/{doc}" if doc else f"{base}/",
            })
            if len(items) >= limit:
                break
        result[sym] = {"cik": cik, "company": sub.get("name", ""), "filings": items}
        time.sleep(0.2)  # SEC 이용 규칙(초당 10회 이하) 준수
    return result


# ---------- 4단계: 실적·재무 (SEC XBRL 재무 데이터) ----------
# 항목마다 회사별로 쓰는 이름이 달라서, 앞에 있는 이름부터 우선 사용합니다.
METRICS = {
    "revenue": (["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                 "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"], "USD", True),
    "operating_income": (["OperatingIncomeLoss"], "USD", True),
    "net_income": (["NetIncomeLoss", "NetIncomeLossAttributableToParent", "ProfitLoss"], "USD", True),
    "eps": (["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"],
            "USD/shares", False),
}


def _days(a, b):
    return (datetime.strptime(b, "%Y-%m-%d") - datetime.strptime(a, "%Y-%m-%d")).days


ANNUAL_CACHE = {}   # quarterly_values가 함께 모은 연간(약 1년) 값: {(대표 이름, 단위): {종료일: (시작일, 값)}}


def quarterly_values(gaap, concepts, unit, derive_q4):
    """분기(약 3개월) 값을 {종료일: (시작일, 값)}으로 모읍니다.
    4분기는 따로 보고되지 않는 경우가 많아, 연간 값 − 1~3분기 합으로 계산합니다(금액 항목만)."""
    quarters, annual = {}, {}
    for rank, concept in enumerate(concepts):
        for e in gaap.get(concept, {}).get("units", {}).get(unit, []):
            if "start" not in e or e.get("val") is None:
                continue
            span = _days(e["start"], e["end"])
            box = quarters if 80 <= span <= 100 else annual if 350 <= span <= 380 else None
            if box is None:
                continue
            key = (e["start"], e["end"])
            old = box.get(key)
            # 우선순위가 높은 이름 → 같은 이름이면 가장 최근에 제출된 값(정정 반영)
            if old is None or rank < old[2] or (rank == old[2] and e.get("filed", "") > old[3]):
                box[key] = (e["val"], e["start"], rank, e.get("filed", ""))
    q = {end: (start, v[0]) for (start, end), v in quarters.items()}
    ANNUAL_CACHE[(concepts[0], unit)] = {end: (start, v[0]) for (start, end), v in annual.items()}
    if derive_q4:
        for (a_start, a_end), v in annual.items():
            if a_end in q:
                continue
            inside = sorted([(s, e, val) for e, (s, val) in q.items() if s >= a_start and e <= a_end],
                            key=lambda x: x[1])
            if len(inside) == 3:
                q_start = (datetime.strptime(inside[-1][1], "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
                q[a_end] = (q_start, v[0] - sum(x[2] for x in inside))
    return q


def fetch_financials(cik):
    facts = sec_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
    gaap = facts.get("facts", {}).get("us-gaap", {})
    series = {k: quarterly_values(gaap, c, u, d) for k, (c, u, d) in METRICS.items()}
    annual = {k: ANNUAL_CACHE.get((c[0], u), {}) for k, (c, u, d) in METRICS.items()}
    ends = sorted(set(series["revenue"]) | set(series["net_income"]))[-12:]  # 최근 12분기(전년 대비 계산용 포함)
    rows = []
    for end in ends:
        start = next((series[k][end][0] for k in series if end in series[k]), None)
        row = {"start": start, "end": end}
        for k in METRICS:
            v = series[k].get(end)
            row[k] = round(v[1], 4) if v else None
        rows.append(row)
    # 연간 실적(10-K) 최근 4개 회계연도 — 연도별 '계획 대비 실적' 비교용
    a_ends = sorted(set(annual["revenue"]) | set(annual["net_income"]))[-4:]
    years = []
    for end in a_ends:
        start = next((annual[k][end][0] for k in annual if end in annual[k]), None)
        row = {"start": start, "end": end}
        for k in METRICS:
            v = annual[k].get(end)
            row[k] = round(v[1], 4) if v else None
        years.append(row)
    return rows, years


def build_financials(cfg):
    """data/financials.json 저장. 실패한 종목은 예전 값을 유지합니다."""
    if not SEC_UA["User-Agent"]:
        print("[재무] SEC_USER_AGENT 비밀값이 없어 건너뜁니다.")
        return
    path = ROOT / "data" / "financials.json"
    try:
        prev = {c["symbol"]: c for c in json.loads(path.read_text(encoding="utf-8"))["companies"]}
    except Exception:
        prev = {}
    companies = []
    for s in cfg["stocks"]:
        item = {"symbol": s["symbol"], "name": s["name"], "quarters": [], "annual": []}
        if s.get("cik"):
            try:
                item["quarters"], item["annual"] = fetch_financials(int(s["cik"]))
            except Exception as e:
                print(f"[재무 실패] {s['symbol']}: {e}")
                if "HTTP 403" in str(e):
                    break
            time.sleep(0.2)
        if not item["quarters"] and prev.get(s["symbol"], {}).get("quarters"):
            item["quarters"] = prev[s["symbol"]]["quarters"]
            item["annual"] = prev[s["symbol"]].get("annual", [])
        companies.append(item)
        print(f"재무 완료: {s['name']} ({len(item['quarters'])}분기)")
    if not companies:
        return
    names = {c["symbol"] for c in companies}
    companies += [c for sym, c in prev.items() if sym not in names and sym in {s["symbol"] for s in cfg["stocks"]}]
    out = {"updated": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "companies": companies}
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("저장:", path)


# ---------- 애널리스트 자료 확장: Seeking Alpha · Investing.com · 대형 투자은행 · Finnhub ----------
# 피드는 개인·비상업 용도로 제공되므로 제목·링크만 저장합니다(본문 저장 X).
INVESTING_FEEDS = {
    "analyst": "https://www.investing.com/rss/news_1061.rss",   # 애널리스트 투자의견
    "company": "https://www.investing.com/rss/news_356.rss",    # 기업 뉴스
    "stock": "https://www.investing.com/rss/news_25.rss",       # 주식시장 뉴스
}
IB_NAMES = ["Goldman Sachs", "Morgan Stanley", "JPMorgan", "Bank of America", "Citi",
            "UBS", "Wells Fargo", "Barclays", "Deutsche Bank", "Jefferies"]


def fetch_rss(url, limit=None):
    """일반 RSS 피드에서 제목·링크·날짜를 읽습니다."""
    root = ET.fromstring(get(url))
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        try:
            date = parsedate_to_datetime(it.findtext("pubDate")).astimezone(KST).strftime("%m/%d %H:%M")
        except Exception:
            date = ""
        if title and link:
            items.append({"title": title, "link": link, "date": date})
        if limit and len(items) >= limit:
            break
    return items


def fetch_seeking_alpha(symbol, limit):
    items = fetch_rss(f"https://seekingalpha.com/api/sa/combined/{urllib.parse.quote(symbol)}.xml", limit)
    for i in items:
        i["source"] = "Seeking Alpha"
    return items


def fetch_investing_all():
    """Investing.com 피드를 한 번씩만 받아 둡니다(종목별로 걸러 씀)."""
    pool = []
    for kind, url in INVESTING_FEEDS.items():
        try:
            for i in fetch_rss(url):
                i["source"] = "Investing.com"
                i["kind"] = kind
                pool.append(i)
        except Exception as e:
            print(f"[Investing.com 실패] {kind}: {e}")
    return pool


def pick_investing(pool, keywords, limit):
    """제목에 종목 이름·기호가 들어간 기사만 고릅니다(애널리스트 피드 우선, 중복 제거)."""
    pats = [re.compile(r"\b" + re.escape(k) + r"\b", re.I) for k in keywords]
    seen, out = set(), []
    for i in sorted(pool, key=lambda x: x["kind"] != "analyst"):
        if i["link"] in seen or not any(p.search(i["title"]) for p in pats):
            continue
        seen.add(i["link"])
        out.append({k: i[k] for k in ("title", "link", "date", "source")} | {"rating": i["kind"] == "analyst"})
        if len(out) >= limit:
            break
    return out


def _mentions(title, keywords):
    return any(re.search(r"\b" + re.escape(k) + r"\b", title, re.I) for k in keywords)


def fetch_ib_news(name_en, keywords, limit):
    """대형 투자은행 이름 + 종목 + 목표주가로 영문 뉴스를 찾습니다.
    제목에 은행 이름과 종목 이름이 모두 있는 기사만 남기고, 같은 제목은 하나만 둡니다."""
    banks = " OR ".join(f'"{b}"' for b in IB_NAMES)
    items = fetch_news(f'({banks}) "{name_en}" price target', 40, "en")
    out, seen = [], set()
    for i in items:
        hit = next((b for b in IB_NAMES if b.lower() in i["title"].lower()), None)
        key = re.sub(r"\W+", " ", i["title"].lower()).strip()[:80]
        if hit and _mentions(i["title"], keywords) and key not in seen:
            seen.add(key)
            out.append(i | {"bank": hit})
        if len(out) >= limit:
            break
    return out


def fetch_investing_search(name_en, keywords, limit):
    """Investing.com 기사 중 이 종목 기사를 Google 뉴스 검색으로 찾습니다(제목·링크만)."""
    items = fetch_news(f'"{name_en}" site:investing.com', 30, "en")
    return [i | {"source": "Investing.com"} for i in items if _mentions(i["title"], keywords)][:limit]


# Finnhub (무료 API 키, GitHub 비밀값 FINNHUB_API_KEY)
FINNHUB_KEY = os.environ.get("FINNHUB_API_KEY", "").strip()


def finnhub(path, **params):
    params["token"] = FINNHUB_KEY
    url = "https://finnhub.io/api/v1/" + path + "?" + urllib.parse.urlencode(params)
    try:
        return json.loads(get(url))
    except urllib.error.HTTPError as e:
        # 403 = 무료 플랜에서 막힌 기능, 401 = 키 오류, 429 = 호출 한도 초과
        raise RuntimeError(f"HTTP {e.code}")


FINNHUB_BLOCKED = set()   # 무료 플랜에서 막힌(403) 기능은 다음 종목부터 호출하지 않음


def fetch_consensus(symbol):
    """추천 의견 추이 · 목표주가 · 등급 변경 기록. 무료 플랜에서 막힌 항목은 비워 둡니다."""
    out = {"recommendation": [], "price_target": None, "changes": [], "unavailable": sorted(FINNHUB_BLOCKED)}
    try:
        rec = finnhub("stock/recommendation", symbol=symbol)
        out["recommendation"] = [
            {k: r.get(k) for k in ("period", "strongBuy", "buy", "hold", "sell", "strongSell")}
            for r in (rec if isinstance(rec, list) else [])[:6]]
    except Exception as e:
        out["unavailable"].append(f"recommendation {e}")
    time.sleep(1.1)  # 무료 플랜 호출 한도(분당 60회) 여유 있게
    if "price-target" not in FINNHUB_BLOCKED:
        try:
            pt = finnhub("stock/price-target", symbol=symbol)
            if pt and pt.get("targetMean"):
                out["price_target"] = {k: pt.get(k) for k in
                                       ("targetHigh", "targetLow", "targetMean", "targetMedian", "lastUpdated")}
        except Exception as e:
            out["unavailable"].append(f"price-target {e}")
            if "403" in str(e):
                FINNHUB_BLOCKED.add("price-target")
        time.sleep(1.1)
    if "upgrade-downgrade" not in FINNHUB_BLOCKED:
        try:
            since = (datetime.now(KST) - timedelta(days=180)).strftime("%Y-%m-%d")
            ch = finnhub("stock/upgrade-downgrade", symbol=symbol, **{"from": since})
            out["changes"] = [
                {"date": datetime.fromtimestamp(c["gradeTime"], KST).strftime("%Y-%m-%d") if c.get("gradeTime") else "",
                 "firm": c.get("company", ""), "from": c.get("fromGrade", ""),
                 "to": c.get("toGrade", ""), "action": c.get("action", "")}
                for c in (ch if isinstance(ch, list) else [])[:10]]
        except Exception as e:
            out["unavailable"].append(f"upgrade-downgrade {e}")
            if "403" in str(e):
                FINNHUB_BLOCKED.add("upgrade-downgrade")
        time.sleep(1.1)
    return out


# ---------- 향후 예상치 (Alpha Vantage, 무료 키: GitHub 비밀값 ALPHAVANTAGE_API_KEY) ----------
AV_KEY = os.environ.get("ALPHAVANTAGE_API_KEY", "").strip()


def fetch_estimates(symbol):
    """분기·연간 예상 EPS·매출(애널리스트 컨센서스). 무료 플랜은 하루 호출 수가 적어 종목당 1회만 호출합니다."""
    url = ("https://www.alphavantage.co/query?function=EARNINGS_ESTIMATES&symbol="
           + urllib.parse.quote(symbol) + "&apikey=" + AV_KEY)
    data = json.loads(get(url))
    if "estimates" not in data:
        # 한도 초과·오류 시 {"Information": "..."} 형태로 옵니다(키 값은 기록하지 않음)
        msg = data.get("Information") or data.get("Note") or data.get("Error Message") or str(list(data))[:120]
        raise RuntimeError(msg[:200])
    return data["estimates"]


def build_estimates(cfg):
    """data/estimates.json 저장. 실패한 종목은 예전 값을 유지합니다."""
    if not AV_KEY:
        print("[예상치] ALPHAVANTAGE_API_KEY 비밀값이 없어 건너뜁니다.")
        return
    path = ROOT / "data" / "estimates.json"
    try:
        prev_all = json.loads(path.read_text(encoding="utf-8"))
        prev = {c["symbol"]: c for c in prev_all["companies"]}
    except Exception:
        prev_all, prev = {}, {}
    # 예상치는 자주 바뀌지 않으므로, 오늘 이미 모든 종목을 받았으면 다시 받지 않음 (무료 하루 25회 한도 절약)
    today = datetime.now(KST).strftime("%Y-%m-%d")
    if (prev_all.get("updated", "")[:10] == today and prev
            and all(c.get("estimates") and not c.get("error") for c in prev.values())):
        print("[예상치] 오늘 이미 받아서 건너뜁니다.")
        return
    companies = []
    for s in cfg["stocks"]:
        item = {"symbol": s["symbol"], "name": s["name"], "estimates": [], "error": ""}
        try:
            item["estimates"] = fetch_estimates(s["symbol"])
        except Exception as e:
            item["error"] = str(e)
            print(f"[예상치 실패] {s['symbol']}: {e}")
            old = prev.get(s["symbol"], {})
            if old.get("estimates"):
                item["estimates"], item["stale"] = old["estimates"], True
        companies.append(item)
        print(f"예상치: {s['name']} ({len(item['estimates'])}개 기간)")
        time.sleep(2)   # 무료 플랜 초당 호출 제한 여유
    out = {"updated": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "companies": companies}
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("저장:", path)


# ---------- 목표주가 (FMP 무료 키: GitHub 비밀값 FMP_API_KEY) ----------
FMP_KEY = os.environ.get("FMP_API_KEY", "").strip()


def fmp(path, **params):
    """FMP stable API 호출. 실패하면 (None, '상태코드 + 응답 앞부분')을 돌려줍니다(키는 기록 안 함)."""
    params["apikey"] = FMP_KEY
    url = "https://financialmodelingprep.com/stable/" + path + "?" + urllib.parse.urlencode(params)
    try:
        return json.loads(get(url)), ""
    except urllib.error.HTTPError as e:
        body = e.read()[:300].decode("utf-8", "replace").replace(FMP_KEY, "***")
        return None, f"HTTP {e.code}: {body}"
    except Exception as e:
        return None, str(e).replace(FMP_KEY, "***")[:200]


def top_analyst_targets(rows, min_stars=5):
    """TipRanks 애널리스트별 목표주가 중 별점 min_stars 이상만 모아 최저·중간·최고·평균 계산.
    (FMP TipRanks 유료 추가 기능이 있을 때만 데이터가 옴. 별점 항목 이름은 받아 본 뒤 맞출 예정이라 여러 이름을 시도)"""
    if not rows:
        return None
    star_keys = [k for k in rows[0] if "star" in k.lower()]
    pt_keys = [k for k in rows[0] if k.lower() in ("pricetarget", "price_target", "target", "pt", "adjustedpricetarget")]
    if not star_keys or not pt_keys:
        return {"error": "fields", "fields": list(rows[0].keys())[:40]}
    vals = []
    for r in rows:
        try:
            if float(r.get(star_keys[0]) or 0) >= min_stars and r.get(pt_keys[0]) not in (None, ""):
                vals.append(float(r[pt_keys[0]]))
        except (TypeError, ValueError):
            continue
    if not vals:
        return {"count": 0}
    vals.sort()
    n = len(vals)
    median = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2
    return {"count": n, "low": vals[0], "median": round(median, 2), "high": vals[-1],
            "mean": round(sum(vals) / n, 2), "min_stars": min_stars}


def build_targets(cfg):
    """전체 애널리스트 목표주가(컨센서스)와 TipRanks 기반 애널리스트별 목표주가를 data/targets.json에 저장."""
    if not FMP_KEY:
        print("[목표주가] FMP_API_KEY 비밀값이 없어 건너뜁니다.")
        return
    path = ROOT / "data" / "targets.json"
    try:
        prev = {c["symbol"]: c for c in json.loads(path.read_text(encoding="utf-8"))["companies"]}
    except Exception:
        prev = {}
    companies = []
    for s in cfg["stocks"]:
        sym = s["symbol"]
        item = {"symbol": sym, "name": s["name"]}
        data, err = fmp("price-target-consensus", symbol=sym)
        item["consensus"] = data[0] if isinstance(data, list) and data else None
        item["consensus_err"] = err or ("" if item["consensus"] else f"빈 응답: {str(data)[:120]}")
        time.sleep(0.5)
        data, err = fmp("tipranks-pit-symbol", symbol=sym)
        item["analysts"] = data if isinstance(data, list) else []
        item["analysts_err"] = err or ("" if item["analysts"] else f"빈 응답: {str(data)[:200]}")
        time.sleep(0.5)
        old = prev.get(sym, {})
        # FMP 무료 목록에 없는 종목: Alpha Vantage 회사 개요의 평균 목표가(1개)로 대신
        item["av_target"] = None
        # Alpha Vantage 회사 개요(OVERVIEW)는 무료 키에서 유료 기능으로 바뀌어 호출하지 않음 (2026-12-04 확인)
        # 유료 키로 바꾸면 AV_OVERVIEW=1 환경 변수로 다시 켤 수 있음
        if not item["consensus"] and AV_KEY and os.environ.get("AV_OVERVIEW") == "1":
            try:
                ov = json.loads(get("https://www.alphavantage.co/query?function=OVERVIEW&symbol="
                                    + urllib.parse.quote(sym) + "&apikey=" + AV_KEY))
                t = ov.get("AnalystTargetPrice")
                if t not in (None, "", "None", "-"):
                    item["av_target"] = float(t)
                elif "Information" in ov or "Note" in ov:
                    print(f"[평균 목표가] {sym}: {(ov.get('Information') or ov.get('Note'))[:100]}")
            except Exception as e:
                print(f"[평균 목표가 실패] {sym}: {e}")
            time.sleep(2)
            if item["av_target"] is None and old.get("av_target"):
                item["av_target"] = old["av_target"]
        item["top"] = top_analyst_targets(item["analysts"])
        if not item["consensus"] and old.get("consensus"):
            item["consensus"], item["stale"] = old["consensus"], True
        if not item["analysts"] and old.get("analysts"):
            item["analysts"], item["stale"] = old["analysts"], True
        companies.append(item)
        print(f"목표주가: {s['name']} (컨센서스 {'O' if item['consensus'] else 'X'}, 평균만 {item['av_target']}, "
              f"애널리스트별 {len(item['analysts'])}명) {item['consensus_err'][:60]} {item['analysts_err'][:60]}")
    out = {"updated": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "companies": companies}
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("저장:", path)


def build_research(cfg):
    """3단계 결과를 data/research.json으로 저장합니다."""
    filings = {}
    if not SEC_UA["User-Agent"]:
        print("[공시] SEC_USER_AGENT 비밀값이 없어 공시 수집을 건너뜁니다.")
    else:
        try:
            filings = fetch_filings(cfg["stocks"], cfg.get("filings_per_company", 12))
        except Exception as e:
            print(f"[공시 실패] {e}")
    per_q = cfg.get("analyst_news_per_query", 4)
    investing_pool = fetch_investing_all()
    if not FINNHUB_KEY:
        print("[Finnhub] FINNHUB_API_KEY 비밀값이 없어 컨센서스 수집을 건너뜁니다.")
    companies = []
    for s in cfg["stocks"]:
        f = filings.get(s["symbol"], {})
        queries = s.get("analyst", [])
        analyst = {"ko": [], "en": [], "ib": [], "seeking_alpha": [], "investing": []}
        for q, lang in zip(queries, ["ko", "en"]):
            try:
                analyst[lang] = fetch_news(q, per_q, lang)
            except Exception as e:
                print(f"[애널리스트 뉴스 실패] {q}: {e}")
        kw = s.get("keywords", [s["name"], s["symbol"]])
        try:
            analyst["ib"] = fetch_ib_news(s.get("name_en", s["name"]), kw, 6)
        except Exception as e:
            print(f"[투자은행 뉴스 실패] {s['symbol']}: {e}")
        try:
            analyst["seeking_alpha"] = fetch_seeking_alpha(s["symbol"], 6)
        except Exception as e:
            print(f"[Seeking Alpha 실패] {s['symbol']}: {e}")
        # Investing.com: 공식 피드에서 찾은 기사(투자의견 우선) + 검색으로 찾은 기사, 링크 중복 제거
        inv = pick_investing(investing_pool, kw, 6)
        try:
            links = {i["link"] for i in inv}
            titles = {i["title"].lower() for i in inv}
            for i in fetch_investing_search(s.get("name_en", s["name"]), kw, 8):
                if i["link"] not in links and i["title"].lower() not in titles:
                    inv.append(i)
        except Exception as e:
            print(f"[Investing.com 검색 실패] {s['symbol']}: {e}")
        analyst["investing"] = inv[:6]

        consensus = None
        if FINNHUB_KEY:
            try:
                consensus = fetch_consensus(s["symbol"])
                if consensus["unavailable"]:
                    print(f"[Finnhub] {s['symbol']} 일부 항목 사용 불가: {consensus['unavailable']}")
            except Exception as e:
                print(f"[Finnhub 실패] {s['symbol']}: {e}")
        companies.append({
            "symbol": s["symbol"], "name": s["name"],
            "cik": f.get("cik") or s.get("cik"), "company": f.get("company", ""),
            "filings": f.get("filings", []), "analyst": analyst, "consensus": consensus,
        })
        print(f"리서치 완료: {s['name']} (공시 {len(f.get('filings', []))}건, "
              f"IB {len(analyst['ib'])} · SA {len(analyst['seeking_alpha'])} · "
              f"Investing {len(analyst['investing'])}"
              f"{' · 컨센서스 O' if consensus and (consensus['recommendation'] or consensus['price_target']) else ''})")
    path = ROOT / "data" / "research.json"
    # 이번에 공시를 못 받았으면, 예전에 받아 둔 공시 목록은 그대로 살려 둡니다.
    if path.exists():
        try:
            prev = {c["symbol"]: c for c in json.loads(path.read_text(encoding="utf-8"))["companies"]}
            for c in companies:
                old = prev.get(c["symbol"], {})
                if not c["filings"] and old.get("filings"):
                    c["filings"] = old["filings"]
                    c["company"] = c["company"] or old.get("company", "")
                # 이번에 못 받은 출처는 예전 목록을 유지
                for k, v in (old.get("analyst") or {}).items():
                    if not c["analyst"].get(k) and v:
                        c["analyst"][k] = v
                if not c["consensus"] and old.get("consensus"):
                    c["consensus"] = old["consensus"]
        except Exception:
            pass
    out = {"updated": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "companies": companies}
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("저장:", path)


def make_briefing(stocks):
    """수집한 숫자로 오늘의 한 줄 브리핑 문장을 만듭니다."""
    ok = [s for s in stocks if s.get("price") is not None]
    if not ok:
        return ["오늘은 주가 정보를 가져오지 못했습니다."]
    up = [s for s in ok if s["change_pct"] > 0]
    down = [s for s in ok if s["change_pct"] < 0]
    best = max(ok, key=lambda s: s["change_pct"])
    worst = min(ok, key=lambda s: s["change_pct"])
    lines = [f"관심종목 {len(ok)}개 중 상승 {len(up)}개, 하락 {len(down)}개입니다."]
    if best["change_pct"] > 0:
        lines.append(f"가장 많이 오른 종목은 {best['name']}({best['change_pct']:+.2f}%)입니다.")
    if worst["change_pct"] < 0:
        lines.append(f"가장 많이 내린 종목은 {worst['name']}({worst['change_pct']:+.2f}%)입니다.")
    big = [s["name"] for s in ok if abs(s["change_pct"]) >= 3]
    if big:
        lines.append("3% 이상 크게 움직인 종목: " + ", ".join(big) + " — 관련 뉴스를 확인해 보세요.")
    return lines


def main():
    cfg = json.loads((ROOT / "watchlist.json").read_text(encoding="utf-8"))
    limit = cfg.get("news_per_stock", 3)
    stocks = []
    for s in cfg["stocks"]:
        item = {k: s.get(k, "") for k in ("symbol", "name", "exchange", "desc", "tag")}
        item.update({"price": None, "news": []})
        try:
            item.update(fetch_price(s["symbol"]))
            save_history(item)
        except Exception as e:
            print(f"[주가 실패] {s['symbol']}: {e}")
            item.pop("_points", None)
        try:
            item["news"] = fetch_news(s.get("news", s["name"]), limit)
        except Exception as e:
            print(f"[뉴스 실패] {s['name']}: {e}")
        stocks.append(item)
        print(f"완료: {s['name']}")

    market_news = []
    for topic in cfg.get("market_news", []):
        try:
            market_news.append({"topic": topic,
                                "items": fetch_news(topic, cfg.get("news_per_topic", 4))})
        except Exception as e:
            print(f"[시장뉴스 실패] {topic}: {e}")

    out = {
        "updated": datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
        "briefing": make_briefing(stocks),
        "stocks": stocks,
        "market_news": market_news,
    }
    (ROOT / "data").mkdir(exist_ok=True)
    path = ROOT / "data" / "market.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("저장:", path)
    save_archive(out)
    build_research(cfg)
    build_financials(cfg)
    build_estimates(cfg)
    build_targets(cfg)


def save_archive(out):
    """1단계 – 날짜별 브리핑 보관: data/archive/YYYY-MM-DD.json + 날짜 목록(index.json)"""
    # 주가를 하나도 못 받은 날은 보관하지 않습니다(빈 브리핑이 쌓이지 않도록).
    if not any(s.get("price") is not None for s in out["stocks"]):
        print("주가 데이터가 없어 보관을 건너뜁니다.")
        return
    folder = ROOT / "data" / "archive"
    folder.mkdir(parents=True, exist_ok=True)
    day = out["updated"][:10]  # "2026-12-03"
    (folder / f"{day}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    index_path = folder / "index.json"
    try:
        dates = json.loads(index_path.read_text(encoding="utf-8"))["dates"]
    except Exception:
        dates = []
    if day not in dates:
        dates.append(day)
    dates.sort(reverse=True)  # 최신 날짜가 맨 앞
    index_path.write_text(json.dumps({"dates": dates}, ensure_ascii=False, indent=2),
                          encoding="utf-8")
    print(f"보관: {day} (총 {len(dates)}일)")


if __name__ == "__main__":
    main()
