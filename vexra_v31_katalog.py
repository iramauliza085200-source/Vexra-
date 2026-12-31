"""Katalog aksi API per modul untuk satu pintu web: satu-satunya sumber menu /app.

Hanya fungsi yang boleh dijalankan peran pemanggil yang dikembalikan (OWASP API5:2023,
Broken Function Level Authorization). Izin tetap ditegakkan ulang oleh dispatcher.
Nama isian dibaca dari kode penangan, sehingga tidak ada daftar kedua yang harus dirawat.
"""

import ast
import importlib
import inspect
from functools import lru_cache

import vexra_v31_erp as erp
import vexra_v31_growth as growth


@lru_cache(maxsize=None)
def _pohon(berkas: str) -> ast.Module:
    with open(berkas, encoding="utf-8") as f:
        return ast.parse(f.read())


#  Aksi sesi dan keamanan punya alur sendiri di layar, jadi bukan formulir modul.
MESIN = {"saya", "katalog", "logout", "mfa_enroll", "mfa_confirm", "passkey_options", "passkey_register", "agen_ajukan"}


def _simpul(kode):
    for n in ast.walk(_pohon(kode.co_filename)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            if min([n.lineno] + [d.lineno for d in getattr(n, "decorator_list", [])]) == kode.co_firstlineno:
                yield n


def _teks(n, ikat: dict, glob: dict) -> tuple:
    """Nilai teks yang mungkin untuk sebuah ekspresi kunci: konstanta, variabel terikat, atau daftar modul."""
    if isinstance(n, ast.Constant):
        return (n.value,) if isinstance(n.value, str) else ()
    if isinstance(n, (ast.Tuple, ast.List, ast.Set)):
        return tuple(x for e in n.elts for x in _teks(e, ikat, glob))
    if isinstance(n, ast.Name):
        if n.id in ikat:
            return ikat[n.id]
        nilai = glob.get(n.id)
        if isinstance(nilai, (tuple, list, set, frozenset, dict)):
            return tuple(x for x in nilai if isinstance(x, str))
    return ()


def _sasaran(n, ruang: dict):
    """Fungsi proyek yang dipanggil, lewat nama langsung atau modul.fungsi."""
    if isinstance(n, ast.Name):
        obj = ruang.get(n.id)
    elif isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
        obj = getattr(ruang.get(n.value.id), n.attr, None)
    else:
        return None
    obj = inspect.unwrap(obj) if callable(obj) else obj
    return obj if inspect.isfunction(obj) and obj.__module__.startswith("vexra") else None


def _baca(fn, data: str, ikat: dict, lihat: set) -> list:
    """Ikuti argumen data ke semua fungsi yang menerimanya."""
    tanda = (fn.__code__, data, tuple(sorted(ikat.items())))
    if tanda in lihat:
        return []
    lihat.add(tanda)
    hasil = []
    for akar in _simpul(fn.__code__):
        ruang, ikat_sini = dict(fn.__globals__), dict(ikat)
        ruang.update({n: c.cell_contents for n, c in zip(fn.__code__.co_freevars, fn.__closure__ or ())})
        semua = list(ast.walk(akar))
        for n in semua:
            if isinstance(n, ast.Import):
                for m in n.names:
                    if m.name.startswith("vexra"):
                        ruang[m.asname or m.name] = importlib.import_module(m.name)
            elif isinstance(n, ast.ImportFrom) and (n.module or "").startswith("vexra"):
                modul = importlib.import_module(n.module)
                for m in n.names:
                    ruang[m.asname or m.name] = getattr(modul, m.name, None)
            elif isinstance(n, (ast.For, ast.comprehension)) and isinstance(n.target, ast.Name):
                ikat_sini[n.target.id] = _teks(n.iter, ikat, fn.__globals__)
        for n in semua:
            objek = kunci = None
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") in ("get", "pop") and n.args:
                objek, kunci = n.func.value, n.args[0]
            elif isinstance(n, ast.Subscript):
                objek, kunci = n.value, n.slice
            elif isinstance(n, ast.Compare) and isinstance(n.ops[0], (ast.In, ast.NotIn)):
                objek, kunci = n.comparators[0], n.left
            if getattr(objek, "id", None) == data:
                hasil += _teks(kunci, ikat_sini, fn.__globals__)
            if not isinstance(n, ast.Call):
                continue
            posisi = [i for i, a in enumerate(n.args) if getattr(a, "id", None) == data]
            tuju = _sasaran(n.func, ruang) if posisi else None
            if not tuju:
                continue
            kode = tuju.__code__
            nama = kode.co_varnames[: kode.co_argcount]
            if posisi[0] >= len(nama):
                continue
            bawaan = tuju.__defaults__ or ()
            baru = {k: (v,) for k, v in zip(nama[len(nama) - len(bawaan):], bawaan) if isinstance(v, str)}
            for k, a in list(zip(nama, n.args)) + [(w.arg, w.value) for w in n.keywords]:
                nilai = _teks(a, ikat_sini, fn.__globals__)
                if nilai:
                    baru[k] = nilai
            hasil += _baca(tuju, nama[posisi[0]], baru, lihat)
    return hasil


def isian(fn, _lihat=None) -> list:
    """Kunci yang dibaca penangan dari argumen data, termasuk lewat pembantu dan penangan yang dilapisi."""
    lihat = set() if _lihat is None else _lihat
    if not inspect.isfunction(fn) or fn in lihat:  # isi closure bisa dict (tak bisa di-hash)
        return []
    lihat.add(fn)
    hasil = _baca(fn, fn.__code__.co_varnames[0], {}, lihat) if fn.__code__.co_argcount else []
    for sel in fn.__closure__ or ():
        isi = sel.cell_contents
        #  hanya penangan yang dilapisi (d, u); pembantu seperti staf(u) tidak membaca isian
        if inspect.isfunction(isi) and isi.__code__.co_argcount == 2 and isi.__code__.co_varnames[1] == "u":
            hasil += isian(isi, lihat)
    return list(dict.fromkeys(hasil))


def a_katalog(d, u):
    return [
        {"aksi": nama, "modul": fn.__module__.replace("vexra_v31_", ""), "isian": isian(fn), "baca": nama in erp.READS}
        for nama, (area, fn) in sorted({**erp.API, **growth.ASYNC_API}.items())
        if nama not in MESIN and erp.diizinkan(u["role"], nama, area, u.get("cabang", "")) and erp.kunci_boleh(u.get("kunci"), nama)
    ]


def pasang() -> None:
    erp.daftarkan_aksi({"katalog": ("self", a_katalog)}, baca={"katalog"})

