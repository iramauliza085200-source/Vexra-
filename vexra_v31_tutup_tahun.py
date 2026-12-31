"""Tutup buku tahunan: saldo pendapatan dan beban dipindahkan ke Laba ditahan (3100), lalu Desember dikunci.

Jurnal asli tidak diubah. Jurnal penutup ber-src "tutup_tahun:" dan dikecualikan dari laporan pergerakan (laba rugi),
sehingga laba rugi Desember tetap terbaca. Aman diulang. Tes: python test_tutup_tahun.py
"""

import vexra_v31_base as v
import vexra_v31_enterprise as ent
import vexra_v31_erp as erp

LABA_DITAHAN = "3100"


def a_tutup_tahun(d, u):
    """Isi tahun (YYYY). jalankan=ya untuk membukukan; selain itu hanya pratinjau."""
    tahun = erp.whole(d.get("tahun"), 2000, 2999)
    if tahun >= int(erp.today()[:4]):
        raise erp.Bad("hanya tahun yang sudah berakhir yang bisa ditutup")
    awal, akhir, desember = f"{tahun}-01-01", f"{tahun}-12-31", f"{tahun}-12"
    jalankan = str(d.get("jalankan", "")).lower() == "ya"
    if jalankan:
        erp.sync_sales()
    with v.tx():
        if v.sql("SELECT 1 FROM gl_entries WHERE src LIKE %s", (f"tutup_tahun:{erp.TENANT}:{tahun}:%",)).fetchone():
            raise erp.Bad(f"tahun {tahun} sudah ditutup")
        buka = [r["bulan"] for r in erp.all_(
            "SELECT DISTINCT substr(day,1,7) bulan FROM gl_entries WHERE day>=%s AND day<%s "
            "AND substr(day,1,7) NOT IN (SELECT period FROM ent_closed) ORDER BY 1", (awal, f"{desember}-01"))]
        if buka:
            raise erp.Bad("tutup dulu bulan: " + ", ".join(buka))
        if erp.closed(akhir):
            raise erp.Bad(f"periode {desember} sudah ditutup; jurnal penutup tidak bisa dibukukan")
        hasil = []
        for kode in [""] + [e["code"] for e in erp.all_("SELECT code FROM ent_entity ORDER BY code")]:
            #  kumulatif sampai akhir tahun, sehingga tahun lama yang belum pernah ditutup ikut tersapu
            saldo = erp.balances(to=akhir, entity=kode)
            baris = [(a, max(-n, 0), max(n, 0)) for a, n in saldo.items() if n and erp.ACCOUNTS[a][1] in "RX"]
            if not baris:
                continue
            laba = -sum(saldo[a] for a, _, _ in baris)
            baris.append((LABA_DITAHAN, max(-laba, 0), max(laba, 0)))
            hasil.append({"entitas": kode or "UTAMA", "laba_bersih": erp.rm(laba), "akun_ditutup": len(baris) - 1})
            if jalankan:
                erp.post(akhir, f"Jurnal penutup tahun {tahun}", baris, f"tutup_tahun:{erp.TENANT}:{tahun}:{kode}", u["name"], entity=kode)
        if jalankan:
            ent.close_period(desember, u["name"])
    return {"tahun": tahun, "dibukukan": jalankan, "baris": hasil}


def pasang() -> None:
    erp.daftarkan_aksi({"tutup_tahun": ("owner", a_tutup_tahun)})

