# Workflow: Market Regime Daily (15 Menit Sebelum Market Buka)

1. Jalankan analisis rezim pasar BEI:
   ```bash
   python -m idx_os regime
   ```
2. Catat batas maksimal eksposur (`Core %` vs `Satellite %` vs `Cash Floor %`).
3. Jika rezim `DEFENSIVE`, **dilarang membuka posisi `SATELLITE` baru**; fokus pada evaluasi posisi terbuka dan perlindungan kas.
