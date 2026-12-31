"""VEXRA v31: pengaman disambungkan ke alur nyata. Tes: python vexra_v31_pengaman.py
Tes database (STAGING saja): DATABASE_URL=... python vexra_v31_pengaman.py --pg
ENV: BATAS_KELUAR (per 24 jam, bawaan 10000), BANK_ACCOUNT_NUMBER"""

import contextlib
import functools
import logging
import os
import re
import sys
import threading
import time

import vexra_v31_ide as I

log = logging.getLogger("vexra.v26")

PERAN_UANG = ("ADMIN", "MANAGER", "OWNER")


def uang_keluar(n, p):
    """(nilai yang dihitung ke batas harian, wajib rekening tujuan) dari baris jurnal yang akan diposting.
    Pindah antar kas bukan arus keluar (IAS 7.9), tetapi tarik tunai dari bank tetap memakan batas."""
    import vexra_v31_modul  # noqa: F401  (memuat modul berurutan)
    from vexra_v31_dasar import UM, D, jenis_akun
    from vexra_v31_ghi import PETA

    if n == 25:
        baris = p.get("baris") or []
    elif n == 78:
        d, k = PETA[p["peristiwa"]]
        baris = [[d, "D", p["jumlah"]], [k, "K", p["jumlah"]]]
    else:
        return D(0), False
    total = bank = D(0)
    for a, s, x in baris:
        j = jenis_akun(a)
        if j is None:
            continue
        #  huruf kecil "k" tetap dihitung sebagai kredit (uang keluar)
        v = D(UM(x)) if str(s).strip().upper() == "K" else -D(UM(x))
        total += v
        if j == "bank":
            bank += v
    total, bank = max(total, D(0)), max(bank, D(0))
    return max(total, bank), total > 0 and bank > 0


def _rek(x):
    return re.sub(r"\D", "", str(x or ""))


def _catat(core, co, n, actor, isi) -> None:
    f = getattr(core, "audit", None)
    if f:
        f(co, n, actor, isi)


def verifikasi_rekening(core, co, rekening, role, actor):
    """Orang KEDUA membenarkan rekening lewat saluran lain (saran FBI IC3 untuk penipuan BEC)."""
    if role not in PERAN_UANG:
        return {"ok": False, "err": "RBAC_DITOLAK"}
    with getattr(core, "LOCK", _L):
        toko, rek = core.Toko(co), _rek(rekening)
        r = toko.get("rekening", rek)
        if r is None:
            return {"ok": False, "err": "REKENING_BELUM_DIAJUKAN"}
        if not isinstance(r, dict):
            r = {"sejak": r, "diajukan": None}
        if not actor or r.get("diajukan") == actor:
            return {"ok": False, "err": "VERIFIKATOR_HARUS_ORANG_LAIN"}
        r.update(diverifikasi=actor, saat_verifikasi=time.time())
        toko.put("rekening", rek, r)
        _catat(core, co, 25, actor, {"verifikasi_rekening": rek})
    return {"ok": True, "rekening": rek}


def temuan_akun(core, co):
    """Jurnal LAMA yang memakai akun di luar daftar resmi (mungkin lolos sebelum perbaikan ini)."""
    from vexra_v31_dasar import jenis_akun

    hasil = []
    for ref, j in core.Toko(co).items("jurnal"):
        for a, s, x in j["baris"]:
            try:
                jenis_akun(a)
            except ValueError:
                hasil.append({"ref": ref, "akun": a, "sisi": s, "nilai": x})
    return hasil


class _Batal(Exception):
    def __init__(self, r) -> None:
        self.r = r


_L = threading.RLock()


def rem_uang(core, asli, n, p=None, role="ADMIN", actor="sys", co="HQ"):
    kunci = getattr(core, "LOCK", _L)
    from vexra_v31_dasar import D

    p = p or {}
    try:
        nilai, perlu = uang_keluar(n, p)
    except (KeyError, TypeError, ValueError, ArithmeticError) as e:
        return {"ok": False, "err": "INPUT_TIDAK_VALID: %r" % e}
    if not nilai > 0:
        return asli(n, p, role, actor, co)
    if role not in PERAN_UANG:
        return {"ok": False, "err": "RBAC_DITOLAK"}
    try:
        batas = D(os.getenv("BATAS_KELUAR", "10000"))  # nan/inf/teks: gagal-tertutup
    except (ValueError, ArithmeticError):
        return {"ok": False, "err": "BATAS_KELUAR_TIDAK_VALID"}
    db = getattr(core, "DB", None)
    try:
        with kunci, db.tx() if db else contextlib.nullcontext():
            toko, pusat, kini = core.Toko(co), core.Toko(co.split("/")[0]), time.time()
            if toko.get("jurnal", p.get("ref")):
                return asli(n, p, role, actor, co)  # ulangan: modul menolak sendiri
            if perlu:
                rek = _rek(p.get("rekening"))
                if not rek:
                    return {"ok": False, "err": "REKENING_WAJIB"}
                r = toko.get("rekening", rek)
                if r is None:
                    r = {"sejak": kini, "diajukan": actor}
                    toko.put("rekening", rek, r)
                    _catat(core, co, n, actor, {"rekening_baru": rek})
                elif not isinstance(r, dict):
                    r = {"sejak": r, "diajukan": None}
                if I.g02_rekening_baru(r["sejak"], kini) == "TAHAN":
                    return {"ok": False, "err": "REKENING_BARU_TAHAN_72_JAM"}
                if not r.get("diverifikasi") or r["diverifikasi"] == actor:
                    return {"ok": False, "err": "REKENING_BUTUH_VERIFIKASI_ORANG_KEDUA"}
            #  batas berlaku untuk SELURUH perusahaan, cabang tidak punya jatah sendiri
            lama = pusat.get("kas_keluar", "riwayat")
            if lama is None:
                lama = pusat.get("sistem", "keluar", [])
            riwayat = [(t, str(x)) for t, x in lama if kini - t < 86400]
            if I.g04_rem_uang(riwayat + [(kini, str(nilai))], kini, batas):
                return {"ok": False, "err": "BATAS_KELUAR_HARIAN"}
            r = asli(n, p, role, actor, co)
            if not r.get("ok"):
                raise _Batal(r)  # jangan commit separuh
            if r.get("status") == "DIPOSTING":
                riwayat.append((kini, str(nilai)))
                pusat.put("kas_keluar", "riwayat", riwayat)
                if I.g06_pecah_transaksi([float(x) for _, x in riwayat], float(batas) / 2):
                    r["peringatan"] = "KEMUNGKINAN_TRANSAKSI_DIPECAH"
            return r
    except _Batal as b:
        return b.r


def pasang_rute(core) -> None:
    app = getattr(core, "app", None)
    if app is None:
        return
    from fastapi import Body, Header, HTTPException

    def siapa(k, cabang):
        i = core.identitas(k)
        if not i:
            raise HTTPException(401, "kunci tidak dikenal")
        if i[0] not in PERAN_UANG:
            raise HTTPException(403, "RBAC_DITOLAK")
        try:
            return i, core.pilih_lingkup(os.environ.get("V26_COMPANY", "HQ"), i[2], cabang)
        except PermissionError as err:
            raise HTTPException(403, "CABANG_DITOLAK") from err

    @app.post("/v26/rekening/verifikasi")
    def verif(body: dict = Body(...), x_api_key: str = Header(""), x_cabang: str = Header("")):
        i, co = siapa(x_api_key, x_cabang)
        r = verifikasi_rekening(core, co, body.get("rekening"), i[0], i[1])
        if not r["ok"]:
            raise HTTPException(409, r["err"])
        return r

    @app.get("/v26/rekening")
    def daftar(x_api_key: str = Header(""), x_cabang: str = Header("")):
        _, co = siapa(x_api_key, x_cabang)
        return dict(core.Toko(co).items("rekening"))

    @app.get("/v26/akun/temuan")
    def temuan(x_api_key: str = Header(""), x_cabang: str = Header("")):
        _, co = siapa(x_api_key, x_cabang)
        return temuan_akun(core, co)


def rekening_asing(asli, s, text, bill_text, bill_sha):
    out = asli(s, text, bill_text, bill_sha)
    if bill_text is None:
        liar = I.g14_rekening_liar(
            text or "", {re.sub(r"\D", "", os.getenv("BANK_ACCOUNT_NUMBER", ""))}
        )
        if liar:
            out["replies"] = list(out.get("replies", [])) + [
                "Demi keamanan: bayar hanya ke rekening resmi yang ada di invois kami."
            ]
            out["alert"] = (
                out.get("alert") or ""
            ) + f" | Nomor rekening asing dari {s.buyer_id}: {', '.join(liar)}"
    return out


def sidik_harian(core, bot, co) -> None:
    toko, hari = core.Toko(co), f"{bot.local():%Y-%m-%d}"
    if not toko.get("sidik", hari):
        akar = I.g05_akar_harian([f"{k}:{v}" for k, v in toko.items("jurnal")])
        toko.put("sidik", hari, akar)
        log.warning("SIDIK BUKU %s %s (simpan di luar server)", hari, akar)


def pasang(core, bot) -> None:
    pasang_rute(core)

    @bot.daftar("sidik")
    async def t_sidik():
        for s in core.lingkup(os.getenv("V26_COMPANY", "HQ")):
            sidik_harian(core, bot, s)


def tes() -> None:
    import vexra_v31_modul as V
    S = V.Memori()

    class Core:
        Toko = staticmethod(lambda co: S)
        @staticmethod
        def call(n, p, role="ADMIN", actor="sys", co="HQ"):
            return rem_uang(Core, lambda n, p, role, actor, co: V.jalankan(n, p, V.Konteks(S, role, actor)),
                            n, p, role, actor, co)

    os.environ.update(BATAS_KELUAR="100", BANK_ACCOUNT_NUMBER="111122223333")
    bayar = lambda ref, x, **k: Core.call(
        78, {"ref": ref, "peristiwa": "bayar_utang", "jumlah": x, **k}, "ADMIN"
    )
    assert bayar("a", 50)["err"] == "REKENING_WAJIB"
    assert bayar("a", 50, rekening="9999-0000-11")["err"].startswith("REKENING_BARU")
    assert (
        verifikasi_rekening(Core, "HQ", "9999000011", "ADMIN", "sys")["err"]
        == "VERIFIKATOR_HARUS_ORANG_LAIN"
    )
    assert verifikasi_rekening(Core, "HQ", "9999000011", "OWNER", "bos")["ok"]
    r = S.get("rekening", "9999000011")
    r["sejak"] = 0
    S.put("rekening", "9999000011", r)
    assert bayar("a", 60, rekening="9999000011")["status"] == "DIPOSTING"
    assert bayar("b", 60, rekening="9999000011")["err"] == "BATAS_KELUAR_HARIAN"
    assert bayar("a", 60, rekening="9999000011")["status"] == "DUPLIKAT_DIABAIKAN"
    assert (
        Core.call(25, {"ref": "z", "baris": [["Utang", "D", 90], ["Bank", "K", 90]]})["err"]
        == "REKENING_WAJIB"
    )

    class S1:
        buyer_id = "601"

    brain = functools.partial(rekening_asing, lambda *a: {"replies": [], "alert": ""})
    assert "asing" in brain(S1, "transfer ke 5555 6666 7777 ya", None, None)["alert"]
    assert not brain(S1, "sudah ke 1111 2222 3333", None, None)["alert"]
    print("TES OK")


def tes_pg() -> None:
    import vexra_v31_infra as F

    c = F.koneksi()
    F.migrasi(c)
    F.migrasi(c)
    kunci, dapat = f"uji-{time.time_ns()}", []
    assert F.antre(c, kunci, "uji", {"k": kunci}) == 1 and F.antre(c, kunci, "uji", {}) == 0
    while F.kerjakan(c, {"uji": dapat.append}):
        pass
    assert {"k": kunci} in dapat
    print("TES POSTGRESQL OK")


if __name__ == "__main__":
    tes_pg() if "--pg" in sys.argv else tes()

