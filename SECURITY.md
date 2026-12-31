# Sebelum publik (wajib)
1. Jalankan lewat HTTPS (docker-compose.aman.yml). Buka hanya port 80/443; SSH pakai kunci, tanpa kata sandi.
2. Pasang CDN/WAF (mis. Cloudflare) untuk DDoS dan bot; batasi /api/login di sana.
3. Aktifkan MFA TOTP untuk semua akun, terutama owner.
4. Semua rahasia acak minimal 32 byte (openssl rand -hex 32), berbeda satu sama lain, lewat *_FILE atau secret manager.
5. Cadangan terenkripsi di luar server, tidak bisa dihapus dari server; uji pemulihan tiap bulan.
6. Perbarui dependensi dan image tiap bulan; jalankan pip-audit dan bandit di CI.
7. Sewa penguji penetrasi independen sebelum menyimpan data klien sungguhan.

# Batas yang diketahui
- Pembatas laju dan blokir IP disimpan per proses (4 worker), bukan terpusat.
- Tidak ada sistem yang mustahil ditembus. Siapkan rencana insiden dan kewajiban lapor kebocoran (PDPA/UU PDP).

