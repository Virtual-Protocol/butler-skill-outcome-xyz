# Running this skill in a duty

A duty trades from its own wallet, signs hands-free (`autoExecute: true`) and runs the same
scripts as chat. Read this before filing one.

## Funding the duty wallet

**Always send `"autoExecute": true` on the `duty_create` itself**, on both paths below. Without it
the duty wallet's first Hyperliquid signature (the trading key's `ApproveAgent`) waits on a second
owner card, and it can never be turned on later without one. Tell the owner, when you propose the
duty, that it signs its own Hyperliquid steps from its own wallet; their yes to the duty is the
say-so.

**Default (acp available):** file the duty with its own new wallet (`"wallet": "new"`), its
built-in funding card (`fundUsdc`, USDC on Base) and `"autoExecute": true`. That is one owner card. A duty wallet is
new to Hyperliquid, so its first acp deposit loses about 1.2 USDC (bridge plus a likely
first-send fee): size the card at least the bets + 1.5, never under 5.5. The duty's deposit step (SKILL.md step 2, `acp trade … --chain-out 1337`) runs
in the duty's session, so it pulls the duty wallet's USDC from whatever chain holds it (Base
here) into the duty wallet's own Hyperliquid account. No Arbitrum funding is needed.

**Without acp (`command -v acp` is empty):** the fallback `deposit.mjs` only moves native USDC
on Arbitrum One (chain 42161), and the built-in card funds Base. So:

1. Create the wallet: `bevo-wallet create --chain ethereum --label <duty name>` (no card).
2. Fund it on Arbitrum: `bevo-wallet fund --wallet <label> --amount <usd> --token usdc
   --chain-id 42161` with at least 5 USDC plus the bets plus 0.5 USDC for the deposit's gas.
   One owner card.
3. Wait until `bevo-wallet list --fresh` shows the USDC on Arbitrum. A lost answer is checked
   with `bevo-read request <key>`, never by funding again.
4. File the duty bound to it: `"wallet": "<label>"`, `"autoExecute": true`, no `fundUsdc`. A
   wallet holding money files a **bind card**; the duty is held until the owner approves it.

Tell the owner which cards they will see before the first one.

## Calling commands from a duty

Every figure the scripts print in `--json` (sizes, prices, fees, `filledShares`, balances) is a
JSON number or `null`, never text. A duty still `float()`s a figure before comparing it, and its
closing note counts fills from `account.mjs` (or a ledger saved in `bevo.state` before each
order), never from a run's own locals, which a crash loses.

A duty calls every command by its bare name (`["acp", "trade", ...]`, `bevo-wallet`, `node`),
never by an absolute path: the duty's own launchers on its PATH carry its session and wallet,
so an absolute path would run without them (the wrong wallet, or no session at all). The script
after `node` keeps its full path (`<skills dir>/outcome-xyz/scripts/place_bet.mjs`).

A duty runs these scripts and `acp` the way the duty-code skill shows and reads the answer from
the result it gives back; it never parses either output by hand. `acp ... --json` puts `code` at
the top and `error` is a sentence, while these scripts nest `error: {code, message, hint}`.

## Reading a bet's result

Every output field of every script is in `references/commands.md`. Use those names exactly;
never guess one (`filledSize`, `filled`, `avgPrice` do not exist).

```python
bet = bevo.run(["node", f"{SCRIPTS}/place_bet.mjs", "--market", market, "--outcome", "YES",
                "--side", "buy", "--size", str(size), "--price", str(price), "--tif", "FAK",
                "--idempotency-key", key])
if bet.ok is True:
    order = bet.get("orderStatus")      # "filled" or "resting"
    shares = bet.num("filledShares")    # shares bought; None unless filled
```

- `bet.status` is `done` for every order that was placed, filled or not: never test it for
  `filled`. Whether it filled is `orderStatus`.
- A `--tif FAK` order that matched nothing is not placed: `bet.ok` is False with code
  `EXCHANGE_ERROR`. Nothing was bought; the next try is a new order under a new key.
- `bet.ok is None` (timeout, no JSON): it may have filled. Read `account.mjs` for the order or a
  fill before anything else; never place it again under a new key.

**Once it filled, the duty is done.** In the same run, save it in `bevo.state` (shares, price)
and call `bevo.done(...)`. Every later tick reads `bevo.state` first and never goes back to
`status.mjs`: after a buy the cash is below `--need`, so status answers `needs_deposit` again,
and a duty that waits for that deposit waits forever.

## Which wallet a run uses

Every script prints `walletScope`. Before the first money step of a duty, read it: `duty` is
the duty's own wallet; `main` means the duty is trading the owner's main wallet. In that case
say so in the duty's first note so the owner sees which wallet it uses. Do not refuse: the
container decides the wallet, the skill only reports it.

## Waiting for a deposit

Deposit once. Save the idempotency key in the duty's state before sending, then only read the
venue status (`status.mjs --need <next step's amount>`) until it no longer says `needs_deposit`,
and continue. Never deposit again: bridge and first-send fees mean the full amount sent never
arrives. If unsure whether the deposit landed, wait and read; never resend with a new key or a
new amount.

## Picking the market

Pick the market in chat, before filing: `markets.mjs --query ...`, then `markets.mjs --id <id>`
for its book, and confirm it with the owner. The duty gets that one market id as a param and reads
only it (`markets.mjs --id <id>`). A duty never scans a list of markets at run time: each read is a
Hyperliquid request, and a 15-market scan per tick hits the 429 rate limit. Scan in the duty only
when the owner asked it to choose by a rule over time ("the first BTC market under 0.4").

## Each tick

`status.mjs`, then `place_bet.mjs` or `cancel.mjs` as the owner instructed, each with the
tick's slot key as `--idempotency-key` (a re-fire is then `KEY_REUSED` / `alreadyDone`, never a
second order). A missing or lapsed trading key is repaired by the trading script itself.

## Errand order

deposit → key → spot → orders → withdraw → retire.

## Close sweep (in the duty's own session, BEFORE it is deleted)

1. `cancel.mjs --all`.
2. Sell open positions at the best bid with `--tif FAK` (no bid: leave them to settle).
3. `ensure_perps.mjs --amount <what will be withdrawn>`.
4. `withdraw.mjs --all` (or acp's move out of Hyperliquid, see `deposit.md`), then `status.mjs`
   until the USDC shows.
5. `revoke_agent.mjs`.

Deleting the duty then returns the wallet's balance to the owner's main wallet.
