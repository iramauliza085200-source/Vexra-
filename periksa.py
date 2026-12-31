"""Gerbang pra-rilis: kompilasi, spasi ujung baris, definisi ganda, penulisan ulang lintas modul,
dan pemanggilan aksi di luar erp.jalankan.

Modul produksi tidak boleh menetapkan atribut pada modul lain. Perluasan dilakukan lewat
``vexra_v31_titik`` atau fungsi registri milik modul tujuan.
"""

import ast
import pathlib
import re
import sys

AKAR = pathlib.Path(__file__).parent


def _alias_modul(pohon: ast.Module) -> set[str]:
    """Nama yang merujuk ke modul: hasil ``import`` dan parameter penerima modul."""
    alias = {"v", "g", "core", "bot", "erp"}
    for n in ast.walk(pohon):
        if isinstance(n, ast.Import):
            alias |= {a.asname or a.name for a in n.names if "." not in (a.asname or a.name)}
    return alias - {"os", "sys"}


def _target(node: ast.AST):
    if isinstance(node, ast.Assign):
        daftar = node.targets
    elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
        daftar = [node.target]
    else:
        return
    for t in daftar:
        yield from t.elts if isinstance(t, (ast.Tuple, ast.List)) else [t]


#  hanya pintu migrasi yang boleh mengubah kolom; migrasi_uang = alat konversi manual, vexra_global = teks pratinjau,
#  vexra_pemburu berdiri sendiri (memakai fungsi kueri yang disuntikkan, bukan koneksi aplikasi)
UBAH_KOLOM = re.compile(r"\b(ADD|DROP|ALTER) COLUMN\b")
BOLEH_UBAH = {"periksa.py", "vexra_v31_migrasi.py", "migrasi_uang.py", "vexra_global.py", "vexra_pemburu.py"}

PELAPISAN = re.compile(r"\.lapisi\(")
LANGSUNG = re.compile(r"\bAPI\[[^\]]+\]\[1\]\(|\bbungkus_aksi\b")


def periksa() -> list[str]:
    salah: list[str] = []
    isi: dict[str, str] = {}
    for f in sorted(AKAR.glob("*.py")):
        teks = f.read_text(encoding="utf-8-sig")
        try:
            pohon = ast.parse(teks)
            compile(pohon, str(f), "exec")
        except SyntaxError as e:
            salah.append(f"{f.name}:{e.lineno} {e.msg}")
            continue
        salah += [
            f"{f.name}:{i} spasi di ujung baris"
            for i, b in enumerate(teks.splitlines(), 1)
            if b != b.rstrip()
        ]
        if f.name.startswith("test_"):
            continue
        if f.name != "periksa.py":
            salah += [f"{f.name}:{i} pelapisan fungsi dilarang; panggil langsung dari fungsi pemiliknya"
                      for i, b in enumerate(teks.splitlines(), 1) if PELAPISAN.search(b)]
        if f.name not in BOLEH_UBAH:
            salah += [f"{f.name}:{i} ubah kolom lewat vexra_v31_migrasi" for i, b in enumerate(teks.splitlines(), 1)
                      if UBAH_KOLOM.search(b)]
        nama = [
            n.name
            for n in pohon.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and n.name != "_"
        ]
        salah += [f"{f.name} definisi ganda: {x}" for x in sorted(set(nama)) if nama.count(x) > 1]
        for n in pohon.body:  # fungsi kembar antar-modul: isi dan parameter sama persis
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                badan = n.body[1:] if ast.get_docstring(n) else n.body
                if badan and n.end_lineno - n.lineno + len(n.body) > 3:
                    kunci = ast.dump(n.args) + "".join(map(ast.dump, badan))
                    asal = isi.setdefault(kunci, f"{f.name}:{n.name}")
                    if asal != f"{f.name}:{n.name}":
                        salah.append(f"{f.name}:{n.lineno} fungsi kembar dengan {asal}")
        #  satu pintu eksekusi: memanggil penangan langsung melewati persetujuan, SoD, dan pemeriksaan lain
        salah += [f"{f.name}:{i} panggil aksi lewat erp.jalankan" for i, b in enumerate(teks.splitlines(), 1)
                  if LANGSUNG.search(b) and f.name != "periksa.py"]
        alias = _alias_modul(pohon)
        for n in ast.walk(pohon):
            for u in _target(n):
                if (
                    isinstance(u, ast.Attribute)
                    and isinstance(u.value, ast.Name)
                    and u.value.id in alias
                ):
                    salah.append(f"{f.name}:{n.lineno} menulis ulang {u.value.id}.{u.attr}")
                #  registri 88 modul: MODUL[n]["fn"] = ... adalah penimpaan diam-diam
                if (
                    isinstance(u, ast.Subscript)
                    and isinstance(u.slice, ast.Constant)
                    and u.slice.value == "fn"
                    and isinstance(u.value, ast.Subscript)
                    and isinstance(u.value.value, ast.Name)
                    and u.value.value.id == "MODUL"
                ):
                    salah.append(f"{f.name}:{n.lineno} menimpa MODUL[...]['fn'] (panggil langsung dari fungsi pemiliknya)")
    return salah


if __name__ == "__main__":
    temuan = periksa()
    print("\n".join(temuan) or "LULUS periksa")
    sys.exit(bool(temuan))

