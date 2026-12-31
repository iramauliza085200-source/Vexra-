"""Jadwal tunggal: urutan tetap, tugas gagal tidak membatalkan tugas lain, detak berhenti bila inti gagal. AST: tanpa database."""

import ast
import asyncio
import logging
from typing import Any, Dict

src = ast.parse(open("vexra_v31_base.py", encoding="utf-8").read())
ambil = [
    n
    for n in src.body
    if (isinstance(n, ast.AnnAssign) and n.target.id in ("TUGAS", "GAGAL"))
    or (isinstance(n, ast.AnnAssign) and n.target.id == "LOKAL")
    or (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in ("daftar", "tick"))
]
g = {"Any": Any, "Dict": Dict, "log": logging.getLogger("t"), "pemimpin": lambda: True}
exec(compile(ast.Module(ambil, []), "base", "exec"), g)
jejak = []


def buat(nama, rusak=False) -> None:
    async def f() -> None:
        jejak.append(nama)
        if rusak:
            raise RuntimeError("sengaja")

    g["daftar"](nama)(f)


for n in ("inti", "invarian", "erp"):
    buat(n, rusak=n == "invarian")
buat("invarian", rusak=True)  # daftar ulang: tidak dobel, posisi tetap
asyncio.run(g["tick"]())
assert jejak == ["inti", "invarian", "erp"] and g["GAGAL"] == {"invarian"}, (jejak, g["GAGAL"])
jejak.clear()
g["pemimpin"] = lambda: False


async def f() -> None:
    jejak.append("lokal")


g["daftar"]("detak", lokal=True)(f)
asyncio.run(g["tick"]())
assert jejak == ["lokal"], ("bukan pemimpin hanya boleh menjalankan tugas lokal", jejak)
print("TES TICK OK")

