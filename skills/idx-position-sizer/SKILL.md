---
name: idx-position-sizer
description: Kalkulator ukuran posisi BEI (1 lot = 100 lembar, fraksi harga resmi IDX) berbasis risiko modal dan V2 Volatility Cone.
---

# IDX Position Sizer

## Tujuan
Memastikan ukuran posisi tidak pernah melebihi batas risiko per trade (default 1% modal) maupun batas alokasi per emiten (maks 25%, atau 15% saat rezim `DEFENSIVE`).

## Cara Menjalankan
```bash
python -m idx_os gate BBCA --entry 9500 --capital 100000000 --risk 0.01
```

## Sumber Stop Loss
1. Jika `--sl` diberikan, dibulatkan ke bawah sesuai fraksi harga resmi BEI.
2. Jika `--sl` dikosongkan dan data OHLCV tersedia, menggunakan batas bawah 1-sigma 5 hari dari **V2 Volatility Cone** (`idx-alert-bot`).
3. Jika data tidak mencukupi, fallback `-5%` dari harga entry.
