import time
import requests
from dataclasses import dataclass
from typing import Dict, Any, List, Optional
from collections import deque
from decimal import Decimal, ROUND_DOWN

from eth_account import Account

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import MarketOrderArgs, OrderType
from py_clob_client.order_builder.constants import BUY
from py_clob_client.exceptions import PolyApiException

# =============================================================================
# CONFIG - DİREK BURAYA YAZ
# =============================================================================

DATA_API = "https://data-api.polymarket.com"
CLOB_HOST = "https://clob.polymarket.com"
CHAIN_ID = 137

TARGET_USER = "0x2005d16a84ceefa912d4e380cd32e7ff827875ea"

# ⚠️ KENDİ KEY'İN / FUNDER'IN
PRIVATE_KEY = "0xYOUR_PRIVATE_KEY_HERE"
FUNDER_ADDRESS = "0xYOUR_FUNDER_ADDRESS_HERE"

SIGNATURE_TYPE = 2  # WalletConnect/MetaMask -> GNOSIS_SAFE

POLL_SECONDS = 0.5
LOOKBACK_SECONDS = 20

ONLY_BUY = True
DRY_RUN = False

ORDER_TYPE = OrderType.FOK  # market order içinde FOK accepted by lib

# Paging
LIMIT = 100
MAX_OFFSET = LIMIT * 4  # 4 page

# Dedup
DEDUP_MAX = 5000

# =============================================================================
# RULESET (senin en son verdiğin)
# >100 => %1
# 75-100 => %1.35
# 60-75 => %1.7
# 50-60 => %2
# <50 => SKIP
# =============================================================================

MIN_ORIG_USD = 10.0
RULES = [
    # (min_inclusive, max_exclusive_or_None, multiplier)
    (10.0, 20.0, 0.10),
    (20.0, 40.0, 0.05),
    (40.0, 50.0, 0.025),
    (50.0, 60.0, 0.02),
    (60.0, 75.0, 0.017),
    (75.0, 100.0, 0.0135),
    (100.0, None, 0.01),
]

# =============================================================================
# HELPERS
# =============================================================================

def now_ts() -> int:
    return int(time.time())

def fmt_ts(ts: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ts)) + "Z"

def fetch_activity_page(user: str, start_ts: int, offset: int, limit: int) -> List[Dict[str, Any]]:
    params = {
        "user": user,
        "type": "TRADE",
        "start": start_ts,
        "limit": limit,
        "offset": offset,
        "sortBy": "TIMESTAMP",
        "sortDirection": "DESC",
    }
    r = requests.get(f"{DATA_API}/activity", params=params, timeout=20)
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, list) else []

def extract_trade(a: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if a.get("type") != "TRADE":
        return None

    side = (a.get("side") or "").upper()
    if ONLY_BUY and side != "BUY":
        return None

    tx = a.get("transactionHash")
    asset = a.get("asset")
    ts = a.get("timestamp")
    usdc_size = a.get("usdcSize")

    if not tx or asset is None or ts is None or usdc_size is None:
        return None

    try:
        usd = float(usdc_size)
    except Exception:
        return None

    return {
        "timestamp": int(ts),
        "side": side,
        "usd": usd,
        "asset": str(asset),
        "tx": str(tx),
        "slug": a.get("slug"),
        "title": a.get("title"),
    }

def key_tx_asset(tx: str, asset: str) -> str:
    return f"{tx.lower()}::{asset}"

def round_usd_2_down(amount: float) -> float:
    # ROUND_DOWN -> “max 2 decimals” hatasını keser, fazla ödemeyi de engeller
    d = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return float(d)

def sizing_rule(orig_usd: float) -> float:
    # ORIG_USD < MIN_ORIG_USD ise ignore
    if orig_usd < MIN_ORIG_USD:
        return 0.0

    for lo, hi, mult in RULES:
        if hi is None:
            if orig_usd >= lo:
                return orig_usd * mult
        else:
            if lo <= orig_usd < hi:
                return orig_usd * mult
    return 0.0

# =============================================================================
# AGG
# =============================================================================

@dataclass
class AggTrade:
    tx: str
    asset: str
    first_ts: int
    last_ts: int
    total_usd: float
    slug: Optional[str]
    title: Optional[str]

# =============================================================================
# CLOB
# =============================================================================

def build_clob_client() -> ClobClient:
    client = ClobClient(
        host=CLOB_HOST,
        key=PRIVATE_KEY,          # ✅ nba_live_1_dollar.py ile aynı
        chain_id=CHAIN_ID,
        signature_type=SIGNATURE_TYPE,
        funder=FUNDER_ADDRESS,
    )
    client.set_api_creds(client.create_or_derive_api_creds())
    return client

def place_market_buy_usd(client: ClobClient, token_id: str, usd_amount: float) -> Dict[str, Any]:
    args = MarketOrderArgs(
        token_id=str(token_id),
        amount=float(usd_amount),
        side=BUY,
        order_type=ORDER_TYPE,
    )
    signed = client.create_market_order(args)
    return client.post_order(signed, ORDER_TYPE)

# =============================================================================
# MAIN
# =============================================================================

def main():
    if not PRIVATE_KEY or PRIVATE_KEY == "0xYOUR_PRIVATE_KEY":
        raise RuntimeError("PRIVATE_KEY'i doldurmadın.")
    if not FUNDER_ADDRESS or FUNDER_ADDRESS == "0xYOUR_FUNDER_SAFE_ADDRESS":
        raise RuntimeError("FUNDER_ADDRESS'i doldurmadın.")

    eoa = Account.from_key(PRIVATE_KEY).address

    print("COPYTRADE WATCHER (REAL ORDERS)")
    print("TARGET_USER  :", TARGET_USER)
    print("DATA_API     :", DATA_API)
    print("POLL(s)      :", POLL_SECONDS)
    print("LOOKBACK(s)  :", LOOKBACK_SECONDS)
    print("ONLY_BUY     :", ONLY_BUY)
    print("DRY_RUN      :", DRY_RUN)
    print("LIMIT        :", LIMIT)
    print("MAX_OFFSET   :", MAX_OFFSET, "(pages:", MAX_OFFSET // LIMIT, ")")
    print("MIN_ORIG_USD :", MIN_ORIG_USD)
    print("RULES        :", RULES)
    print("ROUNDING     : copy USD ROUND_DOWN to 2 decimals")
    print("CLOB_HOST    :", CLOB_HOST)
    print("EOA          :", eoa)
    print("FUNDER       :", FUNDER_ADDRESS)
    print("SIG_TYPE     :", SIGNATURE_TYPE)
    print("=" * 110)

    clob = None
    if not DRY_RUN:
        clob = build_clob_client()

    start_ts = now_ts() - LOOKBACK_SECONDS

    processed = set()
    processed_q = deque(maxlen=DEDUP_MAX)

    while True:
        try:
            # 1) fetch pages
            items: List[Dict[str, Any]] = []
            offset = 0
            while True:
                page = fetch_activity_page(TARGET_USER, start_ts, offset, LIMIT)
                if not page:
                    break
                items.extend(page)
                if len(page) < LIMIT:
                    break
                offset += LIMIT
                if offset >= MAX_OFFSET:
                    break

            # 2) parse + sort oldest->newest
            trades = []
            for a in items:
                t = extract_trade(a)
                if t:
                    trades.append(t)
            trades.sort(key=lambda x: x["timestamp"])

            # 3) aggregate by (tx, asset)
            agg_map: Dict[str, AggTrade] = {}
            newest_ts_seen = None

            for t in trades:
                newest_ts_seen = t["timestamp"]
                k = key_tx_asset(t["tx"], t["asset"])

                if k not in agg_map:
                    agg_map[k] = AggTrade(
                        tx=t["tx"],
                        asset=t["asset"],
                        first_ts=t["timestamp"],
                        last_ts=t["timestamp"],
                        total_usd=float(t["usd"]),
                        slug=t.get("slug"),
                        title=t.get("title"),
                    )
                else:
                    a0 = agg_map[k]
                    a0.last_ts = max(a0.last_ts, t["timestamp"])
                    a0.total_usd += float(t["usd"])
                    if t.get("slug"):
                        a0.slug = t.get("slug")
                    if t.get("title"):
                        a0.title = t.get("title")

            # 4) act in time order
            aggs = sorted(agg_map.values(), key=lambda x: x.last_ts)

            for a in aggs:
                k = key_tx_asset(a.tx, a.asset)
                if k in processed:
                    continue

                processed.add(k)
                processed_q.append(k)
                if len(processed_q) == processed_q.maxlen:
                    processed = set(processed_q)

                orig_usd = float(a.total_usd)

                print("\n" + "-" * 110)
                print("TIME(first,last):", fmt_ts(a.first_ts), "->", fmt_ts(a.last_ts))
                print("TX            :", a.tx)
                print("ASSET(tokenId):", a.asset)
                print("TITLE         :", a.title)
                print("SLUG          :", a.slug)
                print("ORIG_USD(sum) :", f"{orig_usd:.6f}")

                # ✅ SKIP kuralı: ORIG_USD < 50
                if orig_usd < MIN_ORIG_USD:
                    print(f"SKIP: ORIG_USD < {MIN_ORIG_USD}")
                    continue

                copy_usd_raw = sizing_rule(orig_usd)
                copy_usd_2dp = round_usd_2_down(copy_usd_raw)

                print("COPY_USD(raw) :", f"{copy_usd_raw:.6f}")
                print("COPY_USD(2dp) :", f"{copy_usd_2dp:.2f}")

                # Safety: bu ruleset ile olmaması lazım ama edge-case olursa emir atma
                if copy_usd_2dp < 1.00:
                    print("SKIP: copy_usd < 1.00 (unexpected with current ruleset)")
                    continue

                if DRY_RUN:
                    print("DRY_RUN: would place MARKET BUY", {"token_id": a.asset, "usd": copy_usd_2dp})
                    continue

                try:
                    resp = place_market_buy_usd(clob, a.asset, copy_usd_2dp)
                    print("✅ ORDER RESPONSE:", resp)
                except PolyApiException as e:
                    print("❌ ORDER FAILED:", str(e))
                except Exception as e:
                    print("❌ ORDER ERROR :", repr(e))

            # 5) advance start_ts (small buffer)
            if newest_ts_seen is not None:
                start_ts = max(start_ts, int(newest_ts_seen) - 2)

        except KeyboardInterrupt:
            print("\nStopped.")
            break
        except Exception as e:
            print("ERR:", repr(e))

        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
