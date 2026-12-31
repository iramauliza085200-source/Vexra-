"""VEXRA v31 keputusan: komponen blueprint + kausal dipakai sebagai keputusan bisnis berpagar. Semua keluaran = SARAN (tidak mengeksekusi apa pun).
Rute (butuh x-api-key = ADMIN_API_KEY): GET /v30/keputusan, POST /v30/keputusan/{nama} (JSON kwargs), GET /v30/jejak. Tes: python vexra_v31_keputusan.py --selftest"""

import os
import json
import hmac
import time
import sys
import random
import collections
from math import sqrt, log, exp, sin, pi
import vexra_v31_blueprint as B
import vexra_v31_kausal as K

JEJAK = collections.deque(maxlen=500)


def _out(keputusan, alasan, komponen, **pagar):
    return {
        "mode": "saran",
        "keputusan": keputusan,
        "alasan": alasan,
        "komponen": komponen,
        "pagar": pagar,
    }


def _perlu(ok, pesan) -> None:
    if not ok:
        raise ValueError(pesan)


def _surv(riwayat, fitur, t):
    _perlu(
        len(riwayat) >= 30 and sum(r[1] for r in riwayat) >= 10,
        "butuh >=30 riwayat dengan >=10 kejadian",
    )
    m = K.cox_ph([r[0] for r in riwayat], [r[1] for r in riwayat], [list(r[2]) for r in riwayat])
    return K.cox_survival(m, list(fitur), t)


def harga(sampel_nilai, biaya, harga_sekarang, margin=0.15, batas_ubah=0.15):
    """Harga dari sampel nilai pembeli (Myerson), dijepit lantai margin dan batas ubah per langkah."""
    _perlu(
        len(sampel_nilai) >= 20 and biaya > 0 and harga_sekarang > 0,
        "butuh >=20 sampel nilai, biaya>0, harga_sekarang>0",
    )
    r = B.myerson(sampel_nilai, biaya)["reserve"]
    lantai = biaya * (1 + margin)
    p = max(
        min(max(r, lantai), harga_sekarang * (1 + batas_ubah)),
        harga_sekarang * (1 - batas_ubah),
        lantai,
    )
    laba = (p - biaya) * sum(1 for v in sampel_nilai if v >= p) / len(sampel_nilai)
    return _out(
        round(p, 2),
        f"reserve Myerson {r:.2f}, lantai {lantai:.2f}, laba per pembeli {laba:.2f}",
        ["myerson"],
        lantai=round(lantai, 2),
        batas_ubah=batas_ubah,
    )


def menu_paket(tL, tH, pH, margin=0.15):
    """Dua paket kualitas-harga (screening). Paket di bawah margin dibuang."""
    s = B.screening(tL, tH, pH)
    menu = [(q, p) for q, p in s["menu"] if q > 0 and p >= (q * q / 2) * (1 + margin)]
    return _out(
        menu,
        f"laba harapan {s['laba']:.2f}; paket tipe rendah ditekan agar tipe tinggi tidak turun kelas",
        ["screening"],
        margin=margin,
    )


def tenggat_kredit(riwayat, fitur, opsi=(7, 14, 30, 45, 60), maks_risiko=0.1):
    """riwayat=[[hari_sampai_lunas, lunas(0/1), [fitur]]]. Cox: tenggat terpanjang dengan peluang belum lunas <= maks_risiko, selain itu tunai di muka."""
    ok = [(t, _surv(riwayat, fitur, t)) for t in opsi]
    ok = [(t, s) for t, s in ok if s <= maks_risiko]
    if not ok:
        return _out(
            "tunai di muka",
            "tak ada tenggat dengan risiko belum-lunas di bawah batas",
            ["cox_ph"],
            maks_risiko=maks_risiko,
        )
    t, s = max(ok)
    return _out(
        t, f"peluang belum lunas pada hari {t} = {s:.3f}", ["cox_ph"], maks_risiko=maks_risiko
    )


def risiko_churn(riwayat, fitur, jendela=30, ambang=0.5):
    """riwayat=[[hari_diam, churn(0/1), [fitur]]]. Kirim pengingat bila peluang churn dalam jendela >= ambang."""
    p = 1 - _surv(riwayat, fitur, jendela)
    return _out(
        "kirim pengingat" if p >= ambang else "tunggu",
        f"peluang churn {jendela} hari = {p:.3f}",
        ["cox_ph"],
        ambang=ambang,
    )


def efek_diskon(Y, T, X, biaya_per_unit):
    """Double ML: efek tiap unit diskon terhadap nilai pesanan. Lanjut hanya bila batas bawah CI 95% menutup biaya."""
    _perlu(len(Y) >= 300 and len(Y) == len(T) == len(X), "butuh >=300 pengamatan")
    d = K.double_ml(Y, T, X)
    lo, hi = d["ci95"]
    kep = (
        "lanjutkan"
        if lo > biaya_per_unit
        else "hentikan"
        if hi < biaya_per_unit
        else "kumpulkan data lagi"
    )
    return _out(
        kep,
        f"efek {d['theta']:.3f} (CI {lo:.3f}..{hi:.3f}) vs biaya {biaya_per_unit}",
        ["double_ml"],
        n=len(Y),
    )


def lelang_slot(bid, ctr, reserve=0.0):
    """VCG: pemenang jujur-menawar, bayar per klik = eksternalitas."""
    ikut = [i for i, b in enumerate(bid) if b >= reserve]
    _perlu(ikut, "tak ada bid di atas reserve")
    h = B.vcg([bid[i] for i in ikut], ctr)
    return _out(
        {ikut[k]: v for k, v in h.items()},
        "VCG, tak ada insentif menawar palsu",
        ["vcg"],
        reserve=reserve,
    )


def konsensus_agen(skor, f=1, ambang=0.5):
    """Skor agen AI dirata-rata tahan-curang (trimmed mean). Agen kurang dari 3f+1 atau di bawah ambang = TOLAK (aman-gagal)."""
    r = B.byzantine(skor, f, "trim")
    if r is None:
        return _out("TOLAK", f"agen kurang dari {3 * f + 1}", ["byzantine"], f=f)
    med = B.byzantine(skor, f, "median")
    out = [i for i, s in enumerate(skor) if abs(s - med) > 0.35]
    return _out(
        "SETUJU" if r >= ambang else "TOLAK",
        f"trimmed mean {r:.3f}, median {med:.3f}",
        ["byzantine"],
        f=f,
        agen_menyimpang=out,
    )


def ramalan_permintaan(seri, langkah=7):
    """NG-RC (>=40 titik) atau Koopman linear; hasil dijepit 0..3x maksimum historis. Gagal numerik = rata-rata."""
    _perlu(len(seri) >= 12, "butuh >=12 titik")
    try:
        f = (
            B.ngrc(seri, 3, langkah)["prediksi"]
            if len(seri) >= 40
            else B.koopman(seri, 1, langkah)["prediksi"]
        )
    except ValueError:
        f = [sum(seri) / len(seri)] * langkah
    return _out(
        [round(min(max(x, 0.0), 3 * max(seri)), 2) for x in f],
        "ramalan rekursif multi-langkah",
        ["ngrc", "koopman"],
        batas_atas=3 * max(seri),
    )


def stok_optimal(stok, stok_maks, biaya, jual, sisa, skenario, tahap=3):
    """DP mundur multi-tahap (stok integer): berapa unit dipesan sekarang."""
    _perlu(0 <= stok <= stok_maks, "stok di luar 0..stok_maks")
    r = B.sddp(stok_maks, biaya, jual, sisa, [tuple(s) for s in skenario], tahap)
    return _out(
        r["kebijakan"][0][stok],
        f"nilai harapan {r['nilai'][stok]:.2f}",
        ["sddp"],
        stok_maks=stok_maks,
    )


def lindung_kurs(S, K_, T, rd, rf, vol, eksposur, maks_premi_persen=2.0):
    """Opsi call GK untuk eksposur utang valas. Beli opsi bila premi <= batas persen eksposur."""
    g = B.garman_kohlhagen(S, K_, T, rd, rf, vol)
    pr = g["harga"] / S * 100
    return _out(
        "beli opsi call" if pr <= maks_premi_persen else "pakai forward atau terima risiko",
        f"premi {pr:.2f}% eksposur, delta {g['delta']:.2f}, biaya total {g['harga'] * eksposur:.2f}",
        ["garman_kohlhagen"],
        maks_premi_persen=maks_premi_persen,
    )


def klaster_pemasok(titik, gap=None):
    """Banyak klaster stabil = 1 + jumlah interval H0 berumur panjang (persistent homology)."""
    _perlu(2 <= len(titik) <= 40, "butuh 2..40 titik")
    h0 = [d - b for b, d in K.persistent_homology(titik)["H0"] if d != float("inf")]
    med = sorted(h0)[len(h0) // 2]
    g = gap if gap is not None else 3 * med
    n = 1 + sum(1 for x in h0 if x > g)
    return _out(n, f"{n} klaster; ambang umur {g:.3f}", ["persistent_homology"], titik=len(titik))


def pilih_bundel(untung, biaya, anggaran, sinergi=()):
    """Pilih paket item: QUBO (penalti anggaran) lalu perbaikan layak, dibandingkan dengan serakah rasio; ambil yang terbaik dan selalu layak."""
    n = len(untung)
    _perlu(
        n >= 2 and len(biaya) == n and anggaran > 0 and min(biaya) > 0, "data bundel tidak lengkap"
    )
    lam = 2 * max(untung) / min(biaya) ** 2
    syn = {(min(i, j), max(i, j)): s for i, j, s in sinergi}
    nilai = lambda S: (
        sum(untung[i] for i in S) + sum(s for (i, j), s in syn.items() if i in S and j in S)
    )

    def ongkos(S):
        return sum(biaya[i] for i in S)

    a = [-untung[i] + lam * biaya[i] ** 2 - 2 * lam * anggaran * biaya[i] for i in range(n)]
    b = {
        (i, j): -syn.get((i, j), 0) + 2 * lam * biaya[i] * biaya[j]
        for i in range(n)
        for j in range(i + 1, n)
    }
    h = [a[i] / 2 + sum(v for (p, q), v in b.items() if i in (p, q)) / 4 for i in range(n)]
    z = B.qubo(h, [(i, j, v / 4) for (i, j), v in b.items()])["z"]
    S = {i for i in range(n) if z[i] == 1}
    while ongkos(S) > anggaran:
        S.discard(min(S, key=lambda i: untung[i] / biaya[i]))
    G = set()
    for i in sorted(range(n), key=lambda i: -untung[i] / biaya[i]):
        if ongkos(G) + biaya[i] <= anggaran:
            G.add(i)
    best = max((S, G), key=nilai)
    return _out(
        sorted(best),
        f"untung {nilai(best):.2f}, biaya {ongkos(best):.2f} dari {anggaran}",
        ["qubo"],
        anggaran=anggaran,
    )


def cincin_penipuan(edges, skor, ambang=0.6, min_ukuran=3):
    """edges = akun yang berbagi rekening/alamat; skor = {akun: 0..1}. Gugus terhubung berskor tinggi = TINJAU MANUAL (tak pernah blokir otomatis)."""
    P = {}

    def f(x):
        while P.setdefault(x, x) != x:
            x = P[x]
        return x

    for a, b in edges:
        P[f(a)] = f(b)
    G = {}
    for x in list(P):
        G.setdefault(f(x), []).append(x)
    pk = B.perkolasi([tuple(e) for e in edges], [1.0], 1)
    flag = []
    for m in G.values():
        rata = sum(skor.get(x, 0) for x in m) / len(m)
        if len(m) >= min_ukuran and rata >= ambang:
            flag.append({"akun": sorted(m, key=str), "skor_rata": round(rata, 3)})
    return _out(
        "TINJAU MANUAL" if flag else "aman",
        f"{len(flag)} gugus mencurigakan; ambang kritis jaringan {pk['pc']:.2f}",
        ["perkolasi"],
        blokir_otomatis=False,
        gugus=flag,
    )


def korelasi_sku(X):
    """X = N deret (SKU) x T waktu. Eigen korelasi di atas batas Marchenko-Pastur = faktor risiko bersama."""
    r = B.marchenko_pastur(X)
    k = r["sinyal"]
    return _out(
        f"{k} faktor bersama" if k else "tak ada faktor bersama",
        f"eigen terbesar {r['eigen'][0]:.2f} vs batas {r['batas'][1]:.2f}",
        ["marchenko_pastur"],
        faktor=k,
    )


def pilih_pemasok(bobot, U, arah=None, layak=None):
    """MAUT: peringkat pemasok. Yang tidak layak (sanksi, dokumen) dibuang SEBELUM penilaian."""
    layak = layak or [True] * len(U)
    idx = [i for i, ok in enumerate(layak) if ok]
    _perlu(len(idx) >= 1, "tak ada pemasok layak")
    r = B.maut(bobot, [U[i] for i in idx], arah)
    u = [idx[j] for j in r["urutan"]]
    return _out(
        u[0],
        f"urutan {u}, skor terbaik {max(r['skor']):.3f}",
        ["maut"],
        dibuang=[i for i in range(len(U)) if i not in idx],
    )


def kebijakan_dekat(p0, biaya, lam=1.0, kl_maks=1.0):
    """KL control: kebijakan baru tetap dekat kebiasaan p0. Bila KL melewati batas, pertahankan aksi p0 terkuat."""
    r = B.kl_control(p0, biaya, lam)
    if r["kl"] > kl_maks:
        return _out(
            p0.index(max(p0)),
            f"KL {r['kl']:.3f} > {kl_maks}, pertahankan kebiasaan",
            ["kl_control"],
            kl_maks=kl_maks,
        )
    return _out(
        r["pi"].index(max(r["pi"])),
        f"KL {r['kl']:.3f}, peluang {max(r['pi']):.2f}",
        ["kl_control"],
        kl_maks=kl_maks,
    )


def strategi_tawar(M, n=5000):
    """CFR: strategi campuran penawaran (baris) melawan respons terburuk (kolom) pada matriks hasil nol-jumlah."""
    r = B.cfr(M, n)
    return _out([round(p, 3) for p in r["baris"]], f"nilai game {r['nilai']:.3f}", ["cfr"], n=n)


def kas_aman(kas, batas, u, d, dt=0.1):
    """HJI 1D: kas x, kendali u (langkah manajemen), gangguan d (kejutan). Aman bila nilai viabilitas >= 0 di kas sekarang."""
    R = max(abs(kas - batas), 5.0) * 1.5
    xs = [batas - R + 2 * R * i / 40 for i in range(41)]
    h = B.hji(batas, xs, u, d, dt)
    v = h["V"][min(range(41), key=lambda i: abs(xs[i] - kas))]
    return _out("aman" if v >= 0 else "bahaya", f"nilai viabilitas {v:.3f}", ["hji"], batas=batas)


def aksi_chat(A, Bm, b, C, nama_aksi, gamma=4.0):
    """Active Inference: aksi percakapan dengan energi bebas harapan terendah (risiko + ambiguitas)."""
    r = B.active_inference(A, Bm, b, C, gamma)
    return _out(
        nama_aksi[r["aksi"]],
        f"G={[round(g, 3) for g in r['G']]}",
        ["active_inference"],
        gamma=gamma,
    )


def geser_distribusi(lama, baru, ambang=0.15):
    """Wasserstein-1 ternormalisasi rata-rata data lama: deteksi pergeseran pola (harga, nilai pesanan, lead time)."""
    _perlu(len(lama) >= 5 and len(baru) >= 5, "butuh >=5 titik per sampel")
    w = B.wasserstein(lama, baru) / max(abs(sum(lama) / len(lama)), 1e-9)
    return _out(
        "bergeser" if w > ambang else "stabil",
        f"W1 relatif {w:.3f} vs ambang {ambang}",
        ["wasserstein"],
        ambang=ambang,
    )


def pangsa_harga(harga, biaya, beta=2.0):
    """Mean-field logit: pangsa keseimbangan tiap tingkat harga dengan kongesti; keputusan = tingkat harga berpangsa terbesar."""
    r = B.mfg(harga, biaya, beta)
    m = r["populasi"]
    return _out(
        m.index(max(m)),
        f"pangsa {[round(x, 3) for x in m]}, residual {r['residual']:.1e}",
        ["mean_field"],
        konvergen=r["residual"] < 1e-4,
    )


def efek_ikut_ikutan(J, h, T=1.0):
    """Ising pada jaringan pembeli: magnetisasi tinggi = perilaku massal (ikut-ikutan) kuat."""
    m = B.ising(J, h, T)["magnetisasi"]
    return _out(
        "ikut-ikutan kuat" if abs(m) > 0.5 else "ikut-ikutan lemah",
        f"magnetisasi {m:.3f} pada suhu {T}",
        ["ising"],
        T=T,
    )


def alur_funnel(P, ambang=0.1):
    """Produksi entropi rantai Markov antar tahap funnel: besar = arus searah kuat, kecil = bolak-balik (macet/ragu)."""
    s = B.entropi_produksi(P)
    return _out(
        "searah kuat" if s > ambang else "bolak-balik",
        f"laju produksi entropi {s:.3f}",
        ["entropi_produksi"],
        ambang=ambang,
    )


def anomali_harga(seri, z=3.5):
    """Detail Haar level 1 + MAD robust: tandai pasangan titik dengan lonjakan tak wajar."""
    d = B.wavelet_detail(seri, 1)[0]
    med = sorted(abs(v) for v in d)[len(d) // 2]
    mad = max(med, 1e-9)
    idx = sorted(
        i for k, v in enumerate(d) if abs(v) / (mad / 0.6745) > z for i in (2 * k, 2 * k + 1)
    )
    return _out(
        "TINJAU" if idx else "wajar", f"{len(idx)} titik dicurigai", ["wavelet"], titik=idx, z=z
    )


def rencana_stok(stok, permintaan, jual, biaya, simpan, aksi, h=3, beam=80):
    """MPC horizon bergulir (beam search) dengan perkiraan permintaan per hari; kembalikan jumlah dipesan hari ini."""
    _perlu(len(permintaan) >= 1 and len(aksi) >= 1, "butuh perkiraan permintaan dan aksi")

    def f(s, a):
        t, x = s
        d = permintaan[min(t, len(permintaan) - 1)]
        terjual = min(x + a, d)
        sisa = x + a - terjual
        return (t + 1, sisa), jual * terjual - biaya * a - simpan * sisa

    r = B.mpc((0, stok), list(aksi), f, min(h, len(permintaan)), beam)
    return _out(r["aksi"], f"rencana {r['rencana']}, nilai {r['nilai']:.2f}", ["mpc"], h=h)


def rekonsiliasi_data(nilai, hubungan, tetap=(), ambang=0.01):
    """Berkas sel: samakan nilai antar sumber (ERP, faktur, bank) lewat hubungan (i,j,a,b) a*x_i=b*x_j; sisa inkonsistensi besar = konflik, tinjau manual."""
    r = B.sheaf(nilai, [tuple(e) for e in hubungan], tuple(tetap))
    return _out(
        "konsisten" if r["inkonsistensi"] <= ambang else "konflik",
        f"inkonsistensi {r['inkonsistensi']:.4f}",
        ["sheaf"],
        nilai=[round(v, 4) for v in r["x"]],
        ambang=ambang,
    )


def intent_pesan(contoh, teks, min_sim=0.25):
    """Hyperdimensional computing: klasifikasi niat pesan dari contoh; mirip kurang dari min_sim = serahkan ke manusia."""
    lab = B.hdc_klasifikasi(contoh, teks)
    sim = max(B.hdc(teks, c) for c in contoh[lab])
    return _out(
        lab if sim >= min_sim else "serahkan ke manusia",
        f"kemiripan terbaik {sim:.3f}",
        ["hdc"],
        min_sim=min_sim,
    )


def penawaran_beragam(kandidat, sampel_nilai, biaya, margin=0.1, n=1500):
    """MAP-Elites: arsip harga terbaik per tingkat harga (keragaman), selalu di atas lantai margin."""
    _perlu(len(sampel_nilai) >= 20, "butuh >=20 sampel nilai")
    lantai = biaya * (1 + margin)
    fit = lambda p: (
        (p - biaya) * sum(1 for v in sampel_nilai if v >= p) / len(sampel_nilai)
        if p >= lantai
        else -1e9
    )
    r = B.map_elites(
        fit,
        lambda p: int((p - lantai) // 10),
        lambda p, g: max(lantai, p + g.uniform(-8, 8)),
        [max(c, lantai) for c in kandidat],
        n,
    )
    return _out(
        {k: round(p, 2) for k, p in sorted(r["solusi"].items())},
        f"{len(r['arsip'])} tingkat harga, laba terbaik {r['terbaik'][0]:.2f}",
        ["map_elites"],
        lantai=round(lantai, 2),
    )


def alokasi_modal(modal, rugi_maks, skenario=(), aman=0.02):
    """Barbell: porsi berisiko dibatasi agar kerugian terburuk tidak melewati rugi_maks x modal."""
    r = B.barbell(modal, rugi_maks, 1.0, aman, [tuple(s) for s in skenario])
    return _out(
        {"aman": r["aman"], "berisiko": r["berisiko"]},
        f"kerugian maksimum {r['kerugian_maks']:.2f}, EV {r['ev']}",
        ["barbell"],
        rugi_maks=rugi_maks,
    )


KEPUTUSAN = {
    f.__name__: f
    for f in (
        harga,
        menu_paket,
        tenggat_kredit,
        risiko_churn,
        efek_diskon,
        lelang_slot,
        konsensus_agen,
        ramalan_permintaan,
        stok_optimal,
        lindung_kurs,
        klaster_pemasok,
        pilih_bundel,
        cincin_penipuan,
        korelasi_sku,
        pilih_pemasok,
        kebijakan_dekat,
        strategi_tawar,
        kas_aman,
        aksi_chat,
        geser_distribusi,
        pangsa_harga,
        efek_ikut_ikutan,
        alur_funnel,
        anomali_harga,
        rencana_stok,
        rekonsiliasi_data,
        intent_pesan,
        penawaran_beragam,
        alokasi_modal,
    )
}


def pasang(app=None) -> None:
    if app is None:
        return
    from fastapi import Request, HTTPException

    def cek(rq) -> None:
        k = os.getenv("ADMIN_API_KEY", "")
        if not k or not hmac.compare_digest(rq.headers.get("x-api-key", "").encode(), k.encode()):
            raise HTTPException(401)

    @app.get("/v30/keputusan")
    def daftar(request: Request):
        cek(request)
        return {"nama": sorted(KEPUTUSAN), "mode": "saran"}

    @app.post("/v30/keputusan/{nama}")
    async def jalan(nama: str, request: Request):
        cek(request)
        raw = await request.body()
        if nama not in KEPUTUSAN or len(raw) > 200000:
            raise HTTPException(400)
        try:
            arg = json.loads(raw)
            ctx = arg.pop("_ctx", {})
            out = KEPUTUSAN[nama](**arg)
        except Exception as e:
            raise HTTPException(400, f"{type(e).__name__}: {str(e)[:80]}") from e
        import vexra_v31_bayangan as BY

        out["bayangan"] = BY.jalankan(
            nama, out["keputusan"], {"bytes": len(raw), **(ctx if isinstance(ctx, dict) else {})}
        )
        JEJAK.append({"t": time.time(), "nama": nama, "keputusan": out["keputusan"]})
        return out

    @app.get("/v30/jejak")
    def jejak(request: Request):
        cek(request)
        return list(JEJAK)[-100:]


def selftest():
    n = 0

    def T(ok, nama) -> None:
        nonlocal n
        assert ok, "GAGAL: " + nama
        n += 1

    g = random.Random(5)
    h = harga([50 + i for i in range(100)], 60, 100)["keputusan"]
    T(69 <= h <= 115 and h >= 85, "harga dalam lantai dan batas ubah")
    T(len(menu_paket(1, 2, 0.3)["keputusan"]) >= 1, "menu_paket")
    rw = []
    for _ in range(400):
        f = g.choice((0, 1))
        d = g.expovariate(1 / (10 if f == 0 else 40))
        rw.append([min(d, 90), int(d < 90), [f]])
    T(
        tenggat_kredit(rw, [0])["keputusan"] >= 30
        and tenggat_kredit(rw, [1])["keputusan"] == "tunai di muka",
        "tenggat_kredit",
    )
    rc = []
    for _ in range(400):
        f = g.choice((0, 1))
        d = g.expovariate(1 / (20 if f == 1 else 200))
        rc.append([min(d, 120), int(d < 120), [f]])
    T(
        risiko_churn(rc, [1])["keputusan"] == "kirim pengingat"
        and risiko_churn(rc, [0])["keputusan"] == "tunggu",
        "risiko_churn",
    )
    X = [[g.gauss(0, 1)] for _ in range(500)]
    Tr = [g.uniform(0, 5) + 0.3 * x[0] for x in X]
    Y = [3 * t + x[0] + g.gauss(0, 1) for t, x in zip(Tr, X)]
    T(efek_diskon(Y, Tr, X, 1.0)["keputusan"] == "lanjutkan", "efek_diskon")
    v = lelang_slot([10, 6, 3], [1, 0.5])["keputusan"]
    T(v[0]["slot"] == 0 and abs(v[0]["bayar_per_klik"] - 4.5) < 1e-9, "lelang_slot")
    T(
        konsensus_agen([0.9, 0.85, 0.8, 0.0])["keputusan"] == "SETUJU"
        and konsensus_agen([0.9, 0.1, 0.1, 0.1])["keputusan"] == "TOLAK"
        and konsensus_agen([0.9, 0.9])["keputusan"] == "TOLAK",
        "konsensus_agen",
    )
    s = [10 + 3 * sin(2 * pi * t / 7) for t in range(60)]
    T(
        abs(ramalan_permintaan(s, 1)["keputusan"][0] - (10 + 3 * sin(2 * pi * 60 / 7))) < 1,
        "ramalan_permintaan",
    )
    T(stok_optimal(0, 5, 1, 3, 0, [(2, 0.5), (4, 0.5)], 1)["keputusan"] == 4, "stok_optimal")
    T(
        lindung_kurs(1, 1, 1, 0, 0, 0.2, 1000)["keputusan"]
        in ("beli opsi call", "pakai forward atau terima risiko"),
        "lindung_kurs",
    )
    P = [[g.gauss(0, 0.03), g.gauss(0, 0.03)] for _ in range(8)] + [
        [5 + g.gauss(0, 0.03), 5 + g.gauss(0, 0.03)] for _ in range(8)
    ]
    T(klaster_pemasok(P)["keputusan"] == 2, "klaster_pemasok")
    b = pilih_bundel([10, 8, 6, 1], [5, 4, 3, 1], 8, [[0, 1, 2]])
    T(
        sum([5, 4, 3, 1][i] for i in b["keputusan"]) <= 8
        and sum([10, 8, 6, 1][i] for i in b["keputusan"]) >= 15,
        "pilih_bundel layak dan bagus",
    )
    c = cincin_penipuan(
        [("A", "B"), ("B", "C"), ("C", "D"), ("E", "F")],
        {"A": 0.9, "B": 0.8, "C": 0.9, "D": 0.7, "E": 0.1, "F": 0.1},
    )
    T(
        c["keputusan"] == "TINJAU MANUAL"
        and len(c["pagar"]["gugus"]) == 1
        and c["pagar"]["blokir_otomatis"] is False,
        "cincin_penipuan",
    )
    f = [g.gauss(0, 1) for _ in range(200)]
    T(
        korelasi_sku([[2 * f[t] + g.gauss(0, 1) for t in range(200)] for _ in range(6)])["pagar"][
            "faktor"
        ]
        == 1,
        "korelasi_sku",
    )
    P0 = pilih_pemasok([2, 1], [[10, 5], [8, 2], [12, 9]], [-1, -1], [True, False, True])
    T(
        P0["keputusan"] == 0
        and P0["pagar"]["dibuang"] == [1]
        and pilih_pemasok([2, 1], [[10, 5], [8, 2], [12, 9]], [-1, -1])["keputusan"] == 1,
        "pilih_pemasok",
    )
    T(
        kebijakan_dekat([0.5, 0.5], [0, 1])["keputusan"] == 0
        and kebijakan_dekat([0.9, 0.1], [5, 0], 1.0, 0.01)["keputusan"] == 0,
        "kebijakan_dekat",
    )
    T(abs(strategi_tawar([[1, -1], [-1, 1]])["keputusan"][0] - 0.5) < 0.05, "strategi_tawar")
    T(
        kas_aman(5, 0, [-1, 0, 1], [-1, 1])["keputusan"] == "aman"
        and kas_aman(-2, 0, [-1, 0, 1], [-1, 1])["keputusan"] == "bahaya",
        "kas_aman",
    )
    T(
        aksi_chat(
            [[1, 0], [0, 1]],
            [[[1, 0], [0, 1]], [[0, 1], [1, 0]]],
            [1, 0],
            [0.1, 0.9],
            ["diam", "pindah"],
        )["keputusan"]
        == "pindah",
        "aksi_chat",
    )
    T(
        geser_distribusi([1, 2, 3, 4, 5], [1.1, 2.1, 2.9, 4.2, 5.0])["keputusan"] == "stabil"
        and geser_distribusi([1, 2, 3, 4, 5], [10, 11, 12, 13, 14])["keputusan"] == "bergeser",
        "geser_distribusi",
    )
    pr = pangsa_harga([5, 4, 3], 1)
    T(isinstance(pr["keputusan"], int) and pr["pagar"]["konvergen"], "pangsa_harga")
    Jc = [[0 if i == j else 1 for j in range(6)] for i in range(6)]
    T(efek_ikut_ikutan(Jc, [0] * 6, 1.0)["keputusan"] == "ikut-ikutan kuat", "efek_ikut_ikutan")
    T(
        alur_funnel([[0, 0.9, 0.1], [0.1, 0, 0.9], [0.9, 0.1, 0]])["keputusan"] == "searah kuat"
        and alur_funnel([[0.9, 0.1], [0.2, 0.8]])["keputusan"] == "bolak-balik",
        "alur_funnel",
    )
    sr = [100 + g.gauss(0, 0.5) for _ in range(32)]
    sr[17] = 140
    T(
        17 in anomali_harga(sr)["pagar"]["titik"]
        and anomali_harga([100 + g.gauss(0, 0.5) for _ in range(32)])["keputusan"] == "wajar",
        "anomali_harga",
    )
    T(rencana_stok(0, [3, 3, 3], 5, 2, 0.1, [0, 1, 2, 3, 4])["keputusan"] == 3, "rencana_stok")
    T(
        rekonsiliasi_data([10, 12], [(0, 1, 1, 1)], (0,))["keputusan"] == "konsisten"
        and rekonsiliasi_data([10, 12], [(0, 1, 1, 1)], (0, 1))["keputusan"] == "konflik",
        "rekonsiliasi_data",
    )
    ct = {"bayar": ["bayar invois", "transfer bank"], "kirim": ["kirim barang", "ongkir paket"]}
    T(
        intent_pesan(ct, "bayar invois bank")["keputusan"] == "bayar"
        and intent_pesan(ct, "zzz qqq www")["keputusan"] == "serahkan ke manusia",
        "intent_pesan",
    )
    pb = penawaran_beragam([90, 100, 110], [60 + i for i in range(100)], 70)
    T(
        len(pb["keputusan"]) >= 2 and all(p >= 77 for p in pb["keputusan"].values()),
        "penawaran_beragam",
    )
    T(abs(alokasi_modal(100, 0.1)["keputusan"]["berisiko"] - 10) < 1e-9, "alokasi_modal")
    try:
        harga([1, 2], 5, 10)
        T(False, "harga harus menolak data sedikit")
    except ValueError:
        n += 1
    return n


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        print("OK", selftest(), "tes lulus")

