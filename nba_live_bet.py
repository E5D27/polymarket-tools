import json
import time
import requests
from datetime import datetime, timezone, timedelta

from eth_account import Account

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import MarketOrderArgs, OrderType
from py_clob_client.order_builder.constants import BUY
from py_clob_client.exceptions import PolyApiException

# =============================================================================
# ================================ CONFIG ======================================
# =============================================================================

# ⚠️ PRIVATE KEY = MetaMask EOA (0x6c3f...) private key
PRIVATE_KEY = "0xYOUR_PRIVATE_KEY_HERE"

# ✅ FUNDER = Polymarket profile dropdown "Copy address" (proxy wallet / Safe)
FUNDER_ADDRESS = "0xYOUR_FUNDER_ADDRESS_HERE"

CHAIN_ID = 137
CLOB_HOST = "https://clob.polymarket.com"
GAMMA_API = "https://gamma-api.polymarket.com"

# MetaMask/WalletConnect -> GNOSIS_SAFE = 2  (docs)
SIGNATURE_TYPE = 2

USD_PER_BET = 1.0
ORDER_TYPE = OrderType.FOK

# NBA filters (same ones you used successfully)
NBA_SERIES_ID = 10345
NBA_GAMEBET_TAG_ID = 100639

# polling
REQUEST_TIMEOUT = 20
SLEEP_BETWEEN_ORDERS = 0.25

# =============================================================================
# ================================ HELPERS =====================================
# =============================================================================

def parse_iso(s: str | None):
    if not s:
        return None
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return None

def is_live_event(ev: dict, now: datetime) -> bool:
    # Prefer explicit field if present
    if ev.get("live") is True:
        return True
    if ev.get("ended") is True:
        return False

    # Fallback heuristic: within ~3 hours after start
    st = parse_iso(ev.get("startTime"))
    if not st:
        return False
    return st <= now <= (st + timedelta(hours=3))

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
    """
    We want the "normal" full-game moneyline market:
    gamma event title equals market.question and outcomes length is 2.
    """
    title = (ev.get("title") or "").strip()
    for m in ev.get("markets", []):
        q = (m.get("question") or "").strip()
        if q == title:
            outs = safe_list(m.get("outcomes"))
            if len(outs) == 2:
                return m
    return None

def gamma_get_events():
    r = requests.get(
        f"{GAMMA_API}/events",
        params={
            "series_id": NBA_SERIES_ID,
            "tag_id": NBA_GAMEBET_TAG_ID,
            "active": "true",
            "closed": "false",
            "limit": 200,
            "order": "startTime",
            "ascending": "true",
        },
        timeout=REQUEST_TIMEOUT,
    )
    r.raise_for_status()
    return r.json()

def gamma_get_market(market_id: int) -> dict:
    r = requests.get(f"{GAMMA_API}/markets/{market_id}", timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.json()

def extract_token_ids(market: dict):
    """
    Return [token_id_yes, token_id_no] or two outcomes token ids.
    Gamma market payload sometimes uses clobTokenIds as list or string.
    """
    for key in ["clobTokenIds", "clob_token_ids", "clob_tokenIds"]:
        if key in market and market[key]:
            val = market[key]
            if isinstance(val, list):
                ids = [str(x).strip() for x in val if str(x).strip()]
                if len(ids) >= 2:
                    return ids[:2]
            if isinstance(val, str):
                s = val.strip()
                if s.startswith("[") and s.endswith("]"):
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

    raise RuntimeError("Market detail içinde clobTokenIds/tokens bulamadım.")

def clob_get_buy_price(token_id: str) -> float:
    # CLOB endpoint used earlier by you
    r = requests.get(
        f"{CLOB_HOST}/price",
        params={"token_id": token_id, "side": "buy"},
        timeout=REQUEST_TIMEOUT,
    )
    r.raise_for_status()
    return float(r.json()["price"])

# =============================================================================
# =============================== CLOB CLIENT =================================
# =============================================================================

def build_clob_client() -> ClobClient:
    client = ClobClient(
        host=CLOB_HOST,
        key=PRIVATE_KEY,
        chain_id=CHAIN_ID,
        signature_type=SIGNATURE_TYPE,
        funder=FUNDER_ADDRESS,
    )
    # IMPORTANT: creds must be derived for this signature_type + funder combo
    client.set_api_creds(client.create_or_derive_api_creds())
    return client

def place_usd_market_buy(client: ClobClient, token_id: str, usd_amount: float):
    """
    $ market buy: amount is in USD (USDC) for MarketOrderArgs in py_clob_client.
    """
    args = MarketOrderArgs(
        token_id=token_id,
        amount=float(usd_amount),
        side=BUY,
        order_type=ORDER_TYPE,
    )
    signed = client.create_market_order(args)
    return client.post_order(signed, ORDER_TYPE)

# =============================================================================
# ================================== MAIN =====================================
# =============================================================================

def main():
    if not PRIVATE_KEY or PRIVATE_KEY == "0xYOUR_PRIVATE_KEY_HERE":
        raise RuntimeError("PRIVATE_KEY'i doldurmadın.")
    if not FUNDER_ADDRESS or FUNDER_ADDRESS.lower() == "0xyour_wallet_address":
        raise RuntimeError("FUNDER_ADDRESS'i (Polymarket profile copy address) doldurmadın.")

    eoa = Account.from_key(PRIVATE_KEY).address
    print("EOA (derived from PRIVATE_KEY):", eoa)
    print("FUNDER (proxy/safe address)  :", FUNDER_ADDRESS)
    print("signatureType               :", SIGNATURE_TYPE, "(GNOSIS_SAFE)")

    clob = build_clob_client()

    now = datetime.now(timezone.utc)
    events = gamma_get_events()
    live_events = [e for e in events if is_live_event(e, now)]

    print(f"\nCANLI NBA MAÇ SAYISI: {len(live_events)}")
    if not live_events:
        return

    for ev in live_events:
        ml = pick_fullgame_moneyline(ev)
        if not ml:
            continue

        market_id = int(ml["id"])

        print("\n" + "=" * 90)
        print("EVENT:", ev.get("title"), "|", ev.get("score"), ev.get("elapsed"), ev.get("period"))
        print("EVENT SLUG:", ev.get("slug"))
        print("FULLGAME ML MARKET ID:", market_id)

        market = gamma_get_market(market_id)
        token_ids = extract_token_ids(market)

        p0 = clob_get_buy_price(token_ids[0])
        p1 = clob_get_buy_price(token_ids[1])

        chosen = token_ids[0] if p0 < p1 else token_ids[1]
        chosen_price = min(p0, p1)

        print("TOKEN0:", token_ids[0], "price:", p0)
        print("TOKEN1:", token_ids[1], "price:", p1)
        print(f">>> BUY ${USD_PER_BET} ON LOWER PRICE SIDE @ {chosen_price} token_id:", chosen)

        try:
            resp = place_usd_market_buy(clob, chosen, USD_PER_BET)
            print("✅ ORDER RESPONSE:", resp)
        except PolyApiException as e:
            msg = str(e)
            print("❌ ORDER FAILED:", msg)
            low = msg.lower()

            # Most common for your case:
            # - allowance missing on proxy/safe
            # - or funds not actually in proxy wallet
            if "not enough balance" in low or "allowance" in low:
                print("\nYORUM:")
                print("- signatureType=2'de fonlar/USDC ve position tokenlar FUNDER (proxy/safe) adresindedir.")
                print("- UI'da bir kez 'Enable USDC' / approve görüyorsan, bunu Polymarket UI'dan tamamlaman gerekir.")
                print("- Sonra bu bot aynı FUNDER ile order atabilir.\n")
            elif "invalid signature" in low:
                print("\nYORUM:")
                print("- API creds bu signatureType=2 + FUNDER kombinasyonuyla derive edilmemiş olabilir.")
                print("- create_or_derive_api_creds() zaten çağrılıyor; ama eski creds cache vs varsa temizleyip tekrar dene.\n")
            else:
                print("\nYORUM: Bu hata allowance dışında başka bir şey olabilir (rate limit, market closed, etc.).\n")

        time.sleep(SLEEP_BETWEEN_ORDERS)

if __name__ == "__main__":
    main()
