"""Satu-satunya pembulat uang: desimal, setengah ke atas, derau biner float dibuang dulu (15 digit bermakna).
Dasar: tutorial Python "Floating Point Arithmetic" (round(2.675, 2) == 2.67) dan modul decimal."""

from decimal import Decimal, ROUND_HALF_UP


def desimal(x: object) -> Decimal:
    if isinstance(x, bool) or x is None:
        raise ValueError("nilai uang tidak valid")
    d = Decimal(format(x, ".15g")) if isinstance(x, float) else Decimal(str(x))
    if not d.is_finite():
        raise ValueError("nilai uang tidak valid")
    return d


def r2(x: object) -> float:
    return float(desimal(x).quantize(Decimal("0.01"), ROUND_HALF_UP))


def sen(x: object) -> int:
    """Ringgit -> sen bulat."""
    return int((desimal(x) * 100).to_integral_value(ROUND_HALF_UP))

