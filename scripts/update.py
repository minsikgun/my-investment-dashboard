"""
7단계 – 매일 자동 업데이트 스크립트
- 관심종목 주가(야후 파이낸스 공개 차트 API)와 뉴스(구글 뉴스 RSS)를 모아
  data/market.json 파일로 저장합니다.
- 파이썬 기본 라이브러리만 사용하므로 별도 설치(pip)가 필요 없습니다.
- API 키도 필요 없습니다.
"""
import json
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


def fetch_news(query, limit):
    """구글 뉴스 RSS에서 최신 기사 제목과 링크를 가져옵니다."""
    url = ("https://news.google.com/rss/search?q="
           + urllib.parse.quote(query) + "&hl=ko&gl=KR&ceid=KR:ko")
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
