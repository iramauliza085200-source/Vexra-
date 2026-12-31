"""Rumus blueprint: kalkulator murni (versi sederhana). Dipanggil dari panel, belum memutuskan harga di chat."""

from math import exp, log, sqrt, erf, comb, factorial
from itertools import combinations, product
import random
import statistics as st


def N(x):
    return 0.5 * (1 + erf(x / sqrt(2)))


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def norm1(x):
    s = sum(x)
    return [i / s for i in x]


RUMUS = {
    k: f
    for k, f in list(globals().items())
    if callable(f)
    and getattr(f, "__module__", "") == __name__
    and k not in ("norm1",)
    and len(k) > 1
    and k != "dot"
}

