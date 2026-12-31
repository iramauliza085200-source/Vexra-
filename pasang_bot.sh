#!/bin/sh
# Jalankan sebagai root dari folder kode Vexra.
set -eu
install -d -m 755 /opt/vexra-bot
install -m 644 vexra_threads_bot.py vexra_v31_llm.py vexra_v31_url.py requirements-bot.txt /opt/vexra-bot/
python3 -m venv /opt/vexra-bot/venv
/opt/vexra-bot/venv/bin/pip install -r /opt/vexra-bot/requirements-bot.txt
install -m 644 vexra-bot.service /etc/systemd/system/
[ -f /etc/vexra-bot.env ] || printf 'THREADS_TOKEN=\nNVIDIA_API_KEY=\nAUTO=1\n' > /etc/vexra-bot.env
chmod 600 /etc/vexra-bot.env
systemctl daemon-reload
echo "Isi /etc/vexra-bot.env, uji mode tinjau, lalu: systemctl enable --now vexra-bot"

