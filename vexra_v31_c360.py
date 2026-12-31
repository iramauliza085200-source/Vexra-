"""Customer 360: satu profil atas identitas yang tersebar (chat WA/Telegram, member POS, pelanggan SO, pembeli webstore).

Data sumber tidak disalin dan tidak diubah: hanya TAUTAN identitas -> profil. Penggabungan selalu keputusan manusia,
tercatat, dan bisa dibatalkan. Saran duplikat hanya dari nomor telepon yang sama persis (tanpa tebakan nama).
Ekspor per pelanggan mendukung portabilitas data (PDPA Malaysia, Akta A1727, berlaku 1 Juni 2025).
Tes: python test_c360.py
"""
import json
from datetime import datetime, timezone

import vexra_v31_base as v
import vexra_v31_erp as erp
from vexra_v31_billplz import nomor as nomor_telp

SKEMA = """
CREATE TABLE IF NOT EXISTS c360_identitas(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, jenis TEXT NOT NULL,
 nilai TEXT NOT NULL, telp TEXT NOT NULL DEFAULT '', profil BIGINT NOT NULL DEFAULT 0, UNIQUE(tenant_id, jenis, nilai));
CREATE TABLE IF NOT EXISTS c360_gabung(id BIGSERIAL PRIMARY KEY, tenant_id TEXT NOT NULL, dari BIGINT NOT NULL, ke BIGINT NOT NULL,
 dipindah TEXT NOT NULL, alasan TEXT NOT NULL, oleh TEXT NOT NULL, waktu TEXT NOT NULL, batal_oleh TEXT NOT NULL DEFAULT '');
"""


def _telp(x) -> str:
    x = str(x or "")
    if x.startswith("tg_"):
        return ""
    n = nomor_telp(x)
    return n if 8 <= len(n) <= 15 else ""  # E.164 paling panjang 15 digit


def segarkan() -> int:
    """Daftarkan identitas baru dari tabel sumber. Aman diulang; tidak menyentuh tautan yang sudah ada."""
    t = erp.TENANT
    sumber = [("chat", r["buyer_id"], _telp(r["buyer_id"])) for r in erp.all_("SELECT buyer_id FROM customers WHERE tenant_id=%s", (t,))]
    sumber += [("member", r["telp"], _telp(r["telp"])) for r in erp.all_("SELECT telp FROM loy_anggota WHERE tenant_id=%s", (t,))]
    sumber += [("so", r["pelanggan"], "") for r in erp.all_(
        "SELECT pelanggan FROM so_order WHERE tenant_id=%s UNION SELECT pelanggan FROM ar_faktur WHERE tenant_id=%s", (t, t))
        if not r["pelanggan"].startswith("KANAL:")]
    sumber += [("toko", r["pembeli"], _telp(r["telp"])) for r in erp.all_(
        "SELECT pembeli, MAX(telp) AS telp FROM kanal_pembeli WHERE tenant_id=%s GROUP BY pembeli", (t,))]
    ada = {(r["jenis"], r["nilai"]) for r in erp.all_("SELECT jenis,nilai FROM c360_identitas WHERE tenant_id=%s", (t,))}
    baru = [s for s in sumber if (s[0], s[1]) not in ada]
    with v.tx():
        for jenis, nilai, telp in baru:
            r = v.sql("INSERT INTO c360_identitas(tenant_id,jenis,nilai,telp) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
                      (t, jenis, nilai, telp)).fetchone()
            if r:
                v.sql("UPDATE c360_identitas SET profil=%s WHERE id=%s", (r[0], r[0]))
    return len(baru)


def _identitas(profil: int) -> list:
    r = erp.all_("SELECT id,jenis,nilai,telp FROM c360_identitas WHERE tenant_id=%s AND profil=%s ORDER BY id", (erp.TENANT, profil))
    if not r:
        raise erp.Bad("profil tidak ditemukan")
    return r


def _samar(x: str) -> str:
    return x if len(x) <= 6 else x[:4] + "*" * (len(x) - 6) + x[-2:]


def _nilai(nilai: str, u) -> str:
    return nilai if u["role"] == "owner" else _samar(nilai)


def a_cari(d, u):
    segarkan()
    q = str(d.get("cari") or "").strip().lower()
    telp = _telp(q) if q else ""
    r = erp.all_("SELECT profil,jenis,nilai FROM c360_identitas WHERE tenant_id=%s AND (%s='' OR strpos(lower(nilai),%s)>0 "
                 "OR (%s<>'' AND telp=%s)) ORDER BY profil,id LIMIT 200", (erp.TENANT, q, q, telp, telp))
    hasil: dict = {}
    for x in r:
        hasil.setdefault(x["profil"], []).append(x["jenis"] + " " + _nilai(x["nilai"], u))
    return [{"profil": p, "identitas": ", ".join(i)} for p, i in hasil.items()]


def a_duplikat(d, u):
    segarkan()
    return [{"telp": _nilai(r["telp"], u), "profil": r["profil"]} for r in erp.all_(
        "SELECT telp, string_agg(DISTINCT profil::text, ',') AS profil FROM c360_identitas WHERE tenant_id=%s AND telp<>'' "
        "GROUP BY telp HAVING COUNT(DISTINCT profil)>1 ORDER BY telp LIMIT 200", (erp.TENANT,))]


def a_gabung(d, u):
    ke, dari = erp.whole(d.get("ke")), erp.whole(d.get("dari"))
    alasan = erp.text(d.get("alasan"), 200)
    if ke == dari:
        raise erp.Bad("dua profil harus berbeda")
    with v.tx():
        _identitas(ke)
        ids = [x["id"] for x in _identitas(dari)]
        v.sql("UPDATE c360_identitas SET profil=%s WHERE tenant_id=%s AND profil=%s", (ke, erp.TENANT, dari))
        g = v.sql("INSERT INTO c360_gabung(tenant_id,dari,ke,dipindah,alasan,oleh,waktu) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                  (erp.TENANT, dari, ke, json.dumps(ids), alasan, u["name"], v.now())).fetchone()[0]
    return {"gabung_id": g, "profil": ke}


def a_pisah(d, u):
    with v.tx():
        g = v.sql("SELECT * FROM c360_gabung WHERE id=%s AND tenant_id=%s AND batal_oleh='' FOR UPDATE",
                  (erp.whole(d.get("gabung_id")), erp.TENANT)).fetchone()
        if not g:
            raise erp.Bad("penggabungan tidak ada atau sudah dibatalkan")
        ids = json.loads(g["dipindah"])
        kini = {x["id"] for x in _identitas(g["ke"])} if v.sql(
            "SELECT 1 FROM c360_identitas WHERE tenant_id=%s AND profil=%s", (erp.TENANT, g["ke"])).fetchone() else set()
        if not set(ids) <= kini:
            raise erp.Bad("batalkan dulu penggabungan yang lebih baru atas profil ini")
        for i in ids:
            v.sql("UPDATE c360_identitas SET profil=%s WHERE id=%s", (g["dari"], i))
        v.sql("UPDATE c360_gabung SET batal_oleh=%s WHERE id=%s", (u["name"], g["id"]))
    return {"profil": g["dari"]}


def _iso(ts) -> str:
    return datetime.fromtimestamp(float(ts), timezone.utc).isoformat(timespec="seconds") if ts else ""


def rakit(profil: int) -> dict:
    """Seluruh data satu pelanggan, belum disamarkan. Dipakai layar profil dan ekspor."""
    t = erp.TENANT
    ident = _identitas(profil)
    per = {j: [x["nilai"] for x in ident if x["jenis"] == j] for j in ("chat", "member", "so", "toko")}
    waktu, izin, poin = [], [], 0

    def catat(kapan, jenis, ringkas):
        waktu.append({"waktu": kapan or "", "jenis": jenis, "ringkas": ringkas})

    for b in per["chat"]:
        c = v.sql("SELECT optin,optout FROM customers WHERE tenant_id=%s AND buyer_id=%s", (t, b)).fetchone()
        if c:
            izin.append({"identitas": b, "pemasaran": "DITOLAK" if c["optout"] else "SETUJU" if c["optin"] else "BELUM ADA"})
        for r in erp.all_("SELECT channel,dir,text,ts FROM crm_msgs WHERE tenant_id=%s AND buyer_id=%s ORDER BY id DESC LIMIT 100", (t, b)):
            catat(_iso(r["ts"]), "pesan", f"{r['channel']} {r['dir']}: {r['text'] or ''}")
        for r in erp.all_("SELECT order_id,total,status FROM invoices WHERE tenant_id=%s AND buyer_id=%s", (t, b)):
            catat("", "invois chat", f"{r['order_id']} {r['total']} {r['status']}")
        for r in erp.all_("SELECT kind,note,status,created FROM crm_tasks WHERE tenant_id=%s AND buyer_id=%s", (t, b)):
            catat(_iso(r["created"]), "tugas", f"{r['kind']} {r['note']} ({r['status']})")
    so = [r["so_nomor"] for p in per["toko"] for r in erp.all_(
        "SELECT o.so_nomor FROM kanal_pembeli b JOIN kanal_order o ON o.tenant_id=b.tenant_id AND o.akun=b.akun "
        "AND o.no_luar=b.no_luar WHERE b.tenant_id=%s AND b.pembeli=%s AND o.so_nomor<>''", (t, p))]
    so += [r["nomor"] for n in per["so"] for r in erp.all_("SELECT nomor FROM so_order WHERE tenant_id=%s AND pelanggan=%s", (t, n))]
    faktur = {r["nomor"]: r for n in per["so"] for r in erp.all_(
        "SELECT nomor,tanggal,sisa,asing FROM ar_faktur WHERE tenant_id=%s AND pelanggan=%s", (t, n))}
    for n in so:
        o = v.sql("SELECT status,dibuat FROM so_order WHERE tenant_id=%s AND nomor=%s", (t, n)).fetchone()
        if not o:
            continue
        catat(o["dibuat"], "sales order", f"{n} {o['status']}")
        for r in erp.all_("SELECT DISTINCT f.nomor,f.tanggal,f.sisa,f.asing FROM so_order s JOIN so_kirim k ON k.so_id=s.id JOIN ar_faktur f "
                          "ON f.tenant_id=k.tenant_id AND f.nomor=k.faktur WHERE s.tenant_id=%s AND s.nomor=%s", (t, n)):
            faktur[r["nomor"]] = r
    for r in faktur.values():
        catat(r["tanggal"], "faktur", f"{r['nomor']} {erp.rm(r['asing'])}, sisa {erp.rm(r['sisa'])}")
    for m in per["member"]:
        poin += int(v.sql("SELECT COALESCE(SUM(sisa),0) FROM loy_lot WHERE tenant_id=%s AND telp=%s", (t, m)).fetchone()[0])
    riwayat = erp.all_(
        "SELECT id AS gabung_id,dari,ke,alasan,oleh,waktu,batal_oleh FROM c360_gabung WHERE tenant_id=%s AND (ke=%s OR dari=%s) ORDER BY id",
        (t, profil, profil))
    return {"profil": profil, "identitas": [{"jenis": x["jenis"], "nilai": x["nilai"]} for x in ident],
            "piutang_terbuka": erp.rm(sum(r["sisa"] for r in faktur.values())), "poin": poin, "izin": izin,
            "penggabungan": riwayat, "linimasa": sorted(waktu, key=lambda x: x["waktu"], reverse=True)}


def a_profil(d, u):
    segarkan()
    p = rakit(erp.whole(d.get("profil")))
    if u["role"] != "owner":
        for x in p["identitas"]:
            x["nilai"] = _samar(x["nilai"])
        for x in p["izin"]:
            x["identitas"] = _samar(x["identitas"])
    return p


def a_ekspor(d, u):
    segarkan()
    return rakit(erp.whole(d.get("profil")))


AKSI = {
    "pelanggan_cari": ("mkt", a_cari), "pelanggan_profil": ("mkt", a_profil), "pelanggan_duplikat": ("mkt", a_duplikat),
    "pelanggan_gabung": ("mkt", a_gabung), "pelanggan_pisah": ("owner", a_pisah), "pelanggan_ekspor": ("owner", a_ekspor),
}


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(AKSI, baca={"pelanggan_cari", "pelanggan_profil", "pelanggan_duplikat", "pelanggan_ekspor"})

