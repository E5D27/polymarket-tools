import json
import requests

GAMMA = "https://gamma-api.polymarket.com"

def safe_list(x):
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
    for m in ev.get("markets", []):
        q = (m.get("question") or "").strip()
        outs = safe_list(m.get("outcomes"))
        if q == title and len(outs) == 2:
            return m
    return None

def main():
    # ✅ Buraya 2 takım ismini yaz
    TEAM1 = "Real Sociedad"
    TEAM2 = "Real Madrid"

    r = requests.get(f"{GAMMA}/events", params={"limit": 200}, timeout=20)
    r.raise_for_status()
    events = r.json()

    hits = []
    for ev in events:
        t = (ev.get("title") or "")
        if TEAM1.lower() in t.lower() and TEAM2.lower() in t.lower():
            hits.append(ev)

    print("FOUND EVENTS:", len(hits))
    for ev in hits[:20]:
        ml = pick_fullgame_moneyline(ev)
        print("-" * 90)
        print("TITLE:", ev.get("title"))
        print("EVENT SLUG:", ev.get("slug"))
        if ml:
            print("ML MARKET ID:", ml.get("id"))
            print("ML MARKET SLUG:", ml.get("slug"))
            print("QUESTION:", ml.get("question"))
            print("OUTCOMES:", safe_list(ml.get("outcomes")))
        else:
            print("NO FULLGAME ML FOUND in this event")

if __name__ == "__main__":
    main()
