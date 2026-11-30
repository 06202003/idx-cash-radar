---
name: idx-market-regime
description: Analisis kesehatan pasar BEI (breadth % > SMA20/50/200, tren JKSE, distribution days 25 hari) dan batas eksposur Core + Satellite.
---

# IDX Market Regime & Exposure Coach

## Tujuan
Menentukan apakah pasar saham Indonesia sedang kondusif (`RISK_ON`), campuran (`CAUTIOUS`), atau berisiko tinggi (`DEFENSIVE`) sebelum membuka posisi baru.

## Cara Menjalankan
```bash
python -m idx_os regime
python -m idx_os regime --json
```

## Aturan Deterministik
- **RISK_ON (Max Equity 80%: Core 50% / Satellite 30%):** `pct_above_sma50 >= 60%`, `JKSE > SMA50`, dan `distribution_days_25d <= 3`.
- **DEFENSIVE (Max Equity 30%: Core 25% / Satellite 5%):** `pct_above_sma50 < 40%` atau (`JKSE < SMA50` dan `distribution_days_25d >= 5`).
- **CAUTIOUS (Max Equity 55%: Core 40% / Satellite 15%):** Kondisi di antara keduanya.
