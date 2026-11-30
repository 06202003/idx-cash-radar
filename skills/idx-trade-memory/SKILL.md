---
name: idx-trade-memory
description: Jurnal trade SQLite dengan snapshot otomatis kondisi kas XBRL & Market Regime saat entry, serta evaluasi R-multiple dan Weekly Digest.
---

# IDX Trade Memory & Postmortem

## Tujuan
Membangun umpan balik objektif dari keputusan yang sudah diambil agar kesalahan berulang (seperti masuk saat rezim defensif atau mengabaikan flag kas) bisa diaudit.

## Cara Menjalankan
```bash
python -m idx_os trades --status OPEN
python -m idx_os close 1 --exit 9900 --reason TP --note "Sesuai rencana"
python -m idx_os digest --days 7
```
