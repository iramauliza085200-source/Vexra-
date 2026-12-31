# VEXRA v31

## Menjalankan aplikasi
    pip install -r requirements.txt        # ffmpeg dipasang terpisah untuk fitur video
    uvicorn vexra_app:app --host 127.0.0.1 --port 8000

Modul Nexus dan Enterprise terpasang otomatis. Isi variabel lingkungan sebelum aplikasi dijalankan (lihat DEPLOY.md), buka `/app`, lalu periksa `/readyz`.

Setelah aplikasi berjalan:
1. Isi kebijakan melalui API `nexus_policy` (negara yang dikenai sanksi, rezim pemasaran, dan ketentuan impor).
2. Tekan "Sinkron sekarang" untuk memperbarui daftar sanksi.
3. Buat sekurang-kurangnya satu pengguna bagian keuangan tambahan untuk keperluan persetujuan.

## Susunan berkas
Seluruh berkas berada dalam satu folder.

| Berkas | Bahasa | Fungsi |
|---|---|---|
| vexra_app.py | Python | Titik masuk tunggal aplikasi |
| vexra_v31_waktu.py | Python | Tanggal bisnis menurut zona toko |
| vexra_v31_growth.py | Python | Peluang global, proposal, poster, video, dan autopilot |
| vexra_v31_erp.py | Python | SDM, akuntansi, persediaan, pemasaran, dan API web |
| vexra_v31_plus.py | Python | Mutasi bank, pusat komando, dan pemeriksaan invarian |
| vexra_v31_setelan.py | Python | Setelan toko dari web: perusahaan, alamat, WA, Telegram, bank, kurir, diskon, lantai margin |
| vexra_v31_puncak.py | Python | 30 ide: 10 marketing, 10 negosiasi, 10 closing |
| vexra_v31_manusiawi.py | Python | Cermin gaya pelanggan, hitungan bajet oleh mesin, pemeriksa klaim diskon, 20 ide manusiawi |
| vexra_v31_base.py | Python | Mesin transaksi B2B WhatsApp dan AI Arena |
| vexra_v31_titan.py | Python | 50 mesin layanan internasional |
| vexra_v31_suplai.py | Python | Pemasok data perusahaan untuk registri komponen; aksi `mesin_status`, `mesin_jalan` |
| vexra_v31_extras.py | Python | Pustaka mandiri (opsional) |
| vexra_v31_merkle.py | Python | Pohon Merkle RFC 6962: akar, bukti inklusi, dan bukti konsistensi |
| vexra_v31_baru.html | HTML/JS | Web utama (`/app`) |
| world-110m.json | JSON | Data daratan peta (Natural Earth 1:110m), disajikan melalui `/world-110m.json` |
| vexra_v31_gateway.go | Go | Gerbang keamanan di depan webhook |
| vexra_v31_chain.cpp | C++ | Verifikator rantai audit |

- `vexra_v31_pabean.py`, `vexra_v31_uom.py`, `vexra_v31_berlangganan.py`, `vexra_v31_alur.py`, `vexra_v31_arsip.py`, `vexra_v31_kas13.py`, `vexra_v31_statutori.py`, `vexra_v31_buku.py`, `vexra_v31_valas_moneter.py`, `vexra_v31_sod.py`, `vexra_v31_luar.py`: lihat STATUS_BLUEPRINT.md.

- `vexra_v31_jual.py`, `vexra_v31_beli.py`, `vexra_v31_opname.py`, `vexra_v31_dokumen.py`, `vexra_v31_bocor.py`: alur jual-beli, opname, penomoran, radar kebocoran.

## Komponen tambahan
    go build -o vexra_v31_gateway vexra_v31_gateway.go
    g++ -O2 -std=c++17 vexra_v31_chain.cpp -o vexra_v31_chain

## Basis data
Sistem menggunakan PostgreSQL dengan pengodean UTF8, dikonfigurasi melalui `DATABASE_URL`. Utilitas `pg_dump` harus terpasang.

Aplikasi dapat dijalankan dengan beberapa worker (`--workers N`). Tugas terjadwal hanya dijalankan oleh satu worker pemimpin, yang dipilih melalui advisory lock PostgreSQL. Apabila worker tersebut berhenti, worker lain mengambil alih. Setiap worker membuka beberapa koneksi, sehingga nilai N perlu disesuaikan dengan `max_connections`.

## Antarmuka pemrograman
- Mesin Titan: `POST /titan/api/{fungsi}` (argumen JSON) dan `GET /titan/metrics`, dengan header `x-api-key` berisi `ADMIN_API_KEY`.
- Modul operasional: `POST /v26/api/{1..88}`, `POST /v26/ai`, dan `GET /v26/health`, dengan header `x-api-key`.

## Modul dan agen
- `vexra_v31_aura.py` memuat registri 88 modul, 20 usulan pengembangan, 8 agen AI, dan mesin inti berbasis Decimal: pagar margin, pemungutan suara dengan pemutus seri, penahanan 24 jam, berat tertagih, persetujuan bertingkat, gerbang kredit, dan rantai hash.
- `vexra_v31_core.py` memetakan modul 1–88 ke mesin yang berjalan. Seluruh akses melalui kontrol berbasis peran (RBAC) dan dicatat pada rantai audit per `company_id`.
- Panel 12 agen AI berbobot menerapkan aturan deterministik terlebih dahulu. Penggunaan LLM bersifat opsional (`NVIDIA_API_KEY`, dibatasi `AI_MAX_CALLS`).
- Penarik data eksternal dilengkapi cache berbatas waktu, percobaan ulang, dan antrean pesan gagal.
- Pusat Komando menyediakan login, indikator kinerja, radar tender, antrean persetujuan, buku besar, serta pelaksanaan modul. Seluruh perhitungan resmi dilakukan di server.

- `vexra_v31_cabang.py`: profil cabang dan rekening penerima dengan persetujuan pengguna kedua.
- `vexra_v31_mutu.py`: inspeksi mutu; karantina mengeluarkan unit dari stok jual.
- `vexra_v31_pemenuhan.py`: smart order routing, split shipment, dan titik ambil di toko.

## Vexra Kendali
- `vexra_v31_kendali.py`: agen AI mengirim `POST /api/agen_ajukan` (`{"aksi": "po_new", "data": {...}}`, header `Authorization: Bearer <kunci agen>`). Owner mengatur `agen_daftarkan`, `agen_mandat`, `agen_henti`; `kembar_antrean` menyimulasikan seluruh antrean.
- `kendali_segel` (butuh `VEXRA_LOG_SEED`) dan `kendali_bukti`; auditor memeriksa dengan `python vexra_v31_verifikasi_bukti.py bukti-N.json KUNCI_PUBLIK`.
- `vexra_v31_pindai.py`: `pindai_grup` untuk ekspor pembayaran, rekening, dan utang antar anak usaha (maks 10.000 baris).

## Pengujian
    python vexra_v31_base.py --selftest
    python vexra_v31_core.py --selftest
    python vexra_app.py --cek
    for f in test_*.py; do python "$f" || exit 1; done

## Persyaratan sebelum rilis publik
1. Jalankan seluruh pengujian pada server tujuan.
2. Jalankan "Cari peluang sekarang" dan periksa status setiap sumber (TED, UK, SAM) pada API `growth`.
3. Pertahankan `AUTOPILOT=draft` sampai mutu proposal dinyatakan memadai.
4. Aktifkan HTTPS.
5. Periksa ketentuan email pemasaran dan perlindungan data di negara tujuan.

## Perluasan perilaku
Modul tidak menulis ulang atribut modul lain. Titik yang boleh diperluas dideklarasikan dengan `@Titik` (atau `Kait`) di modul pemiliknya, lalu modul lain mendaftarkan lapisan bernama:

```python
@v.brain.lapisi("nama_lapisan")
def lapisan(lanjut, s, text, bill_text, bill_sha):
    return lanjut(s, text, bill_text, bill_sha)
```

Lapisan yang didaftarkan belakangan berada paling luar. `v.brain.lapisan` menampilkan urutan yang terpasang. Aksi API didaftarkan lewat `erp.daftarkan_aksi`. `python periksa.py` menggagalkan rilis bila ada penulisan atribut lintas modul.

