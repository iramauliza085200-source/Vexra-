"""Regresi: pesan yang gagal diproses tidak hilang; dicoba ulang dan menyerah dengan suara, bukan diam-diam."""

import os
import time
import asyncio

os.environ.update(VEXRA_DEV="1", DEBOUNCE_SEC="0")
import vexra_v31_base as v


def cek(c, m) -> None:
    if not c:
        raise AssertionError(m)
    print("PASS", m)


k = f"u{time.time_ns()}:60177"


def antre():
    return v.sql("SELECT COUNT(*) FROM pesan_tunggu WHERE k=%s", (k,)).fetchone()[0]


asli, kabar, dapat = v.process, [], []


async def rusak(*a) -> None:
    raise RuntimeError("database sedang terkunci")


async def baik(*a) -> None:
    dapat.append(a[2])


async def catat(to, teks, *a, **kw) -> None:
    kabar.append(teks)


v.send_text.alihkan(catat)
v.ADMINS = ["60999"]


async def main() -> None:
    v.tampung_pesan(k, dict(text="mau pesan 5", bill=None, sha=None, eid="e1", name=""))
    v.process = rusak
    await v.flush(*k.split(":"), k)
    cek(antre() == 1, "gagal diproses: pesan tetap di antrean")
    v.process = baik
    await v.flush(*k.split(":"), k)
    cek(dapat == ["mau pesan 5"] and antre() == 0, "percobaan berikutnya berhasil, tepat sekali")
    v.tampung_pesan(k, dict(text="racun", bill=None, sha=None, eid="e2", name=""))
    v.process = rusak
    kabar.clear()
    for _ in range(5):
        await v.flush(*k.split(":"), k)
    cek(
        antre() == 0 and any("MENYERAH" in x and "racun" in x for x in kabar),
        "setelah 3 kali gagal: admin menerima isi pesannya",
    )


asyncio.run(main())
v.process = asli
print("LULUS pesan utuh")

