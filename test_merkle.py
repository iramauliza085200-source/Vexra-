"""Pohon Merkle RFC 6962: vektor jawaban-tetap Google certificate-transparency (merkle_tree_test.cc, via Chromium
net/cert/ct_log_verifier_unittest.cc), uji menyeluruh ukuran pohon 0-64, dan serangan yang wajib ditolak. Tanpa database."""

import vexra_v31_merkle as M

H = bytes.fromhex
DATA = [
    H(x)
    for x in (
        "",
        "00",
        "10",
        "2021",
        "3031",
        "40414243",
        "5051525354555657",
        "606162636465666768696a6b6c6d6e6f",
    )
]
DAUN = [
    "6e340b9cffb37a989ca544e6bb780a2c78901d3fb33738768511a30617afa01d",
    "96a296d224f285c67bee93c30f8a309157f0daa35dc5b87e410b78630a09cfc7",
    "0298d122906dcfc10892cb53a73992fc5b9f493ea4c9badb27b791b4127a7fe7",
    "07506a85fd9dd2f120eb694f86011e5bb4662e5c415a62917033d4a9624487e7",
    "bc1a0643b12e4d2d7c77918f44e0f4f79a838b6cf9ec5b5c283e1f4d88599e6b",
    "4271a26be0d8a84f0bd54c8c302e7cb3a3b5d1fa6780a40bcce2873477dab658",
    "b08693ec2e721597130641e8211e7eedccb4c26413963eee6c1e2ed16ffb1a5f",
    "46f6ffadd3d06a09ff3c5860d2755c8b9819db7df44251788c7d8e3180de8eb1",
]
AKAR = [
    "6e340b9cffb37a989ca544e6bb780a2c78901d3fb33738768511a30617afa01d",
    "fac54203e7cc696cf0dfcb42c92a1d9dbaf70ad9e621f4bd8d98662f00e3c125",
    "aeb6bcfe274b70a14fb067a5e5578264db0fa9b51af5e0ba159158f329e06e77",
    "d37ee418976dd95753c1c73862b9398fa2a2cf9b4ff0fdfe8b30cd95209614b7",
    "4e3bbb1f7b478dcfe71fb631631519a3bca12c9aefca1612bfce4c13a86264d4",
    "76e67dadbcdf1e10e1b74ddc608abd2f98dfb16fbce75277b5232a127f2087ef",
    "ddb89be403809e325750d3d263cd78929c2942b7942a34b77e122c9594a74c8c",
    "5dc9da79a70659a9ad559cb701ded9a2ab9d823aad2f4960cfe370eff4604328",
]
INKLUSI = [
    (0, 1, []),
    (
        0,
        8,
        [
            DAUN[1],
            "5f083f0a1a33ca076a95279832580db3e0ef4584bdff1f54c8a360f50de3031e",
            "6b47aaf29ee3c2af9af889bc1fb9254dabd31177f16232dd6aab035ca39bf6e4",
        ],
    ),
    (5, 8, [DAUN[4], "ca854ea128ed050b41b35ffc1b87b8eb2bde461e9e3b5596ece6b9d5975a0ae0", AKAR[3]]),
    (2, 3, [AKAR[1]]),
    (1, 5, [DAUN[0], "5f083f0a1a33ca076a95279832580db3e0ef4584bdff1f54c8a360f50de3031e", DAUN[4]]),
]
KONSISTENSI = [
    (1, 1, []),
    (
        1,
        8,
        [
            DAUN[1],
            "5f083f0a1a33ca076a95279832580db3e0ef4584bdff1f54c8a360f50de3031e",
            "6b47aaf29ee3c2af9af889bc1fb9254dabd31177f16232dd6aab035ca39bf6e4",
        ],
    ),
    (
        6,
        8,
        [
            "0ebc5d3437fbe2db158b9f126a1d118e308181031d0a949f8dededebc558ef6a",
            "ca854ea128ed050b41b35ffc1b87b8eb2bde461e9e3b5596ece6b9d5975a0ae0",
            AKAR[3],
        ],
    ),
    (2, 5, ["5f083f0a1a33ca076a95279832580db3e0ef4584bdff1f54c8a360f50de3031e", DAUN[4]]),
]

#  1. vektor jawaban-tetap
assert (
    M.KOSONG.hex() == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    and M.akar([]) == M.KOSONG
)
assert [M.hash_daun(d).hex() for d in DATA] == DAUN, "hash daun"
assert [M.akar(DATA[: i + 1]).hex() for i in range(8)] == AKAR, "akar ukuran 1..8"
for i, n, p in INKLUSI:
    bp = [H(x) if isinstance(x, str) else x for x in p]
    assert M.bukti_inklusi(DATA[:n], i) == bp, ("bukti inklusi", i, n)
    assert M.verifikasi_inklusi(DATA[i], i, n, bp, H(AKAR[n - 1])), ("verifikasi inklusi", i, n)
for a, b, p in KONSISTENSI:
    bp = [H(x) if isinstance(x, str) else x for x in p]
    assert M.bukti_konsistensi(DATA[:b], a) == bp, ("bukti konsistensi", a, b)
    assert M.verifikasi_konsistensi(a, b, H(AKAR[a - 1]), H(AKAR[b - 1]), bp), (
        "verifikasi konsistensi",
        a,
        b,
    )

#  2. serangan: duplikasi daun dan preimage-kedua (daun menyamar jadi simpul)
d = [f"o{i}".encode() for i in range(7)]
assert M.akar(d + [d[-1]]) != M.akar(d), "duplikasi daun harus mengubah akar"
a, b = M.hash_daun(b"a"), M.hash_daun(b"b")
assert M.akar([b"\x01" + a + b]) != M.akar([b"a", b"b"]), (
    "daun berisi pra-gambar simpul tidak boleh sama dengan pohon dua daun"
)
assert M.akar([b"a", b"b"]) != M.akar([b"b", b"a"]), "urutan penting"

#  3. menyeluruh ukuran 0..64: tiap bukti sah HANYA untuk daun, indeks, ukuran, dan akar yang benar
X = M.hash_daun(b"salah")
for n in range(0, 65):
    dt = [bytes([i]) for i in range(n)]
    r = M.akar(dt)
    for i in range(n):
        p = M.bukti_inklusi(dt, i)
        assert M.verifikasi_inklusi(dt[i], i, n, p, r), ("inklusi", n, i)
        assert not M.verifikasi_inklusi(b"x", i, n, p, r), "daun salah"
        assert not M.verifikasi_inklusi(dt[i], i, n, p, X), "akar salah"
        for i2 in {i - 1, i + 1, i ^ 2, i // 2}:
            if i2 != i:
                assert not M.verifikasi_inklusi(dt[i], i2, n, p, r), ("indeks salah", n, i, i2)
        #  ukuran tidak diautentikasi bukti; yang mengikatnya adalah akar bertanda tangan (checkpoint)
        for n2 in {n * 2, n // 2}:
            if n2 != n:
                assert not M.verifikasi_inklusi(dt[i], i, n2, p, r), (
                    "tinggi pohon salah",
                    n,
                    i,
                    n2,
                )
        for j in range(len(p)):
            assert not M.verifikasi_inklusi(dt[i], i, n, p[:j] + [X] + p[j + 1 :], r), (
                "satu simpul diganti"
            )
        assert not M.verifikasi_inklusi(dt[i], i, n, p + [X], r) and not M.verifikasi_inklusi(
            dt[i], i, n, [X] + p, r
        ), "simpul tambahan"
        if p:
            assert not M.verifikasi_inklusi(dt[i], i, n, p[:-1], r), "simpul kurang"
    for m in range(0, n + 1):
        rm, p = M.akar(dt[:m]), M.bukti_konsistensi(dt, m)
        assert M.verifikasi_konsistensi(m, n, rm, r, p), ("konsistensi", m, n)
        if not p:
            continue
        assert not M.verifikasi_konsistensi(m, n, X, r, p) and not M.verifikasi_konsistensi(
            m, n, rm, X, p
        ), "akar salah"
        assert not M.verifikasi_konsistensi(m, n, r, rm, p), "akar lama dan baru ditukar"
        assert not M.verifikasi_konsistensi(m, n, rm, r, []), "bukti kosong"
        assert not M.verifikasi_konsistensi(m, n, rm, r, p + [X]) and not M.verifikasi_konsistensi(
            m, n, rm, r, [X] + p
        ), "simpul tambahan"
        assert not M.verifikasi_konsistensi(m, n, rm, r, p[:-1]), "simpul kurang"
        for j in range(len(p)):
            assert not M.verifikasi_konsistensi(m, n, rm, r, p[:j] + [X] + p[j + 1 :]), (
                "satu simpul diganti"
            )
        for m2 in {m - 1, m + 1, m ^ 2}:
            if 0 <= m2 != m:
                assert not M.verifikasi_konsistensi(m2, n, rm, r, p), (
                    "ukuran lama salah",
                    m,
                    m2,
                    n,
                )
        for n2 in {n * 2, n // 2}:
            if n2 != n:
                assert not M.verifikasi_konsistensi(m, n2, rm, r, p), (
                    "ukuran baru salah",
                    m,
                    n,
                    n2,
                )

#  4. perilaku tepi
assert not M.verifikasi_konsistensi(2, 1, M.KOSONG, M.KOSONG, []), "pohon tidak boleh menyusut"
assert not M.verifikasi_konsistensi(1, 2, M.akar(DATA[:1]), M.akar(DATA[:2]), []), (
    "ukuran beda: bukti tidak boleh kosong"
)
assert M.verifikasi_konsistensi(
    0, 5, M.KOSONG, M.akar(DATA[:5]), []
) and not M.verifikasi_konsistensi(0, 5, X, M.akar(DATA[:5]), [])
for f in (
    lambda: M.bukti_inklusi([], 0),
    lambda: M.bukti_inklusi(DATA, 8),
    lambda: M.bukti_konsistensi(DATA, 9),
):
    try:
        f()
        raise SystemExit("harus gagal")
    except ValueError:
        pass
print(
    "LULUS merkle: vektor Google CT (akar 1-8, bukti inklusi dan konsistensi), ukuran 0-64 menyeluruh, serangan ditolak"
)

