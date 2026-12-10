#!/usr/bin/env node
// Read-only. One wallet's Outcome (Hyperliquid HIP-4) bets as portfolio/v1.
//
//   node portfolio.mjs --address 0x...              full envelope, bets only
//   node portfolio.mjs positions --address 0x...    bets held
//   node portfolio.mjs orders --address 0x...       open outcome orders (chat only)
//   node portfolio.mjs balances --address 0x...     Hyperliquid spot USDC (chat only)
//   The Butler also passes --walletid <walletId>; --wallet 0x... (deprecated) still reads that address.

import { runScript, okEnvelope, errorEnvelope, parseArgs, SkillError } from "./lib/common.mjs";
import { assertWallet, readAddress, getBalances, getOpenOrders, getPositions, mapVenueError, readPortfolio, knownAccountFor } from "./lib/portfolio.mjs";

const SUBCOMMANDS = new Set(["positions", "orders", "balances"]);

const BAD_ARGS_HINT = "Pass --address <0x wallet address>, optionally after positions, orders or balances.";

await runScript(async () => {
  try {
    return await main();
  } catch (err) {
    if (err instanceof SkillError && err.code === "BAD_ARGS" && !err.hint) err.hint = BAD_ARGS_HINT;
    throw err;
  }
});

async function main() {
  const argv = process.argv.slice(2);
  const sub = argv[0] && !argv[0].startsWith("-") ? argv.shift() : null;
  if (sub && !SUBCOMMANDS.has(sub)) throw new SkillError("BAD_ARGS", `unknown subcommand ${sub}`);
  const args = parseArgs(argv, { walletid: { type: "string" }, wallet: { type: "string" }, address: { type: "string" } });
  const wallet = assertWallet(readAddress(args));
  try {
    if (sub === "positions") return okEnvelope("done", { wallet, asOf: new Date().toISOString(), positions: await getPositions(wallet) });
    if (sub === "orders") {
      return okEnvelope("done", { wallet, asOf: new Date().toISOString(), note: "Outcome open orders only", orders: await getOpenOrders(wallet) });
    }
    if (sub === "balances") {
      return okEnvelope("done", { wallet, asOf: new Date().toISOString(), note: "Hyperliquid spot USDC, not part of the Outcome portfolio value", balances: await getBalances(wallet) });
    }
    const { status, data, notices, awakeUntil, closeOut } = await readPortfolio(wallet);
    const envelope = okEnvelope(status, data);
    if (status === "done") {
      Object.assign(envelope, { notices, awakeUntil });
      if (closeOut) envelope.closeOut = closeOut;
    }
    return envelope;
  } catch (err) {
    const e = mapVenueError(err);
    if (e.code === "BAD_ARGS") throw e;
    const envelope = errorEnvelope(e.code, e.message, { hint: e.hint });
    if (!sub && (await knownAccountFor(wallet))) envelope.knownAccount = true;
    return envelope;
  }
}
process.exitCode = 0;
