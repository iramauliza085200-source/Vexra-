"""Tes perakitan satu pintu dengan tiruan bot/core/FastAPI (tanpa database). python test_satu_pintu.py"""

import os
import sys
import types
import tempfile
import asyncio

os.environ.pop("BACKUP_KEY", None)


class Rute:
    def __init__(s, p) -> None:
        s.path = p


class App:
    def __init__(s, awal=()) -> None:
        s.routes = [Rute(p) for p in awal]
        s.state = types.SimpleNamespace()

    def _d(s, p, **k):
        def d(f):
            s.routes.append(Rute(p))
            return f

        return d

    get = post = _d

    def middleware(s, j):
        return lambda f: f

    def include_router(s, r) -> None:
        s.routes += r.routes


class Router(App):
    def __init__(s, prefix="") -> None:
        super().__init__()
        s.prefix = prefix

    def _d(s, p, **k):
        return App._d(s, s.prefix + p)

    get = post = _d


def modul(nama, **isi):
    m = types.ModuleType(nama)
    m.__dict__.update(isi)
    sys.modules[nama] = m
    return m


modul(
    "fastapi", APIRouter=Router, Header=lambda *a, **k: "", HTTPException=Exception, Request=object
)
modul("fastapi.responses", FileResponse=object)

import vexra_v31_modul as V
import vexra_v31
import vexra_v31_pengaman as P

S = V.Memori()


def call(n, p=None, role="ADMIN", actor="sys", co="HQ"):
    return V.jalankan(n, p, V.Konteks(S, role, actor))


TUGAS = {}


def daftar(n):
    return lambda fn: TUGAS.setdefault(n, fn)


def brain(s, text, bill_text, bill_sha):
    return {"replies": [], "alert": ""}


ada = (
    "/webhook/whatsapp",
    "/webhook/telegram",
    "/readyz",
    "/titan/metrics",
    "/satu/rute/{asal}/{tujuan}",
    "/omega/data",
    "/v26/api/{n}",
    "/v30/outbox",
    "/v30/keputusan",
)
app = App(ada)
CMD, BEBAS = [], []  # yang didaftarkan perakit pada bot (kas laci: /kas dan penafsir kalimat bebas)
bot = modul(
    "vexra_v31_base", app=app, TUGAS=TUGAS, daftar=daftar, brain=brain, E=os.getenv,
    sql=lambda *a, **k: types.SimpleNamespace(fetchone=lambda: (False,)), tx=__import__("contextlib").nullcontext, TENANT="t", _tabel_bersama=lambda: None, cmd=lambda n: (lambda f: (CMD.append(n), f)[1]),
    admin_bebas=lambda f: (BEBAS.append(f), f)[1],
)
core = modul(
    "vexra_v31_core",
    call=lambda n, p=None, role="ADMIN", actor="sys", co="HQ": P.rem_uang(sys.modules["vexra_v31_core"], call, n, p, role, actor, co),
    Toko=lambda co: S,
    lingkup=lambda c: [c],
    sweeper=lambda **k: None,
    identitas=lambda k: None,
    REG={},
    V=V,
    modul_boleh=lambda *a: True,
    UI="ui.html",
)
modul("vexra_satu", sambung=lambda: app)
#  lapisan ini punya tes sendiri (test_komando.py) dan butuh database nyata
modul("vexra_v31_komando", attach=lambda: None)
modul("vexra_v31_legal", pasang=lambda app: None)  # halaman statis; diuji di test_legal.py
modul("vexra_v31_ops_web", pasang=lambda: None)  # pintu web butuh ERP/growth nyata; diuji di test_ops_web.py
modul("vexra_v31_cabang", pasang=lambda: None)  # butuh basis data nyata; diuji di test_cabang_mutu.py
modul("vexra_v31_fondasi", pasang=lambda: None)  # butuh basis data nyata; diuji di test_fondasi.py
modul("vexra_v31_lanjutan", pasang=lambda: None)  # diuji di test_lanjutan.py
modul("vexra_v31_sso", pasang=lambda: None)  # idem
modul("vexra_v31_saml", pasang=lambda: None)  # diuji di test_lengkap.py
modul("vexra_v31_varian", pasang=lambda: None)  # idem
modul("vexra_v31_sekali")  # diuji di test_sekali.py
modul("vexra_v31_mutu", pasang=lambda: None)  # idem
modul("vexra_v31_piutang", pasang=lambda: None)  # diuji di test_piutang.py
modul("vexra_v31_biaya_tiba", pasang=lambda: None)  # diuji di test_stok_faktur.py
modul("vexra_v31_akrual", pasang=lambda: None)  # diuji di test_akrual.py
modul("vexra_v31_aset", pasang=lambda: None)  # diuji di test_aset.py
modul("vexra_v31_sdm", pasang=lambda: None)  # diuji di test_sdm.py
modul("vexra_v31_tutup_valas", pasang=lambda: None)  # diuji di test_tutup_valas.py
modul("vexra_v31_lot", pasang=lambda: None)  # diuji di test_lot.py
modul("vexra_v31_rekonsiliasi", pasang=lambda: None)  # diuji di test_rekonsiliasi.py
modul("vexra_v31_forensik", pasang=lambda: None)  # idem
modul("vexra_v31_alur", pasang=lambda: None)  # diuji di test_blueprint_baru.py
modul("vexra_v31_buku", pasang=lambda: None)  # diuji di test_sisa.py
modul("vexra_v31_luar", pasang=lambda: None)  # diuji di test_sisa.py
modul("vexra_v31_sod", pasang=lambda: None)  # diuji di test_sisa.py
modul("vexra_v31_statutori", pasang=lambda: None)  # diuji di test_sisa.py
modul("vexra_v31_valas_moneter", pasang=lambda: None)  # diuji di test_sisa.py
modul("vexra_v31_arsip", pasang=lambda: None)  # diuji di test_blueprint_baru.py
modul("vexra_v31_berlangganan", pasang=lambda: None)  # diuji di test_blueprint_baru.py
modul("vexra_v31_kas13", pasang=lambda: None)  # diuji di test_blueprint_baru.py
modul("vexra_v31_dimensi", pasang=lambda: None)  # diuji di test_dimensi.py
modul("vexra_v31_jurnal", pasang=lambda core: None)  # diuji di test_jurnal.py
modul("vexra_v31_pabean", pasang=lambda: None)  # diuji di test_blueprint_baru.py
modul("vexra_v31_uom", pasang=lambda: None)  # diuji di test_blueprint_baru.py
modul("vexra_v31_operasi", pasang=lambda: None)  # diuji di test_operasi.py
modul("vexra_v31_dokumen", pasang=lambda: None)  # diuji di test_alur_jual_beli.py
modul("vexra_v31_jual", pasang=lambda: None)  # diuji di test_alur_jual_beli.py
modul("vexra_v31_pemenuhan", pasang=lambda: None)  # diuji di test_pemenuhan.py
modul("vexra_v31_omni", pasang=lambda app: None)  # diuji di test_omni.py
modul("vexra_v31_mcp", pasang=lambda app: None)  # diuji di test_mcp.py
modul("vexra_v31_openapi", pasang=lambda app: None)  # diuji di test_apikey.py
modul("vexra_v31_kurir", pasang=lambda app: None)  # diuji di test_kurir.py
modul("vexra_v31_c360", pasang=lambda: None)  # diuji di test_c360.py
modul("vexra_v31_pos", pasang=lambda: None)  # diuji di test_pos.py
modul("vexra_v31_kas", pasang=lambda: (CMD.append("/kas"), BEBAS.append(None)))  # isi kas diuji di test_pos.py
modul("vexra_v31_beli", pasang=lambda: None)  # diuji di test_alur_jual_beli.py
modul("vexra_v31_opname", pasang=lambda: None)  # diuji di test_alur_jual_beli.py
modul("vexra_v31_bocor", pasang=lambda: None)  # diuji di test_alur_jual_beli.py
modul("vexra_v31_jalur", pasang=lambda: None)  # diuji di test_seri_jalur.py
modul("vexra_v31_survei", pasang=lambda app: None)  # diuji di test_survei.py
modul("vexra_v31_seri", pasang=lambda: None)  # idem
modul("vexra_v31_rute", pasang=lambda: None)  # diuji di test_tiga_bagian.py
modul("vexra_v31_oee", pasang=lambda: None)  # diuji di test_oee.py
modul("vexra_v31_lapangan", pasang=lambda: None)  # diuji di test_tiga_bagian.py
modul("vexra_v31_kolom", pasang=lambda: None)  # diuji di test_tiga_bagian.py
modul("vexra_v31_massal", pasang=lambda: None)  # diuji di test_empat.py
modul("vexra_v31_paraf", pasang=lambda: None)  # diuji di test_empat.py
modul("vexra_v31_layanan", pasang=lambda: None)  # diuji di test_empat.py
modul("vexra_v31_retur_beli", pasang=lambda: None)  # diuji di test_retur_beli.py
modul("vexra_v31_tutup_tahun", pasang=lambda: None)  # diuji di test_tutup_tahun.py
modul("vexra_v31_impor_data", pasang=lambda: None)  # diuji di test_impor_data.py
modul("vexra_v31_cetak", pasang=lambda: None)  # diuji di test_cetak.py
modul("vexra_v31_erp", Bad=Exception)  # modul klaim hanya memakai ERP saat perintah dijalankan, bukan saat dipasang
modul("vexra_v31_segel", pasang=lambda: None)  # butuh basis data nyata; diuji di test_segel.py
modul("vexra_v31_tagihan", pasang=lambda: None)  # butuh basis data nyata; diuji di test_tagihan.py
modul("vexra_v31_web_baru", pasang=lambda app: None)
modul("vexra_v31_panel", pasang=lambda: None)  # butuh basis data nyata; diuji di test_satu_layar.py
modul("vexra_v31_katalog", pasang=lambda: None)  # diuji di test_satu_layar.py
modul("vexra_v31_kotak", pasang=lambda: None)  # diuji di test_kotak.py
modul("vexra_v31_lokal", pasang=lambda: None)
modul("vexra_v31_pengaturan", pasang=lambda app: None)

modul("vexra_v31_kendali", pasang=lambda: None)  # diuji di test_kendali.py
modul("vexra_v31_pindai", pasang=lambda: None)  # diuji di test_pindai.py

modul("vexra_v31_peluang")  # halaman butuh FastAPI/ERP nyata; diuji di uji_peluang.py
import vexra_app  # menyusun seluruh lapisan

paths = {r.path for r in app.routes}
assert set(vexra_app.WAJIB) <= paths and "/v31/healthz" in paths
assert callable(app.state.mulai) and isinstance(vexra_app.app, vexra_v31.Guarded)
assert vexra_v31.app is vexra_app.app, "vexra_v31:app harus sama dengan vexra_app:app"
r = core.call(78, {"ref": "a", "peristiwa": "bayar_utang", "jumlah": 50}, "ADMIN")
assert r["err"] == "REKENING_WAJIB", "rem uang tidak aktif"

bot.TUGAS.pop("sidik")  # simulasikan komponen yang hilang

try:
    vexra_app.periksa_terpasang(app, bot)
    raise AssertionError("komponen hilang lolos")
except SystemExit as e:
    assert "sidik" in str(e)


async def ok(scope, rx, tx) -> None:
    await tx({"type": "http.response.start", "status": 200, "headers": []})


def minta(g, path):
    out = []

    async def rx():
        return {"type": "http.request", "body": b"{}"}

    async def tx(m) -> None:
        out.append(m)

    asyncio.run(g({"type": "http", "path": path, "client": ("1.1.1.1", 1), "headers": []}, rx, tx))
    return out[0]["status"]


g = vexra_v31.Guarded(ok, rate=0, burst=1)
assert [minta(g, "/x"), minta(g, "/x")] == [200, 429]
assert [minta(g, "/webhook/whatsapp") for _ in range(5)] == [200] * 5, (
    "webhook Meta tidak boleh tercekik"
)
assert CMD == ["/kas", "/cuci", "/flash", "/klaim"] and len(BEBAS) == 1, (CMD, BEBAS)  # kas, cuci utang, flash, klaim terpasang tepat sekali oleh perakit
print("LULUS satu pintu")

