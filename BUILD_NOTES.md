# Build notes

- Clean Pump.fun 6H Paper Trading Benchmark (Dec 24) (`u-luna-dev-clean-pump-fun-6h-paper-trading-02211280`), deadline 2026-12-26 07:25 Beijing.
- Momentum on rising real quote reserves with capped stakes; stop-loss/take-profit/trailing/time exits. Vendor SDK copied verbatim from kit.
- Status: NOT submitted; awaiting owner confirmation.
- Checks: py_compile OK; import/on_batch OK; kit SDK unittest OK (pump 12 / bars 16). grade-local blocked locally: no python3.13/docker on this machine.
