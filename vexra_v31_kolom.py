"""Kolom kustom bertipe untuk peluang, proyek, tiket, dan sales order. Nama entitas dibatasi daftar tetap."""

import json
from datetime import date
from decimal import Decimal, InvalidOperation

import vexra_v31_base as v
import vexra_v31_erp as erp

ENTITAS = {"peluang": ("peluang", "mkt"), "proyek": ("prj_projects", "gl"), "tiket": ("srv_tickets", "mkt"), "so": ("so_order", "mkt")}
TIPE = ("teks", "angka", "tanggal", "pilihan")
SKEMA = """
CREATE TABLE IF NOT EXISTS kolom_def(tenant_id TEXT NOT NULL, entitas TEXT NOT NULL, nama TEXT NOT NULL, tipe TEXT NOT NULL,
 pilihan TEXT NOT NULL, PRIMARY KEY(tenant_id, entitas, nama));
CREATE TABLE IF NOT EXISTS kolom_nilai(tenant_id TEXT NOT NULL, entitas TEXT NOT NULL, rujukan BIGINT NOT NULL, nama TEXT NOT NULL,
 nilai TEXT NOT NULL, PRIMARY KEY(tenant_id, entitas, rujukan, nama));
"""


def _entitas(d, u=None) -> str:
    e = str(d.get("entitas", "")).lower()
    if e not in ENTITAS:
        raise erp.Bad("entitas: " + ", ".join(ENTITAS))
    if u and u["role"] != "owner" and ENTITAS[e][1] not in (erp.ROLES.get(u["role"]) or set()):
        raise erp.Bad("peran anda tidak boleh mengakses entitas ini")
    return e


def periksa(tipe: str, pilihan: list, x) -> str:
    t = erp.text(x, 500)
    try:
        if tipe == "angka":
            n = Decimal(t)
            if not n.is_finite():
                raise InvalidOperation
            return str(n)
        if tipe == "tanggal":
            return date.fromisoformat(t).isoformat()
    except (InvalidOperation, ValueError) as e:
        raise erp.Bad(f"nilai bukan {tipe} yang sah") from e
    if tipe == "pilihan" and t not in pilihan:
        raise erp.Bad("pilihan: " + ", ".join(pilihan))
    return t


def a_definisi(d, u):
    e, nama, tipe = _entitas(d), erp.text(d.get("nama"), 40).lower(), str(d.get("tipe", "")).lower()
    pil = [p.strip() for p in str(d.get("pilihan") or "").split(",") if p.strip()][:50]
    if tipe not in TIPE or (tipe == "pilihan") != bool(pil):
        raise erp.Bad("tipe: teks, angka, tanggal, pilihan (pilihan wajib diisi hanya untuk tipe pilihan)")
    if not v.sql("INSERT INTO kolom_def VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING nama",
                 (erp.TENANT, e, nama, tipe, json.dumps(pil))).fetchone():
        raise erp.Bad("kolom sudah ada")
    return {"nama": nama}


def _rujukan(e: str, d) -> int:
    rid = erp.whole(d.get("id"), 1, 2_000_000_000)
    if not v.sql(f"SELECT 1 FROM {ENTITAS[e][0]} WHERE id=%s AND tenant_id=%s", (rid, erp.TENANT)).fetchone():
        raise erp.Bad("data tidak ditemukan")
    return rid


def a_isi(d, u):
    e, nama = _entitas(d, u), erp.text(d.get("nama"), 40).lower()
    with v.tx():
        k = v.sql("SELECT tipe,pilihan FROM kolom_def WHERE tenant_id=%s AND entitas=%s AND nama=%s", (erp.TENANT, e, nama)).fetchone()
        if not k:
            raise erp.Bad("kolom belum didefinisikan")
        isi = periksa(k["tipe"], json.loads(k["pilihan"]), d.get("nilai"))
        v.sql("INSERT INTO kolom_nilai VALUES(%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,entitas,rujukan,nama) DO UPDATE SET nilai=excluded.nilai",
              (erp.TENANT, e, _rujukan(e, d), nama, isi))
    return {"nama": nama, "nilai": isi}


def a_lihat(d, u):
    e = _entitas(d, u)
    return erp.all_("SELECT nama,nilai FROM kolom_nilai WHERE tenant_id=%s AND entitas=%s AND rujukan=%s ORDER BY nama",
                    (erp.TENANT, e, _rujukan(e, d)))


def a_daftar_kolom(d, u):
    boleh = [e for e, (_, area) in ENTITAS.items() if u["role"] == "owner" or area in (erp.ROLES.get(u["role"]) or set())]
    return erp.all_("SELECT entitas,nama,tipe,pilihan FROM kolom_def WHERE tenant_id=%s AND entitas=ANY(%s) ORDER BY entitas,nama",
                    (erp.TENANT, boleh))


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi({"kolom_definisi": ("owner", a_definisi), "kolom_isi": ("self", a_isi), "kolom_lihat": ("self", a_lihat),
                        "kolom_daftar": ("self", a_daftar_kolom)}, baca={"kolom_lihat", "kolom_daftar"})

