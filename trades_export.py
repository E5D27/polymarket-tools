import argparse
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
import requests

DATA_API_TRADES = "https://data-api.polymarket.com/trades"
GAMMA_MARKET_BY_SLUG = "https://gamma-api.polymarket.com/markets/slug/{slug}"


def iso_from_unix(ts: Any) -> str:
    if isinstance(ts, int):
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    return ""


def http_get_json(url: str, params: Optional[Dict[str, Any]] = None, timeout: int = 30) -> Any:
    """GET JSON with simple retry/backoff (handles rate limits/transient errors)."""
    backoff = 1.0
    last_err: Optional[Exception] = None

    for attempt in range(1, 8):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            if r.status_code == 429:
                time.sleep(backoff)
                backoff *= 2
                continue
            r.raise_for_status()
            return r.json()
        except requests.RequestException as e:
            last_err = e
            if attempt == 7:
                raise
            time.sleep(backoff)
            backoff *= 2

    # Shouldn't reach
    raise RuntimeError(f"Request failed: {last_err}")


def resolve_condition_id_from_slug(slug: str) -> str:
    data = http_get_json(GAMMA_MARKET_BY_SLUG.format(slug=slug.strip()))
    condition_id = data.get("conditionId")
    if not isinstance(condition_id, str) or not condition_id.startswith("0x") or len(condition_id) != 66:
        raise ValueError("Slug'dan conditionId bulunamadı veya format yanlış. Slug yanlış olabilir.")
    return condition_id


def fetch_all_trades(
    user_addr: str,
    condition_id: str,
    side: Optional[str] = None,
    taker_only: bool = False,
    limit: int = 1000,
    polite_sleep: float = 0.15,
) -> List[Dict[str, Any]]:
    """
    Pull all trades for one user in one market using limit/offset pagination.
    """
    rows: List[Dict[str, Any]] = []
    offset = 0

    while True:
        params: Dict[str, Any] = {
            "user": user_addr,
            "market": condition_id,
            "limit": limit,
            "offset": offset,
            "takerOnly": str(taker_only).lower(),  # "true"/"false"
        }
        if side:
            params["side"] = side

        batch = http_get_json(DATA_API_TRADES, params=params)

        if not isinstance(batch, list) or len(batch) == 0:
            break

        rows.extend(batch)
        offset += limit

        if len(batch) < limit:
            break

        time.sleep(polite_sleep)

    return rows


def to_excel(rows: List[Dict[str, Any]], out_xlsx: str) -> None:
    """
    Export to Excel: each row is one trade.
    Also adds timestamp_iso column and reorders common columns first.
    """
    if not rows:
        # create empty sheet with headers
        df = pd.DataFrame(columns=[
            "timestamp", "timestamp_iso", "side", "price", "size", "outcome",
            "conditionId", "slug", "eventSlug", "title", "transactionHash"
        ])
        df.to_excel(out_xlsx, index=False, sheet_name="trades")
        return

    # Add timestamp_iso
    for r in rows:
        r["timestamp_iso"] = iso_from_unix(r.get("timestamp"))

    df = pd.DataFrame(rows)

    # Nice-to-have: reorder important columns to the front if present
    preferred = [
        "timestamp_iso",
        "timestamp",
        "side",
        "outcome",
        "price",
        "size",
        "title",
        "slug",
        "eventSlug",
        "conditionId",
        "transactionHash",
        "asset",
        "outcomeIndex",
        "proxyWallet",
        "name",
        "pseudonym",
    ]
    existing_pref = [c for c in preferred if c in df.columns]
    remaining = [c for c in df.columns if c not in existing_pref]
    df = df[existing_pref + remaining]

    # Write Excel
    with pd.ExcelWriter(out_xlsx, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="trades")

        # Optional: basic formatting (freeze header row, set autofilter)
        ws = writer.sheets["trades"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions


def main():
    p = argparse.ArgumentParser(
        description="Export Polymarket trades for a single user in a single market to Excel (.xlsx)."
    )
    p.add_argument("--user", required=True, help="User wallet/profile/proxy address (0x... 40-hex).")

    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--slug", help="Market slug (conditionId otomatik bulunur).")
    g.add_argument("--condition", help="Market conditionId (0x... 64-hex).")

    p.add_argument("--out", default="trades.xlsx", help="Excel output path. Default: trades.xlsx")
    p.add_argument("--side", choices=["BUY", "SELL"], help="Sadece BUY veya sadece SELL çek (opsiyonel).")
    p.add_argument("--taker-only", action="store_true", help="Sadece taker trades (opsiyonel).")

    args = p.parse_args()

    user_addr = args.user.strip()
    if not (user_addr.startswith("0x") and len(user_addr) == 42):
        raise ValueError("user adresi 0x ile başlamalı ve 42 karakter olmalı (0x + 40 hex).")

    condition_id = resolve_condition_id_from_slug(args.slug) if args.slug else args.condition.strip()
    if not (condition_id.startswith("0x") and len(condition_id) == 66):
        raise ValueError("conditionId 0x ile başlamalı ve 66 karakter olmalı (0x + 64 hex).")

    rows = fetch_all_trades(
        user_addr=user_addr,
        condition_id=condition_id,
        side=args.side,
        taker_only=args.taker_only,
    )

    to_excel(rows, args.out)

    print(f"OK -> {args.out} | rows={len(rows)} | conditionId={condition_id}")


if __name__ == "__main__":
    main()
