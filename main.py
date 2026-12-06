"""BTC Ledger bot for make.fun's "BTC Ledger: Trade 14 Assets, Keep the Most BTC"
bounty (harness btc-ledger/v1).

Paper bankroll is 1 BTC; the bot trades ETH, SOL and RAY against BTC
on 15-minute candles. Each input line is one closed candle, quoted in BTC:

    {"asset":"ETH","t":<close ms>,"open":"...","high":"...","low":"...","close":"...","volume":"0"}

Prices are decimal integer strings in pBTC (10^-12 BTC) per whole unit. Each
line is answered with exactly one decision before the next line is read:

    {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}

N is a whole percent of total holdings, 20 to 100. An order fills at the
open of the asset's next candle and pays a 0.3% fee. The score is the final
BTC times (1 - worst drawdown), so a drawdown costs exactly as much as the
same fall in the final balance: this bot is built to not lose first, and to
win second. Only the standard library is used. No network, no randomness, no
clock, no environment, no files: every bit of state comes from the candle
lines themselves, so two runs on the same candles decide identically.

Strategy (see STRATEGY.md for the full write-up)
-----------------------------------------------
Per asset, independently:

* Trend filter. EMA(12) of the closes must clear EMA(20) by 40 bps, the
  latest close must sit above EMA(12), and the 24-bar (6 h) return must be
  at least +50 bps. A slow grind or a dead-cat bounce does not qualify; only
  a confirmed uptrend does. No signal, no trade.
* Tranched entries. Each buy is 20% of total holdings; at most two tranches
  per asset, at most 80% of holdings invested in total, at most 40% in one
  asset. Entries stop after step 260 of 288, so nothing fresh is left
  holding into the forced close at the end.
* No take-profit. Winners run to the end of the window; the forced closing
  sale marks them at the latest close anyway. Selling early only banks fees.
* Exits, whole position at once: the fast EMA falls back below the slow EMA
  by 50 bps, the close falls 6% under the peak seen while holding, or the
  position falls 5% under its average cost. After a full exit the asset
  rests 12 steps before it may re-enter, so a bounce cannot suck it back in.
* Probe trade. The prize bar needs at least one filled trade of its own.
  If step 180 arrives with nothing filled and nothing pending, the bot buys
  20% of the asset with the best 24-bar return, managed by the same exits.
  In a trendless window this is the only trade; in a trending window it
  never fires.

Mirror ledger (why no order is ever rejected)
---------------------------------------------
The bot keeps its own exact integer copy of the engine's books: the BTC
balance, each position's quantity, each asset's latest close, and every
order still waiting to fill. This mirror is what keeps every order valid —
no order is ever sent that the engine would reject. An order decided on a line fills at the open of
that asset's next candle, so when the next line for the asset arrives the
bot settles the pending order against that line's open, using the engine's
own arithmetic (spend falls by the full spend, quantity is the fee-adjusted
spend divided by the open, sells credit the fee-adjusted value at the open).
A pending order whose asset has no candle at the next step is dropped as
rejected, exactly as the engine drops it. Buys are only sent when the spend
plus a 1% safety margin fits the BTC balance less the spend of buys still
waiting to fill, and sells are only sent while the mirrored position is
non-empty with no sell already waiting. Decisions on the last step (287)
never fill, so the bot holds there.

All prices are compared and all money is counted as Python integers; the
EMAs are plain floats updated in line order, which is deterministic.
"""

import json
import sys

STEP_MS = 15 * 60_000
PBTC = 10 ** 12
LAST_STEP = 287  # decisions on the last step never fill: hold there

# Tunable strategy parameters (see the module docstring for what each does).
PARAMS = {
    "fast_len": 12,       # fast EMA length, in 15-minute bars
    "slow_len": 20,       # slow EMA length, in bars
    "sep_bps": 40,        # fast EMA must clear the slow EMA by this much to buy
    "ret24_bps": 50,      # 24-bar (6 h) return must be at least this much to buy
    "flip_bps": 50,       # exit once the fast EMA falls this far under the slow EMA
    "trail_bps": 600,     # trailing stop, bps below the peak close while holding
    "hard_stop_bps": 500,  # hard stop, bps below the position's average cost
    "max_tranches": 2,    # most buy tranches per asset
    "gap": 1,             # minimum steps between two buys of one asset
    "buy_cutoff": 260,    # stop opening new buys after this step
    "pos_cap_bps": 4000,  # cap on one asset's position value, in bps of holdings
    "total_cap_bps": 8000,  # cap on all positions' value, in bps of holdings
    "cooldown": 12,       # steps an asset rests after a full exit before re-entry
    "probe_step": 180,    # step from which the probe trade may fire
}

HOLD = {"action": "hold"}


def after_fee(x):
    return (x * 9970) // 10000


def value(qty, price):
    return (qty * price) // PBTC


class Asset:
    """One asset's view: its closes, EMAs, lots, and its pending order."""

    __slots__ = ("closes", "ema_f", "ema_s", "lots", "cost", "peak",
                 "last_buy_step", "last_exit_step", "pending")

    def __init__(self):
        self.closes = []
        self.ema_f = None
        self.ema_s = None
        self.lots = []          # [qty, fill price] in fill order
        self.cost = 0           # pBTC cost basis of the lots still held
        self.peak = 0           # highest close seen while holding
        self.last_buy_step = -10 ** 9
        self.last_exit_step = -10 ** 9
        # pending: None or (side, amount, t); a buy's amount is its spend in
        # pBTC, a sell's amount is its quantity.
        self.pending = None

    def qty(self):
        return sum(q for q, _ in self.lots)

    def avg_cost(self):
        q = self.qty()
        return (self.cost * PBTC) // q if q > 0 else 0


class Bot:
    def __init__(self, params):
        self.p = params
        self.btc = 10 ** 12
        self.assets = {a: Asset() for a in ("ETH", "SOL", "RAY")}
        self.latest = {}
        self.t0 = None
        self.step = 0
        self.fills = 0          # filled buys so far
        self.probe_done = False

    # -- mirror ledger ---------------------------------------------------
    def equity(self):
        e = self.btc
        for a, v in self.assets.items():
            q = v.qty()
            if q > 0:
                e += value(q, self.latest[a])
        return e

    def pending_buy_spend(self):
        return sum(v.pending[1] for v in self.assets.values()
                   if v.pending is not None and v.pending[0] == "buy")

    def invested(self):
        total = 0
        for a, v in self.assets.items():
            q = v.qty()
            if q > 0:
                total += value(q, self.latest[a])
        return total

    def _settle(self, v, t, open_):
        """Settle v.pending against this line: it filled at this line's open
        when this is the very next step after the decision, and was rejected
        (no candle at the next step) when this line is later."""
        side, amount, decided_t = v.pending
        if t == decided_t + STEP_MS:
            if side == "buy":
                qty = (after_fee(amount) * PBTC) // open_
                if qty > 0:
                    self.btc -= amount
                    v.lots.append([qty, open_])
                    v.cost += (qty * open_) // PBTC
                    self.fills += 1
            else:
                gross = value(amount, open_)
                self.btc += after_fee(gross)
                left = amount
                while left > 0 and v.lots:
                    lot = v.lots[0]
                    take = lot[0] if lot[0] < left else left
                    v.cost -= (take * lot[1]) // PBTC
                    lot[0] -= take
                    left -= take
                    if lot[0] == 0:
                        v.lots.pop(0)
        v.pending = None

    # -- decision ---------------------------------------------------------
    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset, t, open_, close = c.get("asset"), c.get("t"), c.get("open"), c.get("close")
        if asset not in self.assets or type(t) is not int:
            return HOLD
        if not (isinstance(open_, str) and open_.isascii() and open_.isdigit()
                and isinstance(close, str) and close.isascii() and close.isdigit()):
            return HOLD
        if len(open_) > 20 or len(close) > 20:
            return HOLD
        if self.t0 is None:
            self.t0 = t
        self.step = (t - self.t0) // STEP_MS
        v = self.assets[asset]
        o, k = int(open_), int(close)
        if v.pending is not None:
            self._settle(v, t, o)
        self.latest[asset] = k
        p = self.p
        v.closes.append(k)
        if v.ema_f is None:
            v.ema_f = float(k)
            v.ema_s = float(k)
        else:
            af = 2.0 / (p["fast_len"] + 1)
            aslow = 2.0 / (p["slow_len"] + 1)
            v.ema_f += af * (k - v.ema_f)
            v.ema_s += aslow * (k - v.ema_s)
        if self.step >= LAST_STEP:
            return HOLD
        if v.pending is not None:
            return HOLD
        q = v.qty()
        if q > 0 and k > v.peak:
            v.peak = k
        if len(v.closes) < p["slow_len"]:
            return HOLD
        equity = self.equity()
        # Exits, whole position at once.
        if q > 0:
            avg = v.avg_cost()
            gain_bps = (k - avg) * 10000 // avg if avg > 0 else 0
            exit_all = False
            if v.ema_f * 10000 < v.ema_s * (10000 - p["flip_bps"]):
                exit_all = True
            elif v.peak and k * 10000 < v.peak * (10000 - p["trail_bps"]):
                exit_all = True
            elif gain_bps <= -p["hard_stop_bps"]:
                exit_all = True
            if exit_all:
                v.pending = ("sell", q, t)
                v.peak = 0
                v.last_exit_step = self.step
                return {"action": "sell", "pct": 100}
            if self._entry_ok(v, k, equity):
                return self._buy(v, t, equity)
            return HOLD
        # No position: a trend entry, or the probe trade once the window has
        # run most of its course with nothing filled.
        if self._entry_ok(v, k, equity):
            return self._buy(v, t, equity)
        if (p["probe_step"] <= self.step <= p["buy_cutoff"] and self.fills == 0
                and not self.probe_done and self.pending_buy_spend() == 0
                and self._probe_pick() == asset):
            self.probe_done = True
            return self._buy(v, t, equity)
        return HOLD

    def _entry_ok(self, v, k, equity):
        p = self.p
        if self.step > p["buy_cutoff"]:
            return False
        if self.step - v.last_buy_step < p["gap"]:
            return False
        if self.step - v.last_exit_step < p["cooldown"]:
            return False
        if len([lot for lot in v.lots if lot[0] > 0]) >= p["max_tranches"]:
            return False
        if v.qty() > 0 and value(v.qty(), k) * 10000 >= p["pos_cap_bps"] * equity:
            return False
        if self.invested() * 10000 >= p["total_cap_bps"] * equity:
            return False
        # A confirmed uptrend only: fast EMA clears slow by the margin, the
        # close sits above the fast EMA, and the 6-hour return is positive.
        if not (v.ema_f > v.ema_s * (10000 + p["sep_bps"]) / 10000.0
                and k > v.ema_f):
            return False
        if len(v.closes) <= 24:
            return False
        base = v.closes[-25]
        return (k - base) * 10000 // base >= p["ret24_bps"]

    def _probe_pick(self):
        """The asset with the best 24-bar return among the tradable ones."""
        best = None
        best_ret = None
        for a, v in self.assets.items():
            if len(v.closes) <= 24 or v.pending is not None:
                continue
            base = v.closes[-25]
            ret = (v.closes[-1] - base) * 10000 // base
            if best_ret is None or ret > best_ret:
                best, best_ret = a, ret
        return best

    def _buy(self, v, t, equity):
        spend = (equity * 20) // 100
        # A 1% safety margin: the engine's holdings can differ from the
        # mirror's by a hair (a fill that settled in the engine but not yet
        # in the mirror), so never buy right at the edge of the balance.
        if spend * 101 // 100 > self.btc - self.pending_buy_spend():
            return HOLD
        v.pending = ("buy", spend, t)
        v.last_buy_step = self.step
        return {"action": "buy", "pct": 20}


def main():
    """Answer every line on stdin with one decision line on stdout, flushed
    at once, until end of input."""
    bot = Bot(PARAMS)
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(bot.decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
