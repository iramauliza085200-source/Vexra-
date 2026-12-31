# Tinjauan Keamanan Statis

Tanggal: 20 Desember 2026. Alat: Bandit 1.9.4, tanpa berkas `test_*`.
Hasil: temuan tingkat sedang dan tinggi 26 menjadi 0. Temuan tingkat rendah: 334 menjadi 333 dari 360 awal, belum ditinjau.

## Diperbaiki
| Temuan | Lokasi | Tindakan |
|---|---|---|
| B324, SHA-1 | `vexra_v31_base.py` | Ditandai sebagai pemakaian nonkeamanan |
| B314, pemrosesan XML (2 lokasi) | `vexra_v31_enterprise.py` (`parse_un`), `vexra_v31_rujukan.py` (`camt053`) | Diganti `defusedxml` dengan `forbid_dtd=True`. Pemeriksaan teks lama (`b"<!DOCTYPE"`) bisa dilewati dengan dokumen UTF-16; kini ditolak (diuji). Dependensi baru: `defusedxml` di `requirements.txt` |
| B310, `urlopen` (11 lokasi) | titan, vexra_v31, connectors, core, enterprise, kanal, komando, llm, sambung, uji_institusi | Semua lewat satu pintu `vexra_v31_url.buka`: hanya http/https, alamat non-publik (SSRF) ditolak, pengalihan diperiksa ulang, tanpa penangan file/ftp/data. Webhook kanal memakai `hanya_https=True`. Tes: `test_url.py` |
| B608, penyusunan SQL (12 lokasi) | migrasi_uang, base, core, uji_institusi | 5 lokasi disusun ulang tanpa menyambung teks SQL (parameter `%s`, `= ANY(%s)`, dua pernyataan konstan). 7 lokasi lain memang butuh nama objek di teks SQL; kini nama itu hanya lewat `db.ident()` (kutip ganda sesuai aturan PostgreSQL) dan ditutup oleh 5 penanda `# nosec B608`, tiap penanda dengan alasan di atasnya. Penghitung baris tabel disatukan menjadi `_jumlah_baris` (sebelumnya dua salinan) |
| B108, direktori sementara | `db.py` | Ditinjau: kode hanya mengenali jalur, tidak membuat berkas. Ditambah `tempfile.gettempdir()` agar jalur sementara macOS/TMPDIR ikut dikenali. Ditandai `# nosec B108` dengan alasan |

## Masih terbuka
- Pencocokan IP saat pemeriksaan dan saat sambungan nyata dilakukan dua kali (DNS rebinding). Penutup penuh butuh egress proxy atau sambungan ke IP hasil periksa. Batas ini tertulis di `vexra_v31_url.py`.
- Temuan tingkat rendah: belum ditinjau (333).

Tinjauan ini bukan audit keamanan pihak ketiga.

