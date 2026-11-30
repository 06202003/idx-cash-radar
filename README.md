# IDX Trading & Fundamental OS (`idx-trading-os`)

Sistem operasi proses trading & investasi untuk **Bursa Efek Indonesia (BEI)** yang menyatukan fondasi **audit XBRL (`idx-cash-radar`)** dan **riset volatilitas/risiko (`idx-alert-bot`)** ke dalam alur kerja *Core + Satellite* yang disiplin.

> **Bukan layanan sinyal beli/jual.** Seluruh perhitungan bersifat deterministik; keputusan akhir tetap di tangan investor/trader.

## Arsitektur 4 Lapisan
1. **Market Regime & Exposure Coach (`idx_os/market_regime.py`):** Mengukur *market breadth* (`% > SMA20/50/200`), tren `JKSE`, dan *distribution days* (25 hari bursa) untuk menentukan rezim `RISK_ON` / `CAUTIOUS` / `DEFENSIVE` serta batas alokasi `Core + Satellite`.
2. **Position Sizer & Drawdown Circuit Breaker (`idx_os/risk_gate.py`):** Menghitung lot BEI (1 lot = 100 lembar, fraksi harga resmi) memakai stop-loss manual atau *V2 Volatility Cone*, serta memangkas risiko 50% (drawdown 5–10%) atau menghentikan entry Satellite (`HALT` pada drawdown >= 10%).
3. **Pre-Trade Discipline Gate (`idx_os/risk_gate.py`):** Memblokir atau memperingatkan rencana entry jika `FLAG_ACUTE_LIQUIDITY` aktif, status `SUSPENDED/DELISTED`, rezim `DEFENSIVE`, atau `R:R < 1.5x`.
4. **Trade Memory & Weekly Postmortem (`idx_os/trade_memory.py`):** Menyimpan jurnal entry beserta snapshot regime & kas XBRL saat masuk, menghitung `PnL` & `R-multiple` saat tutup, dan merangkum *Weekly Performance Digest*.

## Penggunaan Cepat
```bash
cd idx-trading-os
python -m pytest -q
python -m idx_os regime
python -m idx_os gate BBCA --entry 9500 --book CORE --thesis "Core banking kas kuat"
python -m idx_os digest --days 7
```
