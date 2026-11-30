# Workflow: Pre-Trade Discipline Check

1. Tentukan buku (`CORE` atau `SATELLITE`), harga rencana entry, dan thesis tertulis.
2. Jalankan Pre-Trade Gate (menggabungkan Market Regime + XBRL Cash Health + Drawdown Circuit Breaker + Position Sizer):
   ```bash
   python -m idx_os gate <TICKER> --entry <PRICE> --book <CORE|SATELLITE> --capital <EQUITY_IDR> --peak <PEAK_IDR> --thesis "<ALASAN>"
   ```
3. Jika status `BLOCKED`, **batalkan rencana entry**.
4. Jika `APPROVED` (atau `WARN` dengan alasan yang diterima), tambahkan `--log` untuk menyimpan snapshot ke `trade_memory.db`.
