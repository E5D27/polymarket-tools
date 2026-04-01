import json
import requests

GAMMA = "https://gamma-api.polymarket.com"
TIMEOUT = 20

# Event slug (senin URL'deki)
EVENT_SLUG = "lal-rso-mad-2026-01-04"

# full-game filtre: bunları eleyelim
EXCLUDE_KWS = [
    "1h", "1st half", "first half",
    "2h", "2nd half", "second half",
    "first goal", "next goal",
    "corners", "corner",
    "cards", "yellow", "red",
    "shots", "shots on target",
    "both teams to score", "btts",
    "over", "under", "o/u", "total",
    "handicap", "spread",
    "to advance", "qualify",
]

def safe_list(x):
    if isinstance(x, list):
        return x
    if isinstance(x, str):
        s = x.strip()
        if s.startswith("["):
            try:
                return json.loads(s)
            except Exception:
                return []
    return []

def is_yes_no_market(m: dict) -> bool:
    outs = [str(o).strip().lower() for o in safe_list(m.get("outcomes"))]
    return len(outs) == 2 and set(outs) == {"yes", "no"}

def looks_like_fullgame(m: dict) -> bool:
    q = (m.get("question") or "").lower()
    return not any(k in q for k in EXCLUDE_KWS)

def gamma_get_events_page(offset: int, limit: int = 200):
    r = requests.get(
        f"{GAMMA}/events",
        params={"limit": limit, "offset": offset},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    return r.json()

def gamma_get_event_by_slug_best_effort(slug: str, max_pages: int = 80):
    # 1) bazı gamma kurulumlarında slug filtresi çalışabiliyor:
    # /events?slug=<slug> (dokümantasyonda her parametreyi net söylemiyor, o yüzden try)
    try:
        r = requests.get(f"{GAMMA}/events", params={"slug": slug, "limit": 50}, timeout=TIMEOUT)
        if r.status_code == 200:
            arr = r.json()
            for ev in arr:
                if (ev.get("slug") or "").strip() == slug:
                    return ev
    except Exception:
        pass

    # 2) pagination ile slug eşleşmesi ara
    offset = 0
    for _ in range(max_pages):
        page = gamma_get_events_page(offset=offset, limit=200)
        if not page:
            break
        for ev in page:
            if (ev.get("slug") or "").strip() == slug:
                return ev
        offset += 200

    return None

def gamma_get_market(market_id: int):
    r = requests.get(f"{GAMMA}/markets/{market_id}", timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()

def extract_clob_token_ids(market: dict):
    # market detail payload: clobTokenIds genelde burada
    for key in ["clobTokenIds", "clob_token_ids", "clob_tokenIds"]:
        if key in market and market[key]:
            val = market[key]
            if isinstance(val, list):
                ids = [str(x).strip() for x in val if str(x).strip()]
                if len(ids) >= 2:
                    return ids[:2]
            if isinstance(val, str):
                s = val.strip()
                if s.startswith("["):
                    try:
                        arr = json.loads(s)
                        ids = [str(x).strip() for x in arr if str(x).strip()]
                        if len(ids) >= 2:
                            return ids[:2]
                    except Exception:
                        pass
                if "," in s:
                    parts = [p.strip().strip('"').strip("'") for p in s.split(",")]
                    parts = [p for p in parts if p]
                    if len(parts) >= 2:
                        return parts[:2]

    # fallback: tokens alanı
    tokens = market.get("tokens")
    if isinstance(tokens, list) and len(tokens) >= 2:
        ids = []
        for t in tokens:
            if isinstance(t, dict):
                if "token_id" in t:
                    ids.append(str(t["token_id"]))
                elif "tokenId" in t:
                    ids.append(str(t["tokenId"]))
        if len(ids) >= 2:
            return ids[:2]

    return None

def main():
    ev = gamma_get_event_by_slug_best_effort(EVENT_SLUG)
    if not ev:
        print("❌ Event bulunamadı. EVENT_SLUG yanlış olabilir veya pagination limiti yetmedi.")
        print("Kullandığın slug:", EVENT_SLUG)
        return

    print("✅ EVENT FOUND")
    print("TITLE:", ev.get("title"))
    print("SLUG :", ev.get("slug"))
    print("ID   :", ev.get("id"))
    print()

    markets = ev.get("markets") or []
    # Futbol 1X2 binary set: genelde 3 adet YES/NO market
    candidates = []
    for m in markets:
        if not isinstance(m, dict):
            continue
        if not is_yes_no_market(m):
            continue
        if not looks_like_fullgame(m):
            continue
        candidates.append(m)

    print(f"YES/NO + fullgame aday market sayısı: {len(candidates)}")

    # En pratik ayrım: soru içinde "Draw" geçen 1 tane olur,
    # diğer ikisi de iki takımın adı ile ilgili olur.
    # (Bazen soru formatı farklı olabilir; o yüzden hepsini basıyoruz.)
    for m in candidates:
        mid = int(m.get("id")) if str(m.get("id") or "").isdigit() else None
        print("-" * 100)
        print("market_id   :", m.get("id"))
        print("market_slug :", m.get("slug"))
        print("question    :", m.get("question"))
        print("outcomes    :", safe_list(m.get("outcomes")))
        print("prices      :", safe_list(m.get("outcomePrices")))

        if mid:
            detail = gamma_get_market(mid)
            condition_id = detail.get("conditionId") or detail.get("condition_id")
            clob_ids = extract_clob_token_ids(detail)
            print("conditionId :", condition_id)
            print("clobTokenIds:", clob_ids)
        else:
            print("⚠️ market id parse edemedim (id string değil).")

    print("\n✅ Bitti. Yukarıdaki 3 (bazen 2 veya 4) market: Home/Draw/Away binary set olmalı.")

if __name__ == "__main__":
    main()
