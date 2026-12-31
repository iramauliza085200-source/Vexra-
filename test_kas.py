"""Regresi Kas Laci: logika murni (tanpa DB) lalu jalur nyata lewat admin_cmd di PostgreSQL.
Jalankan: python test_kas.py (butuh DATABASE_URL dan VEXRA_DEV=1)"""

import asyncio
import time

import vexra_v31_base as v
import vexra_v31_kas as K

K.pasang()
K.pasang()  # idempoten: dua kali tidak mendaftar dua kali

#  ---------- murni ----------
for teks, sen in (("12", 1200), ("RM12.50", 1250), ("rm 12,50", 1250), ("1,250.50", 125050), ("0.01", 1), ("  7 ", 700)):
    assert K.baca_sen(teks) == sen, (teks, K.baca_sen(teks))
for salah in ("0", "-5", "12.505", "1,250", "abc", "", "1e3", "nan", "inf", "99999999999", "5000000"):
    try:
        K.baca_sen(salah)
        raise AssertionError(f"harus ditolak: {salah!r}")
    except ValueError:
        pass
assert K.kategori("beli lakban dan tali") == "PERLENGKAPAN" and K.kategori("parkir lori") == "TRANSPORT"
assert K.kategori("servis lori") == "PERBAIKAN" and K.kategori("beli lakban untuk lori") == "PERLENGKAPAN"
assert K.kategori("pending order") == "LAIN"  # 'pen' bukan kata utuh
assert K.kategori("kopi tetamu") == "KONSUMSI" and K.kategori("") == "LAIN"
for jenis in ("modal", "ambil", "prive", "setor"):
    j = K.jurnal(jenis, 777)
    assert sum(d for _, d, _ in j) == sum(k for *_, k in j) == 777
assert K.jurnal_selisih(1000, 1000) == []
assert K.jurnal_selisih(1000, 999) == [("5910", 1, 0), ("1050", 0, 1)]  # kurang 1 sen = beban
assert K.jurnal_selisih(1000, 1001) == [("1050", 1, 0), ("5910", 0, 1)]  # lebih 1 sen = pendapatan
assert K.vonis_prive(0, 100, None, 100)[0] == "HIJAU"  # tanpa plafon: hanya batas isi laci
assert K.vonis_prive(0, 101, None, 100)[0] == "MERAH"
assert K.vonis_prive(5000, 5000, 10000, 99999)[0] == "HIJAU"  # pas di plafon masih aman
assert K.vonis_prive(5000, 5001, 10000, 99999)[0] == "MERAH"  # lebih 1 sen = MERAH
w, al = K.vonis_prive(9000, 2000, 10000, 500)
assert w == "MERAH" and len(al) == 2  # dua alasan dilaporkan sekaligus
assert K.tafsir_bebas("Ambil RM 12 kas laci buat lakban")[:2] == ("ambil", 1200)
assert K.tafsir_bebas("bos ambil rm 200")[:2] == ("prive", 20000)
assert K.tafsir_bebas("ambil rm 12,50 dari laci untuk parkir")[:2] == ("ambil", 1250)
for samar in ("ambil dari laci", "bos ambil duit", "ambil rm 12 dan rm 15 laci", "harga rm 12", "halo bos", "ambil rm 0 laci"):
    assert K.tafsir_bebas(samar) is None, samar  # tak pernah membukukan uang dari kalimat samar

#  ---------- registrasi: tidak ada nama ganda ----------
assert "/kas" in v.CMDS
try:
    v.cmd("/kas")(lambda t, p: "ganda")
    raise AssertionError("perintah ganda harus ditolak")
except ValueError:
    pass
assert v.CMDS["/kas"].__name__ == "f_kas"  # penolakan tidak menimpa yang lama
try:
    v.admin_bebas(K._kalimat_bebas)
    raise AssertionError("penafsir ganda harus ditolak")
except ValueError:
    pass

#  ---------- basis data ----------
T = v.TENANT  # buku besar milik tenant instalasi
run = lambda c: asyncio.run(v.admin_cmd(T, c))[0]  # noqa: E731


def saldo_akun(akun):
    r = v.sql("SELECT COALESCE(SUM(debit)-SUM(credit),0) FROM gl_lines WHERE account=%s", (getattr(K, akun),)).fetchone()
    return int(r[0])


def seimbang():
    r = v.sql("SELECT COALESCE(SUM(debit),0), COALESCE(SUM(credit),0) FROM gl_lines").fetchone()
    assert int(r[0]) == int(r[1]), "buku besar tidak seimbang"


assert "Tiada" not in run("/kas") and "Pakai" in run("/kas")
assert "Laci diisi RM100.00" in run("/kas modal 100") and saldo_akun("LACI") == 10000 and saldo_akun("BANK") == -10000
o = run("/kas ambil 12 beli lakban")
assert "PERLENGKAPAN" in o and "RM88.00" in o and saldo_akun("BIAYA") == 1200 and saldo_akun("LACI") == 8800, o
assert "belum ditetapkan" in run("/kas saldo")
assert "Plafon prive per bulan: RM150.00" in run("/kas plafon 150")

o = run("/kas prive 80 uang makan bos")
assert o.startswith("VONIS HIJAU") and saldo_akun("PRIVE") == 8000 and saldo_akun("LACI") == 10000 - 1200 - 8000, o

#  MERAH karena plafon (80 + 80 > 150), padahal laci cukup setelah diisi lagi
run("/kas modal 500")
o = run("/kas prive 80 bayar kereta")
assert o.startswith("VONIS MERAH") and "plafon" in o and "laci menurut buku" not in o and "TETAP AMBIL" in o and saldo_akun("PRIVE") == 8000, o
n_gerak = int(v.sql("SELECT COUNT(*) FROM kas_gerak WHERE tenant_id=%s", (T,)).fetchone()[0])
o = run("/kas prive 80 bayar kereta tetap ambil")  # huruf kecil tetap dikenali
assert o.startswith("DIPAKSA MERAH") and saldo_akun("PRIVE") == 16000, o
assert int(v.sql("SELECT COUNT(*) FROM kas_gerak WHERE tenant_id=%s AND paksa=1", (T,)).fetchone()[0]) == 1
assert int(v.sql("SELECT COUNT(*) FROM kas_gerak WHERE tenant_id=%s", (T,)).fetchone()[0]) == n_gerak + 1
assert v.sql("SELECT 1 FROM audit_logs WHERE tenant_id=%s AND event='KAS_PRIVE_PAKSA'", (T,)).fetchone(), "paksa harus di rantai audit"
assert v.audit_verify(), "rantai audit utuh setelah kas"

#  MERAH karena uang laci tidak cukup walau plafon longgar
run("/kas plafon 100000")
bal = saldo_akun("LACI")
o = run(f"/kas prive {bal / 100 + 0.01:.2f} sekali")
assert o.startswith("VONIS MERAH") and "laci menurut buku" in o, o

#  biaya tetap dibukukan walau laci kurang, dengan peringatan
bal = saldo_akun("LACI")
o = run(f"/kas ambil {bal / 100 + 5:.2f} servis lori")
assert "Peringatan" in o and "PERBAIKAN" in o and saldo_akun("LACI") == -500, o

#  setor melebihi laci ditolak; setor sah menggeser ke KAS
assert run("/kas setor 1").startswith("Ditolak")
run("/kas modal 20")
kas_sebelum = saldo_akun("BANK")
assert "Disetor" in run("/kas setor 5") and saldo_akun("BANK") == kas_sebelum + 500

#  tutup shift: pas, kurang 1 sen, lebih, dan nol
bal = saldo_akun("LACI")
assert run(f"/kas tutup {bal / 100:.2f}").startswith("Laci pas") and saldo_akun("SELISIH") == 0
o = run(f"/kas tutup {(bal - 1) / 100:.2f}")
assert "SELISIH KURANG RM0.01" in o and saldo_akun("SELISIH") == 1 and saldo_akun("LACI") == bal - 1, o
o = run(f"/kas tutup {(bal + 99) / 100:.2f}")  # buku sekarang bal-1, fisik bal+99 => lebih 100 sen
assert "SELISIH LEBIH RM1.00" in o and saldo_akun("SELISIH") == 1 - 100 and saldo_akun("LACI") == bal + 99, o
assert "SELISIH KURANG" in run("/kas tutup 0") and saldo_akun("LACI") == 0
assert run("/kas tutup").endswith("ValueError).") or "tidak sah" in run("/kas tutup")

#  kalimat bebas lewat jalur resmi (tanpa garis miring) dan lewat /kas catat
run("/kas modal 300")
sebelum = saldo_akun("BIAYA")
assert "PERLENGKAPAN" in run("/kas catat ambil rm 12 kas laci buat lakban") and saldo_akun("BIAYA") == sebelum + 1200
assert "Kalimat kurang jelas" in run("/kas catat ambil dari laci")
assert K._kalimat_bebas(T, "halo selamat pagi") is None  # bukan urusan kas: lanjut ke jalur lain
r = K._kalimat_bebas(T, "bos ambil rm 20")
assert r and ("VONIS" in r or "DIPAKSA" in r), r

#  atomik: jurnal gagal => baris kas_gerak ikut batal (tidak ada gerakan setengah jadi)
nxt = v.sql("SELECT last_value + CASE WHEN is_called THEN 1 ELSE 0 END FROM kas_gerak_id_seq").fetchone()[0]
K.bukukan("uji", [("1050", 1, 0), ("1000", 0, 1)], f"kas:{nxt}")  # menduduki ref yang akan dipakai
n = int(v.sql("SELECT COUNT(*) FROM kas_gerak WHERE tenant_id=%s", (T,)).fetchone()[0])
o = run("/kas modal 1")
assert "gagal" in o, o
assert int(v.sql("SELECT COUNT(*) FROM kas_gerak WHERE tenant_id=%s", (T,)).fetchone()[0]) == n

#  pindahan buku lama: hanya gerakan kas yang disalin, sekali saja, tabel lama diarsipkan
v.sql("CREATE TABLE ledger_lines(tenant_id TEXT, ref TEXT, akun TEXT, debit BIGINT, kredit BIGINT)")
for ref, akun, d, k in (("kas:999001", "KAS_LACI", 700, 0), ("kas:999001", "KAS", 0, 700),
                        ("sale:X", "KAS", 5, 0), ("sale:X", "PENJUALAN", 0, 5), ("biaya:B", "KAS", 0, 3)):
    v.sql("INSERT INTO ledger_lines VALUES(%s,%s,%s,%s,%s)", (T, ref, akun, d, k))
awal = saldo_akun("LACI")
assert K.pindah_buku_lama() == 1 and saldo_akun("LACI") == awal + 700
assert K.pindah_buku_lama() == 0 and saldo_akun("LACI") == awal + 700
assert v.sql("SELECT COUNT(*) FROM ledger_lines_arsip").fetchone()[0] == 5
assert not v.sql("SELECT 1 FROM gl_entries WHERE src IN ('sale:X','biaya:B')").fetchone()
try:
    K.saldo_laci("tenant-lain")
    raise AssertionError("tenant lain harus ditolak")
except ValueError:
    pass

#  biaya akrual: tidak boleh melebihi yang terutang, rujukan tidak boleh dipakai dua kali
assert "melebihi" in run("/bayarbiaya B1 5")
v.jurnal_post("2026-01-05", "akrual uji", [("5200", 1000, 0), ("2110", 0, 1000)], "uji:akrual")
assert run("/bayarbiaya B1 4") == "Dibukukan." and "sudah dibukukan" in run("/bayarbiaya B1 4")
assert v.neraca_saldo(T)["2110 Hutang biaya (akrual)"] == -6.0

#  laporan memuat ringkasan bulan ini
lap = run("/kas saldo")
assert "Prive bulan ini" in lap and "PERLENGKAPAN" in lap and "PERBAIKAN" in lap and "Selisih tutup shift" in lap, lap
seimbang()
assert not v.drift(T) and v.audit_verify()
print("LULUS kas laci: murni, perintah, vonis prive, paksa tercatat, tutup shift, kalimat bebas, atomik, buku seimbang")

