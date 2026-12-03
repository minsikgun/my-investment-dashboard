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
    ends = sorted(set(series["revenue"]) | set(series["net_income"]))[-12:]  # 최근 12분기(전년 대비 계산용 포함)
    rows = []
    for end in ends:
        start = next((series[k][end][0] for k in series if end in series[k]), None)
        row = {"start": start, "end": end}
        for k in METRICS:
            v = series[k].get(end)
            row[k] = round(v[1], 4) if v else None
        rows.append(row)
    return rows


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
        item = {"symbol": s["symbol"], "name": s["name"], "quarters": []}
        if s.get("cik"):
            try:
                item["quarters"] = fetch_financials(int(s["cik"]))
            except Exception as e:
                print(f"[재무 실패] {s['symbol']}: {e}")
                if "HTTP 403" in str(e):
                    break
            time.sleep(0.2)
        if not item["quarters"] and prev.get(s["symbol"], {}).get("quarters"):
            item["quarters"] = prev[s["symbol"]]["quarters"]
        companies.append(item)
        print(f"재무 완료: {s['name']} ({len(item['quarters'])}분기)")
    if not companies:
        return
    names = {c["symbol"] for c in companies}
    companies += [c for sym, c in prev.items() if sym not in names and sym in {s["symbol"] for s in cfg["stocks"]}]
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
    companies = []
    for s in cfg["stocks"]:
        f = filings.get(s["symbol"], {})
        queries = s.get("analyst", [])
        analyst = {"ko": [], "en": []}
        for q, lang in zip(queries, ["ko", "en"]):
            try:
                analyst[lang] = fetch_news(q, per_q, lang)
            except Exception as e:
                print(f"[애널리스트 뉴스 실패] {q}: {e}")
        companies.append({
            "symbol": s["symbol"], "name": s["name"],
            "cik": f.get("cik") or s.get("cik"), "company": f.get("company", ""),
            "filings": f.get("filings", []), "analyst": analyst,
        })
        print(f"리서치 완료: {s['name']} (공시 {len(f.get('filings', []))}건)")
    path = ROOT / "data" / "research.json"
    # 이번에 공시를 못 받았으면, 예전에 받아 둔 공시 목록은 그대로 살려 둡니다.
    if path.exists():
        try:
            prev = {c["symbol"]: c for c in json.loads(path.read_text(encoding="utf-8"))["companies"]}
            for c in companies:
                if not c["filings"] and prev.get(c["symbol"], {}).get("filings"):
                    c["filings"] = prev[c["symbol"]]["filings"]
                    c["company"] = c["company"] or prev[c["symbol"]].get("company", "")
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
