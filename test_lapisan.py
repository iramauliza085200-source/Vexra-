#  test_lapisan.py - satu definisi per nama, pemulihan pesan, retensi dedup. Jalan tanpa PostgreSQL.
import ast
import asyncio
import pathlib

src = (pathlib.Path(__file__).parent / "vexra_v31_base.py").read_text(encoding="utf-8")
fn = {}
for n in ast.parse(src).body:
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
        assert n.name not in fn, "fungsi ganda: " + n.name
        fn[n.name] = n


def ambil(nama, g):
    exec(compile(ast.Module([fn[nama]], []), nama, "exec"), g)
    return g[nama]


#  salinan ulang tidak menghapus catatan pulih milik pemroses asli
hapus = []


async def main() -> None:
    pintu = asyncio.Event()

    async def lama(*a) -> None:
        await pintu.wait()

    sewa = set()
    g = {
        "asyncio": asyncio,
        "os": __import__("os"),
        "_safe_handle": lama,
        "sql": lambda *a: hapus.append(a),
        "ambil_sewa": lambda k, s, n=0: k not in sewa and not sewa.add(k),
        "lepas_sewa": lambda k, s: sewa.discard(k),
    }
    f = ambil("safe_handle", g)
    t = asyncio.create_task(f("t", {"id": "1"}))
    await asyncio.sleep(0)
    await f("t", {"id": "1"})
    assert hapus == [] and "wa:1" in sewa
    pintu.set()
    await t
    assert len(hapus) == 1 and not sewa


asyncio.run(main())


#  floor persen dan urutan perintah admin
class S:
    grade, qty, expense, shipping_fee, min_net_floor, tenant_id = "A", 10, 0, 0, 10, "t"


g = {
    "Sess": S,
    "GRADES": {"A": {"price": 100, "cogs": 60}},
    "ship_cost": lambda s: 0,
    "fpct": lambda t: 0.05,
    "modal_unit": lambda t, k: 60,  # tanpa pembelian: modal katalog
}
assert ambil("room", g)(S()) == 340.0
g = {
    "asyncio": asyncio,
    "Optional": object,
    "List": list,
    "CMDS": {"/x": lambda t, p: "baru"},
    "CMDS_CORE": {"/x": lambda t, p: "lama", "/y": lambda t, p: "inti"},
    "CMDS_OPS": {},
    "CMDS_RISK": {},
    "DIAG": {},
}
g["List"] = __import__("typing").List
g["Optional"] = __import__("typing").Optional
f = ambil("admin_extra", g)
assert asyncio.run(f("t", ["/x"])) == ["baru"] and asyncio.run(f("t", ["/y"])) == ["inti"]
assert "timedelta(days=3)).isoformat()" not in src
print("LULUS lapisan")
#  setiap perintah admin harus bisa dipanggil sebagai handler(tenant, p)
for p in pathlib.Path(__file__).parent.glob("vexra*.py"):
    for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if any(
            isinstance(d, ast.Call) and getattr(d.func, "id", getattr(d.func, "attr", "")) == "cmd"
            for d in n.decorator_list
        ):
            a = n.args
            maks = len(a.posonlyargs + a.args)
            wajib = maks - len(a.defaults)
            assert wajib <= 2 and (maks >= 2 or a.vararg), (
                f"{p.name}:{n.name} tanda tangan salah untuk perintah admin"
            )
print("LULUS perintah admin")

