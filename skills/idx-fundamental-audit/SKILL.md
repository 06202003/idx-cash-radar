---
name: idx-fundamental-audit
description: Audit fakta keuangan XBRL BEI (PSAK 72, Sloan Accrual Ratio, Cash Coverage) dari idx-cash-radar sebagai filter dasar Core + Satellite.
---

# IDX Fundamental Audit (`idx-cash-radar`)

## Tujuan
Memverifikasi kesehatan kas riil emiten berdasarkan laporan XBRL resmi BEI sebelum memasukkan saham ke daftar `CORE` atau `SATELLITE`.

## Aturan Non-Negotiable
- Angka diambil deterministik dari `idx_cash_radar.db` (`computed_metrics` & `canonical_facts`).
- Berita positif **tidak pernah** membatalkan `FLAG_ACUTE_LIQUIDITY` atau `FLAG_ACCRUAL_DIVERGENCE`.
- Tanpa klaim prediktif maupun rekomendasi beli/jual.
