"""Alarm WhatsApp untuk pesan gagal. python test_alarm.py"""
import asyncio, os
os.environ["ALARM_WA"] = "60123456789"
import vexra_v31_base as v
import vexra_v31_fondasi as F

keluar, sukses = [], [False]
async def kirim(body, _ob=False):
    assert _ob, "alarm tidak boleh masuk outbox"
    keluar.append(body); return sukses[0]
jalan = lambda: asyncio.run(F.t_alarm(kirim))
mati = lambda k: v.sql("INSERT INTO outbox VALUES(%s,'{}',5,0,'DEAD','x')", (k,))

assert "alarm_antrean" in v.TUGAS
jalan(); assert not keluar
mati("a"); jalan(); sukses[0] = True; jalan()
assert len(keluar) == 2 and keluar[-1]["to"] == "60123456789"
jalan(); assert len(keluar) == 2, "tidak boleh berulang"
v.sql("UPDATE outbox SET status='Q' WHERE k='a'"); mati("b"); jalan()
assert len(keluar) == 3, "jumlah sama tetapi pesan baru harus dilaporkan"
os.environ["ALARM_WA_TEMPLATE"] = "alarm_antrean"; mati("c"); jalan()
assert keluar[-1]["template"]["name"] == "alarm_antrean"
print("LULUS alarm")

