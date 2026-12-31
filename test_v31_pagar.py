"""Tes pagar ASGI, eksekusi komponen, dan bentrok nama. Jalankan: python test_v31_pagar.py"""

import asyncio
import json
import vexra_v31 as v
import vexra_v31_mesin1_api as api


async def app(scope, receive, send) -> None:
    while (await receive()).get("more_body"):
        pass
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b""})


def minta(g, headers=(), potongan=(b"{}",), ip="1.1.1.1"):
    masuk = [
        {"type": "http.request", "body": b, "more_body": i < len(potongan) - 1}
        for i, b in enumerate(potongan)
    ]
    keluar = []

    async def rx():
        return masuk.pop(0)

    async def tx(m) -> None:
        keluar.append(m)

    asyncio.run(
        g(
            {
                "type": "http",
                "path": "/x",
                "client": (ip, 1),
                "headers": [(a.encode(), b.encode()) for a, b in headers],
            },
            rx,
            tx,
        )
    )
    return keluar[0]["status"]


g = v.Guarded(app, max_body=10, rate=0, burst=100)
assert minta(g) == 200
assert minta(g, potongan=(b"x" * 6, b"x" * 6)) == 413, "badan chunked harus dibatasi"
assert minta(g, [("content-length", "abc")]) == 400
g = v.Guarded(app, rate=0, burst=3)
assert [minta(g, [("x-api-key", f"acak{i}")]) for i in range(5)] == [200] * 3 + [429] * 2, (
    "ganti kunci tidak boleh lolos pembatas"
)
assert all(
    n.startswith("m1_") for n, f in vars(api).items() if callable(f) and not n.startswith("_")
), "adaptor hanya boleh ekspor m1_*"
v._load()
assert not [k for k, (m, f) in v._FN.items() if k.startswith("m1_") and m != "mesin1_api"]
for n, body in ((15, {"fungsi_ke": 99}), (15, []), (15, {"args": 5}), (99, {})):
    assert v.jalankan(n, body)[0] in (404, 422)


def m1(n, *a, ke="m1_", **k):
    fs = next(r for r in v.REG if r[0] == n)[2]
    i = next(i for i, f in enumerate(fs) if f.startswith(ke))
    kode, isi = v.jalankan(n, {"fungsi_ke": i, "args": list(a), "kwargs": k})
    assert kode == 200, (n, kode, isi)
    json.dumps(isi, allow_nan=False)
    return isi


m1(3, [[1, 0]] * 5)
m1(15, 200)
m1(18, 2, [0, 1, 1, 3])
m1(21, [0.5, 0.5], [0.5, 0.5], [[0, 1], [1, 0]])
m1(28, [[1, 2, 3, 4, 5], [2, 1, 4, 3, 6]])
m1(36, list(range(100)), [i % 7 for i in range(100)], [1, 2])
m1(37, episode=20)
m1(42, 30, 0.5, 100, 0.03, 1)
m1(45, 5, 1, 3, 0.5, [[2, 0.5], [4, 0.5]], 2)
m1(48, 1.1, 1.05, 0.5, 0.03, 0.01, 0.1)
m1(49, [[0.04, 0], [0, 0.09]])
m1(50, {"a": ["d", "b"], "b": ["d", "b"], "c": ["d", "b"]})
assert (
    v.jalankan(
        48,
        {
            "fungsi_ke": len(next(r for r in v.REG if r[0] == 48)[2]) - 1,
            "args": [99, 1.1, 1.05, 0.5, 0.03, 0.01],
        },
    )[0]
    == 422
)
print("PASS pagar + registri MESIN-1")

