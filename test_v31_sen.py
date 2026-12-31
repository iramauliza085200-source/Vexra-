"""Regresi pembulatan uang: dibandingkan dengan hitungan desimal eksak."""

import ast
import random
from decimal import Decimal as D, ROUND_HALF_UP
from vexra_v31_uang import r2, sen


def test_kasus_tepi() -> None:
    assert (r2(2.675), r2(1.005), r2(0.125), r2(-2.675)) == (2.68, 1.01, 0.13, -2.68)
    assert (sen(1.005), sen("10.005"), sen(0.1 + 0.2)) == (101, 1001, 30)
    for x in (float("nan"), float("inf"), None, True):
        try:
            r2(x)
        except ValueError:
            continue
        raise AssertionError(x)


def test_200_ribu_invois_berdiskon() -> None:
    g = random.Random(1)
    for _ in range(200000):
        p, k, d = (
            D(g.randrange(100, 50000)) / 100,
            g.randrange(1, 200),
            D(g.choice("1 2 3 5 7 10 12.5 15".split())),
        )
        eksak = (p * k * (1 - d / 100)).quantize(D("0.01"), ROUND_HALF_UP)
        assert D(str(r2(float(p) * k * (1 - float(d) / 100)))) == eksak, (p, k, d)


def test_tidak_ada_pembulat_tandingan() -> None:
    s = open("vexra_v31_base.py", encoding="utf-8").read()
    ast.parse(s)
    assert (
        "def r2(" not in s
        and "def _r2(" not in s
        and "* 100) for x in" not in s
        and "round(rm * 100)" not in s
    )


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
    print("LULUS sen")

