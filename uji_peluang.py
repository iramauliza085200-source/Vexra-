"""Uji klik nyata terhadap server berjalan (basis data UJI; membuat data). ERP_OWNER_PASSWORD=... python uji_peluang.py"""

import os

from playwright.sync_api import expect, sync_playwright

B = os.getenv("URL_APP", "http://localhost:8000")
with sync_playwright() as p:
    kw = {"executable_path": os.environ["CHROME"]} if os.getenv("CHROME") else {}
    b = p.chromium.launch(**kw)
    g = b.new_page(viewport={"width": 1586, "height": 992}, accept_downloads=True)
    err = []
    g.on("pageerror", lambda x: err.append(str(x)))
    g.goto(B + "/app")
    g.fill("[name=name]", "owner")
    g.fill("[name=password]", os.environ["ERP_OWNER_PASSWORD"])
    g.click("dialog .pri")

    def kirim():
        g.click("dialog .pri")
        g.wait_for_selector("dialog[open]", state="detached", timeout=8000)
        g.wait_for_timeout(500)

    def ada(teks):
        expect(g.locator("main")).to_contain_text(teks, timeout=8000)
        print("LULUS", teks)

    g.wait_for_selector("main .head, main .card")
    g.click("main >> button[data-d=baru] >> nth=0")
    g.fill("[name=akun]", "Akun Uji Klik")
    g.fill("[name=mata_uang]", "USD")
    g.fill("[name=probabilitas]", "60")
    kirim()
    ada("Akun Uji Klik")
    g.click("text=Tindakan")
    g.click("dialog >> text=Tambah barang")
    g.fill("[name=produk]", "Kopi Uji")
    g.fill("[name=qty]", "1000")
    g.fill("[name=harga]", "5")
    kirim()
    ada("USD 5.000")
    g.click("text=Jadwalkan")
    g.fill("[name=teks]", "Rapat uji")
    g.fill("[name=jadwal]", "2027-01-05T10:00")
    kirim()
    ada("Rapat uji")
    g.click("text=Tindakan")
    g.click("dialog >> text=Tambah tugas")
    g.fill("[name=teks]", "Tugas uji")
    kirim()
    g.click("main .tindak button")
    kirim()
    ada("Tidak ada tindakan terbuka")
    g.click("text=Tindakan")
    g.click("dialog >> text=Tambah dokumen")
    g.fill("[name=nama]", "Dok uji.pdf")
    kirim()
    ada("Dok uji.pdf")
    g.click("main button.lanjut")
    g.click("dialog >> text=Naikkan tahap")
    kirim()
    ada("Lanjutkan Penawaran")
    g.click("main .bar >> text=Edit")
    g.fill("[name=segmen]", "Segmen Uji")
    kirim()
    ada("Segmen Uji")
    for tab, teks in (("Aktivitas", "Rapat uji"), ("Produk", "Kopi Uji"), ("Dokumen", "Dok uji.pdf"), ("Riwayat", "Tahap Prospek -> Penawaran")):
        g.click(f"main .tabs >> text={tab}")
        ada(teks)
    with g.expect_download():
        g.click("text=Ekspor")
    print("LULUS unduh CSV")
    g.click("nav >> text=CRM")
    g.click("main >> text=contact add")
    g.fill("[name=name]", "Kontak Uji")
    g.fill("[name=phone]", "60123456789")
    g.fill("[name=country]", "MY")
    g.fill("[name=consent]", "ya")
    g.fill("[name=consent_note]", "uji")
    g.click("dialog .pri")
    g.wait_for_timeout(1000)
    print("form kontak:", g.inner_text("dialog #ge") if g.is_visible("dialog") else "tersimpan")
    if g.is_visible("dialog"):
        g.click("dialog >> text=Batal")
    g.click("aside >> text=Kalender")
    ada("Rapat uji")
    with g.expect_download():
        g.click("main >> text=Unduh .ics")
    print("LULUS unduh .ics")
    g.click("aside >> text=Beranda")
    g.click("main >> text=Buka di Pusat Komando")
    g.wait_for_timeout(2500)
    assert "/app/komando" in g.url and g.is_visible("#main"), "Pusat Komando tidak terbuka"
    print("LULUS Pusat Komando terbuka dengan sesi yang sama")
    for w in (390, 820, 1280):
        g.goto(B + "/app")
        g.set_viewport_size({"width": w, "height": 844})
        g.wait_for_selector("main .head")
        assert g.evaluate("document.documentElement.scrollWidth") <= w, f"meluber di {w}px"
    assert not err, err
    print("LULUS peluang")

