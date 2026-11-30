---
name: idx-pre-trade-gate
description: Gerbang disiplin pra-trade yang memblokir entry Satellite saat rezim DEFENSIVE, drawdown >= 10%, atau emiten terkena FLAG_ACUTE_LIQUIDITY.
---

# IDX Pre-Trade Discipline Gate

## Tujuan
Mencegah *impulsive entry* dan paparan pada emiten bermasalah likuiditas sebelum order dikirim ke broker.

## Cara Menjalankan
```bash
python -m idx_os gate TOTL --entry 650 --sl 610 --tp 740 --book SATELLITE --thesis "Breakout volume" --log
```

## Kriteria `BLOCKED`
- Drawdown portofolio `>= 10%` (`HALT`) untuk buku `SATELLITE`.
- Market Regime `DEFENSIVE` untuk buku `SATELLITE`.
- Status emiten `SUSPENDED` atau `DELISTED`.
- `FLAG_ACUTE_LIQUIDITY == 1` di `idx_cash_radar.db`.
- Ukuran posisi hasil perhitungan `<= 0` lot.
