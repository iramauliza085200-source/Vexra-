# Pasang bot Threads
1. sudo sh pasang_bot.sh
2. Isi /etc/vexra-bot.env (hanya token Threads dan API key LLM).
3. Uji mode tinjau di terminal:
   cd /opt/vexra-bot && sudo sh -c 'set -a; . /etc/vexra-bot.env; unset AUTO; venv/bin/python vexra_threads_bot.py'
   Selama bot jalan, komentari postingan dari akun lain, periksa drafnya.
4. Kalau sudah bagus: sudo systemctl enable --now vexra-bot
5. Log: journalctl -u vexra-bot -f
Mode tinjau dan layanan memakai database catatan yang berbeda; komentar sebelum bot menyala tidak dibalas.

