Places one bet on an Outcome.xyz market (Hyperliquid HIP-4) from the duty's own wallet, then
finishes. It needs the `outcome-xyz` skill installed: it runs that skill's scripts from
`OUTCOME_SCRIPTS`.

```text
status → deposit once → trading key → spot USDC → buy at best ask (FAK) → filled → done
```

It checks once a minute. Each run takes one step:

- **Deposit once.** When the account has no USDC on Hyperliquid it sends one acp move from
  the duty wallet (the size the skill's `status.mjs` suggests, at least 5.5 USDC), keeps its
  key, and then only waits for the credit. It never deposits a second time.
- **Trading key and spot.** It runs `setup_agent.mjs` and `ensure_spot.mjs` when the skill's
  status asks for them; a duty with its own auto-execute wallet signs these with no card.
- **The bet.** It reads the side's best ask, buys `floor(BUDGET_USD / ask)` whole shares at
  that price with a fill-or-kill order, and finishes with one note and one push once it
  filled. Whether it filled is read from `data.orderStatus` / `data.filledShares`.

| Setting | Meaning |
| --- | --- |
| `OUTCOME_SCRIPTS` | full path of the skill's `scripts` folder |
| `MARKET_ID` | the market id from `markets.mjs` |
| `OUTCOME` | `YES` or `NO` |
| `BUDGET_USD` | USD to spend; at least 2 (the venue minimum) |
| `MAX_PRICE` | optional cap per share, 0.00001 to 0.99999 |

## What it will not do

- **Buy twice.** A bet that matched nothing bought nothing and is tried again next minute
  under a new key. A bet whose answer was lost is sent again under the same key, and
  shares already held before the bet are never counted as its fill.
- **Sell, cancel or close.** It only buys. Selling, settling and withdrawing stay with the
  skill in chat, or the duty's close sweep.
- **Rest an order.** With no seller, or a best ask above `MAX_PRICE`, it waits and checks
  again; it never leaves a limit order on the book.
- **Bet a second time.** One bet per duty. A repeating plan is another duty.
- **Spend under the $2 minimum.** If `BUDGET_USD` buys under $2 at the ask it finishes with
  a note and places nothing.
