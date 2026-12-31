import contextlib
import migrasi_uang as M


class C:
    def __init__(self) -> None:
        self.q = []

    def transaction(self):
        return contextlib.nullcontext()

    def execute(self, q, a=None):
        self.q.append(q)
        return self

    def fetchall(self):
        return [("s", "invoices", "total"), ("s", "invoices", "expires")]

    def fetchone(self):
        return (1,)


c = C()
assert M.migrasi(c, False) == ['"s"."invoices".total'] and len(c.q) == 1
c = C()
M.migrasi(c, True)
assert sum("ALTER TABLE" in q for q in c.q) == 1
print("TES MIGRASI (tiruan) OK")

