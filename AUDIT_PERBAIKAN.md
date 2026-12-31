# AUDIT & PERBAIKAN — satu sumber kebenaran

Aturan kerja: tiap perbaikan ditutup dari hulu (akar) ke hilir (semua pemakai + tes + CI), dengan acuan pustaka global,
dan kode lama yang digantikan LANGSUNG dibuang. Tidak ada jalur ganda.

## A. Sudah ditutup dan DIUJI (python vexra_pemburu.py --tes lulus; masuk CI dan uji_institusi)

| # | Akar masalah | Perbaikan (hulu → hilir) | Acuan global | Bukti |
|---|---|---|---|---|
| 1 | `avg_gap` disimpan HARI, dibandingkan dengan selisih DETIK → semua pelanggan 2+ order jadi kandidat | `kandidat()` memakai `1.5*avg_gap*HARI`; data uji kini dalam hari seperti produksi; ditambah pelanggan "segar" yang wajib TIDAK diusulkan | — (kesalahan satuan, dibuktikan dari `finalize_payment`, `/reorder`, `/pelanggan`) | tes: `b0`/`segar` tidak pernah masuk usul |
| 2 | Hash rantai tidak mencakup `p_banding` dan `draf` → penentu vonis bisa diubah diam-diam | `_hash()` satu-satunya pembuat hash; mencakup tenant, p_banding, sha256(draf), float dengan repr tetap | Schneier–Kelsey (log hash-chain); praktik `hashchain` (Go): normalisasi waktu ke mikrodetik sebelum hash | tes ubah p_banding dan draf → RANTAI PUTUS |
| 3 | Potong ekor tidak terdeteksi (tiap awalan rantai juga sah) | tabel `pemburu_jangkar` + `jangkar()`/`periksa(luar)`; `surat()` mencetak jangkar untuk disimpan di luar database | Ma & Tsudik (truncation attack); pola "head digest + count retained out of band" | tes potong ekor dengan jangkar dalam dan luar |
| 4 | Dua penulis bisa membuat cabang rantai | `UNIQUE(tenant_id, urut)` + `_tambah()` membaca kepala baru dan mengulang saat kalah balapan | praktik audit-log PostgreSQL: kunci advisory per tenant + PK/UNIQUE(seq) sebagai penjaga terakhir | tes sisip pesaing di tengah → penulis kedua mengulang, rantai utuh |
| 5 | "Harus dibuktikan ulang" tidak pernah terjadi (titik yang sudah divonis dilewati selamanya) | Periode uji (`mulai`): vonis penentu atau titik 800 membuka periode BARU, data baru, anggaran alpha baru; `BELUM` tidak menimpa vonis sah | desain group-sequential: satu eksperimen = satu anggaran alpha | tes: vonis gugur 180 hari → bukti ulang dari data baru |
| 6 | Intipan berulang tanpa koreksi (6 titik × 3 tipe pada z=2,5) | Anggaran alpha O'Brien-Fleming (Lan-DeMets) `belanja()`/`ambang()`; ALPHA 0,05 dibagi 3 tipe; jumlah ambang = anggaran persis (batas gabungan, benar untuk korelasi apa pun) | Lan & DeMets 1983; O'Brien & Fleming 1979; uji permutasi studentized dalam desain group-sequential (arXiv 2404.12483) | tes `sum(ambang)=ALPHA/3`; A/A 1.500 uji: normal 1,33%, berekor 0,47% (anggaran 1,67%) |
| 7 | Selang normal tidak andal untuk laba berekor panjang | Vonis butuh DUA syarat: selang melewati batas OBF DAN uji permutasi p<0,01; permutasi hanya dijalankan bila syarat pertama lolos (hemat) | sda | A/A berekor panjang terukur di atas |
| 8 | N+1 query tiap hari (hitung laba semua usul meski belum ada titik baru) | `matang()` hitung murah dahulu; `data()` hanya saat titik baru tercapai | — | tes lulus, perilaku sama |
| 9 | Teks `created_at` dibandingkan dengan `iso()` yang menghilangkan mikrodetik nol | `now()` (base) dan `iso()` (pemburu) sama-sama `timespec="microseconds"` | `hashchain`: PostgreSQL menyimpan mikrodetik; normalisasi sebelum membandingkan/hash | kompilasi + tes pemburu |
| 10 | Tabel vonis versi lama tidak punya kolom periode | migrasi di `__init__` (tambah `mulai`, `p`) | — | tes memakai skema lama |

| 11 | Nominal unik invois (potongan/tambahan 1-99 sen) hanya menampung 99-198 invois terbuka per total dasar, sesudahnya nominal ganda dan pembayaran bisa salah cocok | DIGANTI: total invois = penawaran apa adanya; tiap invois punya rujukan ISO 11649 unik (`pay_ref`, 14 karakter, indeks UNIQUE) di `vexra_v31_rujukan.py`; mutasi bank dicocokkan lewat rujukan (webhook `/bank/in`, penyata camt.053 `/bank/camt053`, `/csvmatch`), nominal hanya cadangan bila tepat satu invois terbuka yang sisanya sama; lebih bayar, dua rujukan, dan nominal kembar = manual; kurang bayar dengan rujukan benar dicatat sebagai bayaran sebagian | ISO 11649:2009 (RF Creditor Reference, ISO/IEC 7064 MOD 97-10); ISO 20022 camt.053 (CdtrRefInf/Ref, EndToEndId, Ustrd); vektor baku RF18539007547034 | `test_rujukan.py` (vektor baku, 3000 rujukan acak, deteksi galat satu digit, camt.053, PostgreSQL asli: tiga invois total sama dilunasi tepat sasaran lewat rujukan, lebih bayar, kurang bayar, mutasi ganda, /csvmatch) |
| 12 | Modul pembulatan uang: dicurigai | TIDAK ADA bug: fuzz 200.000 nilai (sen bulat, derau di bawah setengah sen, negatif) 0 pelanggaran | Decimal ROUND_HALF_UP, 15 digit bermakna | dijalankan, hasil 0 pelanggaran |
| 13 | Bukti bayar apa pun (termasuk palsu) membuat invois `HELD` yang memegang stok TANPA batas | `tahan_invois()` satu-satunya jalan ke HELD, batas `REVIEW_HOURS` (24) sekali pasang; stok dan kuota promo lepas sesudahnya, bukti tetap bisa disemak; `finalize_payment` menolak invois basi bila stok sudah dipesan orang lain | [OWASP OAT-021 Denial of Inventory](https://owasp.github.io/www-project-automated-threats-to-web-applications/assets/oats/EN/OAT-021_Denial_of_Inventory.html); [Stripe: kedaluwarsa sesi, default 24 jam](https://docs.stripe.com/payments/checkout/managing-limited-inventory) | `test_tahan_stok.py` |
| 14 | Satu pembeli mengirim 10 bukti menyalakan mode panik seluruh tenant | `dead_man` menghitung pembeli berbeda | [OWASP API6:2023](https://owasp.org/API-Security/editions/2023/id/0xa6-unrestricted-access-to-sensitive-business-flows/) | `test_tahan_stok.py` |
| 15 | batas persetujuan per transaksi bisa diakali dengan memecah transaksi | batas kumulatif 24 jam per pengguna (ERP_DAILY_LIMIT) |
| 16 | tidak ada cara mencabut akses pegawai | aksi user_hapus + tombol Cabut akses |
| 17 | MFA hanya sukarela | wajib untuk owner, finance, admin_pusat (ERP_WAJIB_MFA); sesi lama dicabut saat MFA aktif |
| 18 | siapa pun bisa mengunci akun owner dengan 5 tebakan salah | rem 5 per IP+akun, plus 30 per akun |
| 19 | CSP mengizinkan skrip sisipan ('unsafe-inline') | hanya skrip ber-hash milik halaman; object/base/frame ditutup |
| 20 | kontainer bisa menulis sistem berkas sendiri dan naik hak | read_only, cap_drop ALL, no-new-privileges, pids_limit; PGPASS wajib diisi |
| 15 | `/backup` hanya satu schema | dump seluruh database (kecuali `mem_*`); `BACKUP_DATABASE_URL` untuk peran BYPASSRLS | [pg_dump: dump -n tidak dijamin bisa dipulihkan](https://www.postgresql.org/docs/17/app-pgdump.html) | `uji_institusi.py` backup lalu pulih |
| 16 | RLS API `vexra_v31_api` tidak efektif (hanya sebagian tabel, konteks tak pernah diisi, peran superuser) | kebijakan pindah ke pemilik tabel `vexra_v31_db.py` (6 tabel, FORCE, WITH CHECK), `scope()` mengisi perusahaan per transaksi, `db-init.sh` membuat peran non-superuser; RLS lama di `infra` DIBUANG | [PostgreSQL: Row Security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) | `test_tahan_stok.py` sebagai peran non-superuser (juga di CI) |
| 17 | Tes backup gagal di server bersandi; cek ledger pulih menunjuk schema salah; uji beban menganggap 429 sebagai gagal | tes memakai sandi asli saat menjalankan `pg_dump`; semua `ledger_lines` diperiksa; uji beban diganti uji ketahanan banjir | — | `uji_institusi.py`: 63 lulus, 0 gagal (saat perbaikan 13-17) |
| 18 | `flush` menghapus pesan pelanggan SEBELUM diproses; bila gagal, pesan hilang | `ambil_pesan`/`buang_pesan`: dihapus sesudah berhasil, dicoba 3 kali, lalu isinya dikirim ke admin. `klaim_pesan` DIBUANG | [PostgreSQL: advisory lock](https://www.postgresql.org/docs/current/interactive/explicit-locking.html) | `test_pesan_utuh.py` |
| 19 | Satu `ADMIN_API_KEY` membuka tenant mana pun lewat `?tenant=` | `admin_tenant()`: tenant ditentukan kunci; `ADMIN_TENANT_KEYS`; `need_admin` DIBUANG | [OWASP API1:2023](https://owasp.org/API-Security/editions/2023/id/0xa1-broken-object-level-authorization/) | `test_tenant.py` |
| 20 | Tenant ditentukan 4 variabel; panel menampilkan 0 chat | satu `VEXRA_TENANT`; `BANK_TENANT`/`TENANT` lama ditolak saat menyala | — | `test_tenant.py`, uji server |
| 21 | Panel error 500 untuk sesi tanpa gred | `quote()` mengembalikan nol | — | `test_multi_proses.py` |
| 22 | Kunci database tertahan membekukan `/health` 19 detik | `lock_timeout` 3 dtk dan `statement_timeout` 30 dtk per sesi (mitigasi; DB sinkron belum diganti) | [PostgreSQL: lock_timeout](https://www.postgresql.org/docs/10/runtime-config-client.html) | diulang: 0,5 dtk |
| 23 | Antar proses: stok 1 diterbitkan ke 8 pembeli | `issue_invoice` memakai `tx()` (advisory lock database) | [PostgreSQL: advisory lock](https://www.postgresql.org/docs/current/interactive/explicit-locking.html) | `test_multi_proses.py`, 5 putaran |
| 24 | Proses menyala bersamaan bertabrakan saat membuat tabel | DDL bergiliran lewat advisory lock di `db.py` | [PostgreSQL BUG #9956](https://www.postgresql.org/message-id/20140411145120.10532.93247@wrigleys.postgresql.org) | `test_multi_proses.py` |

Rapor terakhir `uji_institusi.py`: 61 lulus, 0 gagal, 1 dilewati (superuser dan peran biasa), ditambah uji server terpisah.

| 25 | Tugas terjadwal, penyapu hold, dan pemanen belajar akan jalan di SETIAP worker (kirim ganda) | `pemimpin()`: tepat satu proses per database, diambil alih bila mati; hanya "detak" yang lokal | [PostgreSQL: session advisory lock](https://www.postgresql.org/docs/current/interactive/explicit-locking.html) | `test_multi_proses.py`, `test_v31_tick.py` |
| 26 | Pelindung pesan ganda `INFLIGHT` di memori satu proses | sewa di database yang diperpanjang selama diproses; `INFLIGHT` DIBUANG | [PostgreSQL: session advisory lock](https://www.postgresql.org/docs/current/interactive/explicit-locking.html) | `test_multi_proses.py`, `test_lapisan.py` |
| 27 | STOP/bekukan autopilot, kebijakan Nexus, bobot model, TTL, dan batas laju hanya berlaku di worker yang menerimanya | dibaca ulang dari database (bobot: dari berkas yang berubah); ubah dalam satu transaksi; `GCRA` lokal Titan DIBUANG | — | `test_multi_proses.py` (bekukan/buka, `/setttl`) |
| 28 | Saran bayangan dan kotak keluar di memori + berkas jsonl: tiap worker punya daftar sendiri, setelah restart kotak keluar kosong | tabel PostgreSQL; keputusan manusia atomik; kode jsonl dan `VEXRA_*_FILE` DIBUANG (isi jsonl lama tidak diimpor) | — | 6 proses menyetujui draf yang sama: tepat 1 |
| 29 | Titik periksa audit: baca-kepala lalu tulis tanpa kunci lintas proses | `checkpoint_make` memakai `tx()` | [PostgreSQL: session advisory lock](https://www.postgresql.org/docs/current/interactive/explicit-locking.html) | selftest enterprise |
| 30 | Penjaga "satu proses" membatasi kapasitas | penjaga DIBUANG; Dockerfile memakai `WEB_CONCURRENCY=4` | [uvicorn: WEB_CONCURRENCY](https://raw.githubusercontent.com/encode/uvicorn/master/docs/settings.md) | 4 worker asli: menyala, 1 pemimpin, 12 kiriman ulang, uji server |
| 31 | `jadwal(…, 0)` menganggap waktu 0 sebagai "sekarang"; tes kanal gagal/lulus tergantung jam | `kini is None` | — | `vexra_v31_kanal.py --selftest` |

Rapor terakhir `uji_institusi.py` (sesudah 25-31): 61 lulus, 0 gagal, 1 dilewati (superuser dan peran biasa), ditambah uji server 4 worker.

Dibuang karena sudah tergantikan: `Z_VONIS`, `SKEMA_VONIS`, `pengadilan()` (jadi `selisih`+`plasebo`+`putuskan`), `DNA` dan `s.d` (tidak pernah dipakai di jembatan), loop `titik` lama.

## C. KOREKSI atas audit sebelumnya
- "Dua buku bisa selisih": TIDAK benar di jalur produksi; `finalize_payment` memanggil `ledger_jual` di transaksi yang sama. Yang benar-benar salah hanya penulisan saat import (sudah ditutup di B).
- "11 fungsi `_` dobel di pro.py": BUKAN bug, itu registri dekorator `@ganti(n)`.
- "Bypass DEV": sudah dijaga `if DEV and WA_TOKEN: SystemExit`; risiko tersisa kecil.
- "3 berkas gagal kompilasi": akibat dua spasi di akhir baris pada ekspor markdown. Bundel ini sudah dibersihkan.

## D. Rekomendasi arsitektur (keputusan Anda)
Nominal unik SUDAH DIHAPUS (poin 11): pencocokan memakai rujukan ISO 11649 per invois. Belum dikerjakan karena butuh akun dan uji langsung: virtual account/penyedia pembayaran (DuitNow QR dinamis, Stripe, Adyen, Wise) dan umpan camt.053 otomatis dari bank; sementara itu penyata camt.053 dan CSV bisa diunggah.

## E. KEPUTUSAN ARSITEKTUR (14 Des 2026)
**Satu instalasi dengan database sendiri per perusahaan pelanggan (model silo), dan di dalamnya banyak entitas/cabang.**
- Isolasi dan kepatuhan paling kuat, tanpa tetangga berisik ([AWS: silo model](https://docs.aws.amazon.com/prescriptive-guidance/latest/multi-tenancy-amazon-neptune/silo-model.html)). Harganya: biaya infrastruktur dan upgrade per pelanggan lebih tinggi.
- Perusahaan besar punya banyak badan hukum dan cabang; itu ditangani di dalam satu database ([Odoo: companies & branches](https://www.odoo.com/documentation/19.0/applications/general/companies.html)).
- Konsekuensi: pemisahan SaaS multi-penyewa TIDAK dikerjakan.

## F. BELUM dikerjakan (urutan kerja)
1. Database tidak menahan loop server: DITUTUP (lihat G), diuji dengan tiruan. Batas kapasitas: di dalam satu worker, rute async masih bergantian di loop kerja saat menunggu database.
2. Dimensi entitas/cabang di ERP, buku besar, stok, hak akses, dan laporan (termasuk konsolidasi).
3. SSO, ekspor audit ke luar, pemantauan terpusat, rencana pemulihan bencana yang dilatih.
4. Masih per worker: angka metrik dan jejak diagnostik, daftar tugas gagal (`/ready` hanya melihat worker yang menjawab), cache dan cooldown konektor, pemutus sirkuit LLM.
5. Belum diuji: WhatsApp asli, mutasi bank asli, dasbor di browser, uji penetrasi, uji kapasitas.

## G. Database tidak menahan server, tahap 1
| # | Akar masalah | Perbaikan | Acuan | Bukti |
|---|---|---|---|---|
| 32 | Satu koneksi dipakai bersama: kueri antre, transaksi ikut tercampur antar-thread, `sql()` menunggu `_lock` | `db.Kolam`: tiap thread meminjam koneksi (tetap dipegang selama transaksi); berlaku untuk semua `db.connect`; `sql()` tanpa `_lock` (penulis `tx()` tetap bergiliran); kunci pemimpin di koneksi sesi tersendiri | [psycopg: concurrent operations](https://www.psycopg.org/psycopg3/docs/advanced/async.html) | tiruan psycopg: 900 ms jadi 0 ms; `test_kolam.py` BELUM dijalankan di PostgreSQL asli |
| 33 | Rute `async def` tanpa `await` menjalankan kueri di event loop | `/verify`, `/admin/stock`, `/admin/leads`, `/admin/report`, `/v27/data`, `/readyz` menjadi `def` (threadpool) | [FastAPI: def vs async def](https://fastapi.tiangolo.com/async/) | kompilasi lulus |

Pengaturan: `DB_POOL` (bawaan 3 per basis data per worker) dan `DB_POOL_TIMEOUT` (10 dtk). Koneksi maksimum kira-kira worker x jumlah basis data x (DB_POOL + 1); jaga di bawah `max_connections`.

### G tahap 2: semua rute async dan tugas latar
`vexra_v31.Guarded` menjalankan aplikasi (termasuk lifespan) di loop kerja terpisah dari loop server. Satu pintu, tanpa mengubah urutan logika bot. `/v31/healthz` tetap di loop server. Acuan: [Python: asyncio dan multithreading](https://docs.python.org/3/library/asyncio-dev.html#concurrency-and-multithreading). Bukti: `test_loop.py`, `test_kolam.py` (tiruan). Belum: uvicorn dan PostgreSQL asli.

## H. Konsolidasi antar-entitas
| # | Akar masalah | Perbaikan (hulu → hilir) | Acuan | Bukti |
|---|---|---|---|---|
| 34 | Selisih kurs antar-entitas dihitung tetapi tidak dimasukkan ke baris neraca: neraca konsolidasi tidak seimbang saat kurs bergerak. Tes lama menutupinya dengan menambahkan angka itu secara terpisah | baris `3910` di `consolidate()`; kunci ganda `selisih_pembulatan_translasi` DIBUANG; selftest dan `test_konsolidasi_laju.py` menuntut jumlah baris = 0 | [IAS 21 par. 45 (IFRIC Update Sep 2025)](https://www.ifrs.org/news-and-events/updates/ifric/2025/ifric-update-september-2025) | fungsi asli dijalankan di SQLite: jumlah neraca sebelum tidak nol, sesudah nol; tes penuh di PostgreSQL BELUM dijalankan |

Koreksi atas F.2: buku besar multi-entitas dan konsolidasi SUDAH ada (`vexra_v31_enterprise.py`). Yang belum: entitas pada penjualan, stok, PO, gaji, hak akses, dan laporan operasional.

## Pusat Komando (tampilan tunggal)
- Tampilan lama (`vexra_v31_command_center.html`, simulator lokal, dan halaman web lama) DIBUANG; satu halaman `vexra_v31_web.html` melayani `/app` dan `/v26/ui`. `vexra_v31_core.UI`, README, dan `test_dasbor.py` diarahkan ke halaman itu.
- Semua tombol memanggil aksi server yang sudah ada (`/api/{action}`, `/v26/*`, `/satu/*`); tidak ada angka karangan di sisi browser.
- Baru, di `vexra_v31_komando.py`: `kontrak` (tender/PJB + status Dual-Signed + hash HMAC yang mencakup penanda tangan dan hold), `kontrak_ttd` (dua orang berbeda, kontrak GUGUR atau sedang hold ditolak), `kontrak_hold` (24 jam), `kontrak_lepas` (owner), `tren` (omzet, laba, kas konsolidasi per bulan untuk kartu KPI). Tes: `test_komando.py`.
- Tampilan disamakan dengan desain acuan (15 Des 2026): sidebar berikon, bilah atas (pencarian ⌘K, pilih entitas, mata uang dasar, penanda neraca seimbang, pengguna, lonceng, pengaturan, jam UTC), lima kartu KPI, Global Tender & Trade Corridor Radar, Dual-Approval & 12-Agent AI Queue, dan buku besar dengan cari/filter/halaman/Export CSV.
- Aturan data: setiap angka berasal dari server (`dash`, `report`, `tren`, `kontrak`, `approvals`, `entities`). Yang belum ada tampil `-`. Sparkline dan perubahan bulanan dihitung server dari buku besar (`tren`); target, nilai contoh, dan angka karangan TIDAK ada.
- Peta: proyeksi Natural Earth I, daratan Natural Earth 1:110m, sisi malam dari jam UTC nyata, zoom (roda/tombol), geser, busur koridor berwarna menurut status, label negara dari `Intl.DisplayNames`, peringatan risiko dari `sebab` server (3 teratas; sisanya di antrean dan buku besar). Titik negara memakai koordinat pusat negara (XY), bukan pelabuhan.
- Mode luring (tombol di layar masuk): halaman bisa dipakai tanpa server; data kontrak ditempel dari hasil aksi `kontrak` dan disimpan di browser; tanda tangan dan hold bekerja lokal. Hash HMAC tidak dibuat di browser.
- Daratan peta: TERPASANG. `world-110m.json` = Natural Earth 1:110m dari paket npm world-atlas 2.0.2 (177 negara, domain publik), dilayani rute `/world-110m.json` di `vexra_v31_erp.py`. Satu jalur muat; bila gagal, peta tetap tampil dengan catatan.

### Pusat Komando: pemeriksaan terhadap gambar acuan (15 Des 2026)
Hasil: struktur halaman sudah sama dengan gambar; yang kurang hanya daratan peta dan beberapa angka kartu KPI. Ditutup hulu → hilir, kode lama yang digantikan dibuang.
| # | Akar masalah | Perbaikan (hulu → hilir) | Acuan global | Bukti |
|---|---|---|---|---|
| 35 | Peta tanpa daratan: berkas `world-110m.json` tidak ada di bundel | berkas ditambahkan; halaman punya SATU jalur muat (`fetch('/world-110m.json')`), jalur cadangan relatif DIBUANG; gagal muat = catatan di peta dan boleh dicoba lagi | [Natural Earth](https://www.naturalearthdata.com/) 1:110m, [world-atlas](https://github.com/topojson/world-atlas) | `test_dasbor.py` (berkas, jalur tunggal, rute server); digambar di Chromium: 177 negara |
| 36 | Blueprint #7 (Kasir WA dan Pelacak Petty Cash) belum ada di kode: uang laci keluar, prive bos, dan selisih kas akhir shift tidak punya catatan 1 sen | Modul baru `vexra_v31_kas.py`: `/kas modal/ambil/prive/setor/tutup/plafon/saldo/catat` dan kalimat bebas admin ("bos ambil rm 200"). Semua ke `ledger_post` (akun KAS_LACI, BIAYA_OPS, PRIVE, SELISIH_KAS); prive dinilai HIJAU/MERAH (plafon bulanan MYT dan isi laci menurut buku); MERAH hanya lolos dengan "TETAP AMBIL" yang tercatat permanen di rantai audit; selisih sekecil 1 sen dibukukan | Akuntansi dana kas kecil sistem imprest dan akun "Cash Over and Short"; prive = pengurang ekuitas, bukan biaya | `test_kas.py` (murni, DB nyata, atomik, buku seimbang); `test_telegram.py` (admin Telegram, non-admin ditolak); `test_satu_pintu.py` |
| 37 | Fungsi ganda diam-diam: `cmd()` mengizinkan nama perintah ditimpa ("sengaja menimpa"), sehingga satu dari dua fungsi mati tanpa tanda | `cmd()` menolak nama ganda (`ValueError`); titik ekstensi resmi baru `admin_bebas()` untuk kalimat bebas admin, juga menolak pendaftaran ganda | aturan satu fungsi per tugas | `test_kas.py`: pendaftaran ganda ditolak dan yang lama tidak tertimpa |
| 38 | Konvensi perakitan: modul tidak boleh bekerja saat diimpor (tabel, pendaftaran perintah). Dua kesalahan awal modul kas ketahuan oleh tes: DDL saat impor memecahkan `test_satu_pintu` (bot tiruan tanpa DB), dan kolom `BOOLEAN` ditolak lapisan `db.py` (bool menjadi smallint) | `vexra_v31_kas.pasang()` idempoten, dipanggil `vexra_app.susun`; kolom bendera memakai SMALLINT 0/1; stub bot di `test_satu_pintu` meniru `sql/cmd/admin_bebas` dan menegaskan kas terpasang tepat sekali | pola `vexra_v31_billplz.pasang` | `test_satu_pintu.py`, `vexra_app.py --cek` |
| 39 | Pesan WA/Telegram yang masuk tidak punya riwayat: hanya state sesi tersimpan, web tidak punya inbox, pelanggan, atau lead yang bisa dibaca | Tabel `crm_msgs` dan `crm_tasks`; ditulis HANYA di dua jalur: `terima()` (masuk, idempoten lewat UNIQUE(tenant, arah, ext_id), tercatat sebelum pemrosesan) dan `wa_post`/`tg_post` (keluar, dengan id pesan WA); web: aksi ERP `inbox`, `percakapan`, `tugas`, `tugas_selesai`, `handoff` (area marketing) dan `balas` (async, di jendela 24 jam WA, mengambil alih percakapan, tercatat di rantai audit) + halaman Inbox | WhatsApp Business Platform: webhook `messages` dan `statuses` | `test_crm_vn.py` |
| 40 | WhatsApp memakai `phone_number_id` sebagai tenant, Telegram dan ERP memakai `TENANT`: bila berbeda, pembeli WA tidak muncul di ERP | `tenant_wa()`: nomor toko ini = `TENANT`; nomor lain tetap tenant sendiri. CATATAN DEPLOY: data lama yang tersimpan di bawah `phone_number_id` tidak dipindah otomatis (bentrok kunci utama berisiko); migrasi manual bila `VEXRA_TENANT` berbeda dari nomor | satu sumber tenant (lihat #20) | `test_crm_vn.py` |
| 41 | Status kirim WhatsApp (`statuses`) diabaikan: gagal, terblokir, atau tidak terbaca tak terlihat | `status_keluar()`: sent/delivered/read tidak pernah turun; `failed` menjadi tugas staf dengan kode galat | WhatsApp Business Platform: objek `statuses` | `test_crm_vn.py` |
| 42 | Pesan yang gagal diproses, menyerah setelah 3 percobaan, atau mati di kotak keluar hanya masuk log: tidak ada tindak lanjut yang tahan lama | `buat_tugas()` (satu tugas terbuka per pembeli, jenis, catatan; tidak melempar galat) dari `_safe_handle`, `pulih_wa`, `flush`, dan `ob_flush` | prinsip dead-letter queue | `test_crm_vn.py` |
| 43 | Voice note dibuang ("belum boleh dengar") dan `file_id` VN Telegram tidak disimpan | `vexra_v31_suara.py`: transkripsi lewat endpoint kompatibel OpenAI yang dikonfigurasi (`STT_URL` https, `STT_KEY`, `STT_MODEL`, `STT_LANG`); `file_id` Telegram dibawa (`tgf:`); pembeli melihat gema "Saya dengar: ..." sebelum angka diproses; transkripsi diperlakukan sebagai data tak tepercaya dan TIDAK PERNAH dapat menjalankan perintah admin; tanpa STT atau gagal: tugas staf + pembeli diberi tahu, tidak dibuang; batas 20 VN per pembeli per jam. Diuji dengan STT tiruan; BELUM diuji dengan layanan atau audio nyata | masukan dari model/pihak ketiga = data tak tepercaya (OWASP LLM01) | `test_crm_vn.py` |
| 44 | Dua tempat menulis tabel `promos` bila modul lain butuh promo | `promo_simpan()` penulis tunggal (validasi pct 1-50), dipakai `/promo` dan `/flash` | aturan satu fungsi per tugas | `test_flash.py` |
| 45 | Blueprint #20 (cuci utang segitiga) belum ada | `vexra_v31_netting.py`, `/cuci A>B 100; B>C 80`: posisi bersih dalam sen, jumlah transfer MINIMUM sampai 16 pihak (DP bitmask atas kelompok berjumlah nol), serakah di atas itu dan dinyatakan bukan minimum; hanya usulan, tidak membukukan | debt simplification (NP-hard kasus umum) | `test_netting.py` (400 skenario acak vs pencacah brute-force independen) |
| 46 | Blueprint #10 (flash bidding stok mati) belum ada | `vexra_v31_flash.py`, `/flash` dan `/flash buat <GRED>`: stok > 0 tanpa invois lunas 45 hari; ruang diskon dari lantai margin sistem (`fpct`) diuji ketat 2000 kasus; promo lewat `promo_simpan`; penerima = pembeli lama opt-in; tidak mengirim pesan. Catatan: waktu penjualan terakhir memakai kolom `expires` karena `invoices` tidak menyimpan waktu terbit | lantai margin yang sama dengan `room()` | `test_flash.py` |
| 47 | `po_receive` membukukan PO penuh walau fisik kurang atau rusak, lalu `po_pay` membayar penuh: kekurangan terbayar tanpa jejak, klaim gugur karena batas waktu lewat | `vexra_v31_klaim_pemasok.py`, `/klaim`: hitung mundur batas klaim (7 hari sejak tanggal terima menurut jurnal `po:<id>`), pencatatan KURANG/RUSAK/MUTU yang tidak pernah melampaui unit atau nilai PO, jurnal HANYA saat pemasok menyetujui (utang terbuka: Dr 2000 / Cr 1200; sudah dibayar: Dr 1400 / Cr 1200 lalu `refund` Dr 1000 / Cr 1400), stok dikurangi lewat `erp.move`, kartu skor pemasok (merah bila klaim disetujui >= 5% nilai PO). Batas: hanya mencatat keputusan admin; tidak menyelesaikan sengketa dengan pemasok; aksi web ada di #49; belum melewati maker-checker enterprise (pemisahan tugas pembuka/penyetuju diterapkan sendiri) | prinsip nota kredit pemasok (three-way match) | `test_klaim_pemasok.py` |
| 48 | Akibat #47 di hulu: bayar PO harus nilai bersih dan klaim terbuka menahannya | `erp.po_pay`: menolak bila ada klaim TERBUKA, membayar `qty x biaya` dikurangi klaim disetujui yang mengurangi utang; tabel `klaim_pemasok`, `klaim_periksa` dan akun 1400 ada di skema ERP; akun 2000 diuji berakhir nol | akun kontra yang sama dengan jurnal PO | `test_klaim_pemasok.py` |
| 49 | `/klaim`, `/flash`, `/cuci` hanya bisa lewat chat admin: halaman web ERP tidak melihatnya | `vexra_v31_ops_web.py`: sembilan aksi web lewat titik ekstensi tunggal `growth.daftarkan_aksi_async` (nama yang sudah dipakai ditolak, tidak ditimpa); gudang (area inv) membuka klaim dan memeriksa PO, keuangan (area gl) memutuskan klaim dan menghitung cuci, pemasaran melihat usulan flash, owner mengaktifkan promo; pembuka klaim tidak boleh menyetujui klaimnya sendiri kecuali owner; galat modul sampai ke web sebagai pesan jelas; halaman web "Klaim, Flash & Cuci" | pemisahan tugas (SoD) | `test_ops_web.py` |
| 50 | Halaman web baru (Inbox, Klaim/Flash/Cuci) baru lolos cek sintaks, belum pernah dijalankan; uji DOM menemukan klaim terbuka tanpa nama pemasok | `buat_fixture_dom.py` (keluaran backend nyata di PostgreSQL) + `uji_dom_halaman.js` (jsdom): 18 pemeriksaan: data tampil, tombol memanggil aksi dengan parameter benar, galat backend jadi toast, isi pesan tidak dirender sebagai HTML, nol galat JavaScript; kolom Pemasok ditambahkan di klaim terbuka dan radar. Batas: jsdom tidak menguji tata letak/CSS; butuh node + `npm i jsdom`; bukan bagian dari 70 skrip Python | uji DOM tanpa browser | `uji_dom_halaman.js` |
| 36 | Kartu Omzet memakai saldo KUMULATIF `consolidate()` tetapi berlabel "Bulan berjalan" | aksi `tren` di `vexra_v31_komando.py`: omzet, laba, kas per bulan = selisih dua saldo kumulatif berurutan; bulan tanpa kurs = kosong, bukan nol; kartu omzet dan margin memakai angka ini; pemanggilan `consolidate` langsung di tampilan Pusat Komando DIBUANG | IAS 21 (pendapatan dengan kurs tanggal transaksi, sudah dipakai `consolidate`) | `test_komando.py`: periode lintas tahun, tanda debit/kredit, selisih, kurs hilang, perubahan |
| 37 | Tidak ada tren atau perubahan bulanan | sparkline dan "Nov vs Okt" dari `tren.banding`: bulan LENGKAP terakhir lawan sebelumnya (bulan berjalan belum penuh, tidak dibandingkan); angka besar diringkas (jt, mlr, trl), nilai penuh di tooltip | — | tes yang sama; tampilan diuji di Chromium |
| 38 | Peta tidak tahu sisi siang dan malam | `surya()` dan `malam()` dari jam UTC nyata, diperbarui tiap 30 detik | rumus posisi matahari Almanak Astronomi | 21 Des 2026 12:00 UTC: deklinasi -23,43, bujur subsolar -0,48 (persamaan waktu +1,9 menit); ekuinoks Maret dan solstis Juni juga cocok |
| 39 | Layar basi sampai halaman dimuat ulang | penyegaran tiap 60 detik: tanya `kontrak`, `approvals`, `dash`; digambar ulang HANYA bila isi berubah, tidak saat pengguna mengetik, dan hasil usang tidak menimpa tab lain | — | diuji di Chromium dengan API tiruan |
| 40 | Dokumen menyebut rute peta ada di `enterprise`, padahal di `vexra_v31_erp.py` | dokumen dibetulkan; `test_dasbor.py` menjaganya | — | `test_dasbor.py` |
| 41 | Empat implementasi pohon Merkle berdampingan: `merkle()` di base (tanpa awalan daun/simpul: daun bisa menyamar jadi simpul) dipakai `/merkle`; `Merkle` di base (titik periksa); salinan identik di `extras`; `merkle_proof`/`merkle_verify` di `titan`. `/merkle` dan `/checkpoint` memberi akar BERBEDA untuk data yang sama; bukti inklusi tidak mengikat indeks dan ukuran; tidak ada bukti hanya-bertambah | satu modul `vexra_v31_merkle.py` (akar, bukti inklusi, bukti konsistensi; stdlib saja); tiga salinan DIBUANG (`merkle()`, `Merkle` base, `Merkle`+`checkpoint()`+`_h` extras, `merkle_proof`/`merkle_verify` titan; ide 22 titan kini mendaftarkan fungsi modul langsung). `/merkle` memakai akar yang sama dengan titik periksa, memeriksa awalan akar lama (KONSISTEN/RUSAK) dan TIDAK menimpa akar lama bila rusak (kunci baru `merkle:rfc6962`). `/proof` kini mengeluarkan `index` dan daftar hex (format lama `[[kiri,hash]]` dihentikan) | [RFC 6962 §2.1](https://www.rfc-editor.org/rfc/rfc6962): awalan 0x00/0x01, tanpa duplikasi daun; verifikasi RFC 9162 §2.1.3.2 dan §2.1.4.2; kelemahan duplikasi daun: [Bitcoin Core merkle.cpp, CVE-2012-2459](https://github.com/bitcoin/bitcoin/blob/master/src/consensus/merkle.cpp); vektor jawaban-tetap: [Google certificate-transparency merkle_tree_test.cc via Chromium ct_log_verifier_unittest.cc](https://chromium.googlesource.com/chromium/src/+/def20b0a429121024fa0b148ad112787f7edb479/net/cert/ct_log_verifier_unittest.cc) | `test_merkle.py`: 8 hash daun, akar ukuran 1-8, 5 bukti inklusi dan 4 bukti konsistensi dari vektor Google, lalu ukuran 0-64 menyeluruh (indeks salah, tinggi pohon salah, akar salah/tertukar, simpul diganti/ditambah/dikurangi ditolak), serangan duplikasi daun dan preimage-kedua; `titan --selftest` 49/50 sama seperti sebelum perubahan (hanya #44 yang butuh PostgreSQL asli) |
| 42 | `test_satu_pintu.py` gagal sejak lapisan `komando` ditambahkan: tiruan `vexra_v31_base` tidak punya `E`, dan `komando.attach()` butuh database nyata | tiruan diberi `E=os.getenv`; `komando` ditiru karena punya tes sendiri (`test_komando.py`) | — | `test_satu_pintu.py` lulus |
| 43 | Rumus yang sama ditulis berkali-kali: Garman-Kohlhagen 4x (mesin, nexus, omega, blueprint), IRR 2x, Kelly 3x, Shapley 2x, Cox PH 2x, Weibull PH 2x | SATU implementasi di `vexra_v31_mesin.py`; salinan lain hanya pembungkus bentuk keluaran (tanpa logika rumus), salinan `vol_implisit` di blueprint dibuang demi `gk_implied_vol` | Garman dan Kohlhagen (1983), J. Int. Money and Finance 2(3):231-237; Kelly (1956), Bell System Tech. J. 35(4):917-926; Shapley (1953), Contributions to the Theory of Games II; Cox (1972), JRSS-B 34(2):187-220 dan Breslow (1974), Biometrics 30(1):89-99 | selftest mesin 69/69, blueprint, omega, kausal, nexus, keputusan, riset lulus; Kelly omega dan omega_ide dicocokkan ke rumus tertutup |
| 44 | Jaro-Winkler 2 salinan (nexus, titan), keduanya menyimpang dari baku: bonus awalan tanpa ambang Jaro > 0,7; salinan titan juga menghitung transposisi berbeda | satu fungsi di nexus dengan ambang 0,7; titan mengimpornya | Jaro (1989), JASA 84(406):414-420; Winkler (1990), Proc. Survey Research Methods Section, ASA | 5.000 pasangan acak: 0 selisih terhadap `rapidfuzz` dan `jellyfish` (sebelumnya titan 844, nexus 332 selisih); ambang penyaringan sanksi 0,9 tidak terpengaruh |
| 45 | `vexra_v31_api.py` (RLS tidak efektif, lihat baris 16) tidak diimpor siapa pun dan tidak disebut di berkas deploy | DIBUANG | — | tidak ada rujukan tersisa; seluruh CI lulus |
| 46 | `vexra_v31_gateway.go` tidak terformat | `gofmt -w`; `go vet` bersih | `gofmt` resmi Go | `go vet` |
| 47 | Blueprint #47 (Wargame Monte Carlo) hanya berupa ide: tidak ada simulasi yang menghitung CVaR kas, kontrak rapuh, atau efek tindakan | `vexra_v31_wargame.py` (modul murni) + aksi `wargame` di `vexra_v31_komando.py`: kurs = badan empiris + ekor GPD (PWM) + kopula-t dari `ent_fx`; selat = bootstrap stasioner atas rasio arus PortWatch nyata; kas dari tender, biaya, dan buku besar; ES memakai `es()` milik `vexra_v31_mesin` (tanpa salinan); kontrak rapuh = MES; tindakan (tahan PO, lindung kurs) pada bilangan acak sama; sensitivitas ambang tutup, hari lewat, dan hari biaya; kalibrasi >92 hari ditandai KEDALUWARSA; data kurang = ditolak | Hosking & Wallis 1987 (Technometrics 29:339-349); McNeil & Frey 2000 (J. Empirical Finance 7:271-300); Demarta & McNeil 2005; Lindskog-McNeil-Schmock 2003; Politis & Romano 1994 (JASA 89:1303-1313); Acharya et al. 2017 (RFS 30:2); Rockafellar & Uryasev 2000 | `test_wargame.py` (pulih parameter GPD, kuantil ekor t(3), kopula, kas kasus hitung-tangan), `test_wargame_db.py` (PostgreSQL asli, ujung ke ujung), `test_komando.py` |
| 48 | Pembacaan baris PortWatch dan definisi "normal" akan ditulis dua kali (selat dan Wargame); `ambil_selat` terpotong di 1000 baris, jadi riwayat 2025 hilang setelah ±27 Sep 2027 | `harian_selat` dan `normal_selat` jadi satu-satunya definisi, dipakai `hitung_selat` dan Wargame; `ambil_selat` mengambil halaman berikut (`resultOffset`) bila halaman penuh | Dokumentasi ArcGIS REST Query (resultOffset) | `test_komando.py`: 1000+37 baris lewat dua halaman, keluaran `hitung_selat` tidak berubah |

TIDAK dikerjakan karena tidak ada sumber data nyata di bundel: target margin, label "Buffer: Optimal", "98/98 Audits Passed", dan peringatan titik sempit pelayaran (Selat Malaka, Laut Merah) pada gambar acuan. Peringatan di peta berasal dari hasil saring sanksi/legalitas (`sebab`). Sumber global yang cocok untuk titik sempit adalah IMF PortWatch; itu butuh konektor di server dan keputusan Anda. Titik peta per pelabuhan menunggu kolom pelabuhan di `ent_tender`.
Belum diuji: halaman dengan FastAPI dan PostgreSQL asli (sejauh ini Chromium dengan API tiruan); `tren` dengan buku besar asli.

Diuji pada PostgreSQL 16 asli (database kosong): seluruh langkah CI (`vexra_app.py --cek`, 50 berkas `test_*.py`, `--selftest` tiap modul, `pemburu`, `sambung`, `ide`, `infra`, `pengaman`) lulus, termasuk `vexra_v31_base.py --selftest` dan `titan` #44 yang sebelumnya belum bisa dijalankan.
MASIH ADA nama fungsi sama dengan MODEL berbeda (bukan salinan, perlu keputusan): `snell` (mesin: rantai Markov; omega dan riset: peluang lanjut per langkah), `cfr` (mesin: poker Kuhn; blueprint: game matriks), `payroll` (ghi dan erp), `tawar` (kanal dan nego), serta `shapley` dan `snell` di tabel `R` milik riset. Belum disatukan karena keluarannya dipakai pemanggil dengan bentuk berbeda.

BATAS WARGAME (jujur): tanpa filter GARCH; rasio selat tanpa pemulihan-ke-rata-rata; kurs dan selat dianggap independen; hari_bayar mengikuti `saring`, sedangkan hari_biaya, hari_lewat, ambang_tutup adalah ASUMSI model (diuji di sensitivitas, bukan data). Pemetaan kontrak ke selat tetap dihitung di halaman web (`jalur`); aksi menerimanya lewat parameter `jalur`, belum ada tombol Wargame di halaman.

## I. Komponen tersambung ke data dan layar (17 Des 2026)
| # | Akar masalah | Perbaikan (hulu → hilir) | Acuan | Bukti |
|---|---|---|---|---|
| 49 | 50 komponen hanya bisa dipanggil lewat API dengan argumen ketikan tangan; tidak ada layar | `vexra_v31_suplai.py`: 11 komponen (4, 19, 24, 27, 28, 30, 36, 41, 43, 47, 49) mengambil data dari ledger, invois, ent_fx, dan buku besar; data kurang ditolak. Halaman "Mesin Analitik" memuat 50 komponen dan fungsi jembatan | [Basel MAR32](https://www.bis.org/committees/bcbs/basel-framework/81326/chapter.pdf) (250 pengamatan, VaR 99%); Romano, Patterson, Candes (2019) untuk CQR | `test_suplai.py` (PostgreSQL asli, data sintetis); tombol diuji di Chromium |
| 50 | Wargame (#47) tidak punya tombol | tombol di halaman yang sama; pemetaan kontrak ke selat memakai `jalur` yang sudah ada | baris 47 | aksi terpanggil di Chromium; hasil dengan data PortWatch langsung BELUM diuji |

39 komponen lain memerlukan model atau parameter keputusan (matriks hasil, utilitas, kendala) yang tidak tersimpan di basis data. Komponen itu dijalankan dengan masukan Owner.



## C. Uji live Telegram gagal ("AI MATI", balasan berulang) — satu jalur LLM

| # | Akar masalah | Perbaikan (hulu → hilir) | Bukti |
|---|---|---|---|
| 1 | 4 jalur LLM terpisah (akal, base.llm, growth.ai_write, agents.llm), semuanya hanya Anthropic; ganti penyedia tak pernah tuntas | `vexra_v31_llm.py` jadi satu-satunya gerbang (OpenAI-compatible, bawaan `nvidia/nemotron-3-ultra-550b-a55b`); 4 jalur lama dibuang | `test_manusia.py` |
| 2 | Model lama dicabut (HTTP 410) / URL salah (404) → langsung mati, tanpa cadangan | 404/410 pindah ke `LLM_FALLBACK_MODEL`; 400 ulang tanpa saklar penalaran | `test_manusia.py` |
| 3 | Model penalaran menghabiskan token → balasan kosong tanpa catatan → pesan admin "AI MATI (?)" | saklar `enable_thinking=false`, balasan kosong dicoba ulang dengan token 2x, alasan gagal SELALU tercatat (`GALAT`) | `test_manusia.py` |
| 4 | Riwayat dikirim sebagai satu blob JSON → model mengulang pembuka ("Terima kasih, X. ...") | `giliran()`: riwayat sebagai giliran chat sungguhan | `test_manusia.py` |
| 5 | Tidak ada aturan gambar/QR → jawaban sama berulang | AI jujur, staf diberi tahu (`minta_media`), pembuka/pertanyaan ganda ditolak (`ulang`) | `test_manusia.py` |
| 6 | Markdown mentah (`**RM350**`), bahasa Indonesia ke pelanggan Melayu | `rapikan()` + `bahasa_balas` di STRATEGI | `test_manusia.py` |

Sepuluh ide manusia: lihat kepala `vexra_v31_manusia.py`.

## Audit 20 Des 2026: bug matematika, gaya bicara, lantai harga, gambar produk
Sumber bukti: dua tangkapan layar (Telegram 03:50-03:52 dan /pusat), kode bundel ini, dan literatur (lihat kolom Data).
| # | Temuan | Akar masalah (hulu) | Perbaikan (hilir ikut) | Data |
|---|--------|---------------------|------------------------|------|
| 1 | Modal RM200, Gred A RM350: bot bilang "boleh beli 1 unit" | LLM disuruh berhitung. periksa() hanya cek himpunan angka (angka 1 ada di DATA) | vexra_v31_manusiawi.mampu_beli menghitung dari v.quote; hasilnya masuk DATA; periksa_klaim menolak klaim mampu-beli yang melebihi hitungan mesin | tes: A=0 unit, kurang RM150; B=1; C=2 |
| 2 | "5 unit 3%, 10 unit 6%, 25 unit 9%" padahal tier 10/25/50 = 3/6/9% | Pemeriksa membandingkan HIMPUNAN angka, bukan PASANGAN unit-persen; DATA menulis tier tanpa kata penghubung dan urut menurun | DATA kini "mulai 10 unit: diskon 3%" urut naik; periksa_klaim memverifikasi tiap pasangan terhadap v.TIERS | tes regresi memakai kalimat asli dari layar |
| 3 | Bot tidak ikut gaya pelanggan | petunjuk() mengunci "Melayu Malaysia santai"; rapikan() selalu mengubah Anda menjadi awak; s.formal tak pernah dibaca akal | gaya_dna (formal/semi/santai/slang berat + kata ganti + sapaan), adaptor selaraskan, bubble dan jeda mengikuti gaya | Taylor & Thomas 2008; Ireland & Henderson 2014 |
| 4 | Konsesi terlalu cepat | BETAS=(1.2,2,3) pada a(t)=(t/T)^(1/beta) = semua Conceder: 58-69% ruang diskon habis di ronde 1; kanal.tawar memakai arah sebaliknya | BETAS=(0.4,0.7,1.0) Boulware sampai linear; status lama dimigrasi di st_get | Faratin, Sierra & Jennings 1998 |
| 5 | Panel: "harga dasar nego 350" > harga 345, padahal bot bisa menawar sampai kira-kira 307 | Dua definisi lantai: panel memakai MIN_MARGIN (promo), bot memakai room() (RM10 + 5%) | Panel menampilkan keduanya, berlabel: batas promo dan lantai nego bot (rumus sama dengan room) | tes bobot |
| 6 | Tambah stok dan gambar hanya di /pusat | Tidak ada aksi ERP untuk katalog | Aksi produk_list, produk_simpan, stok_tambah, produk_gambar; tab Produk di Inventory; foto dikecilkan di browser (640px, <=90.000 karakter) | CSP img-src data: sudah ada |
| 7 | Foto tidak pernah sampai ke pelanggan | Tidak ada alat kirim foto; staf hanya diberi alert | Alat kirim_gambar (Telegram sendPhoto). WhatsApp belum: butuh unggah media Meta | belum diuji di jaringan |
Belum dikerjakan: WhatsApp media, uji integrasi penuh (butuh PostgreSQL, kunci NVIDIA dan jaringan), kalibrasi bobot dari percakapan nyata.

## Tahap 2 (20 Des 2026): sisa bundle, Setelan Toko, 30 ide puncak
| # | Temuan | Perbaikan |
|---|--------|-----------|
| 8 | Nilai bawaan kode adalah milik bundel lama: perusahaan "VEXRA B2B COMMERCE", agen "Aiman", dan alamat walk-in sungguhan di Shah Alam. Tanpa env, pelanggan diberi alamat orang lain | Bawaan netral ("Toko Anda", "Asisten", alamat kosong); bila alamat kosong bot jujur bilang belum diset |
| 9 | Diskon volume (TIERS), lantai margin, bank, WhatsApp, Telegram, kurir hanya bisa diubah lewat env/kode | vexra_v31_setelan + tab Setelan Toko di /app (owner saja). Terapkan tiap giliran AI; kosong = tetap, HAPUS = kembali ke env; token disamarkan, tidak masuk jejak audit |
| 10 | Ongkir hanya per sesi lewat /set shipping= | Ongkir bawaan per kaedah dan kaedah yang dimatikan, dipasang di brain sebelum invois; ongkir manual admin dan invois terbit tidak ditimpa |
| 11 | Strategi pemasaran, negosiasi, closing hanya satu kalimat di prompt | vexra_v31_puncak: 10 marketing, 10 negosiasi, 10 closing; pemilih teknik penutup; semua arahan, angka tetap dari mesin |
Catatan: presisi angka mengikuti Mason dkk. 2013 (jangkar presisi lebih kuat) tetapi dibatasi untuk pembeli ahli menurut Loschelder dkk. 2016 (berbalik). Token Telegram/WhatsApp yang diisi lewat web tersimpan di database yang sama dengan data toko; untuk keamanan tertinggi tetap isi lewat env.
Belum teruji di lingkungan penuh: PostgreSQL, Telegram/WhatsApp nyata, LLM nyata. Jalankan: python test_manusiawi.py, test_puncak.py, test_setelan.py, lalu seluruh test_*.py di server Anda.


## 2026-12-20 E-invois: satu modul (vexra_v31_einvois.py)

Tiga pembangun UBL draf (`ubl` di infra, `ubl` di kanal, `ubl_invoice` di titan) sudah DIBUANG dan digantikan satu modul dengan dua profil: MyInvois (LHDN SDK, Invoice v1.1) dan Peppol BIS Billing 3.0 (EN 16931).
- Pajak dihitung per baris dan per jenis pajak (TaxTotal/TaxSubtotal); angka Decimal, float ditolak; kadar pajak dan kode klasifikasi diisi pemanggil, tanpa default.
- Bidang wajib diperiksa dan dokumen tidak lengkap ditolak (TIN, nomor pendaftaran, MSIC, jam terbit UTC, kurs ke MYR untuk mata uang asing; Peppol: CustomizationID, ProfileID, EndpointID, cara bayar, BuyerReference).
- Pembulatan mengikuti profil: MyInvois menjumlah pajak baris, Peppol membulatkan per kategori (BR-CO-17).
- Tanda tangan digital MyInvois: kunci TIDAK ada di kode. Pemanggil menyuntikkan fungsi penandatangan (KMS/HSM); tanpa itu hasilnya `siap_kirim=False`.
- Tes: `test_einvois.py` (juga memastikan tidak ada pembangun UBL kedua di repo).
Belum teruji: validator resmi MyInvois (sandbox LHDN) dan Schematron Peppol; keduanya wajib dijalankan sebelum rilis. Penandatanganan XAdES belum diimplementasikan.
Sumber: sdk.myinvois.hasil.gov.my/documents dan /types; docs.peppol.eu/poacc/billing/3.0/syntax/ubl-invoice; EN 16931-1:2017.

## C. Putaran audit 2026-12-20 (hulu → hilir)

| # | Akar masalah | Perbaikan | Acuan | Bukti |
|---|---|---|---|---|
| 28 | `python periksa.py` GAGAL: `vexra_v31_setelan.terapkan` menulis 11 atribut modul `base` (`COMPANY`, `AGENT`, `WALKIN`, `BANK_*`, `WA_*`, `TIERS`, `KURIR_*`), padahal gerbang melarang modul menulis atribut modul lain | `base.pasang_setelan(...)` menjadi SATU-SATUNYA penulis (pemilik nilai memegang `global`); `setelan.terapkan` hanya menghitung nilai lalu menyerahkannya. Tidak ada penulisan lintas modul tersisa; tidak ada modul yang menyalin nilai lewat `from ... import` (diperiksa) | Prinsip pemilik tunggal state (Parnas, information hiding); kontrak ekstensi di `vexra_v31_titik.py` | `periksa.py` LULUS; `test_setelan.py` diperluas menguji penulis asli |
| 29 | Berkas hasil ekspor memuat spasi di ujung tiap baris (akhiran markdown), sehingga `\` penyambung baris dan YAML rusak (`SyntaxError` di `vexra_v31_manusiawi.py`, `test_dasbor.py` gagal) | Semua berkas dibersihkan dari spasi ujung baris (gerbang `periksa.py` juga menuntutnya) | — | `compileall` bersih, `periksa.py` LULUS |
| 30 | TEMUAN (belum diperbaiki): `test_multi_proses.py` gagal di database yang sudah dipakai tes lain (`ref jurnal sudah dibukukan: sale:S2` saat 4 worker menyala), lulus di database bersih | Jalankan tiap tes pada database baru (dipakai pada putaran ini: 64 dari 64 lulus), atau tes membersihkan schema sebelum start | - | 20 PASS di database bersih; gagal di database bekas |
| 31 | Validasi MyInvois hanya memeriksa kehadiran bidang: kode jenis pajak sembarang (mis. "SST") lolos, tanggal "N/A" atau 2026-02-30 lolos, jam tanpa "Z" lolos, nomor invois tanpa batas, kategori E tanpa alasan lolos | `periksa()`: kode pajak harus salah satu 01-06 atau E; E wajib alasan (maks 300 karakter); tanggal `YYYY-MM-DD` yang ada di kalender; jam `HH:MM:SSZ`; nomor maks 50 karakter | [MyInvois SDK: tax types](https://sdk.myinvois.hasil.gov.my/codes/tax-types/); [SDK 1.0 Release, pembaruan 03 Jul 2026: format tanggal, angka tanpa notasi ilmiah, nomor maks 50 karakter](https://sdk.myinvois.hasil.gov.my/sdk-1-0-release/) | `test_einvois.py` (13 kasus baru, dua profil) |
| 32 | Callback Billplz bertanda tangan sah tetapi `paid_amount` (yang benar-benar diterima) tidak dibandingkan dengan tagihan | `proses()`: bila `paid_amount` dikirim, harus sama dengan `amount`, selain itu NOMINAL_BEDA dan tidak melunasi | Objek bill Billplz v3 membawa `amount` dan `paid_amount`; pembayaran gagal tetap mengirim callback `paid=false` (sudah ditangani) | `test_billplz.py` |
| 33 | Registri 88 modul ditimpa diam-diam: `MODUL[n]["fn"] = ...` di `pro.py` (13 tempat) dan `finansial.py`; gerbang `periksa.py` tidak melihat penimpaan lewat subscript; akibat nyata: 11 modul kehilangan nama di registri (`<lambda>`) | Pemilik registri (`dasar.m`) membungkus tiap modul dengan `Titik`; semua penimpa jadi lapisan bernama (`.lapisi`), idempoten dan berurutan sama seperti sebelumnya; `periksa.py` kini menolak `MODUL[...]["fn"] =` | kontrak `vexra_v31_titik.py` | snapshot registri sebelum/sesudah: level dan sifat tulis identik, hanya nama yang pulih; seluruh suite lulus |
| 34 | `/bank <nominal>` (selftest `base` 49/50 sejak kode asli) membandingkan `total` float dengan `ABS(...)<0.005`, bukan sisa terutang; selftest mengasumsikan nominal unik padahal tiga invois terbuka bernilai sama (menolak menebak adalah perilaku yang benar) | `/bank` memakai `sisa_invois` dalam sen (satu rumus dengan pencocokan mutasi otomatis); selftest memeriksa dua sisi: nominal kembar ditolak, nominal unik dicocokkan | - | `vexra_v31_base.py --selftest` 51/51 |
| 35 | `finansial.analisa` menerima NaN, inf, `recovery` di luar 0-1, `telat`/`lunas` negatif, `margin` 100%: keputusan LANJUT tak berarti (NaN lolos `<= 0`) | `_angka()`: angka hingga dan dalam rentang, bool ditolak | - | `test_finansial.py` (12 masukan salah, batas sah lolos) |

Hasil putaran terakhir di PostgreSQL 16 nyata, tiap tes pada database baru: `vexra_app.py --cek` LULUS, 70 dari 70 skrip `test_*.py` lulus, 12 selftest modul lulus (`base` 51/51), `pemburu` dan `vexra_pemburu` lulus, `periksa.py` LULUS.


## D. Peta 20 ide blueprint terhadap kode (2026-12-20)

Dasar peta: nama modul dan pencarian kode. Ini BUKAN bukti bahwa tiap fitur lengkap; hanya penanda mana yang punya fondasi dan mana yang belum ditemukan sama sekali. Verifikasi fungsional satu per satu masih harus dilakukan sebelum dijual.

| # | Ide | Status |
|---|---|---|
| 1 | Shadow CFO | fondasi: `/brief`, `/net`, `/cashflow`, `ringkasan_harian`; bahasa bebas + PDF bukti + PIN/TOTP belum diverifikasi |
| 2 | Hakim Vonis Bos | SEBAGIAN BARU (vonis prive di `/kas`: plafon dan isi laci); "dana wajib usaha" (supplier 14 hari, gaji, sewa) belum |
| 3 | Kunci Gaji + countdown H-7 | fondasi: modul 73 `payroll`, 87 `prediksi_kas`; countdown dan status MERAH otomatis belum diverifikasi |
| 4 | Zero-Typing (voice note + foto coretan) | OCR struk ada; transkripsi VN BARU (`vexra_v31_suara.py`, #43), diuji dengan STT tiruan, belum dengan audio nyata |
| 5 | Penagih piutang otomatis | fondasi: modul 77 `piutang`, Billplz, pencocokan mutasi |
| 6 | Re-order proaktif | fondasi: modul 37 `repeat_buyer`, `/radar` |
| 7 | Kasir WA + petty cash | BARU: `vexra_v31_kas.py`; impor CSV POS belum |
| 8 | Anti-Tuyul | fondasi: modul 26 `bocor_margin`, 49 `red_flag`, uji Benford, `/ghost` |
| 9 | Procurement H-2 | fondasi: modul 81 |
| 10 | Flash Bidding stok mati | BARU: `vexra_v31_flash.py` (usulan + promo di atas lantai margin; tanpa kirim pesan; penyiaran lewat kampanye ERP) |
| 11 | Komisi dari duit cair | fondasi: modul 35; dasar "lunas masuk rekening" belum diverifikasi |
| 12 | Radar klaim supplier | BARU: `vexra_v31_klaim_pemasok.py` (#47-#48), admin WA/Telegram dan web (#49) (`retur_klaim` tetap sisi pembeli) |
| 13 | Otak Kedua | fondasi: modul 63 `memori_konteks` |
| 14 | Social Radar, KOREKSI: TELEGRAM (bukan Instagram) | belum. Catatan desain: Bot API hanya melihat grup/kanal tempat bot ditambahkan (mode privasi membatasi pesan yang terlihat); pencarian di grup publik milik orang lain tidak tersedia lewat bot resmi, dan userbot/scraping berisiko melanggar ketentuan Telegram. Jalur sah: bot di grup/kanal milik klien, komentar kanal lewat grup diskusi, draf balasan + persetujuan 1 klik. Perlu diverifikasi ke dokumentasi Bot API saat dibangun |
| 15 | Nego bot-ke-bot (Faratin) | fondasi: `vexra_v31_nego.py` |
| 16 | Makelar lintas tenant | belum ada; perlu rancangan persetujuan dan isolasi data lintas tenant dulu |
| 17 | Hub B2B terenkripsi | belum ada (bergantung #16) |
| 18 | Trust Pass + escrow | reputasi sebagian di `nexus`; escrow belum ada |
| 19 | Patungan MOQ | belum ada (bergantung #16) |
| 20 | Cuci utang segitiga | BARU: `vexra_v31_netting.py` (algoritma murni + `/cuci`, usulan saja; sumber utang otomatis dari piutang/utang tenant belum disambung) |

## Audit pra-rilis 2026-12-22 (bukti: test_rilis.py)
| No | Cacat | Perbaikan di sumber |
|---|---|---|
| 1 | /approve tanpa nominal terbaca mencatat bayaran RM0 dan memakai rujukan | nominal wajib > 0 |
| 2 | /approve menghapus bukti sebelum pelunasan; galat di tengah = bukti hilang | bukti ditutup setelah pelunasan berhasil |
| 3 | txid > 64 karakter dipotong, dua transaksi saling menimpa | diringkas dengan hash (id_mutasi) |
| 4 | /bank/in menerima id null sebagai "None" | ditolak 400 |
| 5 | satu entri camt.053 di atas batas menggagalkan seluruh penyata | ditolak per entri, admin diberi tahu |
| 6 | muatan webhook WhatsApp berbentuk aneh = galat 500 | bentuk diperiksa di pintu masuk (400) |
| 7 | FORWARDED_ALLOW_IPS="*": IP palsu melewati batas laju | hanya jaringan proxy |
| 8 | tanggal bisnis mengikuti zona server (UTC) | vexra_v31_waktu.hari_ini |
| 9 | /docs dan /openapi.json terbuka di produksi | hanya mode DEV |
| 10 | CI memakai satu database untuk semua tes (3 gagal) | database bersih per berkas |
| 11 | test_satu_pintu tidak meniru modul legal | tiruan ditambahkan |
| 12 | versi dependensi tidak dikunci | constraints.txt |
| 13 | /set shipping sesudah invois terbit membuat buku dan resit beda dengan uang yang diterima | ongkir diambil dari invois |
| 14 | gudang bisa menambah/menghapus stok bernilai besar lewat adjust tanpa orang kedua | adjust masuk pagar persetujuan |

Belum diuji langsung: Billplz, Creem, Meta, Telegram, MyInvois, sumber tender, dan build Docker.



## Satu layar (25 Des 2026), bukti: test_satu_layar.py dan 88 berkas tes lulus di PostgreSQL 16

- Toko, panel chat/lab rumus, dan dasbor omega dipindah ke /app sebagai aksi ERP; halaman, rute, kunci PANEL_KEY, /app/modul, dan /v26/ui pada vexra_app dibuang.
- Aksi async (kirim, balas, draf, scout) dulu melewati kewajiban MFA dan tidak diaudit: kini satu gerbang `erp.gerbang` dan `erp.catat_aksi` untuk kedua jalur (acuan: OWASP Authorization Cheat Sheet).
- Ambil alih percakapan memakai `lock_for` yang sama dengan bot.
- Belum: /pusat dan /cabang (identitas kunci V26 bercakupan cabang; peran ERP belum punya cakupan cabang). Layar belum diuji di peramban.

## Cabang di satu layar (25 Des 2026), bukti: test_produk_web.py, test_portal.py, test_satu_layar.py

- /pusat, /cabang, dan /v31/web/* dibuang. Peran `cabang` (kolom erp_users.cabang, kode dari ent_branches) hanya boleh aksi berarea cabang; aksi "self" lain ditolak.
- Aksi ganda `produk_simpan` (katalog tertimpa master SKU) diperbaiki: master SKU menjadi `sku_simpan`; daftarkan_aksi kini menolak nama ganda.
- bungkus_aksi mempertahankan identitas penangan; katalog "Semua modul" tidak lagi galat 400.
- Layar diuji dengan jsdom terhadap server nyata (owner dan cabang), bukan peramban sungguhan.
- Belum: peran finance, hr, gudang, marketing gagal masuk /app karena muat() memanggil web_ringkas (khusus owner).

## Layar staf per peran (25 Des 2026), bukti: test_peran_layar.py
- Akar: layar selalu memanggil web_ringkas (khusus owner) sehingga finance, hr, gudang, dan marketing terlempar ke halaman masuk.
- Perbaikan: satu aturan `erp.diizinkan` (gerbang, katalog, `saya`); `portalStaf` menggantikan `portalCabang`; kartu, formulir, dan tombol disaring izin dari server.
- Acuan: OWASP Authorization Cheat Sheet (tolak secara bawaan, periksa tiap permintaan, uji pemetaan izin).
- Belum: uji di peramban sungguhan; formulir khusus untuk semua aksi server; test_telegram.py tidak selesai dalam batas waktu di lingkungan uji (juga sebelum perubahan).

## Formulir modul (25 Des 2026), bukti: test_formulir.py
- Akar: pembaca katalog tidak mengikuti argumen data ke fungsi pembantu, sehingga formulir tampil tanpa isian; staf juga tidak punya panel "Semua modul"; pesan galat validasi disembunyikan.
- Perbaikan di `vexra_v31_katalog.isian`; aksi sesi/keamanan tidak dijadikan formulir; panel modul ada di layar staf sesuai izin; galat 400 menampilkan pesan server.
- Belum: isian belum bertipe/bertanda wajib (server tetap memvalidasi); belum diuji di peramban.

## Anti-dobel aksi web (25 Des 2026), bukti: test_sekali.py
- Akar: ketuk dua kali atau kirim ulang saat sinyal putus menjalankan aksi tulis dua kali.
- Perbaikan: `vexra_v31_sekali.py` + header `Idempotency-Key` di `/api/{aksi}` dan layar. Acuan: draf IETF Idempotency-Key HTTP Header Field.
- Batas: jawaban asli tidak disimpan (kirim ulang hanya diberi tahu sudah diproses); jalur webhook/chat memakai pelindungnya sendiri.

## Kotak Keputusan (25 Des 2026), bukti: test_kotak.py
- Persetujuan yang tersebar di banyak modul dibaca ke satu daftar (`vexra_v31_kotak.py`); memutuskan tetap lewat aksi asli (maker-checker tidak diduplikasi).
- Urut tenggat lalu nilai; butir di luar wewenang peran disembunyikan.
- Batas: tes hanya menjalankan alur permintaan beli; antrean lain teruji kuerinya pada database kosong, belum dengan data. Belum diuji di peramban.


## Universal Journal, tahap 1 dari 3 (celah 1.1)

- Temuan: gerakan kas laci hanya tercatat di `ledger_lines`, tidak masuk laba rugi maupun neraca. Penjualan dibukukan dua kali dengan perlakuan biaya kirim/lain yang berbeda.
- Perbaikan: `ledger_lines`, `ledger_post`, `ledger_jual`, `ledger_susulan` dihapus. Satu penulis: `jurnal_post` (base), dipakai penjualan ERP dan kas. Biaya kirim/lain menjadi akrual (2110) sampai `/bayarbiaya`.
- `/bayarbiaya` kini ditolak bila melebihi yang terutang. Data kas lama dipindahkan sekali; tabel lama menjadi `ledger_lines_arsip`.
- Batas: baris `sale:` dan `biaya:` lama serta data tenant lain tidak dipindahkan (tetap ada di arsip). Penjualan lama di buku utama tetap dianggap dibayar tunai.
- Belum: jurnal JSON `jurnal` (vexra_v31_dasar) dan `ledger` per perusahaan (vexra_v31_db) masih terpisah; dimensi cost/profit center belum ada.
- Acuan: SAP Universal Journal (help.sap.com), IAS 1 par. 27 (basis akrual).

## Universal Journal, tahap 2 dari 3

- Jurnal 88 modul disimpan di gl_entries/gl_lines (vexra_v31_jurnal.py); dokumen JSON lama dipindahkan sekali dan diarsipkan sebagai `jurnal_arsip`.
- Piutang/persediaan/utang modul di akun kontrol 1190/1290/2090. Akun tambahan: env `PETA_AKUN="Sewa=5200"`; yang belum dipetakan masuk 1990.
- Penjualan bot tidak lagi disalin oleh sambung; modul membacanya dari jurnal `sale:`.
- Radar Peristiwa Dobel: `/dobel` (daftar, batal dengan jurnal balik, atau sah). Hanya usulan, tidak membatalkan sendiri.
- Buku besar 2 desimal: nilai mata uang 3 desimal yang tidak bulat ke sen ditolak.
- Belum: tahap 3, tabel `ledger` per perusahaan di vexra_v31_db.

## Universal Journal, tahap 3 dari 3

- `vexra_v31_db.py` DIBUANG: satu-satunya pemakainya (`vexra_v31_api`) sudah dibuang di baris 45; hanya tes yang masih mengimpornya. Dependensi `psycopg-pool` ikut dibuang.
- Uji isolasi RLS di CI pindah ke `test_fondasi.py` (tabel yang masih dipakai), dijalankan sebagai peran non-superuser.
- Tabel lama di schema public (journal, ledger, dst.) pada instalasi yang pernah memakai API lama tidak dihapus dari database.
- Tiga buku di celah 1.1 kini satu. `gl_adj` (penyesuaian buku paralel LOCAL/TAX) sengaja tetap terpisah dari buku utama.

## Dimensi controlling (celah 1.2)

- Baris laba rugi kini membawa cost_center, profit_center, segment; diturunkan otomatis oleh jurnal_post (isian jurnal manual, aturan, induk cost center). Jurnal balik menyalin dimensi.
- Modul vexra_v31_dimensi.py: master pusat, aturan, laba rugi per dimensi, alokasi (pratinjau lalu bukukan, aman diulang), Radar Biaya Yatim, isi dimensi periode terbuka. Semua lewat menu /app.
- Batas: neraca belum dipecah per dimensi (tanpa document splitting); dimensi tidak masuk rantai segel.
- Acuan: IFRS 8; SAP S/4HANA profit center dan segment.

## Konsolidasi grup: NCI, goodwill, hilang kendali (celah 2.2)

- `vexra_v31_grup.py` (baru), dipakai langsung oleh `consolidate()`. Aksi: anak_akuisisi, anak_lepas, anak_batal, anak_daftar; tiga aksi pertama ikut persetujuan dua orang. Formulir di /app.
- Akun baru: 1700, 1710, 1720, 3300, 3310, 4950, 5970. Entitas yang tidak didaftarkan berperilaku seperti sebelumnya.
- Acuan: IFRS 3 par. 19, 32, 34-36; IFRS 10 par. B86, B94, B98; IAS 21 par. 41, 47, 48, 48B (ifrs.org).
- Belum: IAS 29, IAS 36 (penurunan goodwill), perubahan porsi tanpa hilang kendali (B96/48C), akuisisi bertahap, induk bertingkat, dividen/modal pada anak tidak 100%, pelunasan pinjaman antar-entitas valas (pelepasan anak valas yang masih punya saldo ini ditolak).
- Belum diuji: formulir di peramban. Tes: `test_grup.py`.

## H. State pelindung bersama lintas worker (26 Des 2026, celah 4.1)
| # | Akar masalah | Perbaikan | Acuan | Bukti |
|---|---|---|---|---|
| 34 | Pembatas `Guarded`, blokir IP, pemutus sirkuit LLM, istirahat/jeda konektor, dan jatah harian LLM tersimpan di memori tiap worker | `vexra_v31_bersama.py` (Redis, atomik); `_BR`, `_istirahat`, `_terakhir`, `_pakai` connectors DIBUANG; satu klien Redis juga untuk `limited()`; Redis mati = jatuh ke memori worker | redis.io EVAL; Circuit Breaker; OWASP API4:2023 | `test_bersama.py` (beberapa proses) |

Masih per worker: metrik `UKUR`/`ST` (masuk pekerjaan observability 4.4) dan cache jawaban konektor/LLM.

## I. Putar ulang jawaban Idempotency-Key (26 Des 2026, celah 4.3)
| # | Akar masalah | Perbaikan | Acuan | Bukti |
|---|---|---|---|---|
| 35 | Kirim ulang hanya dijawab "sudah diproses"; ID atau nomor invoice asli hilang | `web_sekali.jawab`: disandikan AES-256-GCM, kunci turunan HKDF dari Idempotency-Key; rahasia sekali tampil dan jawaban >256 KB tidak disimpan; otorisasi diperiksa ulang lewat `gerbang` | draft-ietf-httpapi-idempotency-key-header; RFC 5869; NIST SP 800-38D | `test_sekali.py` |

## J. Sandi kolom payroll dan profil pajak (26 Des 2026, celah 5.1 bagian 1)
| # | Akar masalah | Perbaikan | Acuan | Bukti |
|---|---|---|---|---|
| 36 | Gaji, slip, tambahan gaji, profil pajak, dan rincian statutori tersimpan polos; angka yang sama juga masuk jejak audit | `vexra_v31_gaji_sandi.py` satu pintu baca/tulis (AES-256-GCM, terikat baris); baris lama disandikan saat `pasang()`; `--buka` untuk rollback; `AUDIT_TANPA` di `catat_aksi` | OWASP Cryptographic Storage Cheat Sheet; NIST SP 800-38D | `test_gaji_sandi.py` |

BELUM (5.1): PII pelanggan (`contacts.name`, nomor telepon sebagai kunci), nama karyawan, rotasi kunci.
Jejak audit lama tidak diubah (rantai hash).

## K. Rotasi FIELD_KEY (26 Des 2026, celah 5.1 bagian 2)
| # | Akar masalah | Perbaikan | Acuan | Bukti |
|---|---|---|---|---|
| 37 | Kunci enkripsi kolom tidak bisa diganti tanpa kehilangan data | `FIELD_KEY_LAMA` untuk baca; `vexra_v31_putar_kunci.py` memindahkan semua kolom tersandi (dengan `--periksa`) | OWASP Cryptographic Storage, Secrets Management | `test_putar_kunci.py` |

Masih terbuka (5.1): nomor telepon dan nama pelanggan (23 tabel), nama karyawan.


## L. SAML EncryptedAssertion (26 Des 2026, celah 5.2)
| # | Akar masalah | Perbaikan | Acuan | Bukti |
|---|---|---|---|---|
| 38 | IdP yang mewajibkan assertion terenkripsi tidak bisa masuk | `vexra_v31_saml.py`: AES-GCM/CBC + RSA-OAEP, RSA v1.5 ditolak, CBC hanya setelah tanda tangan Response lolos, rotasi kunci SP | W3C XML Encryption 1.1; Jager & Somorovsky, CCS 2011; Jager dkk., ESORICS 2012 | `test_lengkap.py` |

Belum: uji dengan IdP nyata (Entra, ADFS, Okta); EncryptedID/EncryptedAttribute; metadata SP otomatis.

## M. Migrasi skema berversi dengan rollback (26 Des 2026, celah 1.3)
| # | Akar masalah | Perbaikan | Acuan | Bukti |
|---|---|---|---|---|
| 39 | ALTER tersebar di 10+ modul, dijalankan tiap start, tanpa riwayat dan tanpa jalan turun | Semua perubahan kolom pindah ke `vexra_v31_migrasi.py` (riwayat ber-checksum, kunci advisory, lock_timeout, turun yang menolak kehilangan data); periksa.py menolak ALTER kolom di luar pintu itu | Flyway schema history; PostgreSQL explicit locking dan transactional DDL | `test_skema_migrasi.py` |

Di luar cakupan: CREATE TABLE/INDEX tetap di modul (bentuk awal); pindahan data (`ledger_lines`, sandi kolom), kebijakan RLS,
`migrasi_uang.py`, dan `vexra_pemburu.py` belum masuk riwayat.

## N. Satu pengirim dan satu pintu pesan gagal (26 Des 2026, celah 4.2 bagian 1)
| # | Akar masalah | Perbaikan | Acuan | Bukti |
|---|---|---|---|---|
| 40 | Antrean modul 40 punya pengirim kedua di `vexra_v31_sambung` yang tidak membaca status: templat terkirim kosong, TAK_PASTI terkirim lagi, gagal ditandai terkirim | Pengirim kedua DIBUANG; aplikasi memakai klaim -> kirim -> hasil; pekerja terpisah di `vexra_v31_outbox` DIBUANG; catatan lama dipetakan tanpa kirim ulang | Transactional outbox; idempotent consumer | `test_satu_pengirim.py` |
| 41 | Dua pasang aksi untuk pesan gagal (`pesan_gagal`/`pesan_ulang` dan `dlq_daftar`/`dlq_ulang`) | Sisa satu: `dlq_daftar`/`dlq_ulang`; admin diberi tahu dan `/metrics` memuat status antrean modul 40 | Dead letter queue | `test_fondasi.py`, `test_lanjutan.py` |

Sengaja TIDAK digabung: `wa_pending` dan `pesan_tunggu` adalah antrean MASUK; `outbox_v30` adalah draf menunggu persetujuan manusia.
Belum: satu tabel fisik untuk antrean keluar bot dan modul 40.

## IAS 29 (hiperinflasi) di konsolidasi

- `vexra_v31_ias29.py` (baru), dipakai langsung oleh `consolidate()`. Aksi: indeks_set, hiper_tetapkan, hiper_daftar. Tes: test_ias29.py.
- Anak ber-NCI/goodwill didukung. Penurunan nilai (par. 19) dijurnal lewat ent_journal; indeks resmi diisi pemilik.

## Biaya produksi

- `vexra_v31_biaya_produksi.py` (baru), dipakai langsung oleh `a_wo_selesai`: standard costing dan selisih, produk sampingan, subkontrak. Tes: test_biaya_produksi.py.

## MPS dan jadwal kapasitas terbatas

- `vexra_v31_mps.py` (baru): MPS mingguan, ATP, rilis WO, kalender kerja, jadwal EDD per pusat kerja. Tes: test_mps.py.

## POS kasir offline

- `vexra_v31_pos.py` + `vexra_v31_pos.html` (baru): /app/pos, antrean IndexedDB, sinkron idempoten lewat jalur faktur. Tes: test_pos.py, uji_pos.py (Chromium).
- Diperbaiki: isian formulir menu untuk standar biaya, produk sampingan, dan MPS.

## Loyalti, voucher, non-tunai

- `vexra_v31_loyalti.py` (baru): poin IFRS 15, voucher bernilai, kedaluwarsa, setoran non-tunai; tersambung ke kasir. Tes: test_loyalti.py.
- Poin atas penjualan yang diretur belum dibalik otomatis.

## Stok per gudang dan bin (26 Des 2026, celah 3.1; bagian dari 2.1)
| # | Akar masalah | Perbaikan (hulu ke hilir) | Acuan | Bukti |
|---|---|---|---|---|
| 42 | Isi bin tidak ikut berkurang saat stok keluar (bukti: stok 1, bin masih 30) | trigger `wms_ikut` pada tabel stock menjaga isi bin untuk semua jalur keluar; data lama dipangkas sekali dan dicatat | invarian di basis data, pola yang sama dengan lapisan lot | `test_gudang.py` |
| 43 | Reservasi sales order hanya tingkat perusahaan | `so_alokasi` per bin: otomatis saat konfirmasi (bisa minta gudang tertentu), dipakai saat kirim, dilepas saat batal/selesai | SAP S/4HANA Inventory Management | `test_gudang.py` |
| 44 | Tidak ada pindah antar gudang | `stok_pindah` dan `stok_pindah_terima` (dua langkah); dalam perjalanan tidak bisa dijual atau diopname; tanpa jurnal | SAP transfer posting one-step/two-step; IAS 2 par. 10 | `test_gudang.py` |

Dibuang: `a_lokasi`, `a_taruh`, `a_pick` di operasi (pindah ke `vexra_v31_gudang.py`) dan `stok_cabang` (diganti `stok_gudang`).
Belum: reservasi invois bot masih tingkat perusahaan; opname masih per barang (belum per bin); lot dan nomor seri belum per bin;
layar belum diuji di peramban. `entity_id` di seluruh tabel (celah 2.1) belum dikerjakan.


## H. Retur (RMA) tersambung ke nomor seri
| # | Akar masalah | Perbaikan (hulu ke hilir) | Acuan | Bukti |
|---|---|---|---|---|
| 33 | RMA tidak mencatat nomor seri, sehingga unit retur dan klaim garansi tidak terlacak | `rma_ajukan` memeriksa seri; `rma_putus` memasukkan unit ke KARANTINA; `mutu_putus` meluluskan atau menarik unit; unit recall tidak bisa lulus; jatah seri per SO dihitung dari riwayat; migrasi `016_rma_seri` | [GS1 EPCIS/CBV 2.0](https://ref.gs1.org/guidelines/epcis-cbv/) (receiving, returned); bukan antarmuka EPCIS penuh | `test_seri_jalur.py` |

## I. Dimensi cabang pada alur jual (celah 2.1, tahap 1)
| # | Akar masalah | Perbaikan (hulu ke hilir) | Acuan | Bukti |
|---|---|---|---|---|
| 34 | Pesanan, piutang, dan jurnal jual tidak membawa cabang, sehingga laba rugi per cabang tidak bisa dibuat | cabang pesanan (isian atau cabang aktif) diteruskan ke surat jalan, faktur, faktur gabungan (tidak boleh campur), pelunasan, nota kredit, rebate, revaluasi per cabang, jurnal balik; `laba_dimensi` dimensi `cabang`; migrasi 017-019 | VEXRA_BLUEPRINT (Multi-Entity & Cabang, `branch_id`) | `test_cabang_mutu.py` |

Belum: cabang pada pembelian, stok, RMA, payroll, POS, langganan, dan peluang; `entity_id`. (RBAC dan segel: bagian J.)

## J. Akses per cabang (RBAC) dan segel jurnal mengikat cabang (26 Des 2026)
| # | Akar masalah | Perbaikan (hulu ke hilir) | Acuan | Bukti |
|---|---|---|---|---|
| 45 | Akun selain peran `cabang` tidak bisa diikat ke cabang, sehingga melihat dan mengubah data semua cabang | `erp_users.cabang` berlaku untuk semua peran selain owner/admin_pusat; saringan RLS RESTRICTIVE pada so_order, so_baris, ar_faktur, ar_serah, ar_bayar, gl_entries, gl_lines; akun terikat hanya boleh memakai `SARING_CABANG` (aksi lain ditolak); peran basis data yang melewati RLS ditolak | [PostgreSQL Row Security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html); [OWASP Authorization (deny by default)](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html) | `test_cabang_rbac.py` |
| 46 | Cabang jurnal bisa diubah tanpa merusak segel | segel versi 2 menyertakan cabang; segel lama tetap diverifikasi dengan versi 1 (migrasi 020) | pola hash chain yang sudah dipakai modul segel | `test_cabang_rbac.py` |

Batas: cabang pada jurnal yang SUDAH disegel versi 1 tetap tidak terlindungi. Plafon kredit (`so_konfirmasi`) dan faktur gabungan tetap dikerjakan akun pusat.

## K. Pembelian dan stok per cabang (26 Des 2026)
| # | Akar masalah | Perbaikan (hulu ke hilir) | Acuan | Bukti |
|---|---|---|---|---|
| 47 | PO dan jurnal turunannya tidak membawa cabang | `pos.cabang` (migrasi 021); diteruskan ke jurnal terima, bayar, PPN masukan, retur, klaim, biaya tiba; pengajuan persetujuan menyimpan cabang pengaju | VEXRA_BLUEPRINT (`branch_id`) | `test_cabang_rbac.py` |
| 48 | Pesanan satu cabang bisa mengambil stok bin cabang lain | cabang yang punya bin: PO wajib masuk binnya; reservasi, kirim, retur, klaim hanya dari binnya. Stok cabang = isi bin (tidak ada tabel stok kedua) | SAP S/4HANA Inventory Management (stok per plant/storage location) | `test_cabang_rbac.py` |
| 49 | Akun gudang cabang tidak bisa bekerja dan data PO/bin terbuka | RLS pada pos, wms_locations, wms_bins; `po_new`, `po_receive`, `stok_gudang` boleh untuk akun cabang; trigger stok tetap menghitung semua bin | [PostgreSQL Row Security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) | `test_cabang_rbac.py` |

Batas: biaya rata-rata (HPP) tetap satu untuk seluruh perusahaan. Penjualan bot, kasir, produksi, QC, dan opname belum sadar cabang dan masih bisa memotong stok bin mana pun. Cabang tanpa bin memakai stok bersama.

## L. Stok cabang di semua jalur keluar-masuk (26 Des 2026)
| # | Akar masalah | Perbaikan (hulu ke hilir) | Acuan | Bukti |
|---|---|---|---|---|
| 50 | Trigger stok memotong bin cabang mana pun bila pemanggil tidak menyebut cabang | bin cabang terdaftar hanya keluar lewat cabangnya; recall dan kedaluwarsa memakai tanda `semua` secara eksplisit; `erp.move` satu-satunya pintu (cabang, bin penerima) | [SAP: stok jumlah dikelola per storage location](https://learning.sap.com/courses/inventory-management-and-physical-inventory-in-sap-s-4hana/defining-inventory-management-and-physical-inventory-1) | `test_cabang_stok.py` |
| 51 | Bot menawarkan stok yang berada di bin cabang | ketersediaan kanal tanpa cabang = stok bersama (lapisan `Titik` pada `available`) | [SAP: pemisahan stok per lokasi](https://learning.sap.com/courses/experiencing-supply-chain-business-scenarios-in-sap-s-4hana-cloud-public-edition/identifying-organizational-units-for-supply-chain_b3cd6670-b630-4a15-8514-bcdf63a2ff86) | `test_cabang_stok.py` |
| 52 | Kasir, opname, QC, produksi, RMA, servis tidak membawa cabang | dokumen menyimpan cabang (migrasi 022-024); stok, jurnal, dan layar mengikutinya | [SAP: goods movement membawa plant dan storage location](https://learning.sap.com/courses/experiencing-supply-chain-business-scenarios-in-sap-s-4hana-cloud-public-edition/introducing-goods-movements_ba906e87-54e8-4f56-837e-bde4d82599de) | `test_cabang_stok.py` |
| 53 | Retur beli dan klaim memotong bin lewat panggilan terpisah | disatukan ke `erp.move` | aturan proyek: tanpa fungsi ganda | `test_cabang_rbac.py` |
| 54 | Beberapa worker memasang skema bersamaan: `tuple concurrently updated` (skrip berawal komentar lolos tanpa kunci) | `executescript` selalu bergiliran lewat advisory lock | [pgsql-hackers: CREATE OR REPLACE FUNCTION bersamaan](https://www.postgresql.org/message-id/20250331200057.00a62760966a821d484ea904%40sraoss.co.jp) | `test_multi_proses.py` |

Batas: HPP per cabang selesai di bagian HPP PER AREA VALUASI. Bot hanya menjual stok bersama. Akun terikat cabang belum boleh memakai kasir, opname, QC. Payroll, langganan, peluang, `entity_id` belum membawa cabang. Layar web belum dicoba di peramban.

## HPP per area valuasi (26 Des 2026, celah 2.1), bukti: test_hpp_cabang.py
- Akar: satu rata-rata untuk seluruh perusahaan, sehingga margin, susut, dan nilai stok cabang tercampur.
- Perbaikan: `erp_hpp` berkunci (grade, cabang), migrasi 025 dengan rollback. Cabang berbin = area sendiri; sisanya stok bersama. Satu rumus di `vexra_v31_erp` dipakai beli, produksi, maklon, RMA, retur beli, klaim, biaya tiba, jual, opname, QC, servis lapangan, kedaluwarsa, valuasi.
- Pindah antar area (pindah/terima, taruh ke bin, ambil dari bin) membawa nilai dan dijurnal per cabang lewat akun kliring 1280 (selalu bersaldo nol).
- Ikut ditutup: order tanpa stok cabang tidak bisa lagi memesan atau mengambil bin cabang lain; PO pusat yang diterima di bin cabang menjadi milik cabang itu.
- Acuan: IAS 2 par. 25 dan 27 (rata-rata tertimbang); SAP S/4HANA, dokumen akuntansi pada pindah antar area valuasi pada harga area pengirim (learning.sap.com, help.sap.com).
- Batas: kiriman dalam perjalanan dinilai di area pengirim sampai diterima (SAP dua langkah membukukannya saat barang keluar). Recall lot (`seri.a_tarik`) mengurangi stok tanpa jurnal (sudah begitu sebelumnya, belum diubah). Data lama mewarisi rata-rata bersama.


## Jurnal karantina recall (26 Des 2026), bukti: test_seri_jalur.py
- Akar: `seri_tarik` mengurangi stok tanpa jurnal.
- Perbaikan: Dr 1210 / Cr 1200 per area saat recall; `karantina_musnahkan` Dr 5900 / Cr 1210 (IAS 2 par. 34). 1210 ikut non-moneter IAS 29.
- Belum: retur ke pemasok dari karantina; recall lama (sebelum perbaikan ini) perlu jurnal koreksi manual.

## Akun cabang: kasir, opname, QC (26 Des 2026), bukti: test_akun_cabang.py
- Aksi pos_*, opname_*, mutu_* masuk SARING_CABANG; opn_sesi, opn_baris, qm_inspections, pos_nota disaring RLS (migrasi 026).
- Nota lama bercabang kosong: hanya terlihat oleh akun pusat.

## Cabang pada langganan dan gaji (27 Des 2026), bukti: test_akun_cabang.py
- sub_pelanggan.cabang (027): akun cabang terisolasi RLS; faktur langganan membawa cabang; sub_tagih tetap pusat (plafon perusahaan).
- employees.cabang (028): jurnal gaji dipecah per cabang; payroll tetap owner. Karyawan lama tanpa cabang = tingkat perusahaan.
- Koreksi catatan 26 Des: test_skema_migrasi.py gagal di 007 hanya bila dijalankan dengan peran non-superuser; urutan migrasi 026 dibetulkan.
- Terbuka: peluang, entity_id, uji browser.

## Cabang pada peluang (27 Des 2026), bukti: test_akun_cabang.py
- peluang.cabang (029) + RLS; akun cabang terisolasi; faktur peluang membawa cabang; peluang_tagih tetap pusat.
- Peluang lama tanpa cabang hanya terlihat pusat. `entity_id` tidak ditemukan di kode.


## Retur karantina recall, koreksi recall lama, uji peramban (27 Des 2026), bukti: test_retur_beli.py, test_katalog.py
- Retur ke pemasok dari karantina memakai alur `retur_beli` yang ada (`karantina`, migrasi 030): stok tidak dipotong lagi; Cr 1210 pada nilai buku, selisih terhadap harga PO ke 5900; antar area lewat 1280.
- `karantina_susulan`: recall sebelum jurnal karantina dikoreksi (pratinjau, lalu bukukan, sekali saja), dibukukan di periode berjalan; bila material, IAS 8 meminta penyajian ulang angka pembanding (diputuskan akuntan). Nilai = `harga` dari dokumen asli; bila kosong memakai rata-rata bersama saat ini (perkiraan).
- Acuan: IAS 2 par. 34 (https://www.ifrs.org/issued-standards/list-of-standards/ias-2-inventories/), IAS 8 (https://www.ifrs.org/issued-standards/list-of-standards/ias-8-accounting-policies-changes-in-accounting-estimates-and-errors/).
- Dua katalog isian disatukan ke `vexra_v31_katalog` (aksi `katalog`); `vexra_v31_katalog_aksi.py` dan tesnya dibuang. Akar: regex melewatkan isian sehingga laporan dipanggil kosong; pembantu peran terbaca sebagai isian.
- Carta: halaman analytics, pipeline, orders tidak lagi gagal bila CDN Chart.js tidak terjangkau.
- Peramban (Chromium, 1366 dan 390 px): 68 menu dibuka; kasir akun cabang diuji online, offline, muat ulang offline, sinkron tepat sekali. Belum diuji: isi grafik (CDN tidak terjangkau di lingkungan uji) dan setiap tombol kirim formulir.


## Satu pintu aksi dan seri keluar karantina (27 Des 2026), bukti: test_pintu_aksi.py, test_seri_jalur.py
| # | Akar masalah | Perbaikan (hulu ke hilir) | Acuan |
|---|---|---|---|
| 1 | Persetujuan batas nilai menjalankan penangan mentah: pembuat PO bisa membayar PO-nya sendiri walau aturan SoD melarang | Semua eksekusi lewat `erp.jalankan`; persetujuan hanya melewati gerbang persetujuannya sendiri, pemeriksaan lain diulang | [OWASP Authorization](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html): periksa izin pada setiap permintaan |
| 2 | Aksi yang baru antre sudah tercatat di jejak SoD sebagai dilakukan | Jejak ditulis hanya bila aksi benar-benar berjalan (`Periksa.setelah`) | NIST SP 800-53 AC-5 |
| 3 | `bungkus_aksi` mengganti penangan di 7 modul, urutan bergantung urutan pemasangan | Dibuang. Modul mendaftarkan kait bernama pada tahap tetap `erp.TAHAP`; `periksa.py` menolak panggilan penangan langsung dan `bungkus_aksi` | [SAP Enhancement Framework/BAdI](https://help.sap.com/saphelp_em92/helpdata/en/42/d356adddec036fe10000000a114cbd/content.htm): titik ekstensi eksplisit |
| 4 | Retur/pemusnahan dari karantina recall tidak tercatat per unit | Seri wajib bila pilihannya tidak tunggal; peristiwa shipping/returned dan destroying/destroyed; migrasi `031_retur_seri` | [GS1 CBV](https://ref.gs1.org/standards/cbv) |
| 5 | Selftest ERP gagal (tabel cabang tidak dibuat) | Selftest memasang skema cabang | - |

Masih ada: `Titik.lapisi` (lapisan bernama yang dideklarasikan modul pemilik) di beberapa modul; bukan penulisan ulang atribut, tetapi tetap pelapisan.

## Pelapisan fungsi dibuang (27 Des 2026), bukti: seluruh berkas tes, periksa.py, test_komplain_mutu.py, test_gerbang_radar.py
| # | Akar masalah | Perbaikan (hulu ke hilir) | Acuan |
|---|---|---|---|
| 1 | 19 fungsi dan 14 modul registri dibungkus `lapisi` saat impor atau `pasang()`; urutan tergantung urutan muat | `Titik.lapisi` dihapus; tiap fungsi pemilik memanggil ekstensinya langsung dengan urutan yang sama; `periksa.py` menolak `.lapisi(` | aturan pemilik proyek |
| 2 | Badan `humanize`, `free_flow`, `web_dispatch`, modul 7 tidak pernah jalan di aplikasi terpasang | Diganti oleh yang memang jalan; tes badan mati ikut dibuang | - |
| 3 | Komplain mutu "isi bal tak sama" ditelan jawaban isi bal (omega), tidak sampai ke staf | omega meneruskan bila cocok `GRADE_CLAIM` | - |
| 4 | Terjemahan balasan selalu ditolak (salah kurung di `vexra_v31_lokal.terjemah`, NameError tertelan) | Kurung diperbaiki; tes terima dan tolak | - |

Masih ada: `Titik.alihkan` (pengalih pengirim untuk tes) dan `Kait` (kait opsional).



## Simulasi sebelum setuju (27 Des 2026), bukti: test_simulasi.py
- Akar: penyetuju tidak melihat dampak pengajuan sebelum memutuskan.
- Perbaikan: `erp.simulasikan` menjalankan aksi yang sama persis lalu ROLLBACK; aksi `alur_simulasi` dan `approve_simulasi`; jalur eksekusi dipakai bersama (`_eksekusi`), kait `sesudah` (webhook) tidak dipanggil.
- Acuan: SAP, simulasi dokumen sebelum posting (https://help.sap.com/saphelp_46c/helpdata/en/90/5f15f8a33711d3a77500104b57ed65/content.htm).
- Batas: nomor urut (sequence) tetap maju; dampak dihitung dari keadaan saat simulasi; webhook yang ditahan belum diuji otomatis; formulir web belum dicoba di peramban.
- Koreksi STATUS_BLUEPRINT: biaya standar, MPS, dan kapasitas terbatas sudah ada (vexra_v31_biaya_produksi.py, vexra_v31_mps.py).


## Impor Excel, stok massal, meja keputusan (27 Des 2026), bukti: test_impor_data.py, test_simulasi.py
- `impor_csv` menerima .xlsx (lembar pertama, ECMA-376; rumus ditolak; XML lewat defusedxml) dan jenis `stok` lewat aksi `adjust` yang sama.
- `meja_keputusan`: dampak semua pengajuan menunggu (maks. 20 per antrean), kas keluar terbesar di atas.
- Batas: berkas .xlsx belum diuji dengan hasil simpan Microsoft Excel asli; formulir web belum dicoba di peramban. Impor produk baru massal belum ada.


## File teks CP39 (27 Des 2026), bukti: test_cp39.py
- `gaji_id_pajak` (disandikan bila FIELD_KEY) dan `pcb_cp39`: angka PCB diambil dari hr_statutori, tidak diketik ulang.
- Acuan: LHDN, spesifikasi PCB berkomputer, format file teks (salinan 2024: https://www.hr2eazy.com/images/Statutory-Deductions-pdf/Spesifikasi%20Kaedah%20Pengiraan%20Berkomputer%20PCB%202024.pdf). Versi 2026 di hasil.gov.my tidak bisa diambil.
- Batas: CP38 nol; akhir baris CRLF (pilihan sendiri); belum diuji unggah ke e-Data PCB. Form EA belum dibuat.
- (Selesai: tarif 2027, lihat di bawah.)


## Tarif PCB 2027 (27 Des 2026), bukti: test_pcb_tahun.py
- Tabel dipilih menurut tahun periode: relief individu dan Jadual 1; rumus tetap. 2028 ke atas masih ditolak.
- Sumber sekunder: https://gajicalculator.com/guides/budget-2027/ (merujuk https://www.hasil.gov.my/wp-content/uploads/Spesifikasi-Kaedah-Pengiraan-Berkomputer-PCB-2027.pdf). Enam angka gaji cocok untuk 2026 dan 2027.
- WAJIB sebelum gajian Januari: cocokkan dengan PDF LHDN; status gazet Finance Bill 2026 belum dipastikan. Upah minimum RM2,000 (Juni 2027, diumumkan) tidak diperiksa sistem.


## Data EA setahun, kode formulir dikosongkan (27 Des 2026), bukti: test_cp39.py
- `gaji_ea` menjumlah payslips, hr_statutori, hr_gaji_tambahan, dan hr_id_pajak; keluaran teks ditandai DRAF.
- `KODE_EA` di vexra_v31_statutori kosong menunggu formulir C.P.8A resmi. cp38 dan bebas_pajak tidak dicatat sistem.


## Varian SKU tersambung ke bot (27 Des 2026)
Akar: ent_varian berdiri sendiri; bot menjual per mutu dan stok varian tidak pernah berkurang.
Perbaikan: pilih varian di chat, cadangan per SKU (invoices.sku), potong saat lunas dalam transaksi finalize_payment.
Acuan: GS1 (tiap varian punya identitas sendiri). Bukti: test_varian_bot.py.
SO, faktur, surat jalan dan kasir wajib SKU lewat erp.move; retur dikreditkan ke SKU saat lulus QC (migrasi 032).
Barcode: GTIN (cek digit GS1, 14 digit) per produk/varian, scan di kasir lewat scanner atau kamera (BarcodeDetector). Belum: scan gudang.
Sisa: servis lapangan, retur pembelian, opname, dan produksi masih per mutu.
Ekspor markdown: dua spasi di akhir baris dibuang (membuat vexra_v31_manusiawi.py gagal kompilasi).


## Ruang Hampa tahap 1: mode amati (2026-12-27)
`vexra_v31_hampa.py`, tersambung di `Guarded` dan `GET /v31/hampa`. BOCPD: Adams & MacKay 2007 (arXiv 0710.3742). Hanya mencatat dan menilai; tidak memblokir atau mengalihkan. Belum dikerjakan: gerbang konformal, Hedge, pengalihan, OptStop. ALTER invoices.sku dipindah ke migrasi 033.

Gladi Perang (`GET /v31/hampa/gladi`): suntikan serangan tiruan (MITRE ATT&CK T1110) ke jejak nyata, batas 95% Clopper-Pearson; SIAP hanya bila batas atas alarm palsu <= 1% dan batas bawah deteksi >= 80%.

Serangan pelan: CUSUM Bernoulli (Reynolds & Stoumbos 1999) + baseline median antar sumber; Gladi Perang menguji skenario beruntun dan pelan.

Gerbang konformal (mode amati): p-value konformal (Bates dkk. 2023) + Benjamini-Hochberg FDR 0,2; butuh >= 99 blok kalibrasi; saran verifikasi ulang, tanpa balasan palsu.

Hedge (mesin.hedge) atas label admin `POST /v31/hampa/label`; ranjau jalur (MITRE D3FEND Decoy Object); sidik kampanye lintas IP (Jaccard). Semua tetap mode amati.

Kotak Hitam: vonis dan label Ruang Hampa disegel ke pohon Merkle (vexra_v31_merkle, RFC 6962), titik periksa ditandatangani (vexra_v31_saksi.tanda_log). Simpan titik periksa di luar server.

Audit: pemilihan sumber (gagal dulu, laju normal dari semua sumber), jejak dikembalikan bila tulis gagal, DDL dalam transaksi, vonis terulang dicatat per 24 jam, indeks (sumber, ts).

Audit seluruh kode: lokal.keluar tidak lagi mengubah rujukan ISO 11649 yang memuat "RM" (penyebab test_multi_uang rawan); impor logging ganda di sambung dibuang.

Jalur uang: bukti_bank tidak lagi mengklaim mutasi yang menyebut rujukan invois lain berstatus apa pun; expire_invoices menjadi satu UPDATE atomik. Tes: test_bayar_balapan.py.


## Vexra Kendali (28 Des 2026), bukti: test_kendali.py, test_pindai.py
Agen AI hanya punya satu pintu (`agen_ajukan`): mandat per aksi, anggaran harian, lantai kas (kas buku dikurangi PO belum dibayar), simulasi, tombol henti yang juga menahan pengajuan lama. Keputusan agen menjadi pohon Merkle bertanda tangan yang bisa diperiksa di luar server. `kembar_antrean` menyimulasikan seluruh antrean berurutan. `pindai_grup` memeriksa ekspor pembayaran, rekening, dan utang antar anak usaha. `netting_antar_entitas` kini memberi rencana transfer (mesin netting yang sama). Pembaca CSV, pengajuan alur, dan rencana netting dipakai bersama, bukan disalin.
Diperbaiki sekalian: isi unggahan `xlsx` pada `impor_csv` ikut tercatat di log audit (bisa memuat gaji); kini dibuang seperti `csv`.

BATAS: agen hanya bisa meminta aksi yang punya nilai di `alur.NILAI`; netting lintas perusahaan (bukan antar anak usaha) belum ada; `pindai_grup` maks 10.000 baris dan temuannya petunjuk, bukan vonis; belum diuji dengan data perusahaan nyata, beban, atau penetrasi.

