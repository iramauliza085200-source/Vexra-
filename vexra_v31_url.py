"""VEXRA v31: SATU-SATUNYA pintu keluar HTTP(S) ke alamat yang tidak ditulis sendiri oleh kode.

Masalah yang ditutup (TINJAUAN_KEAMANAN.md, Bandit B310 pada 11 lokasi `urlopen`):
  - `urllib.request.urlopen` menerima skema `file:`, `ftp:`, dan `data:`. Alamat dari env, katalog
    sumber data, atau konfigurasi tenant bisa dipakai membaca berkas lokal.
  - Alamat internal (127.0.0.1, 10.x, 169.254.169.254 metadata cloud) bisa dijangkau lewat alamat
    yang dikendalikan pengguna (SSRF, CWE-918).
  - Pengalihan (redirect) dari alamat publik ke alamat internal melewati pemeriksaan awal.

Aturan:
  1. Hanya http dan https. Pengalih opener dibuat tanpa penangan file/ftp/data.
  2. Kecuali `izinkan_lokal=True`, semua alamat hasil resolusi DNS harus `ipaddress.is_global`.
  3. Setiap pengalihan diperiksa ulang dengan aturan yang sama.
  4. Alamat tidak boleh memuat nama pengguna atau sandi (`https://user:pw@host`).
  5. `hanya_https=True` untuk webhook dan kanal yang membawa rahasia.

Batas yang sengaja dinyatakan terang:
  - Tanpa proxy, sambungan dibuat langsung ke IP hasil periksa (menutup DNS rebinding). Lewat
    HTTP_PROXY/HTTPS_PROXY, resolusi dilakukan proxy sehingga penguncian IP menjadi tugas proxy itu.
  - `ProxyHandler` env (HTTP_PROXY) tetap aktif seperti urlopen biasa; bila proxy dipakai, yang
    diperiksa tetap alamat tujuan akhir, bukan proxy.

Rujukan (diambil 2026-12-20):
  https://docs.astral.sh/ruff/rules/suspicious-url-open-usage   (S310: izinkan hanya http/https)
  https://docs.openstack.org/developer/bandit/blacklists/blacklist_calls.html   (B310)
  CWE-918 Server-Side Request Forgery; Python `ipaddress.IPv4Address.is_global`
Tes: python test_url.py
"""

import http.client
import ipaddress
import socket
import urllib.error
import urllib.request
from urllib.parse import urlsplit

SKEMA = ("http", "https")


class UrlDitolak(ValueError):
    """Alamat melanggar aturan keluar. Subkelas ValueError agar pemanggil lama yang menangkap ValueError tetap jalan."""


def periksa(url, izinkan_lokal=False, hanya_https=False):
    """Mengembalikan `url` bila lolos; selain itu melempar UrlDitolak."""
    if not isinstance(url, str) or not url:
        raise UrlDitolak("alamat kosong")
    p = urlsplit(url)
    skema = p.scheme.lower()
    if skema not in SKEMA:
        raise UrlDitolak("skema tidak diizinkan: %r" % skema)
    if hanya_https and skema != "https":
        raise UrlDitolak("alamat wajib menggunakan HTTPS")
    if p.username or p.password:
        raise UrlDitolak("alamat tidak boleh memuat nama pengguna atau sandi")
    host = p.hostname
    if not host:
        raise UrlDitolak("alamat tanpa nama host")
    if izinkan_lokal:
        return url
    _alamat_publik(host, p.port or (443 if skema == "https" else 80))
    return url


def _alamat_publik(host, port):
    """Resolusi DNS; menolak bila ada SATU saja alamat non-publik. Mengembalikan daftar IP yang lolos."""
    try:
        info = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise UrlDitolak("nama host tidak dapat diresolusi: %s" % host) from e
    lolos = []
    for _f, _t, _p, _c, sa in info:
        ip = ipaddress.ip_address(sa[0].split("%", 1)[0])
        if not ip.is_global:
            raise UrlDitolak("alamat mengarah ke jaringan non-publik: %s" % ip)
        lolos.append(sa[0])
    return lolos


def _sambung_terkunci(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    """Sambung ke IP hasil periksa (bukan resolusi kedua), sehingga DNS rebinding tidak bisa menyelinap."""
    host, port = address
    galat = None
    for ip in _alamat_publik(host, port):
        try:
            return socket.create_connection((ip, port), timeout, source_address)
        except OSError as e:
            galat = e
    raise galat or UrlDitolak("tidak ada alamat untuk %s" % host)


def _kunci(dasar):
    class Terkunci(dasar):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._create_connection = _sambung_terkunci

        def connect(self):
            if self._tunnel_host:  # lewat egress proxy: sambungan pertama memang menuju proxy
                self._create_connection = socket.create_connection
            super().connect()

    return Terkunci


class _Http(urllib.request.HTTPHandler):
    def http_open(self, req):
        kelas = http.client.HTTPConnection if req.has_proxy() else _kunci(http.client.HTTPConnection)
        return self.do_open(kelas, req)


class _Https(urllib.request.HTTPSHandler):
    def https_open(self, req):
        dasar = http.client.HTTPSConnection
        proxy = req.has_proxy() or getattr(req, "_tunnel_host", None)
        return self.do_open(dasar if proxy else _kunci(dasar), req)


class _Alih(urllib.request.HTTPRedirectHandler):
    def __init__(self, izinkan_lokal, hanya_https):
        self.izinkan_lokal, self.hanya_https = izinkan_lokal, hanya_https

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        periksa(newurl, self.izinkan_lokal, self.hanya_https)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _pembuka(izinkan_lokal, hanya_https):
    o = urllib.request.OpenerDirector()
    for h in (
        urllib.request.ProxyHandler(),
        urllib.request.HTTPHandler() if izinkan_lokal else _Http(),
        urllib.request.HTTPSHandler() if izinkan_lokal else _Https(),
        urllib.request.HTTPDefaultErrorHandler(),
        _Alih(izinkan_lokal, hanya_https),
        urllib.request.HTTPErrorProcessor(),
    ):
        o.add_handler(h)
    return o


def buka(req, timeout=15, izinkan_lokal=False, hanya_https=False):
    """Pengganti `urllib.request.urlopen(req, timeout=...)`. `req` boleh str atau urllib.request.Request.
    Hasilnya objek respons yang bisa dipakai dengan `with`, sama seperti urlopen."""
    alamat = req if isinstance(req, str) else req.full_url
    periksa(alamat, izinkan_lokal, hanya_https)
    return _pembuka(izinkan_lokal, hanya_https).open(req, timeout=timeout)

