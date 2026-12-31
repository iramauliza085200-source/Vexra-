"""Object storage kompatibel S3 (AWS S3, Cloudflare R2, MinIO), tanda tangan SigV4 tanpa pustaka tambahan.
ENV: S3_ENDPOINT, S3_BUCKET, S3_KEY, S3_SECRET, S3_REGION (bawaan us-east-1)."""

import base64
import hashlib
import hmac
import os
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit


def _h(k, m):
    return hmac.new(k, m.encode(), hashlib.sha256).digest()


def tanda(metode, url, header, isi, kunci, rahasia, wilayah, waktu) -> dict:
    """Header lengkap dengan Authorization SigV4. URL tanpa query string."""
    u = urlsplit(url)
    amz = waktu.strftime("%Y%m%dT%H%M%SZ")
    badan = hashlib.sha256(isi).hexdigest()
    h = {k.lower(): str(v).strip() for k, v in header.items()}
    h.update({"host": u.netloc, "x-amz-date": amz, "x-amz-content-sha256": badan})
    nama = ";".join(sorted(h))
    kanon = "\n".join([metode, u.path or "/", "", "".join(f"{k}:{h[k]}\n" for k in sorted(h)), nama, badan])
    lingkup = f"{amz[:8]}/{wilayah}/s3/aws4_request"
    teks = "\n".join(["AWS4-HMAC-SHA256", amz, lingkup, hashlib.sha256(kanon.encode()).hexdigest()])
    k = ("AWS4" + rahasia).encode()
    for bagian in (amz[:8], wilayah, "s3", "aws4_request"):
        k = _h(k, bagian)
    h["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={kunci}/{lingkup},SignedHeaders={nama},Signature={_h(k, teks).hex()}"
    )
    return h


def _minta(metode, nama, isi=b"", header=None, klien=None):
    import httpx

    url = f"{os.environ['S3_ENDPOINT'].rstrip('/')}/{os.environ['S3_BUCKET']}/{quote(nama)}"
    h = tanda(metode, url, header or {}, isi, os.environ["S3_KEY"], os.environ["S3_SECRET"],
              os.getenv("S3_REGION", "us-east-1"), datetime.now(timezone.utc))
    with klien or httpx.Client(timeout=30) as c:
        r = c.request(metode, url, headers=h, content=isi)
    r.raise_for_status()
    return r


def taruh(nama: str, isi: bytes, jenis: str, klien=None, kunci_sampai: str = "") -> None:
    """kunci_sampai (YYYY-MM-DD): S3 Object Lock. Bucket harus dibuat dengan Object Lock aktif.
    S3_LOCK_MODE=GOVERNANCE (bawaan) atau COMPLIANCE (tidak bisa dibatalkan siapa pun)."""
    header = {"content-type": jenis}
    if kunci_sampai:
        header["content-md5"] = base64.b64encode(hashlib.md5(isi).digest()).decode()
        header["x-amz-object-lock-mode"] = os.getenv("S3_LOCK_MODE", "GOVERNANCE")
        header["x-amz-object-lock-retain-until-date"] = f"{kunci_sampai}T23:59:59Z"
    _minta("PUT", nama, isi, header, klien)


def ambil(nama: str, klien=None) -> bytes:
    return _minta("GET", nama, klien=klien).content

