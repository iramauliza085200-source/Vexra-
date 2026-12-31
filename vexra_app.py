"""Titik masuk tunggal VEXRA v31.
Produksi : uvicorn vexra_app:app --host 127.0.0.1 --port 8000 --workers 4
Periksa  : python vexra_app.py --cek     (susun semua lapisan, tanpa menyalakan server)"""

import os
import sys

WAJIB = (
    "/webhook/whatsapp",
    "/webhook/telegram",
    "/readyz",
    "/titan/metrics",
    "/satu/rute/{asal}/{tujuan}",
    "/v26/api/{n}",
    "/v26/slo",
    "/v30/outbox",
    "/v30/keputusan",
    "/v31/fungsi/{nama}",
    "/v31/deal/evaluasi",
)


def pasang_ui(app, core) -> None:
    """Status dan daftar modul; layarnya sendiri hanya /app."""
    from fastapi import Header, HTTPException
    @app.get("/v26/live")
    def live():
        return {"ok": True}

    @app.get("/v26/modules")
    def modules(x_api_key: str = Header("")):
        i = core.identitas(x_api_key)
        if not i:
            raise HTTPException(401, "kunci tidak dikenal")
        return [
            {
                "n": n,
                "judul": m["t"],
                "bagian": m["s"],
                "mesin": m["k"],
                "contoh": core.V.MODUL[n]["contoh"],
            }
            for n, m in core.REG.items()
            if core.modul_boleh(i[2], n)
        ]


def periksa_terpasang(app, bot) -> None:
    """Gagal-tertutup: server tidak dijalankan apabila satu komponen tidak terpasang."""
    ada = {getattr(r, "path", None) for r in app.routes}
    hilang = [p for p in WAJIB if p not in ada]
    if "sidik" not in bot.TUGAS:
        hilang.append("sidik buku harian")
    if hilang:
        raise SystemExit("Komponen tidak terpasang: " + ", ".join(hilang))


def susun():
    import vexra_v31_infra as infra

    infra.muat_rahasia()  # *_FILE harus terbaca sebelum modul lain membaca variabel lingkungan
    import vexra_satu

    app = vexra_satu.sambung()
    import vexra_v31_agents as AG
    import vexra_v31_base as bot
    import vexra_v31_core as core
    import vexra_v31_ide as ide
    import vexra_v31_pengaman as pengaman
    import vexra_v31_sambung as sambung

    if app is not bot.app:
        raise SystemExit("Aplikasi bercabang: sambung() tidak memakai app milik bot")
    import vexra_v31_jurnal

    vexra_v31_jurnal.pasang(core)  # jurnal 88 modul langsung ke buku besar tunggal
    sambung.pasang(core, bot)  # bot pembukuan -> 88 modul, antrean pesan, cadangan
    import vexra_v31_billplz

    vexra_v31_billplz.pasang(app, bot)  # aktif hanya bila PAY_PROVIDER=billplz
    import vexra_v31_langganan

    vexra_v31_langganan.pasang(app, bot)  # aktif hanya bila LANGGANAN_PROVIDER=creem
    import vexra_v31_legal

    vexra_v31_legal.pasang(app)  # harga, syarat, privasi, refund, AUP
    import vexra_v31_kas

    vexra_v31_kas.pasang()  # tabel kas laci, /kas, dan penafsir kalimat bebas admin (WA dan Telegram)
    import vexra_v31_cabang
    import vexra_v31_flash
    import vexra_v31_fondasi
    import vexra_v31_klaim_pemasok
    import vexra_v31_lanjutan
    import vexra_v31_netting
    import vexra_v31_mutu
    import vexra_v31_aset
    import vexra_v31_sdm
    import vexra_v31_operasi
    import vexra_v31_akrual
    import vexra_v31_biaya_tiba
    import vexra_v31_ops_web
    import vexra_v31_piutang
    import vexra_v31_tutup_valas
    import vexra_v31_lot
    import vexra_v31_rekonsiliasi
    import vexra_v31_forensik
    import vexra_v31_alur
    import vexra_v31_buku
    import vexra_v31_luar
    import vexra_v31_sod
    import vexra_v31_statutori
    import vexra_v31_valas_moneter
    import vexra_v31_arsip
    import vexra_v31_berlangganan
    import vexra_v31_kas13
    import vexra_v31_pabean
    import vexra_v31_uom
    import vexra_v31_dokumen
    import vexra_v31_jual
    import vexra_v31_pemenuhan
    import vexra_v31_beli
    import vexra_v31_cetak
    import vexra_v31_impor_data
    import vexra_v31_retur_beli
    import vexra_v31_tutup_tahun
    import vexra_v31_opname
    import vexra_v31_bocor
    import vexra_v31_jalur
    import vexra_v31_kolom
    import vexra_v31_layanan
    import vexra_v31_massal
    import vexra_v31_paraf
    import vexra_v31_lapangan
    import vexra_v31_oee
    import vexra_v31_rute
    import vexra_v31_seri
    import vexra_v31_katalog

    import vexra_v31_panel

    vexra_v31_panel.pasang()
    vexra_v31_katalog.pasang()  # satu pintu web: katalog aksi semua modul
    import vexra_v31_kotak

    vexra_v31_kotak.pasang()  # semua persetujuan menunggu dalam satu daftar
    import vexra_v31_mcp

    vexra_v31_mcp.pasang(app)  # POST /mcp: alat MCP di atas katalog dan gerbang yang sama
    import vexra_v31_openapi

    vexra_v31_openapi.pasang(app)  # /mitra/openapi.json
    vexra_v31_netting.pasang()  # /cuci: netting utang silang (usulan, tidak membukukan)
    vexra_v31_flash.pasang()  # /flash: stok mati -> promo kilat di atas lantai margin (tidak mengirim pesan)
    vexra_v31_klaim_pemasok.pasang()  # /klaim: radar klaim pemasok, klaim menahan bayar PO
    vexra_v31_ops_web.pasang()  # pintu web untuk klaim, flash, dan cuci (peran + pemisahan tugas)
    vexra_v31_cabang.pasang()  # profil cabang dan rekening penerima (persetujuan ganda)
    vexra_v31_mutu.pasang()  # inspeksi mutu; karantina mengeluarkan stok dari yang bisa dijual
    vexra_v31_akrual.pasang()  # pendapatan diterima di muka (IFRS 15) dan pemeriksa buku besar
    vexra_v31_piutang.pasang()  # faktur kredit, plafon, umur, selisih kurs
    vexra_v31_tutup_valas.pasang()  # nota kredit, revaluasi IAS 21, guncangan kurs
    vexra_v31_lot.pasang()  # lapisan lot FIFO/FEFO dan kedaluwarsa
    vexra_v31_biaya_tiba.pasang()  # biaya tiba nyata masuk nilai persediaan
    vexra_v31_aset.pasang()  # aset tetap, penyusutan, anggaran PO
    vexra_v31_sdm.pasang()  # klaim biaya karyawan dan cuti
    vexra_v31_operasi.pasang()  # katalog, WMS/TMS, produksi, EAM, proyek, servis, rekrutmen; layar /app/modul
    vexra_v31_rekonsiliasi.pasang()  # impor MT940 dan rekonsiliasi kas
    vexra_v31_forensik.pasang()  # Benford dan RSF atas data buku nyata
    vexra_v31_fondasi.pasang()  # cabang aktif, e-invois cabang, pencarian, DLQ, /metrics
    vexra_v31_pabean.pasang()  # aturan pajak bertanggal, berat tagih, deklarasi impor
    vexra_v31_uom.pasang()  # multi satuan; po_new menerima satuan beli
    vexra_v31_dokumen.pasang()  # penomoran tanpa celah dan riwayat dokumen
    vexra_v31_pemenuhan.pasang()  # smart order routing: pilih gudang, paket, titik ambil
    vexra_v31_jual.pasang()  # daftar harga, sales order, reservasi, pengiriman + faktur
    import vexra_v31_omni

    vexra_v31_omni.pasang(app)  # webhook Shopify/WooCommerce -> sales order; kotak masuk, SKU, ATP
    import vexra_v31_kurir

    vexra_v31_kurir.pasang(app)  # AWB, pelacakan webhook, setoran COD, rapor kurir
    import vexra_v31_survei

    vexra_v31_survei.pasang(app)  # CSAT/NPS sesudah tiket selesai
    import vexra_v31_c360

    vexra_v31_c360.pasang()  # Customer 360: tautan identitas, gabung/pisah, linimasa, ekspor
    import vexra_v31_pos

    vexra_v31_pos.pasang()  # kasir tunai offline (/app/pos)
    vexra_v31_beli.pasang()  # PR, tawaran pemasok, titik pesan ulang, rapor pemasok
    vexra_v31_opname.pasang()  # stok opname dengan persetujuan orang kedua
    vexra_v31_bocor.pasang()  # janji kirim dan radar kebocoran
    vexra_v31_retur_beli.pasang()  # retur ke pemasok dan nota debit
    vexra_v31_tutup_tahun.pasang()  # jurnal penutup tahunan ke laba ditahan
    vexra_v31_impor_data.pasang()  # impor CSV untuk cutover
    vexra_v31_cetak.pasang()  # PDF faktur, SO, PO, nota debit
    vexra_v31_massal.pasang()  # bayar pemasok massal (lewat pagar po_pay)
    vexra_v31_paraf.pasang()  # tanda persetujuan SO dan PO
    vexra_v31_layanan.pasang()  # basis pengetahuan dan pembagian lead
    vexra_v31_rute.pasang()  # routing pabrik dan beban pusat kerja
    vexra_v31_oee.pasang()  # OEE, MTBF/MTTR, nilai kerugian per pusat kerja
    vexra_v31_lapangan.pasang()  # kunjungan teknisi lapangan
    vexra_v31_kolom.pasang()  # kolom kustom bertipe
    vexra_v31_jalur.pasang()  # jalur kritis proyek
    vexra_v31_seri.pasang()  # nomor seri dan penarikan produk
    vexra_v31_berlangganan.pasang()  # prorata, MRR/ARR, LTV, komisi bertingkat
    vexra_v31_arsip.pasang()  # brankas data pribadi dan arsip ber-retensi
    vexra_v31_kas13.pasang()  # proyeksi kas 13 minggu
    vexra_v31_statutori.pasang()  # KWSP, PERKESO, PCB di dalam payroll
    vexra_v31_valas_moneter.pasang()  # kas dan hutang valas
    vexra_v31_buku.pasang()  # multi-GAAP, soft close, pajak tangguhan, netting antar-entitas
    import vexra_v31_dimensi

    vexra_v31_dimensi.pasang()  # cost/profit center, segment, laporan dan alokasi
    vexra_v31_luar.pasang()  # Peppol dan kubus analitik
    import vexra_v31_segel

    vexra_v31_segel.pasang()  # /segel: rantai hash jurnal dan audit invarian
    import vexra_v31_tagihan

    vexra_v31_tagihan.pasang()  # /tagihan: three-way matching menahan bayar PO
    vexra_v31_sod.pasang()  # pemisahan tugas; sebelum alur supaya ikut saat aksi disetujui
    vexra_v31_alur.pasang()  # TERAKHIR di kelompok ini: persetujuan bertingkat membungkus aksi yang sudah jadi
    import vexra_v31_kendali
    import vexra_v31_pindai

    vexra_v31_pindai.pasang()  # pindai kebocoran grup dari berkas ekspor
    vexra_v31_kendali.pasang()  # mandat agen AI, kembar antrean, bukti keputusan (memakai alur)
    infra.pasang(app, core)
    import vexra_v31_sekali  # noqa: F401  skema diterapkan saat start, bukan saat permintaan pertama

    bot._tabel_bersama()
    import vexra_v31_saml
    import vexra_v31_sso
    import vexra_v31_varian

    vexra_v31_saml.pasang()  # /saml/login hanya bila SAML_* diisi
    vexra_v31_varian.pasang()  # varian SKU dengan stok sendiri
    vexra_v31_sso.pasang()  # /sso/login hanya bila OIDC_* diisi
    import vexra_v31_komando
    import vexra_v31_peluang  # noqa: F401  detail peluang /app/peluang

    vexra_v31_komando.attach()  # kontrak, tanda tangan ganda, hold 24 jam, hash HMAC
    pengaman.pasang(core, bot)  # rute verifikasi rekening dan sidik buku harian
    pasang_ui(app, core)
    import vexra_v31_jembatan

    vexra_v31_jembatan.pasang(app)  # fungsi analitik dan evaluasi deal
    import vexra_v31_web_baru

    vexra_v31_web_baru.pasang(app)  # data untuk web baru
    import vexra_v31_lokal

    vexra_v31_lokal.pasang()  # kunci mata uang/bahasa permanen
    import vexra_v31_pengaturan

    vexra_v31_pengaturan.pasang(app)  # mata uang, media, webhook, API key
    vexra_v31_lanjutan.pasang()  # TERAKHIR setelah semua tabel dibuat: RLS penuh
    periksa_terpasang(app, bot)
    jalan = []

    def mulai() -> None:
        if not jalan:  # sekali per proses; yang bertindak hanya pemimpin
            jalan.append(1)
            core.sweeper(boleh=bot.pemimpin)

    app.state.mulai = mulai
    return app


def buat():
    import vexra_v31

    return vexra_v31.build(susun())  # rute /v31 + pagar ASGI


if __name__ == "__main__":
    a = buat()
    if "--cek" in sys.argv:
        print("LULUS: semua lapisan terpasang")
    else:
        import uvicorn

        uvicorn.run(a, host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")))
else:
    app = buat()

