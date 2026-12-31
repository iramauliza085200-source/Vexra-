"""Database lambat (sinkron) di aplikasi tidak boleh menahan loop server. Tanpa database."""

import asyncio
import time
import vexra_v31

jejak = []


async def app(scope, receive, send) -> None:
    if scope["type"] == "lifespan":
        await receive()

        async def latar() -> None:
            time.sleep(1)
            jejak.append("latar")  # tugas latar yang memblokir

        t = asyncio.create_task(latar())
        await send({"type": "lifespan.startup.complete"})
        await receive()
        await t
        await send({"type": "lifespan.shutdown.complete"})
        return
    if scope["path"] == "/lambat":
        time.sleep(1)  # meniru kueri sinkron 1 detik
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


g = vexra_v31.Guarded(app, rate=100, burst=100)


async def minta(path):
    out = []

    async def rx():
        return {"type": "http.request", "body": b""}

    async def tx(m) -> None:
        out.append(m)

    await g({"type": "http", "path": path, "client": ("1.1.1.1", 1), "headers": []}, rx, tx)
    return out[0]["status"]


async def utama() -> None:
    masuk, keluar = asyncio.Queue(), asyncio.Queue()
    hidup = asyncio.create_task(g({"type": "lifespan"}, masuk.get, keluar.put))
    await masuk.put({"type": "lifespan.startup"})
    await keluar.get()
    lambat = asyncio.create_task(minta("/lambat"))
    t0 = time.time()
    await asyncio.sleep(0.1)
    assert await minta("/v31/healthz") == 200
    detak = time.time() - t0
    assert detak < 0.5, f"loop server tertahan {detak:.2f} dtk"
    assert await lambat == 200
    await masuk.put({"type": "lifespan.shutdown"})
    await keluar.get()
    await hidup
    assert jejak == ["latar"]
    print(
        f"LULUS loop server: healthz terjawab {detak * 1000:.0f} ms (termasuk jeda 100 ms) saat database lambat"
    )


asyncio.run(utama())

