# Status terhadap VEXRA_BLUEPRINT.md (23 Des 2026)

## Dikerjakan pada putaran ini
- Profil cabang dan rekening penerima per cabang, persetujuan oleh pengguna kedua, salin instruksi transfer (bagian 3.B dan 3.C sebagian).
- Inspeksi mutu per batch: grade, karantina, lulus, tolak dengan jurnal susut (bagian 4.4 sebagian, tanpa foto bukti).
- Penguncian IP untuk sambungan keluar tanpa proxy (bagian 9, DNS rebinding).
- Label "AI" di Pusat Komando diganti (bagian 1.1). Halaman lain dan balasan bot tidak diubah.
- Satu implementasi `allocate` (sebelumnya ada dua salinan sama).

## Belum dikerjakan
- Cabang: kalender fiskal, propagasi otomatis ke header, quotation, dan e-invoice; switcher cabang.
- Katalog: SKU varian, satuan ukur, galeri object storage, stok per cabang/gudang.
- Redis untuk rate limit, outbox/DLQ terpadu, object storage.
- XAdES signing e-invois dan uji MyInvois/Peppol (perlu sertifikat dan akun sandbox).
- SSO SAML/OIDC, enkripsi field, RLS di seluruh tabel operasional (tabel baru memakai kolom tenant_id, belum branch_id).
- Modul baru: Fixed Assets, Budgeting/EPM, WMS/TMS, Manufacturing, EAM, Projects, Service/RMA, Expenses, Leave/Recruitment.
- Uji live integrasi luar, load test, pentest, DR drill.

## Cara pakai tambahan
- Buat minimal dua pengguna (owner dan finance) agar rekening bisa disetujui.
- Rekening cabang belum menggantikan rekening di Setelan Toko yang dipakai bot.

## Putaran fondasi
- Cabang aktif per pengguna, pencarian Ctrl+K di /app/modul, aksi einvois_cabang, identitas cabang di proforma (VEXRA_CABANG_UTAMA).
- FIELD_KEY: enkripsi nomor rekening cabang (hanya kolom ini). RLS pada tiga tabel cabang (belum seluruh tabel).
- REDIS_URL: pembatas laju memakai Redis, cadangan database. Pesan gagal semua antrean keluar: dlq_daftar / dlq_ulang.
- /metrics dengan METRICS_TOKEN (hanya jumlah antrean). uji_beban.py dan latihan_pulih.sh tersedia, belum dijalankan di staging.
- Masih belum: object storage, XAdES, MyInvois/Peppol, SSO, quotation per cabang, kalender fiskal, pentest.

Buat FIELD_KEY: python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"
Simpan di tempat aman; kalau hilang, nomor rekening terenkripsi tidak bisa dibaca.
Di docker compose, VEXRA_CABANG_UTAMA, FIELD_KEY, REDIS_URL, METRICS_TOKEN diisi lewat .env. Server Redis dipasang sendiri.

## Putaran lanjutan
- Kalender fiskal dan quotation per cabang, stok per cabang, unggah berkas ke S3/R2/MinIO, DLQ terpadu, SSO OIDC, XAdES + kirim MyInvois.
- RLS untuk semua tabel ber-tenant_id di schema aplikasi. Tabel inti multi-perusahaan (kolom company) tidak diubah.
- XAdES, MyInvois, SSO, dan S3 hanya diuji dengan sertifikat uji dan server tiruan. Wajib dicoba di preprod/staging.
- Belum: Peppol (perlu access point), SAML, enkripsi selain nomor rekening, varian SKU, pentest independen.

ENV baru: S3_ENDPOINT S3_BUCKET S3_KEY S3_SECRET S3_REGION; OIDC_ISSUER OIDC_CLIENT_ID OIDC_CLIENT_SECRET OIDC_REDIRECT OIDC_USERS;
MYINVOIS_CERT MYINVOIS_KEY MYINVOIS_KEY_PASS MYINVOIS_CLIENT_ID MYINVOIS_CLIENT_SECRET MYINVOIS_URL.

## Putaran lengkap
- SAML 2.0 (tanpa assertion terenkripsi), varian SKU dengan stok sendiri, Redis di docker compose.
- FIELD_KEY kini juga mengenkripsi rahasia MFA dan token bot di Setelan (nilai lama tetap terbaca; terenkripsi saat disimpan ulang).
- RLS tabel inti: opsional lewat RLS_INTI=1 (matikan dengan RLS_INTI=0).
- Latihan pemulihan lokal dengan database aplikasi uji: cocok. Ulangi di staging dengan data nyata.
- ENV SAML: SAML_IDP_SSO SAML_IDP_ISSUER SAML_IDP_CERT SAML_SP_ID SAML_ACS SAML_USERS.
- Varian SKU belum terhubung ke penjualan bot; stok varian diatur manual.

## Putaran tutup valas (24 Des 2026)
- Nota kredit piutang (potongan harga, tanpa retur stok), revaluasi valas piutang IAS 21 dengan jurnal balik, uji guncangan kurs.
- Aksi: piutang_nota_kredit, valas_revaluasi, valas_guncangan. Tes: test_tutup_valas.py.
- Belum ada: revaluasi utang dan kas valas, FIFO/FEFO, saldo menurun ganda, PPN/WHT terpisah, prorata langganan, konsolidasi IAS 21, MT940, EAM, mesin workflow.

## Putaran lot persediaan (24 Des 2026)
- vexra_v31_lot.py: lapisan FIFO/FEFO lewat trigger database, label lot dan kedaluwarsa, pembanding nilai terhadap rata-rata tertimbang (tidak dijurnal).
- Aksi: lot_label, lot_daftar, lot_valuasi. Tes: test_lot.py.
- Batas: retur, batal, dan lulus QC masuk sebagai lapisan baru tanpa lot asal; lot kedaluwarsa ditandai tetapi penjualan tidak diblokir.

## Putaran pajak dan lot ketat (24 Des 2026)
- Lot kedaluwarsa diblokir di database dan dihapus buku otomatis; QC kembali ke lot asal; lapisan lama bisa dipecah per batch.
- PPN keluaran eksklusif pada faktur piutang (aksi piutang_faktur, field ppn); WHT pada bayar PO (po_pay, field wht). Tarif diisi pengguna.
- Belum: PPN masukan pada tagihan pemasok, PPN pada penjualan bot, asal lot untuk retur RMA.

## Putaran pajak penuh dan retur (24 Des 2026)
- PPN masukan pada tagihan pemasok; PPN inklusif pada penjualan bot (PPN_PERSEN, PPN_MULAI); ongkir tidak dikenai PPN.
- Retur RMA dengan field pesanan kembali ke lot asal. Label tanggal lewat harus disertai sudah_lewat=ya.
- Belum: form web untuk aksi baru, laporan SPT/e-Faktur.


## Putaran rekonsiliasi dan forensik (24 Des 2026), terhadap Blueprint ERP/CRM Bagian 1-2
- 1C: vexra_v31_rekonsiliasi.py (MT940, cocok otomatis/manual, rumus saldo disesuaikan). Aksi rek_impor, rek_cocok, rek_laporan.
- 1D: saldo menurun ganda (metode=SMG, umur kelipatan 12) di vexra_v31_aset.py.
- 1E: varians persen anggaran di anggaran_lihat.
- 1I: batas klaim per kategori (klaim_biaya_kebijakan), bayar = min(klaim, batas).
- Forensik: forensik_benford, forensik_rsf (vexra_v31_forensik.py).
- Belum dari blueprint: ikatan CAMT.053 ke rekonsiliasi, konsolidasi/CTA IAS 21, PoC proyek, UoM, volumetrik/CIF, prorata, MRR/ARR, rebate,
  pipeline tertimbang, mesin workflow, crypto-shredding, retensi WORM, netting antar-entitas penuh. Sebagian lain perlu diaudit ulang.
- Aksi baru hanya lewat API; belum ada formulir web.

## Putaran CAMT, pendapatan proyek, rebate, akun bentrok (24 Des 2026)
- Koreksi: konsolidasi IAS 21 (CTA/OCI, eliminasi) SUDAH ada di vexra_v31_enterprise.consolidate.
- rek_impor menerima camt.053; entri PDNG/INFO tidak lagi dihitung (juga di /bank/camt053).
- Pendapatan metode BIAYA (aksi pendapatan_biaya), rebate_akui / rebate_bayar.
- Akun bentrok dipisah: aset 1600, penyusutan 5600, hutang klaim 2150, piutang proyek 1150, pendapatan proyek 4300.
  Saat start pertama, jurnal reklas "reklas:lama:baru" diposting otomatis (jurnal asli tidak diubah).
  Cadangkan database dulu. Reklas laba rugi masuk periode berjalan; periksa bersama akuntan.

## Putaran blueprint lengkap (24 Des 2026)
Ditambahkan (tes: test_blueprint_baru.py):
- vexra_v31_pabean.py: aturan pajak bertanggal (tanpa tarif bawaan), berat tagih, deklarasi impor (bea dan cukai masuk persediaan).
- vexra_v31_uom.py: konversi satuan; po_new menerima satuan beli.
- vexra_v31_berlangganan.py: prorata, tagihan bulanan, MRR/ARR, LTV, komisi bertingkat.
- vexra_v31_alur.py: persetujuan bertingkat untuk piutang_plafon, po_new, journal, aset_tambah.
- vexra_v31_arsip.py: crypto-shredding PII (wajib FIELD_KEY) dan catatan arsip ber-retensi.
- vexra_v31_kas13.py: proyeksi kas 13 minggu dan simulasi badai (aksi kas_badai).
- Lembur/tunjangan/bonus di payroll yang sama; penurunan nilai aset (IAS 36); formulir web untuk aksi utama.

## Putaran kedua (tes: test_sisa.py)
- vexra_v31_statutori.py: KWSP, SOCSO, EIS, SKBBK, PCB 2026 di dalam payroll (perlu gaji_profil). PCB cocok dengan satu contoh resmi LHDN.
- vexra_v31_buku.py: buku LOCAL/TAX, soft close, buku aset pajak dan pajak tangguhan, netting antar-entitas.
- vexra_v31_valas_moneter.py: kas dan hutang valas. vexra_v31_sod.py: pemisahan tugas.
- vexra_v31_luar.py: kirim Peppol ke access point, kubus analitik dari replika baca.
- BOM bersatuan, persetujuan atas usulan otomatis (decide), Object Lock S3 pada arsip_catat (field data).

Perlu Anda lakukan atau verifikasi:
- Cocokkan KWSP/PERKESO dengan jadual resmi (nilai dihitung dari rumus band, bukan salinan tabel).
- Tarif statutori hanya 2026: payroll 2027 untuk karyawan berprofil akan ditolak sampai tarif diperbarui.
- Peppol: isi PEPPOL_AP_URL/TOKEN dan sesuaikan dengan API penyedia; belum pernah diuji ke access point asli.
- S3: bucket harus dibuat dengan Object Lock; belum diuji ke S3 asli.
- ANALYTICS_DATABASE_URL: replika disiapkan di infrastruktur Anda.

## Putaran jual-beli (24 Des 2026), tes: test_alur_jual_beli.py
- vexra_v31_jual.py: daftar harga bertingkat/segmen, penawaran, sales order, reservasi stok, kirim parsial + faktur, laba sejati per order.
- vexra_v31_beli.py: PR, tawaran pemasok, pemilihan (membuat PO), titik pesan ulang harian, rapor pemasok.
- vexra_v31_opname.py: stok opname dengan persetujuan orang kedua dan jurnal selisih.
- vexra_v31_dokumen.py: penomoran SO/SJ/INV/PR tanpa celah, riwayat dokumen yang tidak bisa diubah.
- vexra_v31_bocor.py: janji kirim (available-to-promise) dan radar kebocoran.
- SLA tiket: jam kerja dan hari libur (aksi sla_kalender, sla_libur); tanpa kalender tetap 24/7.
- Lewat aksi API atau konsol server saja: janji_kirim, so_laba, pr_banding, catatan_*.
- Batas: reservasi per perusahaan (belum per gudang); satu pengiriman = satu kode = satu faktur; retur SO lewat RMA dan nota kredit;
  PO dari pr_menang yang ditahan persetujuan bertingkat tidak tertaut balik ke PR; kalender SLA belum dipakai HR.
- Belum dari blueprint: POS offline/PWA, serial number, routing/work center, field service, gantt proyek, custom field, legal hold,
  e-signature dokumen umum, multi bahasa UI, uji live dengan layanan luar, load test, pentest.

## Putaran seri, legal hold, jalur kritis (24 Des 2026), tes: test_seri_jalur.py
- vexra_v31_seri.py: nomor seri, riwayat tak bisa diubah, recall yang mengarantina stok dan memasang legal hold.
- vexra_v31_arsip.py: legal hold (hukum_tahan, hukum_lepas oleh orang kedua).
- vexra_v31_jalur.py: jalur kritis proyek. Aksi baru hanya lewat API.
- Belum: routing/work center, custom field, field service, POS offline, e-signature umum, seri pada retur RMA.

## Putaran routing, field service, kolom kustom (24 Des 2026), tes: test_tiga_bagian.py
- vexra_v31_rute.py, vexra_v31_lapangan.py, vexra_v31_kolom.py. Aksi baru hanya lewat API.
- Belum: penjadwalan kapasitas per jam, GPS/offline lapangan, POS offline, e-signature umum, seri pada retur, formulir web.

## Formulir web (24 Des 2026)
- /app/modul: formulir untuk nomor seri, legal hold, routing, jalur kritis, kunjungan lapangan, kolom kustom.
- Semua isian formulir kartu kini berlabel terlihat (WCAG 2.2, 3.3.2). Belum ada audit aksesibilitas penuh.

## Putaran empat (24 Des 2026), tes: test_empat.py
- Bayar pemasok massal (vexra_v31_massal.py), paraf SO/PO (vexra_v31_paraf.py), basis pengetahuan dan pembagian lead (vexra_v31_layanan.py).

## BELUM ADA (dicocokkan dengan blueprint lewat pencarian kata, bukan audit lengkap)
- POS dan PWA offline, barcode, loyalty/voucher.
- Impor produk baru massal; template notifikasi; @mention pada chatter. (Impor .xlsx dan stok massal sudah ada.)
- (Sudah ada: biaya standar, seri pada retur RMA.)
- Grafik Gantt. (Produk sampingan, subkontrak, MPS, kapasitas terbatas sudah ada.)
- Form EA; GPS/offline teknisi; multi bahasa dokumen. (File teks CP39 sudah ada.)
- Migrasi skema berversi; OpenAPI per modul.
- Perlu pihak/akun luar: uji MyInvois, Peppol, bank, WhatsApp nyata; load test; pentest; DR drill.
- Sudah dirapikan (27 Des 2026): semua aksi lewat erp.jalankan dengan tahap tetap; bungkus_aksi dibuang.


- Tahap 1 branch_id: alur jual (pesanan sampai jurnal) dan laba rugi per cabang. RBAC per cabang serta modul lain belum.
- Tahap 2 branch_id: RBAC per cabang untuk alur jual dan piutang (RLS), segel jurnal mengikat cabang. Cabang pada pembelian, stok, RMA, payroll, POS, langganan, peluang, dan entity_id belum.
- Tahap 3 branch_id: pembelian dan stok per cabang (PO, penerimaan ke bin cabang, reservasi/kirim, retur, klaim, jurnal turunan PO, RLS). RMA, payroll, POS, langganan, peluang, entity_id belum.

## Blueprint Omnichannel, modul 1 (27 Des 2026): order webstore ke sales order
Selesai dan diuji (test_omni.py, PostgreSQL asli): webhook Shopify/WooCommerce bertanda tangan, kotak masuk idempoten dengan
coba ulang dan DLQ (menyatu di dlq_daftar), pemetaan SKU dan paket, reservasi dan ATP dengan buffer, batal, kirim + faktur + GL.
Reservasi SO dipindah ke satu fungsi: vexra_v31_jual.reservasi.
Marketplace (Shopee, Lazada, TikTok Shop): kanal_akun_simpan jenis shopee/lazada/tiktok, env PASAR_ID_<AKUN>, PASAR_KEY_<AKUN>,
(Shopee) PASAR_URL_<AKUN>, FIELD_KEY wajib; lalu kanal_token_set (kode otorisasi atau refresh token), kanal_sku_set, kanal_listing_set; arahkan push ke /omni/<AKUN>.
Sinkron otomatis: push + tarikan tiap 10 menit, stok yang berubah didorong. BELUM diuji ke sandbox resmi (butuh kunci aplikasi);
Tanpa kunci: simulator_pasar.py.
belum ada: halaman callback OAuth (kode disalin manual), sinkron harga/produk, kirim resi, retur, chat pembeli. Bukti: test_pasar.py.

Pasang: kanal_akun_simpan (jenis, buffer, plafon), env OMNI_SECRET_<AKUN>, arahkan webhook ke /omni/<AKUN>, lalu kanal_sku_set.
Batas: belum diuji dengan toko asli. Order berpajak atau beda mata uang ditahan di DLQ. Ongkir (lain_sen) dan sisa pembulatan
(selisih_sen) dibukukan saat pencairan (kanal_cair). Retur dan refund sesudah kirim hanya membuat tugas staf.
Stok ATP belum didorong balik ke toko (butuh kredensial API).
Belum ada: Shopee, Lazada, TikTok Shop, kurir/AWB, inbox IG/FB/email/live chat.

## Modul 2 (27 Des 2026): pencairan kanal ke buku besar
kanal_cair: satu laporan = satu transaksi; faktur dilunasi lewat piutang.bayar, potongan ke akun beban (IFRS 15 B34-B38:
penjualan bruto), total wajib sama dengan uang masuk bank, ref idempoten. kanal_belum_cair: piutang kanal yang belum cair.
Format baku no_luar,jenis,jumlah (PENJUALAN, KOMISI, TRANSAKSI, AFILIASI, IKLAN, ONGKIR, PENALTI, SUBSIDI), bukan format asli
platform. Belum: pembaca berkas asli Shopee/Lazada/TikTok, pajak atas biaya platform, COD Shopify (order belum berbayar tidak
menjadi SO). Retur: terbitkan nota kredit dulu (piutang_nota_kredit), baru impor.

## Modul 3 (27 Des 2026): Customer 360
vexra_v31_c360: identitas chat, member POS, pelanggan SO, dan pembeli webstore ditautkan ke satu profil tanpa menyalin data.
Saran duplikat dari nomor telepon sama; gabung manual, tercatat, bisa dipisah; linimasa (pesan, invois chat, tugas, SO, faktur),
poin, piutang, status penolakan pemasaran; penyamaran nomor untuk selain owner; ekspor JSON per pelanggan. Tes: test_c360.py.
Sekaligus diperbaiki: kanal_order_daftar (modul 1) mengembalikan nama kolom, bukan data.
Batas: nomor lokal berawalan 0 dianggap Malaysia (aturan billplz.nomor). Belum: penghapusan data atas permintaan pada data
tertaut, email sebagai identitas, pencatatan persetujuan per kanal beserta bukti waktu, segmentasi RFM/CLV, pipeline penjualan.
Pembeli webstore hanya tercatat untuk order yang diterima sejak modul ini dipasang.

## Modul 4 (27 Des 2026): Smart Order Routing, split shipment, ambil di toko
vexra_v31_pemenuhan: satu perencana alokasi untuk konfirmasi SO, order webstore, dan so_alokasi (pilihan per baris dan
so_alokasi lama di vexra_v31_gudang dibuang). Urutan: hindari gudang penuh, paket paling sedikit, jarak terdekat, prioritas.
Kirim per gudang (so_kirim gudang=...), daftar paket (so_rencana), evaluasi ulang (so_alokasi ulang=ya), ambil di toko dengan
kode sekali tampil (so_ambil_siapkan, so_ambil_serahkan; lima salah = terkunci). Tes: test_pemenuhan.py.
Pasang: titik_simpan per gudang (koordinat, prioritas, kapasitas, ambil).
Batas: hanya memilih di dalam kolam stok cabang order, tidak memindah order antar cabang. Jarak garis lurus, bukan jarak jalan
atau ongkir kurir. Koordinat otomatis hanya dari Shopify. Pencarian tepat sampai 4 gudang per order, di atas itu serakah.
Kapasitas = jumlah order yang menahan stok, bukan per hari. Belum: backorder, pre-order, portal pelanggan untuk ambil.

## Modul 5 (28 Des 2026): Kurir, AWB, pelacakan, setoran COD
vexra_v31_kurir: surat jalan -> awb_buat (NINJAVAN, SIMULATOR, MANUAL) -> webhook /kurir/{kurir} bertanda tangan ->
cod_setor (melunasi faktur, biaya ke 5100). Status tahan kiriman ganda dan urutan terbalik; retur dan paket macet menjadi
tugas staf; kurir_rapor memakai batas bawah Wilson 95%. Data penerima tidak disimpan. Tes: test_kurir.py.
Pasang: KURIR_NV_ID, KURIR_NV_SECRET, KURIR_NV_NEGARA, KURIR_NV_PENGIRIM; daftarkan webhook di Ninja Dash.
Simulator hanya bila KURIR_SIM_SECRET diisi (jangan di produksi).
Batas: adaptor Ninja Van disusun dari dokumentasi publik dan belum dicoba ke sandbox. Belum: cetak label resmi kurir,
cek tarif, kiriman retur terbalik, COD mata uang asing, adaptor J&T (pakai MANUAL).

Dilebur (28 Des 2026): TMS lama (tms_shipments, aksi kirim dan kirim_tiba) dibuang. Picking wave dikirim lewat
awb_buat wave=N; tagihan ongkir lewat ongkir_bayar. Data lama dipindah otomatis saat mulai (pindah_tms).

