"""VEXRA v31: state pelindung bersama lintas worker di Redis.

Mencakup jeda/istirahat konektor, penghitung (pemutus sirkuit, jatah harian), ember token, dan blokir IP.
Tiap keputusan atomik (perintah tunggal atau skrip Lua) dan memakai jam server Redis, bukan jam worker.
Tanpa REDIS_URL, atau saat Redis mati, state jatuh ke memori worker: tetap ada batas, hanya tidak bersama.
Acuan: redis.io (EVAL atomik); pola Circuit Breaker; OWASP API4:2023. Tes: python test_bersama.py
"""

import os
import threading
import time

JEDA_COBA = 5.0  # sesudah Redis gagal, jangan menahan permintaan dengan mencoba terus
_klien, _mati, _k = [], [0.0], threading.Lock()
_batas, _angka = {}, {}  # cadangan memori: nama -> kedaluwarsa; nama -> (nilai, kedaluwarsa)

EMBER = """local t=redis.call('TIME') local kini=t[1]+t[2]/1e6
local r,b=tonumber(ARGV[1]),tonumber(ARGV[2])
local x=redis.call('HMGET',KEYS[1],'s','t')
local s=math.min(b,(tonumber(x[1]) or b)+(kini-(tonumber(x[2]) or kini))*r)
local boleh=0 if s>=1 then s=s-1 boleh=1 end
redis.call('HSET',KEYS[1],'s',s,'t',kini)
redis.call('EXPIRE',KEYS[1],r>0 and math.ceil(b/r)+1 or 3600)
return boleh"""

#  KEYS: gagal, blokir, kali. ARGV: batas, jendela, dasar (detik)
BLOKIR = """local n=redis.call('INCR',KEYS[1])
if n==1 then redis.call('EXPIRE',KEYS[1],ARGV[2]) end
if n>=tonumber(ARGV[1]) then
  local k=redis.call('INCR',KEYS[3]) redis.call('EXPIRE',KEYS[3],172800)
  redis.call('SET',KEYS[2],1,'EX',math.floor(math.min(86400,ARGV[3]*2^(k-1))))
  redis.call('DEL',KEYS[1])
end
return n"""


def aktif() -> bool:
    return bool(os.getenv("REDIS_URL"))


def klien():
    """Satu klien Redis per proses; None bila tidak diatur atau baru saja gagal."""
    if not aktif() or time.monotonic() < _mati[0]:
        return None
    with _k:
        if not _klien:
            import redis

            _klien.append(redis.Redis.from_url(os.environ["REDIS_URL"], socket_timeout=1, socket_connect_timeout=1))
    return _klien[0]


def gagal_redis(e: Exception) -> None:
    _mati[0] = time.monotonic() + JEDA_COBA
    print("redis:", type(e).__name__)


def _nama(n: str) -> str:
    return f"vx:{os.getenv('VEXRA_TENANT') or os.getenv('WA_PHONE_NUMBER_ID') or 'default'}:s:{n}"


def _jalan(di_redis, di_memori):
    r = klien()
    if r is not None:
        try:
            return di_redis(r)
        except Exception as e:  # Redis mati: tetap membatasi di worker ini
            gagal_redis(e)
    with _k:
        return di_memori()


def tunda(nama: str, detik: float) -> None:
    _jalan(lambda r: r.set(_nama(nama), 1, px=max(1, int(detik * 1000))),
           lambda: _batas.__setitem__(nama, time.time() + detik))


def sisa(nama: str) -> float:
    """Detik tersisa dari sebuah tunda; 0 bila sudah boleh."""
    return _jalan(lambda r: max(0, r.pttl(_nama(nama))) / 1000,
                  lambda: max(0.0, _batas.get(nama, 0) - time.time()))


def jatah(nama: str, jeda: float) -> bool:
    """True untuk tepat satu pemanggil per `jeda` detik di seluruh worker."""
    if jeda <= 0:
        return True

    def lokal():
        if _batas.get(nama, 0) > time.time():
            return False
        _batas[nama] = time.time() + jeda
        return True

    return _jalan(lambda r: bool(r.set(_nama(nama), 1, nx=True, px=int(jeda * 1000))), lokal)


def hitung(nama: str, ttl: int) -> int:
    """Naikkan penghitung; kedaluwarsa dipasang saat penghitung lahir."""

    def di_redis(r):
        p = r.pipeline()
        p.set(_nama(nama), 0, nx=True, ex=ttl)
        p.incr(_nama(nama))
        return p.execute()[1]

    def lokal():
        n, habis = _angka.get(nama, (0, 0))
        if habis <= time.time():
            n, habis = 0, time.time() + ttl
        _angka[nama] = (n + 1, habis)
        return n + 1

    return _jalan(di_redis, lokal)


def hapus(*nama: str) -> None:
    def lokal():
        for n in nama:
            _batas.pop(n, None)
            _angka.pop(n, None)

    _jalan(lambda r: r.delete(*map(_nama, nama)), lokal)


def ember(nama: str, laju: float, isi: int):
    """Ember token bersama. None bila Redis tidak tersedia (pemanggil memakai embernya sendiri)."""
    return _jalan(lambda r: bool(r.eval(EMBER, 1, _nama(nama), laju, isi)), lambda: None)


def blokir_gagal(ip: str, batas: int, jendela: int, dasar: int) -> bool:
    """Catat gagal autentikasi. False bila Redis tidak tersedia."""
    k = [_nama(f"{j}:{ip}") for j in ("gagal", "blokir", "kali")]
    return _jalan(lambda r: r.eval(BLOKIR, 3, *k, batas, jendela, dasar) is not None, lambda: False)

