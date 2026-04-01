import json
import requests
from datetime import datetime, timezone, timedelta

NBA_SERIES_ID = 10345
NBA_GAMEBET_TAG_ID = 100639
EVENTS_URL = "https://gamma-api.polymarket.com/events"

def parse_iso(s: str):
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return None

def is_live_event(ev: dict, now: datetime) -> bool:
    if ev.get("live") is True:
        return True
    if ev.get("ended") is True:
        return False
    st = parse_iso(ev.get("startTime"))
    if not st:
        return False
    return st <= now <= (st + timedelta(hours=3))

def safe_list(x):
    if x is None:
        return []
    if isinstance(x, list):
        return x
    if isinstance(x, str) and x.strip().startswith("["):
        try:
            return json.loads(x)
        except Exception:
            return []
    return []

def pick_fullgame_moneyline(ev: dict):
    title = (ev.get("title") or "").strip()
    markets = ev.get("markets") or []

    # FULL GAME ML = question tam olarak event title (en sağlam sinyal)
    for m in markets:
        q = (m.get("question") or "").strip()
        if q != title:
            continue

        outcomes = safe_list(m.get("outcomes"))
        # iki takım olmalı
        if len(outcomes) != 2:
            continue

        # ekstra güvenlik: 1H vs vs olmasın
        qlow = q.lower()
        if "1h" in qlow or "half" in qlow:
            continue

        return m

    return None

def main():
    now = datetime.now(timezone.utc)

    params = {
        "series_id": NBA_SERIES_ID,
        "tag_id": NBA_GAMEBET_TAG_ID,
        "active": "true",
        "closed": "false",
        "limit": 200,
        "order": "startTime",
        "ascending": "true",
    }

    r = requests.get(EVENTS_URL, params=params, timeout=15)
    r.raise_for_status()
    events = r.json()

    live_events = [ev for ev in events if is_live_event(ev, now)]

    print(f"CANLI NBA event sayısı: {len(live_events)}\n")

    for ev in live_events:
        ml = pick_fullgame_moneyline(ev)
        if not ml:
            continue

        outcomes = safe_list(ml.get("outcomes"))
        prices = safe_list(ml.get("outcomePrices"))

        print("=" * 90)
        print("TITLE    :", ev.get("title"))
        print("SLUG     :", ev.get("slug"))
        print("startTime:", ev.get("startTime"))
        print("score    :", ev.get("score"), "|", ev.get("elapsed"), ev.get("period"))
        print(f"FULLGAME ML Market: {ml.get('id')} | {ml.get('question')} | slug={ml.get('slug')}")

        for o, p in zip(outcomes, prices):
            print(f"  {o}: {p}")

if __name__ == "__main__":
    main()
