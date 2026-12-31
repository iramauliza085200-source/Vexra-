"""Uji beban sederhana. Pakai: python uji_beban.py http://127.0.0.1:8000/v31/healthz [jumlah] [paralel]
Hanya untuk server milik sendiri (staging)."""

import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx


def main() -> None:
    url = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 500
    p = int(sys.argv[3]) if len(sys.argv) > 3 else 20
    with httpx.Client(timeout=10, limits=httpx.Limits(max_connections=p)) as c:

        def satu(_):
            t = time.perf_counter()
            try:
                ok = c.get(url).status_code < 400
            except httpx.HTTPError:
                ok = False
            return ok, time.perf_counter() - t

        mulai = time.perf_counter()
        with ThreadPoolExecutor(p) as ex:
            r = list(ex.map(satu, range(n)))
        total = time.perf_counter() - mulai
    lama = sorted(x for _, x in r)
    print(f"{n} permintaan, gagal {sum(not ok for ok, _ in r)}, {n / total:.0f}/detik, "
          f"p50 {lama[n // 2] * 1000:.0f} ms, p95 {lama[int(n * 0.95) - 1] * 1000:.0f} ms")


if __name__ == "__main__":
    main()

