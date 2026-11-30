# Workflow: Weekly Postmortem Loop

1. Tutup seluruh trade yang sudah selesai dieksekusi:
   ```bash
   python -m idx_os close <TRADE_ID> --exit <PRICE> --reason <TP|SL|TIME|THESIS_BROKEN> --note "<PELAJARAN>"
   ```
2. Hasilkan ringkasan performa 7 hari terakhir:
   ```bash
   python -m idx_os digest --days 7
   ```
3. Periksa performa per `regime_at_entry` dan per `book` (`CORE` vs `SATELLITE`) untuk mengidentifikasi pola kesalahan berulang.
