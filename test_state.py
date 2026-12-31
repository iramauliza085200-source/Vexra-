"""State bersama: kunci lintas worker, penggabungan pesan, batas laju API."""

import os
import asyncio
import time

os.environ.update(VEXRA_DEV="1", VEXRA_DB=":memory:", VEXRA_V26_DB=":memory:", V26_RATE="3")
import vexra_v31_base as v
import vexra_v31_core as core

assert v.ambil_sewa("k", "w1") and not v.ambil_sewa("k", "w2")
v.lepas_sewa("k", "w1")
assert v.ambil_sewa("k", "w2", -1) and v.ambil_sewa("k", "w3")
for x in ("a", "b"):
    v.tampung_pesan("t:1", {"text": x})
assert v.ambil_pesan("t:1", 60) == []
r = v.ambil_pesan("t:1", 0)
assert [p["text"] for *_, p in r] == ["a", "b"] and len(v.ambil_pesan("t:1", 0)) == 2
v.buang_pesan([x[0] for x in r])
assert v.ambil_pesan("t:1", 0) == []
urut = []


async def kerja(n) -> None:
    async with v.lock_for("t:2"):
        urut.append(n)
        await asyncio.sleep(0.05)
        urut.append(n)


async def utama() -> None:
    await asyncio.gather(kerja(1), kerja(2))


asyncio.run(utama())
assert urut in ([1, 1, 2, 2], [2, 2, 1, 1])
assert [core.allow("rahasia") for _ in range(5)] == [True, True, True, False, False]
print("LULUS state")

#  ujung ke ujung: dua pesan beruntun digabung dan diproses satu kali
dapat = []


async def catat_proses(t, s, teks, *a) -> None:
    dapat.append(teks)


v.process, v.DEBOUNCE = catat_proses, 0.05


async def chat() -> None:
    for i, teks in enumerate(("halo", "nak order")):
        await v.handle("t", {"from": "601", "id": f"m{i}", "type": "text", "text": {"body": teks}})
    await asyncio.gather(*list(v.BG))


asyncio.run(chat())
assert dapat == ["halo nak order"], dapat
print("LULUS ujung-ke-ujung")

