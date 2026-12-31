"""Regresi: rem uang keluar tidak boleh ditembus lewat nama akun, cabang, atau batas rusak."""

import os
import vexra_v31_modul as V
import vexra_v31_pengaman as P


def _inti():
    S = {}

    class Core:
        Toko = staticmethod(lambda co: S.setdefault(co, V.Memori()))
        @staticmethod
        def call(n, p, role="ADMIN", actor="sys", co="HQ"):
            return P.rem_uang(Core, lambda n, p, role, actor, co: V.jalankan(n, p, V.Konteks(Core.Toko(co), role, actor)),
                              n, p, role, actor, co)

    os.environ.update(BATAS_KELUAR="100", AKUN_KAS="Bank:BCA", AKUN_TAMBAHAN="")
    return Core


def _j(ref, akun, nilai=9000000, lawan="Utang"):
    return {"ref": ref, "baris": [[lawan, "D", nilai], [akun, "K", nilai]]}


def test_nama_akun_palsu_ditolak() -> None:
    C = _inti()
    for i, a in enumerate(["bank", "BANK", "Bank ", "Bank BCA", "Bank:asing", "kas", "Dompet"]):
        assert C.call(25, _j("x%d" % i, a))["ok"] is False, a
    assert not C.Toko("HQ").items("jurnal")


def test_semua_akun_kas_kena_batas() -> None:
    C = _inti()
    for i, a in enumerate(["Kas", "SetaraKas"]):
        assert C.call(25, _j("k%d" % i, a))["err"] == "BATAS_KELUAR_HARIAN"
    for i, a in enumerate(["Bank", "Bank:BCA"]):
        assert C.call(25, _j("b%d" % i, a))["err"] == "REKENING_WAJIB"
    assert C.call(25, _j("t", "Bank", 500, "Kas"))["err"] == "BATAS_KELUAR_HARIAN"  # tarik tunai
    #  pindah rekening sendiri
    assert C.call(25, _j("p", "Bank", 500, "Bank:BCA"))["ok"]


def test_cabang_berbagi_satu_batas() -> None:
    C = _inti()
    assert C.call(25, _j("a", "Kas", 60), co="HQ/KL")["ok"]
    assert C.call(25, _j("b", "Kas", 60), co="HQ/JB")["err"] == "BATAS_KELUAR_HARIAN"


def test_batas_rusak_gagal_tertutup() -> None:
    C = _inti()
    for v in ("nan", "inf", "abc"):
        os.environ["BATAS_KELUAR"] = v
        assert C.call(25, _j(v, "Kas", 1))["err"] == "BATAS_KELUAR_TIDAK_VALID"


def test_temuan_data_lama() -> None:
    C = _inti()
    C.Toko("HQ").put("jurnal", "lama", {"baris": [["Bank BCA", "K", "9.00"]]})
    assert P.temuan_akun(C, "HQ")[0]["akun"] == "Bank BCA"


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
    print("LULUS kas")

