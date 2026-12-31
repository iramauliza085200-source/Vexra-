# Panduan Penerapan VEXRA v31

## Langkah penerapan
1. Buat berkas `.env`. Jangan menyimpannya di repositori.

       PGPASS=sandi-acak-tanpa-simbol-url
       APP_DB_PASS=sandi-acak-lain
       BACKUP_DB_PASS=sandi-acak-lain-lagi
       WHATSAPP_APP_SECRET=...
       WA_VERIFY_TOKEN=...
       WA_ACCESS_TOKEN=...
       WA_PHONE_NUMBER_ID=...
       ADMIN_API_KEY=acak-minimal-24-karakter
       RECEIPT_HMAC_KEY=acak-panjang
       V26_KEYS=OWNER:kunci1,MANAGER:kunci2
       BANK_ACCOUNT_NUMBER=...

2. Jalankan `docker compose -f docker-compose.v30.yml up -d --build --remove-orphans`. Tanpa Docker: `uvicorn vexra_app:app --host 127.0.0.1 --port 8000 --workers 4`.
3. Periksa `curl http://127.0.0.1:8000/v31/healthz`, kemudian `/readyz`.
4. Pasang HTTPS di depan aplikasi (Caddy: `reverse_proxy 127.0.0.1:8000`).
5. Akses dasbor melalui `/app` (satu-satunya layar; akun peran `cabang` otomatis melihat portal cabang).

Jalankan hanya satu instans aplikasi pada setiap mesin. Instans kedua akan ditolak; jangan menjalankan dua kontainer aplikasi.

## Keamanan: wajib sebelum rilis
1. Segera sesudah rilis, masuk ke `/app` sebagai owner dan aktifkan MFA. Sebelum MFA aktif, pemegang kata sandi bisa mendaftarkan autentikatornya sendiri. Lakukan hal yang sama untuk setiap akun finance dan admin_pusat begitu dibuat. Kunci autentikator hilang = minta owner lain mereset (`mfa_reset`); siapkan minimal dua owner.
2. Semua rahasia di `.env` dibuat acak (contoh: `openssl rand -hex 32`), berbeda satu sama lain, `chmod 600 .env`.
3. Pasang HTTPS dan WAF/pembatas di depan aplikasi (misalnya Caddy plus Cloudflare). Port 8000 dan 5432 tidak dibuka ke internet. SSH hanya dengan kunci.
4. Salin cadangan ke luar server dan uji pemulihannya.
5. Pegawai keluar: Kepatuhan → Pengguna & MFA → Cabut akses. Ganti juga `V26_KEYS` atau `ADMIN_API_KEY` bila ia memegangnya.
6. `ERP_DAILY_LIMIT` (bawaan 3 x `ERP_APPROVAL_LIMIT`) membatasi total per pengguna per 24 jam; lewat dari itu butuh orang kedua.

Tidak ada sistem yang mustahil ditembus. Sebelum memegang uang dalam jumlah besar, minta uji penetrasi pihak ketiga.

## Tenant, administrator, dan batas basis data
- `VEXRA_TENANT` (bawaan: `WA_PHONE_NUMBER_ID`) menggantikan `BANK_TENANT` dan `TENANT`. Aplikasi menolak berjalan apabila nilai lama berbeda.
- `ADMIN_API_KEY` hanya berlaku untuk tenant tersebut. Tenant lain: `ADMIN_TENANT_KEYS=idtenant=kunci-minimal-24-karakter,...`
- `DB_LOCK_TIMEOUT_MS` (3000) dan `DB_STATEMENT_TIMEOUT_MS` (30000).

## Peran basis data
Pada instalasi baru, `db-init.sh` membuat peran `vexra` (bukan superuser) dan `vexra_backup`.

Pada instalasi lama dengan volume yang sudah berisi data, skrip tersebut tidak dijalankan kembali. Buat cadangan, lalu pindahkan kepemilikan skema dan tabel ke peran `vexra` sebelum mengganti `DATABASE_URL`.

## Pengendalian dana keluar
- `BATAS_KELUAR` (batas per 24 jam untuk seluruh perusahaan), `AKUN_KAS` (subrekening resmi, misalnya `Bank:BCA`), dan `AKUN_TAMBAHAN` (akun nonkas baru).
- Rekening tujuan baru ditahan 72 jam dan wajib diverifikasi oleh orang lain melalui `POST /v26/rekening/verifikasi` dengan isi `{"rekening": "..."}`. Diperlukan minimal dua kunci pada `V26_KEYS`. Pembayar tidak boleh memverifikasi sendiri.
- Sebelum digunakan, periksa jurnal lama melalui `GET /v26/akun/temuan`.

## Telegram (kanal kedua, dua arah)
WhatsApp dan Telegram memakai satu jalur logika yang sama: pembeli Telegram diberi id `tg_<chat_id>`, pesannya diubah ke bentuk pesan WhatsApp lalu diproses oleh mesin yang sama (negosiasi, penawaran, invois, bukti bayar, Billplz, pelunasan bank, tindak lanjut, kotak keluar, perintah admin). Hanya obrolan pribadi yang dilayani.

1. Buat bot lewat @BotFather, lalu tambahkan ke `.env`:

       TELEGRAM_BOT_TOKEN=123456:ABC...
       TELEGRAM_WEBHOOK_SECRET=acak-16-sampai-256-karakter-A-Z-a-z-0-9-_-
       ADMIN_TELEGRAM_IDS=111111111,222222222      (id numerik pengguna; minta ke @userinfobot)
       PAY_EMAIL=kas@domain-anda                    (wajib agar pembeli Telegram bisa membayar lewat Billplz)

2. Daftarkan webhook sekali (setelah HTTPS aktif; jalankan di server, karena gateway tidak pernah mengekspos `/admin/*`): `curl -X POST http://127.0.0.1:8000/admin/telegram/webhook -H "X-Admin-Key: $ADMIN_API_KEY" -H "Content-Type: application/json" -d '{"url":"https://domain-anda"}'` (tanpa isi `url`, dipakai `PAY_PUBLIC_URL`). Telegram hanya mengirim `message` dan `callback_query`, dengan header `X-Telegram-Bot-Api-Secret-Token` yang diperiksa server.
3. Jalur `/webhook/telegram` sudah diteruskan oleh gateway Go. Untuk Caddy/nginx tanpa gateway, teruskan path itu ke aplikasi.
4. `VEXRA_TENANT` harus sama dengan `WA_PHONE_NUMBER_ID` (bawaan) agar stok dan pelanggan dipakai bersama kedua kanal.
5. Perbedaan yang memang tidak bisa disamakan: Telegram tidak punya jendela 24 jam dan templat Meta (tindak lanjut dan kampanye dikirim sebagai teks biasa selagi pembeli tidak opt-out), dan tidak ada tanda dibaca (diganti indikator mengetik). Kampanye berkanal `whatsapp` otomatis memilih jalur per penerima (nomor WA atau id `tg_`).
6. Nama env lama `TELEGRAM_TOKEN` tetap terbaca; konektor satu arah (hub dan kanal Hantu) kini memakai token yang sama.

## Produk dari web (tanpa menyentuh kode)
Masuk ke `/app` sebagai owner atau admin_pusat. Di menu Inventory produk bisa ditambah, diubah, dinonaktifkan, ditambah stoknya, dan dihapus; bot di WhatsApp dan Telegram langsung menjualnya. Stok awal hanya berlaku saat produk baru; setelah itu gunakan "Tambah stok". Produk tidak bisa dihapus selagi ada invois terbuka (nonaktifkan dulu). Tiap produk menampilkan bobot dari angkanya sendiri (margin terhadap `MIN_MARGIN` bot, harga dasar negosiasi, porsi laba persediaan) dan harga acuan USD dari kurs ECB bila jaringan mengizinkan. Berkas `VEXRA_KATALOG` lama hanya diimpor sekali; setelah itu web adalah satu-satunya sumber.

## Pembayaran Billplz
Tambahkan ke `.env` di folder aplikasi. Jangan menuliskannya di dalam kode.

    PAY_PROVIDER=billplz
    PAY_SANDBOX=1
    PAY_API_KEY=...
    PAY_X_SIGNATURE=...
    PAY_COLLECTION_ID=...
    PAY_PUBLIC_URL=https://domain-anda
    VEXRA_NOMOR_UJI=60123456789
    PAY_EMAIL=            (hanya untuk pembeli tanpa nomor telepon)

Alamat callback adalah `PAY_PUBLIC_URL/webhook/billplz`; fitur X Signature wajib diaktifkan di Billplz. Selama `PAY_SANDBOX=1`, hanya nomor uji yang menerima tautan dan dapat melunasi. Untuk produksi, ganti ketiga kunci dengan kunci akun produksi, lalu tetapkan `PAY_SANDBOX=0`.



## LLM (NVIDIA)
Set `NVIDIA_API_KEY` (kunci dari build.nvidia.com). Opsional: `LLM_MODEL` (bawaan `nvidia/nemotron-3-ultra-550b-a55b`), `LLM_BASE_URL`, `LLM_FALLBACK_MODEL` (koma), `LLM_THINKING=1`.
Hapus `ANTHROPIC_API_KEY` dari lingkungan. Cek: `python vexra_v31_llm.py --cek` harus mencetak `AI HIDUP:`.

## Voice note (transkripsi)

Tanpa konfigurasi ini, voice note tidak dibuang: menjadi tugas staf di Inbox dan pembeli diberi tahu.

    STT_URL=https://HOST-PENYEDIA/.../audio/transcriptions   # wajib https; path lengkap menurut dokumentasi penyedia (format OpenAI)
    STT_KEY=...                                              # atau STT_KEY_FILE
    STT_MODEL=whisper-1                                      # sesuaikan dengan penyedia
    STT_LANG=id                                              # opsional (id, ms, en)

Transkripsi tidak pernah dapat menjalankan perintah admin. Pembeli melihat gema "Saya dengar: ..." sebelum diproses.
Bila `VEXRA_TENANT` berbeda dari `WA_PHONE_NUMBER_ID`, percakapan WA lama tersimpan di bawah nomor itu dan perlu dipindah manual.


## Langganan SaaS (Creem)

    LANGGANAN_PROVIDER=creem
    CREEM_WEBHOOK_SECRET=...        # Creem > Developers > Webhook
    CREEM_PRODUCT_ID=prod_...       # opsional

- URL webhook: https://DOMAIN/webhook/creem
- Checkout wajib membawa metadata `tenant_id` = VEXRA_TENANT pelanggan.
- Pemasangan baru mendapat uji coba 14 hari (LANGGANAN_TRIAL_HARI).
- Setelah berakhir: permintaan tulis ditolak (402); /webhook/* dan /bank/* tetap jalan, jadi bot chat tidak berhenti.
- Belum diuji dengan akun Creem sungguhan: kirim transaksi test mode sebelum go-live.

## Catatan rilis 2026-12-22
- Pasang dependensi dengan `-c constraints.txt` (versi yang diuji).
- `FORWARDED_ALLOW_IPS` bawaan `172.16.0.0/12`. Bila jaringan docker atau reverse proxy Anda di alamat lain, isi alamatnya. Jangan `*`.
- `/docs` dan `/openapi.json` hanya ada saat `VEXRA_DEV=1`.
- E-invois: ambang wajib LHDN naik menjadi omzet RM3 juta per 1 September 2026. Periksa status usaha Anda di hasil.gov.my/e-invois.


## Masuk SAML 2.0 dengan assertion terenkripsi (opsional)
1. Buat pasangan kunci SP: `openssl req -x509 -newkey rsa:3072 -nodes -days 730 -subj /CN=vexra-sp -keyout sp.key -out sp.crt`
2. Unggah `sp.crt` ke IdP (Microsoft Entra: Enterprise application, Token encryption). Pilih AES-GCM bila IdP menyediakannya.
3. Isi `SAML_SP_KEY=/path/sp.key` (di Docker, pasang berkasnya sebagai volume baca-saja; jangan masuk repo).
4. IdP yang memakai AES-CBC (bawaan Entra) wajib menandatangani Response, bukan hanya Assertion.
5. Rotasi: `SAML_SP_KEY=/path/baru.key,/path/lama.key`, ganti sertifikat di IdP, lalu buang path lama.

## Migrasi skema dan rollback
- Migrasi diterapkan otomatis saat start, tepat sekali per schema. Untuk menerapkannya sebelum server naik: `python vexra_app.py --cek`.
- Status: `python vexra_v31_migrasi.py status`.
- Rollback: cadangkan database, hentikan aplikasi, lalu `python vexra_v31_migrasi.py turun ID` memakai kode VERSI BARU, baru pasang kode lama.
- Ditolak bila kolom berisi data (tambah `--hapus-data` hanya sesudah cadangan) atau bila kolom wajib sudah berisi kosong
  (contoh: sandi payroll harus dibuka dulu dengan `python vexra_v31_gaji_sandi.py --buka`).
- Perubahan kolom baru: tambah entri di `DAFTAR`; jangan mengubah entri yang sudah dirilis.

