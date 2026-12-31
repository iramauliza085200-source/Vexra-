"""Satu pengirim untuk antrean modul 40: tidak ada kirim dobel, templat utuh, gagal tidak hilang."""

import asyncio

import vexra_v31_modul as V
import vexra_v31_outbox as O
import vexra_v31_sambung as sambung

S, SIANG = V.Memori(), 1_800_000_000 - 1_800_000_000 % 86400 + 2 * 3600  # 10:00 di UTC+8


def cek(k, m):
    if not k:
        raise AssertionError(m)
    print("PASS", m)


class Core:
    Toko = staticmethod(lambda co: S)
    call = staticmethod(lambda n, p, role, actor, co: V.jalankan(n, p, V.Konteks(S, role, actor, SIANG, None, None, None, b"k")))


class Bot:
    ADMINS = {"admin"}
    WA_TOKEN, WA_PHONE, GRAPH = "t", "1", "https://graph.invalid"
    berhenti = set()

    def __init__(self):
        self.alarm, self.jejak = [], []

    def sql(self, q, a):
        kena = a[1] in self.berhenti

        class H:
            def fetchone(_):
                return (1,) if kena else None

        return H()

    async def send_text(self, ke, teks):
        self.alarm.append((ke, teks))

    def jejak_keluar(self, badan, status, ob):
        self.jejak.append((badan["to"], status))


def antre(k, **x):
    S.put("outbox", k, {"tujuan": "+60" + k, "teks": "halo", "hari": "2026-12-26", "terkirim": False, **x})


dikirim = []


def kirim(p):
    dikirim.append(p["id"])
    return {"2": ("MATI", "400"), "3": ("TAK_PASTI", "ReadTimeout")}.get(p["id"], ("OK", ""))


b = Bot()
antre("1", template={"nama": "promo", "bahasa": "id"}, teks="")
antre("2")
antre("3")
antre("4", status="TAK_PASTI")
S.put("outbox", "5", {"tujuan": "+605", "teks": "x", "hari": "2026-12-01", "terkirim": True, "hasil": "TERKIRIM"})
S.put("outbox", "6", {"tujuan": "+606", "teks": "x", "hari": "2026-12-01", "terkirim": True, "hasil": "GAGAL"})
asyncio.run(sambung.kirim_antrean(Core, b, "t", pengirim=kirim))
asyncio.run(sambung.kirim_antrean(Core, b, "t", pengirim=kirim))
cek(sorted(dikirim) == ["1", "2", "3"], "tiap pesan antre dikirim tepat sekali; TAK_PASTI dan catatan lama tidak diulang")
cek([O.status(S.get("outbox", k)) for k in "123456"] == ["TERKIRIM", "MATI", "TAK_PASTI", "TAK_PASTI", "TERKIRIM", "MATI"],
    "status akhir benar; gagal tidak ditandai terkirim")
cek(len(b.alarm) == 1 and "2=MATI" in b.alarm[0][1] and "3=TAK_PASTI" in b.alarm[0][1], "admin diberi tahu sekali")

#  pengirim asli: templat tetap templat, opt-out bot dihormati, jejak tercatat
badan = []


class R:
    status_code, text = 200, ""


import httpx  # noqa: E402

asli, httpx.post = httpx.post, lambda url, **kw: (badan.append((url, kw["json"])), R())[1]
try:
    kirim_asli = sambung._pengirim(b, "t")
    cek(kirim_asli({"id": "7", "tujuan": "+607", "teks": "", "template": {"nama": "promo", "bahasa": "id"}}) == ("OK", ""),
        "pengirim asli berhasil")
    cek(badan[0][0] == "https://graph.invalid/1/messages" and badan[0][1]["template"]["name"] == "promo" and "text" not in badan[0][1],
        "kampanye templat tidak menjadi teks kosong")
    b.berhenti = {"608"}
    cek(kirim_asli({"id": "8", "tujuan": "+608", "teks": "x"}) == ("MATI", "OPT_OUT") and len(badan) == 1, "opt-out tidak dikirimi")
    cek(b.jejak == [("607", "TERKIRIM")], "jejak pesan keluar tercatat")
finally:
    httpx.post = asli

