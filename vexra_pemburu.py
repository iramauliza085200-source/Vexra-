#!/usr/bin/env python3
#  vexra_pemburu.py - jembatan VEXRA <-> PEMBURU. Membaca tabel VEXRA, hanya menulis tabel pemburu_*.
#  Tidak pernah mengirim pesan sendiri: pemilik yang menyetujui lalu mengirim.
#    DATABASE_URL=... python vexra_pemburu.py TENANT endus|daftar|setuju ID|tolak ID|rapor
#    DATABASE_URL=... python vexra_pemburu.py TENANT siklus|periksa [JANGKAR]   (satu detak harian / cek catatan)
#    python vexra_pemburu.py --tes
import os
import sys
import time
import math
import random
import hashlib
from statistics import NormalDist
from datetime import datetime, timezone
from pemburu import rata, simpangan

#  ATURAN PRA-DAFTAR: ditulis sebelum ada data, tidak boleh diubah sambil melihat hasil
#  titik intip (jumlah minimum per kelompok) dalam SATU periode uji
CEK = (25, 50, 100, 200, 400, 800)
#  ALPHA: total salah-vonis, dibagi rata antar tipe; P_MAKS: syarat tambahan uji permutasi
ALPHA, P_MAKS, PUTARAN = 0.05, 0.01, 2000
#  hari; sesudahnya vonis gugur dan periode uji BARU (data baru) harus membuktikan ulang
UMUR_VONIS = 180

HARI, JENDELA, MAKS_HARIAN = 86400, 14, 10
TIPE = {
    "ulang": "Pelanggan lewat jadwal order",
    "tunggu": "Daftar tunggu, stok sudah ada",
    "gagal": "Nego gagal, belum beli lagi",
}
SKEMA = (
    """CREATE TABLE IF NOT EXISTS pemburu_usul(id TEXT PRIMARY KEY, tenant_id TEXT, tipe TEXT, buyer_id TEXT,
 dibuat DOUBLE PRECISION, grup TEXT, status TEXT, draf TEXT, hash TEXT, p_banding DOUBLE PRECISION, urut BIGINT)""",
    #  UNIQUE(tenant_id, urut): penjaga terakhir rantai; dua penulis tidak bisa membuat cabang, yang kalah gagal lalu mengulang
    "CREATE UNIQUE INDEX IF NOT EXISTS pemburu_usul_urut ON pemburu_usul(tenant_id, urut)",
    """CREATE TABLE IF NOT EXISTS pemburu_vonis(tenant_id TEXT, tipe TEXT, mulai DOUBLE PRECISION, titik BIGINT, vonis TEXT,
 bawah DOUBLE PRECISION, atas DOUBLE PRECISION, ts DOUBLE PRECISION, p DOUBLE PRECISION, PRIMARY KEY(tenant_id, tipe, mulai, titik))""",
    "CREATE TABLE IF NOT EXISTS pemburu_jangkar(tenant_id TEXT, urut BIGINT, hash TEXT, ts DOUBLE PRECISION, PRIMARY KEY(tenant_id, urut))",
)


#  mikrodetik tetap: sama dengan now() di vexra_v31_base, supaya perbandingan teks created_at tidak salah di batas detik
def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="microseconds")


N01 = NormalDist()


#  pelanggaran UNIQUE/PK, baik PostgreSQL maupun SQLite
def _bentrok(e):
    n, m = type(e).__name__.lower(), str(e).lower()
    return "integrity" in n or "unique" in n or "unique" in m or "duplicate" in m


#  fungsi pembelanjaan alpha O'Brien-Fleming (Lan-DeMets), t = fraksi informasi
def belanja(t, a):
    return 0.0 if t <= 0 else min(a, 2 * (1 - N01.cdf(N01.inv_cdf(1 - a / 2) / math.sqrt(t))))


#  alpha yang BOLEH dipakai di titik ini = belanja kumulatif sekarang - sebelumnya
def ambang(titik, a=ALPHA / len(TIPE)):
    #  jumlah semua ambang <= a (batas gabungan), benar untuk korelasi apa pun antar intipan
    i = CEK.index(titik)
    return belanja(CEK[i] / CEK[-1], a) - (belanja(CEK[i - 1] / CEK[-1], a) if i else 0.0)


class Jembatan:
    def __init__(s, q, tenant, jam=time.time, acak=random.random) -> None:
        s.q, s.t, s.jam, s.acak = q, tenant, jam, acak
        for x in SKEMA:
            q(x)
        try:
            #  tabel vonis versi lama: tambahkan kolom periode uji
            q("SELECT mulai, p FROM pemburu_vonis LIMIT 0")
        except Exception:
            q("ALTER TABLE pemburu_vonis ADD COLUMN mulai DOUBLE PRECISION DEFAULT 0")
            q("ALTER TABLE pemburu_vonis ADD COLUMN p DOUBLE PRECISION")

    #  skor bayar dari invoice nyata; izin kontak wajib
    def layak(s, b):
        c = s.q("SELECT optin, optout FROM customers WHERE tenant_id=%s AND buyer_id=%s", (s.t, b))
        if not c or c[0][0] != 1 or c[0][1]:
            return False
        st = dict(
            s.q(
                "SELECT status, COUNT(*) FROM invoices WHERE tenant_id=%s AND buyer_id=%s GROUP BY status",
                (s.t, b),
            )
        )
        ok, gagal = st.get("PAID", 0) + 1, st.get("EXPIRED", 0) + 1
        return not (ok + gagal > 8 and ok / (ok + gagal) < 0.80)

    def kandidat(s):
        n = s.jam()
        #  customers.avg_gap disimpan dalam HARI (finalize_payment), last_order_ts dalam detik: samakan satuan sebelum membandingkan
        for (b,) in s.q(
            "SELECT buyer_id FROM customers WHERE tenant_id=%s AND orders>=2 AND avg_gap>0 AND %s-last_order_ts>1.5*avg_gap*%s "
            "AND NOT EXISTS(SELECT 1 FROM crm_tasks k WHERE k.tenant_id=customers.tenant_id AND k.buyer_id=customers.buyer_id "
            "AND k.kind='tindak_rfm' AND k.status='OPEN')",
            (s.t, n, HARI),
        ):
            yield (
                "ulang",
                b,
                "Halo, sudah waktunya isi stok lagi? Kabari kami kalau mau dicek ketersediaannya.",
            )
        for b, g, qty in s.q(
            "SELECT w.buyer_id, w.grade, w.qty FROM waitlist w JOIN stock k ON k.tenant_id=w.tenant_id AND k.grade=w.grade WHERE w.tenant_id=%s AND k.qty>=w.qty",
            (s.t,),
        ):
            yield "tunggu", b, f"Stok Gred {g} untuk {qty} unit sudah tersedia. Mau kami siapkan?"
        for (b,) in s.q("SELECT DISTINCT buyer_id FROM lost_deals WHERE tenant_id=%s", (s.t,)):
            yield (
                "gagal",
                b,
                "Halo, apakah masih mencari barang? Kami bisa cek pilihan yang sesuai anggaran.",
            )

    #  laba bersih NYATA dari buku VEXRA dalam jendela
    def untung(s, b, dari):
        return float(
            s.q(
                "SELECT COALESCE(SUM(revenue+ship_income-cogs-ship_cost-expense),0) FROM ledger WHERE tenant_id=%s AND buyer_id=%s AND created_at>=%s AND created_at<%s",
                (s.t, b, iso(dari), iso(dari + JENDELA * HARI)),
            )[0][0]
        )

    def mulai(s, tipe):
        """Awal periode uji berjalan = saat vonis penentu terakhir atau titik akhir terakhir. Tiap periode memakai data BARU dan anggaran alpha-nya sendiri."""
        return s.q(
            "SELECT COALESCE(MAX(ts),0) FROM pemburu_vonis WHERE tenant_id=%s AND tipe=%s AND (vonis<>'BELUM' OR titik=%s)",
            (s.t, tipe, CEK[-1]),
        )[0][0]

    #  hitungan murah (satu query) sebelum menghitung laba per usul
    def matang(s, tipe, sejak):
        h = dict(
            s.q(
                "SELECT grup, COUNT(*) FROM pemburu_usul WHERE tenant_id=%s AND tipe=%s AND dibuat>%s AND dibuat<=%s GROUP BY grup",
                (s.t, tipe, sejak, s.jam() - JENDELA * HARI),
            )
        )
        return min(h.get("aksi", 0), h.get("banding", 0))

    def data(s, tipe, sejak):
        """Usul matang dalam periode uji, dikelompokkan per peluang pembanding. SEMUA kelompok aksi ikut dihitung,
        disetujui atau tidak, supaya pilihan pemilik tidak membiaskan hasil."""
        n, x = s.jam(), {}
        for b, t, g, p in s.q(
            "SELECT buyer_id, dibuat, grup, p_banding FROM pemburu_usul WHERE tenant_id=%s AND tipe=%s AND dibuat>%s",
            (s.t, tipe, sejak),
        ):
            if n - t >= JENDELA * HARI:
                x.setdefault(p, {"aksi": [], "banding": []})[g].append(s.untung(b, t))
        return [
            (v["aksi"], v["banding"])
            for v in x.values()
            if min(len(v["aksi"]), len(v["banding"])) >= 2
        ]

    #  tambahan laba per usul (rata-rata berbobot antar lapisan) dan galat bakunya
    def selisih(s, lapis):
        bobot = [len(a) + len(c) for a, c in lapis]
        W = sum(bobot)
        asli = sum(w * (rata(a) - rata(c)) for w, (a, c) in zip(bobot, lapis)) / W
        se = (
            math.sqrt(
                sum(
                    w * w * (simpangan(a) ** 2 / len(a) + simpangan(c) ** 2 / len(c))
                    for w, (a, c) in zip(bobot, lapis)
                )
            )
            / W
        )
        return asli, se

    #  acak ulang label: seberapa sering kebetulan menyamai hasil asli? (tanpa asumsi sebaran)
    def plasebo(s, lapis, asli):
        r = random.Random(7)
        bobot = [len(a) + len(c) for a, c in lapis]
        W = sum(bobot)
        kena = 0
        for _ in range(PUTARAN):
            tot = 0.0
            for w, (a, c) in zip(bobot, lapis):
                v = a + c
                r.shuffle(v)
                tot += w * (rata(v[: len(a)]) - rata(v[len(a) :]))
            kena += abs(tot / W) >= abs(asli)
        return (kena + 1) / (PUTARAN + 1)

    def putuskan(s, lapis, titik):
        """Vonis hanya bila DUA syarat lolos: (1) selang kepercayaan melewati batas O'Brien-Fleming titik ini, (2) uji permutasi p < P_MAKS
        (penjaga untuk laba berekor panjang). Uji permutasi hanya dijalankan bila syarat (1) lolos."""
        c = N01.inv_cdf(1 - max(ambang(titik), 1e-15) / 2)
        asli, se = s.selisih(lapis)
        lo, hi = asli - c * se, asli + c * se
        if not (lo > 0 or hi < 0):
            return "BELUM", lo, hi, None
        p = s.plasebo(lapis, asli)
        return ("TERBUKTI" if lo > 0 else "MATI") if p < P_MAKS else "BELUM", lo, hi, p

    #  vonis PENENTU terakhir yang belum kedaluwarsa; BELUM tidak pernah menimpa
    def vonis(s, tipe):
        r = s.q(
            "SELECT vonis, bawah, atas, ts FROM pemburu_vonis WHERE tenant_id=%s AND tipe=%s AND vonis<>'BELUM' ORDER BY ts DESC, titik DESC LIMIT 1",
            (s.t, tipe),
        )
        return r[0] if r and s.jam() - r[0][3] < UMUR_VONIS * HARI else None

    def adili(s) -> None:
        for t in TIPE:
            sejak = s.mulai(t)
            n = s.matang(t, sejak)
            titik = max((k for k in CEK if k <= n), default=0)
            if not titik or s.q(
                "SELECT 1 FROM pemburu_vonis WHERE tenant_id=%s AND tipe=%s AND mulai=%s AND titik=%s",
                (s.t, t, sejak, titik),
            ):
                continue
            lapis = s.data(t, sejak)
            n = min(sum(len(a) for a, _ in lapis), sum(len(c) for _, c in lapis))
            if n < titik:
                #  lapisan kecil dibuang: tunggu sampai jumlah bersih cukup
                continue
            v, lo, hi, p = s.putuskan(lapis, titik)
            try:
                s.q(
                    "INSERT INTO pemburu_vonis(tenant_id,tipe,mulai,titik,vonis,bawah,atas,ts,p) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (s.t, t, sejak, titik, v, lo, hi, s.jam(), p),
                )
            except Exception as e:
                if not _bentrok(e):
                    raise  # penjalan lain sudah memvonis titik yang sama

    #  makin terbukti, makin sedikit yang didiamkan; tidak pernah nol
    def peluang_banding(s, tipe):
        v = s.vonis(tipe)
        return 0.1 if v and v[0] == "TERBUKTI" else 0.5

    #  SEMUA yang memengaruhi vonis ikut di-hash (termasuk p_banding dan isi draf)
    def _hash(s, lalu, tipe, b, n, g, p, draf):
        return hashlib.sha256(
            f"{s.t}|{lalu}|{tipe}|{b}|{float(n)!r}|{g}|{float(p)!r}|{hashlib.sha256(draf.encode()).hexdigest()}".encode()
        ).hexdigest()

    #  tambah satu mata rantai; bila kalah balapan (UNIQUE urut), baca kepala baru lalu ulang
    def _tambah(s, tipe, b, n, grup, p, draf):
        for _ in range(8):
            r = s.q(
                "SELECT hash, urut FROM pemburu_usul WHERE tenant_id=%s ORDER BY urut DESC LIMIT 1",
                (s.t,),
            )
            lalu, urut = (r[0][0], r[0][1] + 1) if r else ("", 1)
            h = s._hash(lalu, tipe, b, n, grup, p, draf)
            try:
                s.q(
                    "INSERT INTO pemburu_usul VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (h[:12], s.t, tipe, b, n, grup, "BARU", draf, h, p, urut),
                )
                return h, urut
            except Exception as e:
                if not _bentrok(e):
                    raise
        raise RuntimeError("usulan terus berbenturan; jalankan ulang")

    #  kepala rantai "urut:hash": SIMPAN DI LUAR database ini (surel, git, bucket WORM)
    def jangkar(s):
        r = s.q(
            "SELECT urut, hash FROM pemburu_usul WHERE tenant_id=%s ORDER BY urut DESC LIMIT 1",
            (s.t,),
        )
        return f"{r[0][0]}:{r[0][1]}" if r else ""

    def periksa(s, luar=None):
        """Ubah/hapus/sisip/geser catatan = rantai putus. Memotong ekor hanya terdeteksi lewat jangkar (tiap awalan rantai juga rantai sah):
        jangkar di database ini menahan penyusup biasa; jangkar `luar` ("urut:hash" simpanan Anda) menahan yang punya akses penuh ke database."""
        lalu, hs = "", {}
        for i, t, b, n, g, p, d, h, u in s.q(
            "SELECT id, tipe, buyer_id, dibuat, grup, p_banding, draf, hash, urut FROM pemburu_usul WHERE tenant_id=%s ORDER BY urut",
            (s.t,),
        ):
            if u != len(hs) + 1 or s._hash(lalu, t, b, n, g, p, d) != h:
                return f"RANTAI PUTUS di {i}"
            hs[u] = lalu = h
        ada = [
            (u, h)
            for u, h in s.q("SELECT urut, hash FROM pemburu_jangkar WHERE tenant_id=%s", (s.t,))
        ]
        if luar:
            u, _, h = luar.partition(":")
            ada.append((int(u), h))
        for u, h in ada:
            if u > len(hs):
                return f"RANTAI DIPOTONG: jangkar {u} tapi hanya ada {len(hs)} catatan"
            if hs[u] != h:
                return f"RANTAI DIGANTI: catatan {u} tidak cocok dengan jangkar"
        return "catatan utuh"

    def endus(s):
        n = s.jam()
        s.adili()
        v = {t: s.vonis(t) for t in TIPE}
        hari_ini = s.q(
            "SELECT COUNT(*) FROM pemburu_usul WHERE tenant_id=%s AND dibuat>%s", (s.t, n - HARI)
        )[0][0]
        kand = sorted(s.kandidat(), key=lambda k: -(v[k[0]][1] if v[k[0]] else 0))
        baru, kepala = 0, None
        for tipe, b, draf in kand:
            if hari_ini + baru >= MAKS_HARIAN:
                break
            if v[tipe] and v[tipe][0] == "MATI":
                continue
            if s.q(
                "SELECT 1 FROM pemburu_usul WHERE tenant_id=%s AND buyer_id=%s AND dibuat>%s",
                (s.t, b, n - JENDELA * HARI),
            ):
                continue
            if not s.layak(b):
                continue
            p = s.peluang_banding(tipe)
            grup = "banding" if s.acak() < p else "aksi"
            kepala = s._tambah(tipe, b, n, grup, p, draf)
            baru += 1
        if kepala:
            s.q("INSERT INTO pemburu_jangkar VALUES(%s,%s,%s,%s)", (s.t, kepala[1], kepala[0], n))
        return baru

    def surat(s):  # satu detak harian: buktikan, buru, lapor
        baru = s.endus()
        return "\n".join(
            [
                f"Usul baru dicatat: {baru} | menunggu persetujuan: {len(s.daftar())} | {s.periksa()}",
                f"JANGKAR (simpan di luar database): {s.jangkar()}",
            ]
            + [f"- {a}: {b}" for a, b in s.rapor().items()]
        )

    def daftar(s):
        return s.q(
            "SELECT id, tipe, buyer_id, draf FROM pemburu_usul WHERE tenant_id=%s AND grup='aksi' AND status='BARU' AND dibuat>%s",
            (s.t, s.jam() - 2 * HARI),
        )

    def putus(s, id_, setuju):
        if not any(r[0] == id_ for r in s.daftar()):
            return False
        s.q(
            "UPDATE pemburu_usul SET status=%s WHERE tenant_id=%s AND id=%s",
            ("SETUJU" if setuju else "TOLAK", s.t, id_),
        )
        return True

    def rapor(s):
        out = {}
        for t in TIPE:
            v = s.vonis(t)
            out[TIPE[t]] = (
                "belum terbukti"
                if not v
                else f"{v[0]} (tambahan laba per usul {v[1]:.2f} s/d {v[2]:.2f})"
            )
        return out


def pg(url):
    import psycopg

    c = psycopg.connect(url, autocommit=True)

    def q(sql, a=()):
        cur = c.execute(sql, a)
        return cur.fetchall() if cur.description else []

    return q


def tes() -> None:
    import sqlite3

    c = sqlite3.connect(":memory:")

    def q(sql, a=()):
        return c.execute(sql.replace("%s", "?"), a).fetchall()

    for x in (
        "customers(tenant_id,buyer_id,orders,avg_gap,last_order_ts,optin,optout)",
        "invoices(tenant_id,buyer_id,status)",
        "waitlist(tenant_id,buyer_id,grade,qty)",
        "stock(tenant_id,grade,qty)",
        "lost_deals(tenant_id,buyer_id)",
        "crm_tasks(tenant_id,buyer_id,kind,status)",
        "ledger(tenant_id,buyer_id,revenue,ship_income,cogs,ship_cost,expense,created_at)",
    ):
        q("CREATE TABLE " + x)
    #  skema lama
    q(
        "CREATE TABLE pemburu_vonis(tenant_id TEXT, tipe TEXT, titik BIGINT, vonis TEXT, bawah DOUBLE PRECISION, atas DOUBLE PRECISION, ts DOUBLE PRECISION)"
    )
    T = [1.8e9]
    r = random.Random(1)
    J = Jembatan(q, "a", jam=lambda: T[0], acak=r.random)
    assert q("SELECT mulai, p FROM pemburu_vonis") == [], "migrasi tabel vonis lama"
    #  batas alpha: jumlah ambang semua titik tidak boleh melebihi anggaran per tipe (batas gabungan Bonferroni atas intipan berulang)
    assert abs(sum(ambang(k) for k in CEK) - ALPHA / len(TIPE)) < 1e-9
    for i in range(200):
        #  avg_gap 10 HARI, terakhir order 40 hari lalu
        q(
            "INSERT INTO customers VALUES('a',%s,3,10,%s,%s,0)",
            (f"b{i}", T[0] - 40 * HARI, int(i != 0)),
        )
    #  baru order kemarin: belum waktunya
    q("INSERT INTO customers VALUES('a','segar',3,10,%s,1,0)", (T[0] - 1 * HARI,))
    assert J.endus() == MAKS_HARIAN and J.endus() == 0, "batas harian"

    def putaran() -> None:
        for _ in range(12):
            for id_, *_x in J.daftar():
                J.putus(id_, True)
            T[0] += HARI + 1
            J.endus()

    def isi_ledger(sejak) -> None:
        for b, t, g in q(
            "SELECT buyer_id, dibuat, grup FROM pemburu_usul WHERE dibuat>%s", (sejak,)
        ):
            q(
                "INSERT INTO ledger VALUES('a',%s,%s,0,0,0,0,%s)",
                (b, (50 if g == "aksi" else 10) + r.gauss(0, 5), iso(t + HARI)),
            )

    putaran()
    assert not q("SELECT 1 FROM pemburu_usul WHERE buyer_id IN ('b0','segar')"), (
        "tanpa izin / belum waktunya ikut diusulkan"
    )
    assert J.vonis("ulang") is None and J.periksa() == "catatan utuh"
    isi_ledger(0)
    T[0] += JENDELA * HARI
    J.adili()
    assert J.vonis("ulang")[0] == "TERBUKTI" and J.peluang_banding("ulang") == 0.1
    ang = J.jangkar()
    assert J.periksa(ang) == "catatan utuh"
    #  rantai: ubah p_banding, potong ekor, balapan dua penulis
    q("UPDATE pemburu_usul SET p_banding=0.9 WHERE urut=3")
    assert J.periksa().startswith("RANTAI PUTUS"), "p_banding harus ikut di-hash"
    q("UPDATE pemburu_usul SET p_banding=0.5 WHERE urut=3")
    lama = q("SELECT draf FROM pemburu_usul WHERE urut=4")[0][0]
    q("UPDATE pemburu_usul SET draf='x' WHERE urut=4")
    assert J.periksa().startswith("RANTAI PUTUS"), "draf harus ikut di-hash"
    q("UPDATE pemburu_usul SET draf=? WHERE urut=4", (lama,))
    ekor = q("SELECT * FROM pemburu_usul ORDER BY urut DESC LIMIT 1")[0]
    q("DELETE FROM pemburu_usul WHERE urut=?", (ekor[10],))
    assert J.periksa(ang).startswith("RANTAI DIPOTONG"), "pemotongan ekor"
    q("DELETE FROM pemburu_jangkar")
    assert J.periksa() == "catatan utuh" and J.periksa(ang).startswith("RANTAI DIPOTONG"), (
        "jangkar luar menahan yang menghapus jangkar dalam"
    )
    q("INSERT INTO pemburu_usul VALUES(?,?,?,?,?,?,?,?,?,?,?)", ekor)
    orig, kena = J.q, [0]

    def q2(sql, a=()):
        if sql.startswith("INSERT INTO pemburu_usul") and not kena[0]:
            kena[0] = 1
            J._tambah("ulang", "saingan", T[0], "aksi", 0.5, "x")
        return orig(sql, a)

    J.q = q2
    J._tambah("ulang", "aku", T[0], "aksi", 0.5, "y")
    J.q = orig
    assert (
        kena[0]
        and q("SELECT COUNT(*) FROM pemburu_usul WHERE buyer_id IN ('saingan','aku')")[0][0] == 2
        and J.periksa() == "catatan utuh"
    ), "kalah balapan harus mengulang, bukan bercabang"
    #  periksa ulang: vonis gugur, periode BARU membuktikan ulang dengan data baru
    T[0] += (UMUR_VONIS + 1) * HARI
    assert J.vonis("ulang") is None and J.peluang_banding("ulang") == 0.5
    t0 = J.mulai("ulang")
    assert t0 > 0
    putaran()
    isi_ledger(t0)
    T[0] += JENDELA * HARI
    J.adili()
    assert (
        J.vonis("ulang")[0] == "TERBUKTI"
        and q(
            "SELECT COUNT(DISTINCT mulai) FROM pemburu_vonis WHERE tipe='ulang' AND vonis<>'BELUM'"
        )[0][0]
        == 2
        and J.mulai("ulang") > t0
    ), "bukti ulang dari data baru"
    #  A/A: tidak ada efek sama sekali. Laba normal DAN berekor panjang (nol di 70% pelanggan, lognormal sisanya), semua 6 intipan
    for nama, gen in (
        ("normal", lambda g: g.gauss(20, 30)),
        ("berekor", lambda g: g.lognormvariate(3, 1.5) if g.random() < 0.3 else 0.0),
    ):
        salah = 0
        for u in range(300):
            g = random.Random(u)
            a, c2, kena_ = [], [], False
            for k in CEK:
                while len(a) < k:
                    a.append(gen(g))
                    c2.append(gen(g))
                kena_ |= J.putuskan([(a[:], c2[:])], k)[0] != "BELUM"
            salah += kena_
        assert salah <= 2 * 300 * ALPHA / len(TIPE), (
            f"A/A {nama}: salah vonis {salah} dari 300 melebihi 2x anggaran"
        )
        print(
            f"  A/A {nama}: salah vonis {salah} dari 300 (anggaran {ALPHA / len(TIPE):.3f} per tipe)"
        )
    g = random.Random(5)
    a, c2 = [g.gauss(25, 30) for _ in range(800)], [g.gauss(0, 30) for _ in range(800)]
    assert J.putuskan([(a, c2)], 800)[0] == "TERBUKTI", "efek nyata harus terdeteksi di titik akhir"
    print("TES JEMBATAN LULUS (database tiruan)")


if __name__ == "__main__":
    if "--tes" in sys.argv:
        tes()
        sys.exit()
    if len(sys.argv) < 3:
        sys.exit(
            "pakai: vexra_pemburu.py TENANT endus|daftar|setuju ID|tolak ID|rapor|siklus|periksa [JANGKAR]"
        )
    J = Jembatan(pg(os.environ["DATABASE_URL"]), sys.argv[1])
    k = sys.argv[2]
    if k == "endus":
        print(J.endus(), "kandidat dicatat")
    elif k == "daftar":
        [print(*x, sep=" | ") for x in J.daftar()]
    elif k in ("setuju", "tolak"):
        print("OK" if J.putus(sys.argv[3], k == "setuju") else "ID tidak ada")
    elif k == "siklus":
        print(J.surat())
    elif k == "periksa":
        print(J.periksa(sys.argv[3] if len(sys.argv) > 3 else None))
    elif k == "rapor":
        [print(a, ":", b) for a, b in J.rapor().items()]

