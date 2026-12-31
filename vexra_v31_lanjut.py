"""v30: versi KECIL (stdlib) dari KAN, PINN, graf, world model, self-play, Kelly, bahasa 50 negara.
Semua MODE SARAN: tidak mengubah harga/kredit sendiri. Data kurang = tidak menjawab."""

from vexra_v31_mesin import limit_dari_riwayat
import os
import re
import json
import random
import math
import vexra_v31_base as v


def kan_fit(X, y, knot=6, epoch=400, lr=0.3):
    """KAN aditif 1 lapis: f(x)=b+sum_p phi_p(x_p), phi = spline linear (basis topi)."""
    if len(y) < 30:
        raise ValueError("data kurang dari 30")
    lo, hi = [min(c) for c in zip(*X)], [max(c) for c in zip(*X)]

    def basis(x, p):
        u = min(1, max(0, (x - lo[p]) / ((hi[p] - lo[p]) or 1))) * (knot - 1)
        i = min(int(u), knot - 2)
        return i, u - i

    W = [[0.0] * knot for _ in lo]
    b = sum(y) / len(y)

    def f(x):
        return b + sum(
            W[p][i] * (1 - a) + W[p][i + 1] * a for p in range(len(lo)) for i, a in [basis(x[p], p)]
        )

    for _ in range(epoch):
        for x, t in zip(X, y):
            e = t - f(x)
            for p in range(len(lo)):
                i, a = basis(x[p], p)
                W[p][i] += lr * e * (1 - a) / len(lo)
                W[p][i + 1] += lr * e * a / len(lo)
    return f


def pinn_fit(data, k, T, deg=5, lam=1.0):
    """Physics-informed: min sum(N(t)-y)^2 + lam*sum(N'(t)+kN(t))^2, N polinomial (bukan jaringan saraf)."""
    rows = [([(t / T) ** j for j in range(deg + 1)], y) for t, y in data]
    for c in (i / 20 for i in range(21)):
        rows.append(
            (
                [
                    lam**0.5 * ((j * c ** (j - 1) / T if j else 0) + k * c**j)
                    for j in range(deg + 1)
                ],
                0.0,
            )
        )
    n = deg + 1
    M = [
        [sum(r[i] * r[j] for r, _ in rows) + (1e-9 if i == j else 0) for j in range(n)]
        + [sum(r[i] * y for r, y in rows)]
        for i in range(n)
    ]
    for i in range(n):
        for j in range(i + 1, n):
            f = M[j][i] / M[i][i]
            M[j] = [a - f * b for a, b in zip(M[j], M[i])]
    w = [0.0] * n
    for i in reversed(range(n)):
        w[i] = (M[i][n] - sum(M[i][j] * w[j] for j in range(i + 1, n))) / M[i][i]
    return lambda t: sum(a * (t / T) ** j for j, a in enumerate(w))


def graf_risiko(edges, awal, alpha=0.85, iterasi=200):
    """Penyebaran risiko dari akun buruk yang sudah diketahui: PageRank terpersonalisasi, iterasi r = a*T*r + (1-a)*d
    (Gyongyi dkk, TrustRank, VLDB 2004; a=0.85 nilai baku PageRank), di sini benihnya akun BURUK.
    edges: pasangan tak berarah (berbagi rekening/alamat/telepon). awal: {akun: bobot risiko >0}.
    Hasil 0..1 relatif terhadap akun paling berisiko. Ini skor urutan pemeriksaan, bukan peluang penipuan."""
    if not 0 < alpha < 1:
        raise ValueError("alpha di (0,1)")
    A = {}
    for a, b in edges:
        if a != b:
            A.setdefault(a, set()).add(b)
            A.setdefault(b, set()).add(a)
    for k in awal:
        A.setdefault(k, set())
    if any(v < 0 for v in awal.values()):
        raise ValueError("bobot awal tidak boleh negatif")
    total = sum(awal.values())
    if total <= 0:
        return {k: 0.0 for k in A}
    d = {k: awal.get(k, 0) / total for k in A}
    r = dict(d)
    for _ in range(iterasi):
        #  simpul tanpa tetangga mengembalikan massanya ke benih
        hilang = sum(r[k] for k in A if not A[k])
        baru = {
            k: (1 - alpha) * d[k] + alpha * (hilang * d[k] + sum(r[m] / len(A[m]) for m in A[k]))
            for k in A
        }
        selesai = sum(abs(baru[k] - r[k]) for k in A) < 1e-12
        r = baru
        if selesai:
            break
    puncak = max(r.values())
    return {k: v / puncak for k, v in r.items()}


def audit_aliran(transaksi, maks_panjang=6, jendela_hari=90, rasio_balik=0.8):
    """Tanda bahaya pada aliran dana. transaksi: dict {dari, ke, jumlah, hari, pembeli?, invois?}.
    1) putaran: dana kembali ke pengirim awal lewat <=maks_panjang langkah, berurutan waktu, dalam jendela, dan
       jumlah terkecil >= rasio_balik x terbesar.  2) pihak_ketiga: pembayar bukan pembeli pada invois.
    3) tanpa_invois. Pola 2 dan 3 tercantum di studi kasus pencucian uang berbasis dagang US Treasury (2006);
    ambang pola 1 adalah pilihan operasional, bukan standar. Temuan = bahan periksa manual, bukan vonis."""
    keluar = {}
    for i, t in enumerate(transaksi):
        if t["jumlah"] <= 0:
            raise ValueError("jumlah harus > 0")
        keluar.setdefault(t["dari"], []).append(i)
    putaran = []

    def telusur(awal_i, jalur, dilewati) -> None:
        a, z = transaksi[awal_i], transaksi[jalur[-1]]
        if z["ke"] == a["dari"]:
            j = [transaksi[i]["jumlah"] for i in jalur]
            if min(j) >= rasio_balik * max(j):
                putaran.append(
                    {
                        "akun": [transaksi[i]["dari"] for i in jalur],
                        "transaksi": list(jalur),
                        "jumlah_min": min(j),
                    }
                )
            return
        if len(jalur) >= maks_panjang or len(putaran) >= 1000:
            return
        for i in keluar.get(z["ke"], []):
            u = transaksi[i]
            if (
                i in jalur
                or u["ke"] in dilewati
                or not z["hari"] <= u["hari"] <= a["hari"] + jendela_hari
            ):
                continue
            if (u["hari"], i) < (a["hari"], awal_i):
                continue  # tiap putaran dihitung sekali, dari transaksi paling awal
            telusur(awal_i, jalur + [i], dilewati | {u["ke"]})

    for i, t in enumerate(transaksi):
        if t["dari"] != t["ke"]:
            telusur(i, [i], {t["ke"]})
    return {
        "putaran": putaran,
        "pihak_ketiga": [
            i for i, t in enumerate(transaksi) if t.get("pembeli") and t["pembeli"] != t["dari"]
        ],
        "tanpa_invois": [i for i, t in enumerate(transaksi) if "invois" in t and not t["invois"]],
        "terpotong": len(putaran) >= 1000,
    }


def world_model(riwayat, mulai, tujuan="PAID", langkah=10):
    """Model dunia Markov: P(s'|s) dari riwayat tahap; hasil = peluang sampai tujuan dalam H langkah."""
    if len(riwayat) < 30:
        raise ValueError("percakapan kurang dari 30")
    C = {}
    for h in riwayat:
        for a, b in zip(h, h[1:]):
            C.setdefault(a, {})
            C[a][b] = C[a].get(b, 0) + 1
    V = {tujuan: 1.0}
    for _ in range(langkah):
        V = {
            **{
                s: sum(n * V.get(t, 0) for t, n in d.items()) / sum(d.values())
                for s, d in C.items()
            },
            tujuan: 1.0,
        }
    return V.get(mulai, 0.0)


def self_play(harga, lantai, n=20000, seed=1):
    """Q-learning melawan pembeli SINTETIS (batas bayar acak). Aksi = persen potongan per ronde."""
    rng = random.Random(seed)
    aksi = [p for p in (0, 3, 6, 9) if harga * (1 - p / 100) >= lantai] or [0]
    Q = {(r, a): 0.0 for r in range(3) for a in aksi}
    for i in range(n):
        batas = rng.uniform(harga * 0.85, harga * 1.05)
        for r in range(3):
            a = (
                rng.choice(aksi)
                if rng.random() < max(0.05, 1 - i / (n * 0.7))
                else max(aksi, key=lambda x: Q[r, x])
            )
            tawar = harga * (1 - a / 100)
            jadi = tawar <= batas
            target = (
                tawar - lantai if jadi else (0.9 * max(Q[r + 1, x] for x in aksi) if r < 2 else 0)
            )
            Q[r, a] += 0.02 * (target - Q[r, a])
            if jadi:
                break
    return [max(aksi, key=lambda x: Q[r, x]) for r in range(3)]


def skenario_kurs(S0, mu, sig, lam, jm, js, T=1 / 12, n=5000, seed=1):
    """Monte Carlo jump-diffusion Merton -> ES 95% kenaikan biaya kurs."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        J = 0.0
        t = rng.expovariate(lam) if lam else T + 1
        while t <= T:
            J += rng.gauss(jm, js)
            t += rng.expovariate(lam)
        out.append(
            S0 * math.exp((mu - sig * sig / 2) * T + sig * T**0.5 * rng.gauss(0, 1) + J) - S0
        )
    out.sort()
    ekor = out[int(0.95 * n) :]
    return sum(ekor) / len(ekor)


#  kode telepon:bahasa
NEGARA = dict(
    x.split(":")
    for x in (
        "60:ms 65:en 62:id 66:th 84:vi 63:tl 673:ms 855:km 86:zh 852:zh 886:zh 81:ja 82:ko 91:hi 92:ur 880:bn 94:si "
        "971:ar 966:ar 974:ar 965:ar 90:tr 20:ar 212:ar 234:en 254:sw 233:en 27:en 44:en 353:en 33:fr 49:de 31:nl 32:nl 34:es 351:pt 39:it 41:de 43:de 48:pl "
        "46:sv 47:no 45:da 358:fi 1:en 52:es 55:pt 61:en 64:en 54:es"
    ).split()
)


def bahasa(nomor):
    n = re.sub(r"\D", "", str(nomor))
    return next((NEGARA[n[:i]] for i in (3, 2, 1) if n[:i] in NEGARA), "en")


async def multibahasa(lanjut, s, pesan, fakta):
    import vexra_v31_akal as akal

    lang = bahasa(s.buyer_id)
    if (
        os.getenv("VEXRA_MULTIBAHASA") == "1"
        and lang not in ("ms", "id")
        and v.LLM_KEY
        and fakta
    ):
        r = await akal.api(
            f"Terjemahkan FAKTA ke bahasa berkode '{lang}', sopan, meniru gaya pelanggan. Angka, kode, alamat tidak boleh berubah. Balas teksnya saja.",
            [
                {
                    "role": "user",
                    "content": json.dumps(
                        {"pelanggan": pesan, "FAKTA": fakta}, ensure_ascii=False
                    ),
                }
            ],
        )
        t = "\n".join(
            b.get("text", "") for b in (r or {}).get("content", []) if b.get("type") == "text"
        ).strip()

        def nums(x):
            return sorted(re.findall(r"\d+(?:\.\d+)?", x))

        if t and nums(t) == nums(" ".join(fakta)):
            return [t]
    return await lanjut(s, pesan, fakta)


def pasang(app=None) -> None:
    if app is None:
        return
    import hmac
    from fastapi import Request, HTTPException

    F = {
        "graf": graf_risiko,
        "dunia": world_model,
        "selfplay": self_play,
        "kurs": skenario_kurs,
        "kredit": limit_dari_riwayat,
        "kan": lambda X, y, uji: [kan_fit(X, y)(u) for u in uji],
        "pinn": lambda data, k, T, uji: [pinn_fit(data, k, T)(t) for t in uji],
    }

    @app.post("/omega/riset/{nama}")
    async def riset(nama: str, request: Request):
        k = os.getenv("ADMIN_API_KEY", "")
        if not k or not hmac.compare_digest(
            request.headers.get("x-api-key", "").encode(), k.encode()
        ):
            raise HTTPException(401)
        body = await request.body()
        if nama not in F or len(body) > 8000:
            raise HTTPException(400)
        a = json.loads(body)
        if nama in ("selfplay", "kurs"):
            a = a[:2] if nama == "selfplay" else a[:6]
        try:
            return {"mode": "saran", "hasil": F[nama](*a)}
        except Exception as e:
            raise HTTPException(400, str(e)[:80]) from e

