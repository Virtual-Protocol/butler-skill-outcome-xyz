"""Place one Outcome.xyz bet (Hyperliquid HIP-4) from the duty's own wallet, then finish.

Each run walks the account forward one step: deposit once into Hyperliquid, set up the
trading key, move USDC to spot, then buy BUDGET_USD of one side at the best ask with a
fill-or-kill order. A bet that matched nothing buys nothing and is tried again on the next
run under a new key. A bet whose answer was lost is sent again under the SAME key, which
the skill refuses as KEY_REUSED when Hyperliquid already has it, so one bet never becomes
two. Once it fills the duty finishes in that same run.

Settings: OUTCOME_SCRIPTS, MARKET_ID, OUTCOME, BUDGET_USD, MAX_PRICE.
"""

import json
import math
import os
import subprocess
import time

import bevo

PARAMS = json.loads(os.environ.get("PARAMS") or "{}")

SCRIPTS = str(PARAMS.get("OUTCOME_SCRIPTS") or "").rstrip("/")
MARKET_ID = str(PARAMS.get("MARKET_ID") or "")
OUTCOME = str(PARAMS.get("OUTCOME") or "YES")
BUDGET = float(PARAMS.get("BUDGET_USD") or 0)
MAX_PRICE = PARAMS.get("MAX_PRICE")

ORDER_MIN_USD = 2.0
FIRST_DEPOSIT_MIN_USD = 5.5
SCRIPT_TIMEOUT_S = 180
TRADE_TIMEOUT_S = 300
SETTLE_WAIT_S = 20
LOST = ("ORDER_UNKNOWN", "UNEXPECTED", "TIMEOUT", "NO_JSON")
UNCLEAR_LIMIT = 5


def num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def answer_of(text):
    text = (text or "").strip()
    if not text:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        start = text.find("{")
        if start < 0:
            return None
        try:
            value, _ = json.JSONDecoder().raw_decode(text, start)
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def script(name, *args):
    """One skill script -> (ok, status, data, code, message). ok is None when nothing readable came back."""
    try:
        done = subprocess.run(
            ["node", "%s/%s" % (SCRIPTS, name), *args],
            capture_output=True,
            text=True,
            timeout=SCRIPT_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None, None, {}, "TIMEOUT", "%s: no answer within %d s" % (name, SCRIPT_TIMEOUT_S)
    except OSError as error:
        return False, None, {}, "CANNOT_RUN", "%s: %s" % (name, error)
    answer = answer_of(done.stdout)
    if answer is None:
        tail = (done.stderr or "").strip()[-200:]
        return None, None, {}, "NO_JSON", "%s printed nothing readable %s" % (name, tail)
    error = answer.get("error") or {}
    data = answer.get("data") if isinstance(answer.get("data"), dict) else {}
    return answer.get("ok") is True, answer.get("status"), data, error.get("code"), error.get("message")


def deposit(args, key):
    """One acp move into Hyperliquid -> placed | wait | refused | retry | unknown."""
    try:
        done = subprocess.run(
            ["acp", "trade", *args, "--idempotency-key", key],
            capture_output=True,
            text=True,
            timeout=TRADE_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "retry", None
    answer = answer_of(done.stdout)
    if answer is None:
        return "retry", None
    status = answer.get("status")
    code = answer.get("code")
    if answer.get("executed") or answer.get("asked") or answer.get("ok") or status == "accepted":
        return "placed", None
    if code == "IDEMPOTENT_IN_FLIGHT":
        return "placed", None
    if status in ("unknown_outcome", "not_found"):
        return "retry", None
    if status == "unknown" or code == "IDEMPOTENT_UNKNOWN_OUTCOME":
        return "unknown", None
    if code in ("pocket_pending", "pocket_empty", "wallet_short", "INSUFFICIENT_FUNDS"):
        return "wait", answer.get("error") or code
    return "refused", answer.get("error") or status or code


def settled(key):
    if hasattr(bevo, "settled"):
        try:
            return bevo.settled(key, route="trade", wait=SETTLE_WAIT_S, again=True)
        except TypeError:
            return bevo.settled(key, route="trade", wait=SETTLE_WAIT_S)
    return "waiting"


def held_shares():
    """Shares of MARKET_ID / OUTCOME the account holds now, and their average cost; None when unreadable."""
    ok, _, data, _, _ = script("account.mjs", "--days", "1")
    if ok is not True:
        return None, None
    for row in data.get("positions") or []:
        if str(row.get("marketId")) == MARKET_ID and str(row.get("outcome")).upper() == OUTCOME:
            return num(row.get("shares")) or 0.0, num(row.get("avgCost"))
    return 0.0, None


def finish_filled(shares, price):
    cost = round(shares * price, 2) if price is not None else None
    bevo.state["filled"] = {"shares": shares, "price": price, "at": time.time()}
    bevo.done("filled", shares=shares, price=price, cost=cost)


def key_for(kind, n):
    return "outcome-bet:%s:%s:%d" % (bevo.SERVICE_ID, kind, n)


def step_deposit(nxt):
    key = bevo.state.get("deposit_key")
    if key:
        fate = settled(key)
        if fate in ("executed", "unknown"):
            if not bevo.state.get("deposit_told"):
                bevo.state["deposit_told"] = True
                bevo.notify("deposited", amount=bevo.state.get("deposit_amount"), quiet=True)
            bevo.status("depositing")
        elif fate == "approval":
            bevo.status("deposit_card")
        elif fate in ("again", "dropped"):
            if fate == "dropped":
                bevo.done("deposit_failed", why=bevo.failure(key) if hasattr(bevo, "failure") else None)
                return
            bevo.state.update(deposit_key=None, deposit_try=int(bevo.state.get("deposit_try") or 0) + 1)
            bevo.status("waiting_topup")
        else:
            bevo.status("depositing")
        return
    if bevo.state.get("deposit_sent"):
        bevo.status("depositing")
        return
    amount = num(nxt.get("acpSendUsdc")) or max(FIRST_DEPOSIT_MIN_USD, BUDGET + 1.5)
    amount = max(amount, FIRST_DEPOSIT_MIN_USD)
    attempt = int(bevo.state.get("deposit_try") or 0)
    pending = bevo.state.get("deposit_pending") or {
        "amount": ("%.2f" % amount).rstrip("0").rstrip("."),
        "key": key_for("deposit", attempt),
    }
    bevo.state["deposit_pending"] = pending
    args = ["--token-in", "usdc", "--amount-in", pending["amount"], "--token-out", "usdc", "--chain-out", "1337"]
    outcome, why = deposit(args, pending["key"])
    bevo.log("deposit %s USDC: %s %s" % (pending["amount"], outcome, why or ""))
    if outcome == "retry":
        bevo.status("depositing")
        return
    bevo.state["deposit_pending"] = None
    if outcome == "wait":
        bevo.state["deposit_try"] = attempt + 1
        bevo.status("waiting_topup")
        return
    if outcome == "refused":
        bevo.done("deposit_failed", why=why)
        return
    bevo.state.update(deposit_key=pending["key"], deposit_amount=pending["amount"], deposit_sent=True)
    step_deposit(nxt)


def step_bet():
    pending = bevo.state.get("bet_pending")
    if not pending:
        ok, _, data, code, message = script("markets.mjs", "--id", MARKET_ID)
        if ok is not True:
            bevo.fail("market %s: %s" % (MARKET_ID, message or code or "unreadable"))
            return
        sides = (data.get("market") or {}).get("sides") or []
        side = next((s for s in sides if str(s.get("outcome")).upper() == OUTCOME), None)
        ask = num((side or {}).get("bestAsk"))
        if ask is None or ask <= 0 or ask >= 1:
            bevo.status("no_ask")
            return
        cap = num(MAX_PRICE)
        if cap is not None and ask > cap:
            bevo.status("above_max", ask=ask)
            return
        size = int(math.floor(BUDGET / ask))
        if size * ask < ORDER_MIN_USD:
            bevo.done("too_small", ask=ask)
            return
        base, _ = held_shares()
        if base is None:
            bevo.status("unclear")
            return
        n = int(bevo.state.get("bet_try") or 0)
        pending = {"key": key_for("bet", n), "size": size, "price": ask, "base": base}
        bevo.state["bet_pending"] = pending
    ok, _, data, code, message = script(
        "place_bet.mjs",
        "--market", MARKET_ID,
        "--outcome", OUTCOME,
        "--side", "buy",
        "--size", str(pending["size"]),
        "--price", repr(pending["price"]),
        "--tif", "FAK",
        "--idempotency-key", pending["key"],
    )
    bevo.log("bet %s x %s: ok=%s order=%s code=%s" % (pending["size"], pending["price"], ok, data.get("orderStatus"), code))
    if ok is True and data.get("orderStatus") == "filled":
        finish_filled(num(data.get("filledShares")) or float(pending["size"]), num(data.get("price")) or pending["price"])
        return
    if ok is True or code == "KEY_REUSED" or ok is None or code in LOST:
        shares, _ = held_shares()
        bought = None if shares is None else shares - float(pending.get("base") or 0)
        if bought is not None and bought > 0:
            finish_filled(bought, pending["price"])
            return
        if bought is None or ok is None or code in LOST:
            unclear = int(bevo.state.get("unclear") or 0) + 1
            bevo.state["unclear"] = unclear
            bevo.status("unclear")
            if unclear >= UNCLEAR_LIMIT:
                bevo.fail("bet: no clear answer after %d tries (%s)" % (unclear, message or code or "unreadable"))
            return
    bevo.state.update(bet_pending=None, unclear=0, bet_try=int(bevo.state.get("bet_try") or 0) + 1)
    if code == "EXCHANGE_ERROR" or code == "KEY_REUSED" or ok is True:
        bevo.status("retrying")
        return
    bevo.fail("bet: %s" % (message or code or "refused"))


for tick in bevo.ticks():
    if bevo.state.get("filled"):
        continue
    if not SCRIPTS or not MARKET_ID or BUDGET < ORDER_MIN_USD:
        bevo.fail("settings: OUTCOME_SCRIPTS, MARKET_ID and BUDGET_USD >= 2 are required")
        continue
    if bevo.state.get("bet_pending"):
        step_bet()
        continue
    ok, status, data, code, message = script("status.mjs", "--need", ("%.2f" % BUDGET))
    if ok is not True:
        bevo.fail("status: %s" % (message or code or "unreadable"))
        continue
    if data.get("walletScope") == "main" and not bevo.state.get("told_main"):
        bevo.state["told_main"] = True
        bevo.notify("main_wallet")
    nxt = data.get("next") or {}
    step = nxt.get("status") or status
    if step == "needs_deposit":
        step_deposit(nxt)
        continue
    if step == "needs_agent":
        ok, _, _, code, message = script("setup_agent.mjs", "--idempotency-key", key_for("agent", int(time.time() // 3600)))
        if ok is not True:
            bevo.fail("trading key: %s" % (message or code or "failed"))
            continue
        bevo.status("preparing")
        continue
    if step == "needs_spot":
        ok, _, _, code, message = script(
            "ensure_spot.mjs", "--amount", ("%.2f" % BUDGET), "--idempotency-key", key_for("spot", int(time.time() // 60))
        )
        if ok is not True:
            bevo.fail("spot USDC: %s" % (message or code or "failed"))
            continue
        bevo.status("preparing")
        continue
    if step == "ready":
        step_bet()
        continue
    bevo.fail("status said %s" % step)
