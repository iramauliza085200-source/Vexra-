"""Tes vexra_v31_url: skema, jaringan non-publik, pengalihan, tanpa jaringan luar. python test_url.py"""

import http.server
import threading
import urllib.request

import vexra_v31_url as U


def ditolak(url, **kw):
    try:
        U.periksa(url, **kw)
    except U.UrlDitolak:
        return True
    return False


def test_skema():
    for u in ("file:///etc/passwd", "ftp://1.1.1.1/x", "data:text/plain,hai", "gopher://1.1.1.1/", "//1.1.1.1/x", ""):
        assert ditolak(u, izinkan_lokal=True), u
    assert U.periksa("https://1.1.1.1/x") and U.periksa("http://8.8.8.8/")


def test_non_publik():
    for u in (
        "http://127.0.0.1/", "http://10.0.0.5/", "http://192.168.1.1/", "http://172.16.0.1/",
        "http://169.254.169.254/latest/meta-data/", "http://[::1]/", "http://0.0.0.0/", "http://[fd00::1]/",
    ):
        assert ditolak(u), u
    assert not ditolak("http://127.0.0.1/", izinkan_lokal=True)


def test_hanya_https_dan_kredensial():
    assert ditolak("http://1.1.1.1/", hanya_https=True)
    assert not ditolak("https://1.1.1.1/", hanya_https=True)
    assert ditolak("https://user:pw@1.1.1.1/")


def test_pengalihan():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/ok":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")
            else:
                self.send_response(302)
                self.send_header("Location", {"/f": "file:///etc/passwd", "/p": "http://10.0.0.5/x"}.get(self.path, "/ok"))
                self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    b = "http://127.0.0.1:%d" % srv.server_address[1]
    try:
        with U.buka(b + "/ok", 5, izinkan_lokal=True) as r:
            assert r.read() == b"ok"
        with U.buka(urllib.request.Request(b + "/x"), 5, izinkan_lokal=True) as r:  # alih lokal ke /ok
            assert r.read() == b"ok"
        for jalur in ("/f", "/p"):
            try:
                U.buka(b + jalur, 5, izinkan_lokal=True).close()
            except (U.UrlDitolak, urllib.error.URLError):
                pass
            else:
                raise AssertionError("pengalihan berbahaya lolos: " + jalur)
        assert ditolak(b + "/ok")  # tanpa izin lokal, 127.0.0.1 ditolak
    finally:
        srv.shutdown()


if __name__ == "__main__":
    for k, v in sorted(globals().items()):
        if k.startswith("test_") and callable(v):
            v()
            print("ok", k)

