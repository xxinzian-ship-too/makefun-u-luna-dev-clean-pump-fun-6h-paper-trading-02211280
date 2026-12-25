"""Clean pump-curve paper trader.

Idea in one line: only step into curves whose real quote reserves have been
steadily building, size each step modestly, and leave on a fixed ladder of
stop / target / trailing / time exits.  Paper money only; the vendor shim
handles the harness protocol.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot

LAMPORTS = makefun_bot.LAMPORTS_PER_SOL
MIN_DEPTH = 5 * LAMPORTS
LOOKBACK = 8
MIN_RISE = 0.18
MAX_RISE = 2.50          # parabolic already: too late, skip it
CASH_SHARE = 0.08
HARD_CAP = LAMPORTS // 3
LOSS_LIMIT = -0.22
GAIN_TARGET = 0.75
TRAIL_START = 0.30
TRAIL_GIVEBACK = 0.25
HOLD_LIMIT = 400
ENTRY_BPS = 600
EXIT_BPS = 800


class CurveWatcher:
    """Keeps a short reserve history plus per-position peak/age bookkeeping."""

    def __init__(self):
        self.history = {}
        self.opened_at = {}
        self.peak_value = {}

    def observe(self, state):
        for mint, curve in state.curves.items():
            trail = self.history.setdefault(mint, [])
            if not trail or trail[-1] != curve.real_quote_reserves:
                trail.append(curve.real_quote_reserves)
                del trail[: -LOOKBACK - 1]
        for mint in list(self.opened_at):
            if mint not in state.positions:
                del self.opened_at[mint]
                self.peak_value.pop(mint, None)
        for mint in state.positions:
            self.opened_at.setdefault(mint, state.seq)
            worth = self.worth(state, mint)
            if worth is not None:
                self.peak_value[mint] = max(worth, self.peak_value.get(mint, worth))

    @staticmethod
    def worth(state, mint):
        pos = state.positions.get(mint)
        curve = state.curves.get(mint)
        if pos is None or curve is None or curve.virtual_token_reserves <= 0:
            return None
        return pos.token_amount * curve.virtual_quote_reserves // curve.virtual_token_reserves

    def rise(self, mint):
        trail = self.history.get(mint, [])
        if len(trail) < 4 or trail[0] <= 0:
            return None
        return trail[-1] / trail[0] - 1.0

    def should_exit(self, state, mint):
        pos = state.positions[mint]
        curve = state.curves.get(mint)
        if curve is not None and curve.complete:
            return True
        if state.seq - self.opened_at.get(mint, state.seq) >= HOLD_LIMIT:
            return True
        worth = self.worth(state, mint)
        if worth is None or pos.cost_lamports <= 0:
            return False
        change = worth / pos.cost_lamports - 1.0
        if change <= LOSS_LIMIT or change >= GAIN_TARGET:
            return True
        peak = self.peak_value.get(mint, worth)
        peak_change = peak / pos.cost_lamports - 1.0
        return peak_change >= TRAIL_START and worth <= peak * (1.0 - TRAIL_GIVEBACK)


def ranked_entries(state, watcher):
    taken = set(state.positions)
    taken.update(p.order["mint"] for p in state.pending.values())
    scored = []
    for mint, curve in state.curves.items():
        if mint in taken or curve.complete or curve.real_quote_reserves < MIN_DEPTH:
            continue
        rise = watcher.rise(mint)
        if rise is None or not (MIN_RISE <= rise <= MAX_RISE):
            continue
        depth_bonus = min(curve.real_quote_reserves / (80 * LAMPORTS), 0.20)
        scored.append((rise + depth_bonus, mint))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [mint for _, mint in scored]


def build_on_batch():
    watcher = CurveWatcher()

    def on_batch(state, batch):
        watcher.observe(state)
        cap = state.hello["caps"]["max_orders_per_batch"]
        orders = []
        for mint in sorted(state.positions):
            if len(orders) >= cap:
                break
            if watcher.should_exit(state, mint):
                orders.append({
                    "side": "sell",
                    "mint": mint,
                    "token_amount": state.positions[mint].token_amount,
                    "max_slippage_bps": EXIT_BPS,
                })

        slots = state.hello["caps"]["max_open_positions"] - state.committed_position_count()
        fee = state.tx_fee_lamports()
        spendable = state.free_cash_lamports()
        for mint in ranked_entries(state, watcher):
            if slots <= 0 or len(orders) >= cap:
                break
            amount = min(int(spendable * CASH_SHARE), HARD_CAP, state.max_buy_lamports(mint))
            if amount <= fee * 25 or amount + fee > spendable:
                continue
            orders.append({
                "side": "buy",
                "mint": mint,
                "quote_lamports": amount,
                "max_slippage_bps": ENTRY_BPS,
            })
            spendable -= amount + fee
            slots -= 1
        return orders

    return on_batch


if __name__ == "__main__":
    makefun_bot.run(build_on_batch())
