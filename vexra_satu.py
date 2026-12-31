#!/usr/bin/env python3
"""VEXRA SATU SISTEM: satu berkas, satu server.
Pasang   : pip install fastapi uvicorn httpx reportlab tzdata
Jalankan : python vexra_satu.py            Tes: python vexra_satu.py --selftest (pakai database staging)
Wajib    : set WHATSAPP_APP_SECRET, WA_VERIFY_TOKEN, ADMIN_API_KEY, RECEIPT_HMAC_KEY (coba lokal: VEXRA_DEV=1 + ADMIN_API_KEY)."""

from vexra_v31_waktu import hari_ini
import os
import sys
import hmac
import time
import asyncio
import threading
import subprocess
from datetime import date
from pathlib import Path

#  Hanya berkas yang memang punya tes. Modul pustaka dan skrip server tidak boleh masuk sini.
TES = [
    ("vexra_v31_base.py", "--selftest"),
    ("vexra_v31_aura.py", "--selftest"),
    ("vexra_v31_core.py", "--selftest"),
    ("vexra_v31_erp.py", "--selftest"),
    ("vexra_v31_extras.py", "--selftest"),
    ("vexra_v31_growth.py", "--selftest"),
    ("vexra_v31_plus.py", "--selftest"),
    ("vexra_v31_titan.py", "--selftest"),
    ("titan.py", "test"),
    ("vexra_v31_sambung.py", "--tes"),
    ("vexra_v31_ide.py",),
    ("vexra_v31_hantu.py", "--selftest"),
    ("vexra_v31_kanal.py", "--selftest"),
    ("vexra_v31_infra.py",),
    ("vexra_v31_pengaman.py",),
    ("vexra_v31_blueprint.py", "--selftest"),
    ("vexra_v31_kausal.py", "--selftest"),
    ("vexra_v31_keputusan.py", "--selftest"),
    ("vexra_v31_bayangan.py", "--selftest"),
    ("vexra_v31_eksekutor.py", "--selftest"),
]

RUNTIME = Path(__file__).resolve().parent


def sambung():
    import vexra_v31_core  # rantai: mesin dasar -> growth -> erp -> plus -> v26
    import vexra_v31_growth as g
    import titan
    import agents

    app = vexra_v31_core.app
    if app is None:
        raise SystemExit("Gagal memuat. Pasang: pip install fastapi uvicorn httpx")
    import vexra_v31_akal
    import vexra_v31_omega_ide

    vexra_v31_omega_ide.pasang(app)
    import vexra_v31_riset

    vexra_v31_riset.pasang(app)
    import vexra_v31_lanjut

    vexra_v31_lanjut.pasang(app)
    import vexra_v31_blueprint

    vexra_v31_blueprint.pasang()
    import vexra_v31_kausal

    vexra_v31_kausal.pasang()
    import vexra_v31_bayangan

    vexra_v31_bayangan.pasang(app)
    import vexra_v31_eksekutor

    vexra_v31_eksekutor.pasang(app)
    import vexra_v31_keputusan

    vexra_v31_keputusan.pasang(app)
    from fastapi import HTTPException, Request

    kunci = threading.Lock()
    if os.getenv("KANAL_HMAC"):
        import vexra_v31_kanal

        vexra_v31_kanal.pasang(app)

    #  proposal PDF + agen A/B langsung dari ID peluang
    def cek(request) -> None:
        k = os.getenv("ADMIN_API_KEY", "")
        if not k or not hmac.compare_digest(
            request.headers.get("x-api-key", "").encode(), k.encode()
        ):
            raise HTTPException(401, "unauthorized")

    @app.post("/satu/proposal/{oid}")
    async def proposal(oid: int, request: Request):
        cek(request)
        d = await request.json()
        o = await asyncio.to_thread(
            lambda: g.v.sql("SELECT * FROM g_opps WHERE id=%s", (oid,)).fetchone()
        )
        if not o:
            raise HTTPException(404, "peluang tidak ditemukan")
        iso = {x["iso3"]: c for c, x in titan.C.items()}
        d.update(
            id=f"OPP{oid}",
            buyer=o["buyer"] or "Buyer",
            tujuan=d.get("tujuan") or iso.get(o["country"], o["country"]),
            asal=os.getenv("VEXRA_ASAL", "ID").upper(),
        )
        if len(d["tujuan"]) != 2:
            raise HTTPException(400, "isi 'tujuan' dengan kode 2 huruf")

        def kerja() -> None:
            with kunci:
                agents.proposal(d, bool(d.pop("owner_ok", False)))

        try:
            await asyncio.to_thread(kerja)
        except SystemExit as e:
            raise HTTPException(400, str(e)) from e
        except Exception as e:
            raise HTTPException(400, f"{type(e).__name__}: {e}") from e
        return {"pdf": f"OPP{oid}.pdf", "catatan_internal": f"OPP{oid}_internal.txt"}

    @app.get("/satu/rute/{asal}/{tujuan}")
    async def rute(asal: str, tujuan: str, request: Request):
        cek(request)
        return agents.check_route(asal.upper(), tujuan.upper())

    @app.get("/satu/peringkat/{hs}")
    async def peringkat(hs: str, request: Request):
        cek(request)
        if not (hs == "TOTAL" or hs.isdigit()):
            raise HTTPException(400, "kode HS harus berupa angka atau TOTAL")

        def kerja():
            data, gagal = [], 0
            for cc in titan.C:
                try:
                    data.append((titan.comtrade(cc, hs, hari_ini().year - 2), cc))
                except Exception:
                    gagal += 1
                time.sleep(1.5)
            data = sorted((x for x in data if x[0]), reverse=True)
            return {
                "kolom": ["No", "Negara", "Impor USD"],
                "baris": [[i, cc, f"{v:,.0f}"] for i, (v, cc) in enumerate(data, 1)],
                "catatan": f"Nilai impor {hari_ini().year - 2}. {len(data)} negara ada data, {gagal} gagal diambil.",
            }

        return await asyncio.to_thread(kerja)

    @app.get("/satu/lawan/{cc}/{hs}")
    async def mitra(cc: str, hs: str, request: Request):
        cek(request)
        cc = cc.upper()
        if cc not in titan.C or not (hs == "TOTAL" or hs.isdigit()):
            raise HTTPException(400, "kode negara/HS tidak dikenal")
        try:
            baris = await asyncio.to_thread(agents.mitra, cc, hs)
        except Exception as e:
            raise HTTPException(502, "sumber data gagal: " + type(e).__name__) from e
        return {
            "kolom": ["Tujuan", "Ekspor USD", "Status rute"],
            "baris": baris,
            "catatan": "Menurut nilai ekspor resmi, bukan jumlah tawaran. CEK bukan berarti boleh.",
        }

    return app


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        gagal = []
        daftar = TES + [(f.name,) for f in sorted(RUNTIME.glob("test_*.py"))]
        for n, *arg in daftar:
            try:
                kode = subprocess.run(
                    [sys.executable, str(RUNTIME / n), *arg], cwd=RUNTIME, timeout=300
                ).returncode
            except subprocess.TimeoutExpired:
                kode = "waktu habis"
            if kode:
                gagal.append(n)
        print("GAGAL:" if gagal else f"SEMUA LULUS ({len(daftar)} tes)", *gagal)
        sys.exit(1 if gagal else 0)
    else:
        sys.exit(
            __import__("subprocess").call(
                [
                    sys.executable,
                    os.path.join(os.path.dirname(os.path.abspath(__file__)), "vexra_app.py"),
                ]
            )
        )

