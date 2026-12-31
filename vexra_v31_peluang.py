#  vexra_v31_peluang.py - peluang penjualan: data nyata per tenant, nilai dihitung server dari baris barang.
import json, re, time
from decimal import Decimal, InvalidOperation
import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_fondasi as fondasi
import vexra_v31_migrasi as migrasi
import vexra_v31_piutang as piutang

TAHAP = ("Prospek", "Penawaran", "Negosiasi", "Kontrak", "Implementasi", "Penutupan")
FIELDS = ("judul", "akun", "kontak", "email", "telepon", "sumber", "negara", "segmen", "probabilitas", "target",
          "incoterms", "pelabuhan", "pembayaran", "termin", "bank", "mata_uang", "harga_lantai",
          "kode_ais", "jumlah", "harga_satuan", "nilai_penawaran",
          "sales_nama", "sales_email", "sales_telp", "manajer_nama", "manajer_email", "manajer_telp", "hasil")
v.sql("CREATE TABLE IF NOT EXISTS peluang(id BIGSERIAL PRIMARY KEY, tenant_id TEXT, tahap INT, isi TEXT, diubah DOUBLE PRECISION)")
migrasi.naik(v._db, "029_peluang_cabang")


def _angka(x):
    try:
        d = Decimal(str(x or 0))
    except InvalidOperation:
        raise erp.Bad("angka tidak sah")
    if not d.is_finite() or d < 0 or d > Decimal("1e12"):
        raise erp.Bad("angka di luar batas")
    return d


def _ambil(pid):
    r = v.sql("SELECT * FROM peluang WHERE id=%s AND tenant_id=%s", (int(pid), erp.TENANT)).fetchone()
    if not r:
        raise erp.Bad("peluang tidak ditemukan")
    return r, json.loads(r["isi"])


def _hasil(pid):
    r, o = _ambil(pid)
    total = Decimal(0)
    for b in o["barang"]:
        j = _angka(b["qty"]) * _angka(b["harga"])
        b["jumlah"] = str(j)
        total += j
    lantai = _angka(o.get("harga_lantai"))
    o.update(id=r["id"], tahap=r["tahap"], cabang=r["cabang"], nilai=str(total), kode=o.get("kode") or f"PLG-{r['id']:05d}",
             di_bawah_lantai=[b["produk"] for b in o["barang"] if lantai and _angka(b["harga"]) < lantai])
    return o


def _catat(o, u, teks):
    o.setdefault("riwayat", []).append({"ts": time.time(), "oleh": u["name"], "teks": teks})
    del o["riwayat"][:-200]


def a_daftar(d, u):
    q = v.sql("SELECT id FROM peluang WHERE tenant_id=%s ORDER BY diubah DESC LIMIT 100", (erp.TENANT,)).fetchall()
    return [{k: o.get(k) for k in ("id", "kode", "judul", "akun", "nilai", "tahap", "cabang", "aktivitas", "mata_uang", "nilai_penawaran")} for o in (_hasil(r["id"]) for r in q)]


def a_ramal(d, u):
    """Pipeline tertimbang (nilai x probabilitas) per mata uang, dan win rate dari peluang yang sudah diputus."""
    per, menang, kalah = {}, 0, 0
    for r in v.sql("SELECT id FROM peluang WHERE tenant_id=%s", (erp.TENANT,)).fetchall():
        o = _hasil(r["id"])
        if o.get("hasil"):
            menang += o["hasil"] == "MENANG"
            kalah += o["hasil"] == "KALAH"
            continue
        m = per.setdefault((o.get("mata_uang") or "MYR").upper(), [Decimal(0), Decimal(0)])
        m[0] += Decimal(o["nilai"])
        m[1] += Decimal(o["nilai"]) * _angka(o.get("probabilitas")) / 100
    return {
        "baris": [{"mata_uang": k, "terbuka": str(a), "tertimbang": str(b.quantize(Decimal("0.01")))} for k, (a, b) in per.items()],
        "per_mata_uang": {k: {"terbuka": str(a), "tertimbang": str(b.quantize(Decimal("0.01")))} for k, (a, b) in per.items()},
        "win_rate_persen": round(100 * menang / (menang + kalah), 1) if menang + kalah else None,
    }


#  Ambang hari diam per tahap, dari contoh modul Trailhead "Identify stuck sales deals" (Salesforce):
#  Qualification 30, Proposal/Quote 15, Negotiation 30. Pemetaan ke tahap VEXRA adalah asumsi; tahap lain memakai 30.
AMBANG_DIAM = (30, 15, 30, 30, 30, 30)


def nilai_macet(tahap, diubah, nilai, probabilitas, kini):
    """(hari_diam, ambang, skor). skor = nilai tertimbang x (hari_diam / ambang); 0 bila belum lewat ambang."""
    hari = max(0, int((kini - diubah) // 86400))
    ambang = AMBANG_DIAM[min(max(tahap, 0), len(AMBANG_DIAM) - 1)]
    skor = nilai * probabilitas / 100 * hari / ambang if hari > ambang else Decimal(0)
    return hari, ambang, skor


def a_radar(d, u):
    """Deal terbuka yang macet atau datanya bolong, diurutkan per mata uang menurut uang yang dipertaruhkan."""
    kini, out = time.time(), []
    for r in v.sql("SELECT id, diubah FROM peluang WHERE tenant_id=%s", (erp.TENANT,)).fetchall():
        o = _hasil(r["id"])
        if o.get("hasil"):
            continue
        prob = _angka(o.get("probabilitas"))
        hari, ambang, skor = nilai_macet(o["tahap"], r["diubah"], Decimal(o["nilai"]), prob, kini)
        masalah = [teks for kena, teks in (
            (hari > ambang, f"diam {hari} hari (ambang {ambang})"),
            (not prob, "probabilitas kosong"),
            (not o.get("aktivitas"), "belum ada aktivitas"),
            (bool(o["di_bawah_lantai"]), "harga di bawah lantai"),
        ) if kena]
        if masalah:
            out.append({"id": o["id"], "kode": o["kode"], "akun": o.get("akun"), "mata_uang": (o.get("mata_uang") or "MYR").upper(),
                        "nilai": o["nilai"], "skor": str(skor.quantize(Decimal("0.01"))), "masalah": masalah})
    return sorted(out, key=lambda x: (x["mata_uang"], -Decimal(x["skor"])))


def a_get(d, u):
    return _hasil(d["id"])


def a_simpan(d, u):
    pid = d.get("id")
    o = _ambil(pid)[1] if pid else {"barang": [], "aktivitas": [], "dokumen": []}
    if o.get("faktur") and d.get("hasil", "MENANG") != "MENANG":
        raise erp.Bad("peluang sudah ditagih; hasil tidak bisa diubah")
    for k in FIELDS:
        if k in d:
            o[k] = str(d[k]).strip()[:200]
    if not o.get("akun"):
        raise erp.Bad("akun wajib diisi")
    if _angka(o.get("probabilitas")) > 100:
        raise erp.Bad("probabilitas 0-100")
    if o.get("hasil", "") not in ("", "MENANG", "KALAH"):
        raise erp.Bad("hasil: kosong, MENANG, atau KALAH")
    for k in ("harga_lantai", "jumlah", "harga_satuan", "nilai_penawaran"):
        _angka(o.get(k))
    _catat(o, u, "Data peluang diperbarui" if pid else "Peluang dibuat")
    if pid:
        v.sql("UPDATE peluang SET isi=%s, diubah=%s WHERE id=%s AND tenant_id=%s", (json.dumps(o), time.time(), int(pid), erp.TENANT))
    else:
        pid = v.sql("INSERT INTO peluang(tenant_id,tahap,isi,diubah,cabang) VALUES(%s,0,%s,%s,%s) RETURNING id",
                    (erp.TENANT, json.dumps(o), time.time(), fondasi.cabang_dokumen(d.get("cabang"), u["name"]))).fetchone()["id"]
    return _hasil(pid)


def a_tambah(d, u):
    """Tambah baris barang, aktivitas, atau dokumen. Baris dikunci supaya dua pengguna tidak saling menimpa."""
    jenis, pid = d.get("jenis"), int(d["id"])
    if jenis == "barang":
        row = {"produk": str(d["produk"])[:100], "qty": str(_angka(d["qty"])), "harga": str(_angka(d["harga"]))}
    elif jenis == "aktivitas":
        row = {"kanal": str(d.get("kanal", "Catatan"))[:20], "teks": str(d["teks"])[:300],
               "jadwal": str(d.get("jadwal", ""))[:20], "prioritas": str(d.get("prioritas", ""))[:12],
               "oleh": u["name"], "ts": time.time()}
    elif jenis == "dokumen":
        url = str(d.get("url", ""))[:300]
        if url and not re.match(r"https://", url):
            raise erp.Bad("tautan dokumen harus https://")
        row = {"nama": str(d["nama"])[:120], "status": str(d.get("status", "Draf"))[:20], "url": url, "ts": time.time()}
    else:
        raise erp.Bad("jenis tidak dikenal")
    with v.tx():
        r = v.sql("SELECT isi FROM peluang WHERE id=%s AND tenant_id=%s FOR UPDATE", (pid, erp.TENANT)).fetchone()
        if not r:
            raise erp.Bad("peluang tidak ditemukan")
        o = json.loads(r["isi"])
        if jenis == "barang" and o.get("faktur"):
            raise erp.Bad("peluang sudah ditagih; baris barang dikunci")
        o[jenis].append(row)
        _catat(o, u, "Tambah " + jenis)
        v.sql("UPDATE peluang SET isi=%s, diubah=%s WHERE id=%s", (json.dumps(o), time.time(), pid))
    return _hasil(pid)


def a_maju(d, u):
    with v.tx():
        r, o = _ambil(d["id"])
        if int(d["dari"]) != r["tahap"] or r["tahap"] >= len(TAHAP) - 1:
            raise erp.Bad("tahap sudah berubah atau sudah terakhir; muat ulang")
        _catat(o, u, f"Tahap {TAHAP[r['tahap']]} -> {TAHAP[r['tahap'] + 1]}")
        n = v.sql("UPDATE peluang SET tahap=tahap+1, isi=%s, diubah=%s WHERE id=%s AND tahap=%s AND isi=%s",
                  (json.dumps(o), time.time(), r["id"], r["tahap"], r["isi"])).rowcount
        if n != 1:
            raise erp.Bad("peluang berubah bersamaan; muat ulang")
    return _hasil(r["id"])


def a_tagih(d, u):
    """Peluang MENANG -> faktur kredit, sekali saja. Baris berkode SKU memotong stok dan membukukan HPP; jasa butuh jasa=1."""
    pid = int(d["id"])
    with v.tx():
        r = v.sql("SELECT isi FROM peluang WHERE id=%s AND tenant_id=%s FOR UPDATE", (pid, erp.TENANT)).fetchone()
        if not r:
            raise erp.Bad("peluang tidak ditemukan")
        h, o = _hasil(pid), json.loads(r["isi"])
        if o.get("hasil") != "MENANG":
            raise erp.Bad("hanya peluang MENANG yang bisa ditagih")
        if o.get("faktur"):
            raise erp.Bad("sudah ditagih: " + o["faktur"])
        if h["di_bawah_lantai"]:
            raise erp.Bad("ada harga di bawah lantai")
        if Decimal(h["nilai"]) <= 0:
            raise erp.Bad("belum ada baris barang")
        barang, jasa = [], Decimal(0)
        for b in h["barang"]:
            kode = b["produk"].strip().upper()
            if kode in v.GRADES:
                qty = _angka(b["qty"])
                if qty != int(qty) or qty < 1:
                    raise erp.Bad(f"qty {kode} harus bilangan bulat")
                barang.append((b["jumlah"], (kode, int(qty))))
            elif str(d.get("jasa")) == "1":
                jasa += Decimal(b["jumlah"])
            else:
                raise erp.Bad(f"{b['produk']} bukan kode SKU; isi jasa=1 bila ini jasa")
        if jasa:
            barang.append((str(jasa), None))
        nomor = []
        for i, (jumlah, stok) in enumerate(barang, 1):
            nomor.append(f"{erp.TENANT}/{h['kode']}-{i}")
            piutang.faktur(nomor[-1], o["akun"][:80], erp.sen(jumlah), (o.get("mata_uang") or "MYR").upper(),
                           erp.today(), d.get("tempo"), u["name"], stok, d.get("ppn"), cabang=h["cabang"])
        o["faktur"] = ", ".join(nomor)
        _catat(o, u, "Ditagih: " + o["faktur"])
        v.sql("UPDATE peluang SET isi=%s, diubah=%s WHERE id=%s", (json.dumps(o), time.time(), pid))
    return _hasil(pid)


def a_selesai(d, u):
    """Tandai satu aktivitas/tugas selesai (riwayat tetap ada)."""
    pid, i = int(d["id"]), int(d["indeks"])
    with v.tx():
        r = v.sql("SELECT isi FROM peluang WHERE id=%s AND tenant_id=%s FOR UPDATE", (pid, erp.TENANT)).fetchone()
        if not r:
            raise erp.Bad("peluang tidak ditemukan")
        o = json.loads(r["isi"])
        if not 0 <= i < len(o["aktivitas"]):
            raise erp.Bad("aktivitas tidak ditemukan")
        o["aktivitas"][i]["selesai"] = True
        _catat(o, u, "Selesai: " + o["aktivitas"][i]["teks"])
        v.sql("UPDATE peluang SET isi=%s, diubah=%s WHERE id=%s", (json.dumps(o), time.time(), pid))
    return _hasil(pid)


def _baris(q):
    return [{k: (float(x) if isinstance(x, Decimal) else x) for k, x in dict(r).items()}
            for r in v.sql(q, (erp.TENANT,)).fetchall()]


def a_pesanan(d, u):
    return _baris("SELECT order_id AS pesanan, buyer_id AS pembeli, grade AS produk, qty, total, status "
                  "FROM invoices WHERE tenant_id=%s ORDER BY order_id DESC LIMIT 200")


def a_faktur(d, u):
    return _baris("SELECT no AS nomor, code AS kode_verifikasi FROM docs WHERE tenant_id=%s ORDER BY no DESC LIMIT 200")


def a_pengiriman(d, u):
    return _baris("SELECT order_id AS pesanan, buyer_id AS pembeli, track AS kurir, ship_income AS ongkir_diterima, "
                  "ship_cost AS biaya_kirim, created_at AS tanggal FROM ledger WHERE tenant_id=%s ORDER BY id DESC LIMIT 200")


def a_pemasok(d, u):
    #  tabel pos milik instalasi ini (satu entitas), sama dengan aksi "stock"
    return [{"pemasok": r["supplier"], "jumlah_po": r["n"], "po_terakhir": r["t"]} for r in v.sql(
        "SELECT supplier, COUNT(*) n, MAX(created_at) t FROM pos GROUP BY supplier ORDER BY supplier").fetchall()]


erp.daftarkan_aksi({"daftar_pesanan": ("report", a_pesanan), "daftar_faktur": ("report", a_faktur),
                    "daftar_pengiriman": ("report", a_pengiriman), "daftar_pemasok": ("inv", a_pemasok)},
                   baca={"daftar_pesanan", "daftar_faktur", "daftar_pengiriman", "daftar_pemasok"})
erp.daftarkan_aksi({"peluang_daftar": ("mkt", a_daftar), "peluang_get": ("mkt", a_get), "peluang_ramal": ("mkt", a_ramal),
    "peluang_radar": ("mkt", a_radar), "peluang_tagih": ("gl", a_tagih), "peluang_simpan": ("mkt", a_simpan),
                    "peluang_tambah": ("mkt", a_tambah), "peluang_maju": ("mkt", a_maju),
                    "peluang_selesai": ("mkt", a_selesai)},
                   baca={"peluang_daftar", "peluang_get", "peluang_ramal", "peluang_radar"})

