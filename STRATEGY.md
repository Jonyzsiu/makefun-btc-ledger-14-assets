# STRATEGY.md — how the bot decides

## The game

The bot starts with 1.0 BTC of paper money and answers 864 candle lines
(288 fifteen-minute steps × ETH, SOL, RAY, each quoted in BTC). Every order
is 20–100% of total holdings, fills at the next candle's open, and pays a
0.3% fee. The score is `final BTC × (1 − worst drawdown)`, so a drawdown
costs exactly as much as the same fall in the final balance. The entry also
needs at least one filled trade of its own, or it ranks below every entry
that traded and takes no prize.

## What the development window taught us

The practice window (2026-12-01 → 2026-12-04) is not a steady grind: prices
chop sideways-to-down for ~54 hours, then rally +8–10% in the last 12 hours.
A naive one-candle momentum bot scores 0.62 on it (440 trades, 0.23 BTC of
fees). A buy-and-hold-everything bot would catch the rally but also sit
through every dip. The bot below was tuned on the practice window plus four
transformed copies of it (time-reversed, sign-flipped, and two return
rotations that move the rally to the middle and the start), and picked for
the best average across all five — not for the best practice score alone.

## Rules

Per asset, independently, on each candle line:

1. **Trend filter (entry).** Buy only when all three hold:
   - EMA(12) of the closes clears EMA(20) by 40 bps,
   - the latest close sits above EMA(12),
   - the 24-bar (6 h) return is at least +50 bps.
   A slow grind, a sideways chop, or a dead-cat bounce does not qualify.
2. **Tranched entries.** Each buy is 20% of total holdings; at most two
   tranches per asset, at most 40% of holdings in one asset, at most 80%
   invested in total. Buys stop after step 260 of 288.
3. **No take-profit.** Winners run to the end of the window. The forced
   closing sale marks them at the latest close anyway; selling early only
   banks fees and caps the upside.
4. **Exits, whole position at once.** Sell 100% when the fast EMA falls
   back below the slow EMA by 50 bps, when the close falls 6% under the
   peak seen while holding, or when the position falls 5% under its average
   cost. After a full exit the asset rests 12 steps before it may re-enter,
   so a bounce cannot suck it back in.
5. **Probe trade.** If step 180 arrives with no filled trade and nothing
   pending, buy 20% of the asset with the best 24-bar return, managed by
   the same exits. In a trendless window this is the only trade; in a
   trending window it never fires. It exists only to clear the one-trade
   prize bar; its worst case is a ~5% stop on a 20% tranche.

## Why no order is ever rejected

The bot keeps an exact integer mirror of the engine's books: the BTC
balance, each position's quantity, each asset's latest close, and every
order still waiting to fill. An order fills at the open of the asset's next
candle, so when that asset's next line arrives the bot settles the pending
order against that line's open with the engine's own arithmetic. Buys are
sent only when the spend plus a 1% safety margin fits the BTC balance less
the spend of buys still waiting to fill; sells are sent only while the
mirrored position is non-empty with no sell already waiting. Decisions on
the last step (287) never fill, so the bot holds there.

## Results (offline simulator replicating the kit's exact integer engine)

| window | score (BTC) | final (BTC) | worst drawdown | trades | rejected |
|---|---|---|---|---|---|
| practice (dev) | 1.0368 | 1.0569 | 1.90% | 4 | 0 |
| time-reversed | 0.9967 | 1.0000 | 0.33% | 1 | 0 |
| sign-flipped | 0.9824 | 0.9929 | 1.05% | 2 | 0 |
| returns rotated +96 | 1.0256 | 1.0455 | 1.90% | 4 | 0 |
| returns rotated −96 | 1.0220 | 1.0429 | 2.00% | 4 | 0 |

The bot never loses more than ~2% of score in a hostile window, because it
simply does not trade there — and the probe trade keeps it prize-eligible
even then.
