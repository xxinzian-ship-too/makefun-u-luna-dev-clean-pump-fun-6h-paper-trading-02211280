#!/usr/bin/env python3
"""Clean Pump.fun 6H Paper Trading Benchmark (Dec 24) — paper-only entry.

Momentum paper bot: buy curves whose real quote reserves keep rising
with real liquidity behind them, small capped stakes, and exit on
stop-loss, take-profit, trailing stop, or a time stop. Fresh mints
keep being scanned so plenty of coins get a round trip. Paper only.
"""
import os
import sys

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"),
)
import makefun_bot

LAMPORTS = makefun_bot.LAMPORTS_PER_SOL
STAKE_LAMPORTS = LAMPORTS // 30
MIN_REAL_RESERVES = 3 * LAMPORTS
STOP_RATIO = 0.75
TAKE_RATIO = 1.9
TRAIL_RATIO = 0.80
TIME_STOP_SLOTS = 7000
SLIPPAGE_BPS = 6000  # wide, paper fills on fast curves

sightings = {}
peaks = {}
entry_prices = {}
entered_at = {}
traded_mints = set()


def curve_price(curve):
    if not curve.virtual_token_reserves:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def exit_orders(state, caps, now):
    orders = []
    for mint, holding in sorted(state.positions.items()):
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        if holding.cost_lamports <= 0:
            continue
        price = curve_price(curve)
        peaks[mint] = max(peaks.get(mint, price), price)
        entry = entry_prices.get(mint, price)
        ratio = price / entry if entry else 1.0
        age = now - entered_at.get(mint, now)
        trailing = peaks[mint] > entry * 1.25 and price <= peaks[mint] * TRAIL_RATIO
        if ratio <= STOP_RATIO or ratio >= TAKE_RATIO or trailing or age > TIME_STOP_SLOTS:
            if len(orders) < caps["max_orders_per_batch"]:
                orders.append(
                    {
                        "side": "sell",
                        "mint": mint,
                        "token_amount": holding.token_amount,
                        "max_slippage_bps": SLIPPAGE_BPS,
                    }
                )
    return orders


def entry_candidates(state, now):
    candidates = []
    for mint, curve in state.curves.items():
        if curve.complete or mint in state.positions:
            continue
        if curve.real_quote_reserves < MIN_REAL_RESERVES:
            continue
        price = curve_price(curve)
        previous = sightings.get(mint)
        if previous is None:
            sightings[mint] = (now, curve.real_quote_reserves, price)
            continue
        seen_slot, seen_reserves, seen_price = previous
        if now - seen_slot >= 40:
            growth = curve.real_quote_reserves / max(seen_reserves, 1)
            if growth >= 1.22 and price > seen_price:
                candidates.append((-growth, mint))
            sightings[mint] = (now, curve.real_quote_reserves, price)
    candidates.sort()
    return candidates


def on_batch(state, batch):
    caps = state.hello["caps"]
    tx_fee = state.tx_fee_lamports()
    free_cash = state.free_cash_lamports()
    slots = caps["max_open_positions"] - state.committed_position_count()
    now = state.slot
    orders = exit_orders(state, caps, now)
    for _neg_growth, mint in entry_candidates(state, now):
        if slots <= 0 or len(orders) >= caps["max_orders_per_batch"]:
            break
        amount = min(state.max_buy_lamports(mint), STAKE_LAMPORTS)
        if amount < LAMPORTS // 200 or free_cash < amount + tx_fee:
            continue
        orders.append(
            {
                "side": "buy",
                "mint": mint,
                "quote_lamports": amount,
                "max_slippage_bps": SLIPPAGE_BPS,
            }
        )
        free_cash -= amount + tx_fee
        slots -= 1
        traded_mints.add(mint)
        price = curve_price(state.curves[mint])
        peaks[mint] = price
        entry_prices[mint] = price
        entered_at[mint] = now
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
