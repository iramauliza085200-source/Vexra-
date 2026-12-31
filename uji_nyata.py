"""Uji sambungan asli, hanya membaca (tidak mengirim pesan). Jalankan: python uji_nyata.py"""

import os
import vexra_v31_connectors as K


def cek(nama, fn) -> None:
    try:
        fn()
        print("OK   ", nama)
    except Exception as e:
        print("GAGAL", nama, type(e).__name__, str(e)[:150])


def db() -> None:
    import psycopg

    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        c.execute("SELECT 1")


def wa() -> None:
    K._http(
        "GET",
        f"https://graph.facebook.com/{os.getenv('GRAPH_VERSION', 'v26.0')}/{os.environ['WA_PHONE_NUMBER_ID']}",
        headers={"authorization": "Bearer " + os.environ["WA_ACCESS_TOKEN"]},
    )


cek("PostgreSQL", db)
cek("WhatsApp", wa)
cek("Kurs", lambda: K.fx("USD"))
cek("Peta", lambda: K.geocode("Kuala Lumpur"))
cek("LLM", lambda: K.ask("Balas: OK"))

