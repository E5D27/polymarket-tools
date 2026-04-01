import argparse
import json
import time
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

import requests
import pandas as pd

GAMMA = "https://gamma-api.polymarket.com"
DATA_API = "https://data-api.polymarket.com"   # trades endpoint burada
REQ_TIMEOUT = 25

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

def http_get_json(url: str, params: Optional[dict] = None) -> Any:
    r = requests.get(url, params=params or {}, timeout=REQ_TIMEOUT)
    r.raise_for_status()
    return r.json()

def gamma_get_events_page(offset: int, limit: int = 200) -> list:
    return http_get_json(f"{GAMMA}/events", params={"limit": limit, "offset": offset})

def gamma_get_event_by_slug(slug: str, max_pages: int = 120) -> Optional[dict]:
    # Try direct filter first (works in some deployments)
    try:
        arr = http_get_json(f"{GAMMA}/events", params={"slug": slug, "limit": 50})
        for ev in arr:
            if (ev.get("slug") or "").strip() == slug:
                return ev
    except Exception:
        pass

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

def gamma_get_market(market_id: int) -> dict:
    return http_get_json(f"{GAMMA}/markets/{market_id}")

def pick_soccer_1x2_markets_from_event(ev: dict) -> List[dict]:
    """Return 3 markets for Home/Draw/Away as dicts from ev['markets']"""
    markets = ev.get("markets") or []
    cands = []
    for m in markets:
        if not isinstance(m, dict):
            continue
        if not is_yes_no_market(m):
            continue
        if not looks_like_fullgame(m):
            continue
        # must have id and slug
        if not m.get("id") or not m.get("slug"):
            continue
        cands.append(m)

    # Usually exactly 3. If more, keep the ones that look like win/draw
    # We'll just return all candidates; later we fetch conditionId per market.
    return cands

def resolve_condition_id_from_market_slug(market_slug: str) -> str:
    # this endpoint works for market slugs:
    data = http_get_json(f"{GAMMA}/markets/slug/{market_slug}")
    # market payload: conditionId (camel) or condition_id
    cond = data.get("conditionId") or data.get("condition_id")
    if not cond:
        raise RuntimeError(f"conditionId not found for market_slug={market_slug}")
    return cond

def fetch_user_trades_for_condition(user: str, condition_id: str) -> List[Dict[str, Any]]:
    """
    Pull trades from Polymarket data API for a user+condition.
    Data API pagination differs; we’ll do simple cursor pagination if present.
    """
    all_rows: List[Dict[str, Any]] = []
    cursor = None

    while True:
        params = {
            "user": user,
            "condition_id": condition_id,
            "limit": 500,
        }
        if cursor:
            params["cursor"] = cursor

        data = http_get_json(f"{DATA_API}/trades", params=params)

        # data can be dict with {data:[], nextCursor:...} or list
        if isinstance(data, list):
            rows = data
            next_cursor = None
        else:
            rows = data.get("data") or []
            next_cursor = data.get("nextCursor") or data.get("next_cursor") or data.get("next")

        if rows:
            all_rows.extend(rows)

        if not next_cursor:
            break
        cursor = next_cursor

        # be nice to API
        time.sleep(0.15)

    return all_rows

def normalize_trades(rows: List[Dict[str, Any]], label: str, market_slug: str, condition_id: str) -> pd.DataFrame:
    """
    Normalize into a clean dataframe.
    We keep whatever fields exist; add helper columns.
    """
    if not rows:
        return pd.DataFrame()

    df = pd.json_normalize(rows)

    # Common columns seen in Polymarket trade exports (varies):
    # created_at / timestamp / time
    # price
    # size / amount / shares
    # side (buy/sell)
    # outcome / token_id
    for cand in ["created_at", "timestamp", "time", "createdAt"]:
        if cand in df.columns:
            df["ts"] = df[cand]
            break
    if "ts" not in df.columns:
        df["ts"] = None

    df["market_group"] = label        # HOME / DRAW / AWAY
    df["market_slug"] = market_slug
    df["condition_id"] = condition_id
    return df

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", required=True, help="0x user address (trader)")
    ap.add_argument("--slug", required=True, help="EVENT slug from polymarket URL (soccer match)")
    ap.add_argument("--out", required=True, help="Output xlsx file")
    args = ap.parse_args()

    user = args.user.strip()
    event_slug = args.slug.strip()
    out_path = args.out.strip()

    ev = gamma_get_event_by_slug(event_slug)
    if not ev:
        raise RuntimeError(f"Event not found for slug={event_slug}")

    title = ev.get("title")
    markets = pick_soccer_1x2_markets_from_event(ev)
    if not markets:
        raise RuntimeError("No suitable YES/NO fullgame markets found in event.")

    print(f"[EVENT] {title} | slug={event_slug} | candidates={len(markets)}")

    frames = []
    for m in markets:
        market_slug = m["slug"]
        market_id = int(m["id"])
        question = m.get("question") or ""
        label = "UNKNOWN"
        ql = question.lower()
        if "draw" in ql:
            label = "DRAW"
        elif "win" in ql:
            # try to infer HOME/AWAY by question text:
            # For 1X2, there are 2 win questions; we just label as WIN_1/WIN_2 if unsure.
            label = "WIN"

        # Resolve conditionId via market slug
        condition_id = resolve_condition_id_from_market_slug(market_slug)
        print(f" - {label:5s} | market_id={market_id} | market_slug={market_slug} | condition={condition_id}")

        rows = fetch_user_trades_for_condition(user=user, condition_id=condition_id)
        df = normalize_trades(rows, label=label, market_slug=market_slug, condition_id=condition_id)
        frames.append(df)

    out_df = pd.concat([f for f in frames if not f.empty], ignore_index=True) if any(not f.empty for f in frames) else pd.DataFrame()

    # Sort by timestamp if possible
    if "ts" in out_df.columns:
        # attempt parse
        out_df["_ts_parsed"] = pd.to_datetime(out_df["ts"], errors="coerce", utc=True)
        out_df = out_df.sort_values("_ts_parsed").drop(columns=["_ts_parsed"])

    # Write
    with pd.ExcelWriter(out_path, engine="openpyxl") as w:
        out_df.to_excel(w, index=False, sheet_name="trades_all")
        # optional: per market group sheets
        for g in sorted(out_df["market_group"].unique()) if "market_group" in out_df.columns and not out_df.empty else []:
            out_df[out_df["market_group"] == g].to_excel(w, index=False, sheet_name=f"trades_{g}")

    print(f"[OK] wrote: {out_path} | rows={len(out_df)}")

if __name__ == "__main__":
    main()
