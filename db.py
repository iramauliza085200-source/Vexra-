"""Koneksi PostgreSQL (DATABASE_URL): koneksi, transaksi, sambung ulang. Tiap komponen punya schema sendiri."""

import os
import re
import hashlib
import uuid
import subprocess
import contextlib
import contextvars
import queue
import tempfile
import threading
import psycopg
from psycopg.types.numeric import FloatLoader

Error, IntegrityError, OperationalError = psycopg.Error, psycopg.IntegrityError, psycopg.Error
IDLE = psycopg.pq.TransactionStatus.IDLE


class Row(tuple):
    """Baris yang bisa diakses lewat angka maupun nama kolom."""

    def __new__(cls, v, k):
        o = tuple.__new__(cls, v)
        o.k = k
        return o

    def __getitem__(self, i):
        return tuple.__getitem__(self, self.k.index(i) if isinstance(i, str) else i)

    def keys(self):
        return list(self.k)


def _row(cur):
    k = [d.name for d in cur.description or []]
    return lambda v: Row(v, k)


class Hasil:
    def __init__(self, rows=(), rowcount=-1) -> None:
        self.r, self.rowcount = list(rows), rowcount

    def fetchone(self):
        return self.r.pop(0) if self.r else None

    def fetchall(self):
        r, self.r = self.r, []
        return r

    def __iter__(self):
        return iter(self.fetchall())


def ident(*bagian):
    """Kutip nama objek SQL (tabel, kolom, schema) sesuai aturan PostgreSQL: dibungkus tanda kutip ganda,
    tanda kutip di dalamnya digandakan. Hanya satu pintu ini yang boleh menyusun nama objek ke teks SQL,
    karena nama objek tidak bisa dikirim sebagai parameter %s.
    Rujukan: PostgreSQL 16, 4.1.1 Identifiers and Key Words; psycopg.sql.Identifier."""
    if not bagian:
        raise ValueError("nama objek kosong")
    for b in bagian:
        if not isinstance(b, str) or not b or "\x00" in b or len(b.encode()) > 63:
            raise ValueError("nama objek tidak sah: %r" % (b,))
    return ".".join('"' + b.replace('"', '""') + '"' for b in bagian)


_JALUR_SEMENTARA = ("/tmp", tempfile.gettempdir())  # nosec B108 - hanya mengenali jalur, tidak membuat berkas


def _schema(path):
    """Nama schema stabil per nama database."""
    p = str(path)
    if p == ":memory:":
        return "mem_" + uuid.uuid4().hex[:12]
    if os.path.dirname(p).startswith(_JALUR_SEMENTARA):
        return "tmp_" + hashlib.sha1(p.encode(), usedforsecurity=False).hexdigest()[:16]
    b = os.path.basename(p)
    return (
        re.sub(r"\W", "_", b.lower())[:40]
        + "_"
        + hashlib.sha1(b.encode(), usedforsecurity=False).hexdigest()[:6]
    )


#  cabang yang membatasi permintaan berjalan ("" = semua); dibaca kebijakan RLS lewat vexra.cabang
CABANG = contextvars.ContextVar("vexra_cabang", default="")


class Connection:
    def __init__(self, path=":memory:", schema=None, **_) -> None:
        self.path, self.schema, self.row_factory, self._tx = (
            path,
            schema or _schema(path),
            None,
            False,
        )
        self._buka()

    def _buka(self) -> None:
        url = os.environ.get("DATABASE_URL")
        if not url:
            raise RuntimeError(
                "DATABASE_URL belum diisi, mis. postgresql://user:sandi@host/vexra (lihat DEPLOY.md)"
            )
        self.c = psycopg.connect(url, autocommit=True)
        self._cabang = ""
        self.c.adapters.register_loader("numeric", FloatLoader)
        enc = self.c.execute("SHOW server_encoding").fetchone()[0]
        if enc.upper() != "UTF8":
            raise RuntimeError(
                f"Database harus UTF8 (sekarang {enc}); buat ulang: CREATE DATABASE vexra ENCODING 'UTF8' TEMPLATE template0"
            )
        with self._giliran_ddl():
            self.c.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"')
        self.c.execute(f'SET search_path TO "{self.schema}"')
        tenant = os.environ.get("VEXRA_TENANT") or os.environ.get("WA_PHONE_NUMBER_ID") or "default"
        self.c.execute("SELECT set_config('vexra.company', %s, false)", (tenant,))
        induk = os.environ.get("V26_COMPANY") or os.environ.get("VEXRA_COMPANY") or "HQ"
        self.c.execute("SELECT set_config('vexra.inti', %s, false)", (induk,))
        #  Per sesi (bukan postgresql.conf): tanpa batas, satu kunci yang tertahan membekukan seluruh event loop.
        self.c.execute(f"SET lock_timeout = {int(os.environ.get('DB_LOCK_TIMEOUT_MS', 3000))}")
        self.c.execute(
            f"SET statement_timeout = {int(os.environ.get('DB_STATEMENT_TIMEOUT_MS', 30000))}"
        )

    @contextlib.contextmanager
    def _giliran_ddl(self):
        """ "IF NOT EXISTS" tidak aman bila dua proses membuat objek yang sama bersamaan: bergiliran lewat advisory lock."""
        with self.c.transaction():
            self.c.execute("SET LOCAL lock_timeout = 60000")
            self.c.execute("SELECT pg_advisory_xact_lock(hashtext('vexra:ddl'))")
            yield

    @property
    def in_transaction(self):
        return self.c.info.transaction_status != IDLE

    def bagian(self):
        """Di dalam transaksi: blok yang bisa dibatalkan sendiri (SAVEPOINT) bila melempar pengecualian."""
        return self.c.transaction()

    def execute(self, q, args=()):
        kata = q.strip().rstrip(";").upper()
        if self.c.closed or self.c.broken:  # PostgreSQL restart
            putus, self._tx = self._tx, False
            self._buka()
            if kata == "ROLLBACK":
                return Hasil()
            if putus:
                raise OperationalError(
                    "koneksi terputus saat transaksi berlangsung; ulangi dari awal"
                )
        args = tuple(int(a) if isinstance(a, bool) else a for a in args) or None

        def jalan():
            cur = self.c.cursor(row_factory=_row)
            cur.execute(q, args)
            return Hasil(cur.fetchall() if cur.description else [], cur.rowcount)

        def kirim():
            if kata not in ("COMMIT", "ROLLBACK"):
                self._ikut_cabang()
            if kata in ("BEGIN", "COMMIT", "ROLLBACK"):
                r = jalan()
                self._tx = kata == "BEGIN"
                return r
            if not self.in_transaction:
                if not kata.startswith(("CREATE", "ALTER", "DO ")):
                    return jalan()
                with self._giliran_ddl():
                    return jalan()
            with self.c.transaction():
                return jalan()  # savepoint: satu query gagal tidak merusak transaksi

        #  Koneksi mati baru ketahuan saat dipakai. Aman diulang hanya di luar transaksi untuk BEGIN/SELECT;
        #  perintah tulis TIDAK diulang karena bisa saja sudah tersimpan sebelum koneksi putus.
        aman = not self._tx and (kata == "BEGIN" or kata.startswith("SELECT"))
        try:
            return kirim()
        except psycopg.OperationalError:
            if not (aman and (self.c.closed or self.c.broken)):
                raise
            self._buka()
            return kirim()

    def _ikut_cabang(self) -> None:
        mau = CABANG.get()
        if mau != self._cabang:
            self.c.execute("SELECT set_config('vexra.cabang', %s, false)", (mau,))
            #  di dalam transaksi ROLLBACK membatalkan setelan: jangan dianggap sudah terpasang
            self._cabang = None if self.in_transaction else mau

    def executemany(self, q, seq) -> None:
        for a in seq:
            self.execute(q, a)

    def executescript(self, script) -> None:
        """Banyak perintah, atomik. Skema selalu bergiliran antar proses, apa pun kata pertamanya
        (skrip berawal komentar atau LOCK dulu lolos tanpa kunci: "tuple concurrently updated")."""
        if self.in_transaction:
            self.execute(script)
            return
        with self._giliran_ddl():
            self.execute(script)

    @contextlib.contextmanager
    def tx(self):
        """Transaksi dengan kunci per schema (satu penulis dalam satu waktu, lintas proses)."""
        #  koneksi mati melapor "bukan IDLE": tanpa sambung ulang di sini, BEGIN terlewat dan data bisa tersimpan separuh
        if (self.c.closed or self.c.broken) and not self._tx:
            self._buka()
        if self.in_transaction:
            yield self
            return
        self.execute("BEGIN")
        try:
            self.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema()))")
            yield self
        except BaseException:
            self.execute("ROLLBACK")
            raise
        self.execute("COMMIT")

    def commit(self) -> None:
        if self.in_transaction:
            self.execute("COMMIT")

    def rollback(self) -> None:
        if self.in_transaction:
            self.execute("ROLLBACK")

    def cursor(self):
        return self

    def backup(self, berkas) -> None:
        #  Sandi lewat env PG*, bukan argumen: argumen terlihat di /proc/<pid>/cmdline dan `ps aux`.
        from psycopg.conninfo import conninfo_to_dict

        peta = {
            "host": "PGHOST",
            "port": "PGPORT",
            "user": "PGUSER",
            "password": "PGPASSWORD",
            "dbname": "PGDATABASE",
            "sslmode": "PGSSLMODE",
            "sslrootcert": "PGSSLROOTCERT",
            "sslcert": "PGSSLCERT",
            "sslkey": "PGSSLKEY",
        }
        env = {
            k: x for k, x in os.environ.items() if k not in ("DATABASE_URL", "BACKUP_DATABASE_URL")
        }
        #  RLS FORCE: perlu peran BYPASSRLS
        url = os.environ.get("BACKUP_DATABASE_URL") or os.environ["DATABASE_URL"]
        for k, e in peta.items():
            d = conninfo_to_dict(url).get(k)
            if d not in (None, ""):
                env[e] = str(d)
        #  Seluruh database: dump satu schema (-n) tidak dijamin bisa dipulihkan dan meninggalkan data modul lain.
        subprocess.run(
            ["pg_dump", "--exclude-schema=mem_*", "-f", berkas], check=True, timeout=600, env=env
        )

    def close(self) -> None:
        self.commit()
        if self.schema.startswith("mem_") and not self.c.closed:
            #  database memori = schema sementara: jangan ditinggal
            self.c.execute(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE')
        self.c.close()


class Kolam:
    """Satu basis data, beberapa koneksi: tiap thread meminjam koneksinya sendiri, transaksi tidak pernah bercampur.
    psycopg: satu koneksi yang dipakai bersama menjalankan perintah satu per satu dan berbagi transaksi."""

    def __init__(self, path=":memory:", **_) -> None:
        #  koneksi sesi: hanya untuk kunci advisory tingkat sesi
        self._utama = Connection(path)
        self.path, self.schema, self.row_factory = path, self._utama.schema, None
        self._kunci, self._lokal = threading.Lock(), threading.local()
        self._tunggu = float(os.environ.get("DB_POOL_TIMEOUT", 10))
        self._bebas = queue.LifoQueue()
        for _ in range(max(1, int(os.environ.get("DB_POOL", 3)))):
            self._bebas.put(None)  # dibuka saat dipakai

    @contextlib.contextmanager
    def _pinjam(self):
        c = getattr(self._lokal, "c", None)
        if c is None:
            try:
                c = self._bebas.get(timeout=self._tunggu)
            except queue.Empty as err:
                raise OperationalError(
                    "kapasitas koneksi basis data penuh (naikkan DB_POOL)"
                ) from err
            if c is None:
                try:
                    c = Connection(self.path, schema=self.schema)
                except BaseException:
                    self._bebas.put(None)
                    raise
            self._lokal.c = c
        try:
            yield c
        finally:  # selama transaksi terbuka, koneksi tetap milik thread ini
            pegang = c._tx if (c.c.closed or c.c.broken) else c.in_transaction
            if not pegang and getattr(self._lokal, "c", None) is c:
                self._lokal.c = None
                self._bebas.put(c)

    def sesi(self, q, args=()):
        with self._kunci:
            return self._utama.execute(q, args)

    @property
    def c(self):
        with self._pinjam() as k:
            return k.c

    @property
    def in_transaction(self):
        c = getattr(self._lokal, "c", None)
        return bool(c and c.in_transaction)

    def execute(self, q, args=()):
        with self._pinjam() as c:
            return c.execute(q, args)  # hasil sudah diambil penuh

    def executemany(self, q, seq) -> None:
        with self._pinjam() as c:
            c.executemany(q, seq)

    def executescript(self, script) -> None:
        with self._pinjam() as c:
            c.executescript(script)

    @contextlib.contextmanager
    def tx(self):
        with self._pinjam() as c, c.tx():
            yield self

    @contextlib.contextmanager
    def bagian(self):
        with self._pinjam() as c, c.bagian():
            yield

    def commit(self) -> None:
        if self.in_transaction:
            self.execute("COMMIT")

    def rollback(self) -> None:
        if self.in_transaction:
            self.execute("ROLLBACK")

    def cursor(self):
        return self

    def backup(self, berkas) -> None:
        with self._pinjam() as c:
            c.backup(berkas)

    def close(self) -> None:
        self.commit()
        while not self._bebas.empty():
            c = self._bebas.get_nowait()
            if c:
                c.c.close()
        self._utama.close()


connect = Kolam

