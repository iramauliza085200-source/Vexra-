"""VEXRA KENDALI: satu pintu untuk setiap tindakan uang yang diminta agen AI, di atas mesin yang sudah ada.

Jaga   : mandat per agen dan per aksi (batas otomatis, batas keras, anggaran harian), lantai kas, tombol henti.
         Pemeriksaan ini kait ``periksa`` sehingga diulang juga saat pengajuan yang disetujui akhirnya dijalankan.
Kembar : tiap permintaan disimulasikan dulu; seluruh antrean persetujuan bisa disimulasikan berurutan sekaligus.
Bukti  : keputusan agen menjadi daun pohon Merkle (vexra_v31_merkle) dengan titik periksa bertanda tangan
         (vexra_v31_saksi); diverifikasi di luar server oleh vexra_v31_verifikasi_bukti.py.
Persetujuan memakai vexra_v31_alur; nilai tiap aksi memakai alur.NILAI. Tes: python test_kendali.py
"""

import base64
import hashlib
import json
import os
import secrets
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import vexra_v31_alur as alur
import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp
import vexra_v31_merkle as MK
import vexra_v31_saksi as saksi

#  "decide" tidak pernah boleh dimandatkan: agen tidak boleh memutuskan usulan
AKSI_AGEN = frozenset(alur.NILAI) - {"decide"}
UMUR_KUNCI = 90 * 86400

SKEMA = """
CREATE TABLE IF NOT EXISTS kdl_agen(tenant_id TEXT NOT NULL, agen TEXT NOT NULL, aktif BIGINT NOT NULL DEFAULT 1,
 kas_minimum BIGINT NOT NULL DEFAULT 0, PRIMARY KEY(tenant_id, agen));
CREATE TABLE IF NOT EXISTS kdl_mandat(tenant_id TEXT NOT NULL, agen TEXT NOT NULL, aksi TEXT NOT NULL,
 otomatis BIGINT NOT NULL, maksimum BIGINT NOT NULL, harian BIGINT NOT NULL, PRIMARY KEY(tenant_id, agen, aksi));
CREATE TABLE IF NOT EXISTS kdl_pakai(tenant_id TEXT NOT NULL, agen TEXT NOT NULL, hari TEXT NOT NULL, sen BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS kdl_keputusan(tenant_id TEXT NOT NULL, n BIGINT NOT NULL, catatan TEXT NOT NULL, PRIMARY KEY(tenant_id, n));
CREATE TABLE IF NOT EXISTS kdl_titik(tenant_id TEXT NOT NULL, n BIGINT NOT NULL, note TEXT NOT NULL, PRIMARY KEY(tenant_id, n));
"""


#  ---------- BUKTI ----------
def _catat(agen: str, aksi: str, data: dict, nilai: int, status: str, alasan: str = "") -> int:
    with v.tx():
        n = v.sql("SELECT COALESCE(MAX(n),0)+1 FROM kdl_keputusan WHERE tenant_id=%s", (erp.TENANT,)).fetchone()[0]
        sidik = hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()
        catatan = json.dumps(
            {"n": n, "waktu": v.now(), "agen": agen, "aksi": aksi, "nilai_sen": nilai, "status": status,
             "alasan": alasan, "sidik_data": sidik, "garam": secrets.token_hex(16)},
            sort_keys=True, ensure_ascii=False, default=str)
        v.sql("INSERT INTO kdl_keputusan VALUES(%s,%s,%s)", (erp.TENANT, n, catatan))
        v.audit(v.Sess(buyer_id=agen, tenant_id=erp.TENANT), "KENDALI_" + status, {"n": n, "aksi": aksi})
    return n


def _daun() -> list:
    return [r["catatan"].encode() for r in erp.all_(
        "SELECT catatan FROM kdl_keputusan WHERE tenant_id=%s ORDER BY n", (erp.TENANT,))]


def _titik() -> list:
    return [r["note"] for r in erp.all_("SELECT note FROM kdl_titik WHERE tenant_id=%s ORDER BY n", (erp.TENANT,))]


def a_segel(d, u):
    """Tanda tangani akar keputusan saat ini; menolak bila catatan lama berubah sejak segel terakhir."""
    try:
        kunci = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(os.getenv("VEXRA_LOG_SEED", "")))
    except ValueError as err:
        raise erp.Bad("VEXRA_LOG_SEED belum diisi (64 hex)") from err
    with v.tx():
        daun, titik = _daun(), _titik()
        if not daun:
            raise erp.Bad("belum ada keputusan")
        if titik:
            _, _, lama, akar_lama, _ = saksi.urai(titik[-1])
            if len(daun) < lama or MK.akar(daun[:lama]) != akar_lama:
                raise erp.Bad("CATATAN RUSAK: keputusan lama berubah sejak segel terakhir")
        asal = os.getenv("VEXRA_LOG_ASAL", "vexra.local/audit") + "/kendali"
        note = saksi.tanda_log(kunci, asal, len(daun), MK.akar(daun))
        v.sql("INSERT INTO kdl_titik VALUES(%s,%s,%s) ON CONFLICT DO NOTHING", (erp.TENANT, len(daun), note))
    return {"ukuran": len(daun), "kunci_publik": saksi.publik(kunci).hex()}


def a_bukti(d, u):
    """Paket bukti SATU keputusan: auditor tidak perlu melihat keputusan lain."""
    n = erp.whole(d.get("nomor"), 1, 2_000_000_000)
    daun, titik = _daun(), _titik()
    if not titik or n > saksi.urai(titik[-1])[2]:
        raise erp.Bad("keputusan ini belum disegel; jalankan kendali_segel dulu")
    ukuran = saksi.urai(titik[-1])[2]
    paket = {"catatan": daun[n - 1].decode(), "indeks": n - 1, "note": titik[-1],
             "inklusi": [base64.b64encode(h).decode() for h in MK.bukti_inklusi(daun[:ukuran], n - 1)]}
    if len(titik) > 1:  # buktikan segel sebelumnya adalah awalan segel ini: riwayat hanya bertambah
        paket["note_lama"] = titik[-2]
        paket["konsistensi"] = [base64.b64encode(h).decode()
                                for h in MK.bukti_konsistensi(daun[:ukuran], saksi.urai(titik[-2])[2])]
    return {"nama": f"bukti-{n}.json", "teks": json.dumps(paket, ensure_ascii=False, indent=1)}


#  ---------- JAGA ----------
def _mandat(agen: str, aksi: str, nilai: int) -> dict:
    """Satu-satunya aturan mandat; dipakai saat permintaan masuk dan saat aksi benar-benar dijalankan."""
    a = v.sql("SELECT aktif,kas_minimum FROM kdl_agen WHERE tenant_id=%s AND agen=%s", (erp.TENANT, agen)).fetchone()
    semua = v.sql("SELECT aktif FROM kdl_agen WHERE tenant_id=%s AND agen='*'", (erp.TENANT,)).fetchone()
    if semua and not semua["aktif"]:
        raise erp.Bad("semua agen sedang dihentikan")
    if not a or not a["aktif"]:
        raise erp.Bad("agen tidak terdaftar atau dihentikan")
    m = v.sql("SELECT otomatis,maksimum,harian FROM kdl_mandat WHERE tenant_id=%s AND agen=%s AND aksi=%s",
              (erp.TENANT, agen, aksi)).fetchone()
    if not m:
        raise erp.Bad(f"aksi {aksi} di luar mandat")
    if nilai <= 0 or nilai > m["maksimum"]:
        raise erp.Bad("nilai di luar batas keras mandat")
    pakai = v.sql("SELECT COALESCE(SUM(sen),0) FROM kdl_pakai WHERE tenant_id=%s AND agen=%s AND hari=%s",
                  (erp.TENANT, agen, erp.today())).fetchone()[0]
    if int(pakai) + nilai > m["harian"]:
        raise erp.Bad("anggaran harian agen habis")
    return {"otomatis": m["otomatis"], "kas_minimum": a["kas_minimum"]}


def periksa_mandat(aksi, d, u):
    if u.get("role") != "agen":
        return None
    nilai = alur.NILAI[aksi](d)
    _mandat(u["name"], aksi, nilai)

    def catat(hasil):
        v.sql("INSERT INTO kdl_pakai VALUES(%s,%s,%s,%s)", (erp.TENANT, u["name"], erp.today(), nilai))
        _catat(u["name"], aksi, d, nilai, "DIJALANKAN")

    return erp.Periksa(setelah=catat)


def _kas_tersedia() -> int:
    """Kas buku dikurangi PO yang sudah jadi komitmen tetapi belum dibayar."""
    komitmen = v.sql("SELECT COALESCE(SUM(qty*unit_cost),0) FROM pos WHERE status IN ('ORDERED','RECEIVED')").fetchone()[0]
    return erp.balances()["1000"] - int(komitmen)


def a_ajukan(d, u):
    """Dipanggil agen AI: aksi, data (objek JSON). Hasil: DIJALANKAN, MENUNGGU (butuh manusia), atau DITOLAK."""
    if u["role"] != "agen":
        raise erp.Bad("khusus akun agen")
    aksi, data = str(d.get("aksi", "")), d.get("data")
    if not isinstance(data, dict):
        raise erp.Bad("data harus objek JSON")
    nilai = 0

    def tolak(alasan):
        n = _catat(u["name"], aksi, data, nilai, "DITOLAK", alasan)
        return {"status": "DITOLAK", "alasan": alasan, "nomor": n}

    try:
        if aksi not in AKSI_AGEN:
            return tolak("aksi tidak boleh diminta agen")
        nilai = alur.NILAI[aksi](data)
        m = _mandat(u["name"], aksi, nilai)
        dampak = erp.simulasikan(lambda: erp.jalankan(aksi, data, u, sudah=frozenset({"alur", "batas_nilai"})))
        if not dampak.get("bisa_dijalankan"):
            return tolak(dampak.get("alasan", "tidak bisa dijalankan"))
        keluar = sum(erp.sen(b["kredit"]) - erp.sen(b["debit"]) for b in dampak["jurnal"] if b["akun"] == "1000")
        if aksi == "po_new":  # belum ada jurnal, tetapi kas sudah terikat
            keluar = max(keluar, nilai)
        #  lantai kas diperiksa di bawah kunci transaksi: dua permintaan serentak tidak bisa sama-sama lolos
        with v.tx():
            alasan = ""
            if nilai > m["otomatis"]:
                alasan = "di atas batas otomatis"
            elif keluar > 0 and _kas_tersedia() - keluar < m["kas_minimum"]:
                alasan = "kas tersedia akan turun di bawah lantai"
            if alasan:
                hasil = alur.ajukan(aksi, data, u, alur.rantai_untuk(aksi, nilai) or ["owner"], nilai)
                n = _catat(u["name"], aksi, data, nilai, "MENUNGGU", alasan)
                return {"status": "MENUNGGU", "alasan": alasan, "nomor": n, "pengajuan": hasil["menunggu_persetujuan"],
                        "dampak": dampak}
            hasil = erp.jalankan(aksi, data, u)
    except erp.Bad as e:
        return tolak(str(e))
    except (ValueError, TypeError, KeyError, OverflowError):
        return tolak("input tidak sah")
    if isinstance(hasil, dict) and ("menunggu_persetujuan" in hasil or "needs_approval" in hasil):
        n = _catat(u["name"], aksi, data, nilai, "MENUNGGU", "aturan persetujuan perusahaan")
        return {"status": "MENUNGGU", "nomor": n, "hasil": hasil}
    return {"status": "DIJALANKAN", "hasil": hasil}


def a_daftarkan(d, u):
    """Buat atau putar kunci agen. Kunci hanya ditampilkan sekali dan berlaku 90 hari."""
    nama = erp.text(d.get("agen"), 40).lower()
    lama = v.sql("SELECT role FROM erp_users WHERE name=%s", (nama,)).fetchone()
    if nama == "*" or (lama and lama["role"] != "agen"):
        raise erp.Bad("nama itu sudah dipakai akun manusia")
    lantai = erp.sen(d.get("kas_minimum") or 0)
    kunci = secrets.token_urlsafe(32)
    with v.tx():
        erp.user_set(nama, secrets.token_urlsafe(32), "agen")
        v.sql("INSERT INTO erp_tokens VALUES(%s,%s,%s)",
              (hashlib.sha256(kunci.encode()).hexdigest(), nama, time.time() + UMUR_KUNCI))
        v.sql("INSERT INTO kdl_agen(tenant_id,agen,kas_minimum) VALUES(%s,%s,%s) "
              "ON CONFLICT (tenant_id,agen) DO UPDATE SET kas_minimum=excluded.kas_minimum", (erp.TENANT, nama, lantai))
    return {"agen": nama, "kunci": kunci}


def a_mandat(d, u):
    agen, aksi = erp.text(d.get("agen"), 40).lower(), str(d.get("aksi", ""))
    if aksi not in AKSI_AGEN:
        raise erp.Bad("aksi: " + ", ".join(sorted(AKSI_AGEN)))
    if not v.sql("SELECT 1 FROM kdl_agen WHERE tenant_id=%s AND agen=%s", (erp.TENANT, agen)).fetchone():
        raise erp.Bad("agen belum didaftarkan")
    if str(d.get("hapus", "")).lower() == "ya":
        v.sql("DELETE FROM kdl_mandat WHERE tenant_id=%s AND agen=%s AND aksi=%s", (erp.TENANT, agen, aksi))
        return "mandat dicabut"
    oto, maks, hari = (erp.sen(d.get(k)) for k in ("otomatis", "maksimum", "harian"))
    if not (0 <= oto <= maks <= hari and maks > 0):
        raise erp.Bad("syarat: otomatis <= maksimum <= harian")
    v.sql("INSERT INTO kdl_mandat VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,agen,aksi) "
          "DO UPDATE SET otomatis=excluded.otomatis, maksimum=excluded.maksimum, harian=excluded.harian",
          (erp.TENANT, agen, aksi, oto, maks, hari))
    return "mandat tersimpan"


def a_henti(d, u):
    """Tombol henti. agen='*' menghentikan semua; aktif=ya menghidupkan lagi."""
    agen = erp.text(d.get("agen"), 40).lower()
    aktif = str(d.get("aktif", "")).lower() == "ya"
    if agen != "*" and not v.sql("SELECT 1 FROM kdl_agen WHERE tenant_id=%s AND agen=%s", (erp.TENANT, agen)).fetchone():
        raise erp.Bad("agen tidak ditemukan")
    v.sql("INSERT INTO kdl_agen(tenant_id,agen,aktif) VALUES(%s,%s,%s) "
          "ON CONFLICT (tenant_id,agen) DO UPDATE SET aktif=excluded.aktif", (erp.TENANT, agen, aktif))
    return {"agen": agen, "aktif": aktif}


def a_panel(d, u):
    hari = erp.today()
    return [dict(r, otomatis=erp.rm(r["otomatis"] or 0), maksimum=erp.rm(r["maksimum"] or 0), harian=erp.rm(r["harian"] or 0),
                 terpakai=erp.rm(int(r["terpakai"]))) for r in erp.all_(
        "SELECT a.agen,a.aktif,m.aksi,m.otomatis,m.maksimum,m.harian,"
        "(SELECT COALESCE(SUM(p.sen),0) FROM kdl_pakai p WHERE p.tenant_id=a.tenant_id AND p.agen=a.agen AND p.hari=%s) terpakai "
        "FROM kdl_agen a LEFT JOIN kdl_mandat m ON m.tenant_id=a.tenant_id AND m.agen=a.agen "
        "WHERE a.tenant_id=%s ORDER BY a.agen,m.aksi", (hari, erp.TENANT))]


#  ---------- KEMBAR ----------
def a_kembar(d, u):
    """Jalankan SELURUH antrean persetujuan berurutan lalu batalkan: mana yang gagal setelah yang lain disetujui."""
    antre = [(f"alur#{r['id']}", r["aksi"], lambda r=r: alur._eksekusi(r)) for r in erp.all_(
        "SELECT * FROM alur_ajuan WHERE tenant_id=%s AND status='MENUNGGU' ORDER BY id LIMIT 50", (erp.TENANT,))]
    for r in erp.all_("SELECT * FROM ent_approvals WHERE status='PENDING' ORDER BY id LIMIT 50"):
        maker = v.sql("SELECT name,role FROM erp_users WHERE name=%s", (r["maker"],)).fetchone()
        if maker:
            antre.append((f"batas_nilai#{r['id']}", r["action"], lambda r=r, m=maker: ent._eksekusi(r, m)))
    baris = []

    def semua():
        for ref, aksi, jalan in antre:
            try:
                with v._db.bagian():
                    jalan()
            except erp.Bad as e:
                hasil = {"bisa": False, "alasan": str(e)}
            else:
                hasil = {"bisa": True, "alasan": ""}
            baris.append({"pengajuan": ref, "aksi": aksi, **hasil, "kas_tersedia": erp.rm(_kas_tersedia())})

    awal = erp.rm(_kas_tersedia())
    erp.simulasikan(semua)
    return {"kas_tersedia_sekarang": awal, "kas_terendah": min([awal, *(b["kas_tersedia"] for b in baris)]), "baris": baris}


def pasang() -> None:
    v._db.executescript(SKEMA)
    erp.daftarkan_aksi(
        {"agen_ajukan": ("agen", a_ajukan), "agen_daftarkan": ("owner", a_daftarkan), "agen_mandat": ("owner", a_mandat),
         "agen_henti": ("owner", a_henti), "agen_panel": ("report", a_panel), "kembar_antrean": ("owner", a_kembar),
         "kendali_segel": ("gl", a_segel), "kendali_bukti": ("report", a_bukti)},
        baca={"agen_panel", "kembar_antrean", "kendali_bukti"},
    )
    erp.kait_aksi("periksa", "mandat", AKSI_AGEN, periksa_mandat)

