# VEXRA Enterprise — Master System Blueprint
**Dokumen ini adalah cetak biru (*blueprint*) arsitektur dan produk menyeluruh untuk mentransformasi VEXRA v31 menjadi platform ERP, CRM & Treasury skala enterprise global yang *white-label*, tanpa label *AI* di antarmuka pengguna, dan dirancang sebagai mesin penggerak sekaligus pelindung arus kas perusahaan. Dokumen ini sengaja disusun murni sebagai spesifikasi sistem (tanpa kode).**
## 1. Prinsip Desain Utama
**1. Zero "AI" Branding (Fokus Kepercayaan Korporat): Semua fitur otomatisasi tampil sebagai instrumen rekayasa bisnis yang deterministik: *Policy Engine*, *Structured Pricing Rules*, *Margin Guardrails*, *Rule-Based Advisory*, dan *Quantitative Stress Engine*.**
**2. Self-Service White-Label Penuh: Setiap perusahaan klien dapat mengubah nama perusahaan, logo/monogram, tema warna, nomor telepon, email, alamat, nomor registrasi usaha, Tax ID, serta rekening bank—baik di level grup maupun per cabang/anak perusahaan.**
**3. Clean Core & Modular Ekstensi: Inti transaksi ERP/CRM dijaga standar dan tidak dimodifikasi sembarangan. 88 modul registry, 50 engine kuantitatif, serta bot sampingan (⁠vexra_threads_bot.py⁠) dipisahkan ke lapisan ekstensi/plugin berbasis API dan event.**
**4. Silo Multi-Tenancy untuk Klien Enterprise: Mempertahankan keputusan arsitektur 1 instalasi/database PostgreSQL per perusahaan klien untuk isolasi maksimal, dilengkapi *control plane* untuk provisioning tenant, migrasi skema, dan backup otomatis (⁠vexra_backup⁠).**
**5. Single Source of Truth (SSOT): Setiap jenis data hanya memiliki satu pemilik tulis (*write authority*). Modul lain membaca atau menerima sinkronisasi melalui event.**
**2. Arsitektur Teknis Standar Raksasa Global**

| Lapisan | Pola Referensi Global | Penerapan Wajib di VEXRA Enterprise |
| --------------------- | -------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Ledger Keuangan | SAP S/4HANA Universal Journal (ACDOCA) | Satukan seluruh posting finansial (GL, AP, AR, stok/HPP, aset tetap, proyek, selisih kurs) ke satu struktur jurnal berdimensi lengkap (entity_id, cost_center, profit_center, mata uang transaksi & mata uang grup). |
| Klasifikasi Data | Microsoft Dynamics 365 CDM | Pisahkan tegas 4 kelas data: Master Data (pelanggan, vendor, produk), Configuration (mata uang, pajak, cabang, bank), Transactional (order, invoice, PO, jurnal), dan Analytical/Inferred (skor RFM, forecast, stres kas). |
| Multi-Entity & Cabang | Oracle NetSuite OneWorld & Odoo | Hierarki 3 tingkat: Holding/Group → Entitas Legal/Subsidiary (mata uang, pajak, buku, eliminasi IAS 21) → Cabang/Gudang (alamat, telepon, rekening bank penerima, gudang stok). |
| Event Bus & Antrean | Transactional Outbox Pattern | Perubahan data bisnis dan pesan event disimpan dalam satu transaksi database ke tabel outbox. Worker terpisah mengirim event ke antrean dengan idempotent consumer dan Dead-Letter Queue (DLQ). |
| State & Rate Limit | Distributed Cache (Redis) | Ganti seluruh rate limiter dan IP blocker berbasis memori lokal per worker di vexra_v31.py menjadi store terpusat di Redis. |
| Media & Lampiran | Object Storage + CDN (S3/R2/GCS) | Foto produk, bukti QC, foto klaim barang rusak, dan PDF invoice tidak disimpan sebagai BLOB di tabel transaksi PostgreSQL. Database hanya menyimpan URL, path thumbnail, MIME type, ukuran, dan hash integritas. |
| Analitik & Arsip | OLTP vs OLAP Separation | Pisahkan beban operasional harian dari simulasi berat (Monte Carlo wargame, tender scraping, konsolidasi historis) dan siapkan kebijakan pengarsipan data transaksi lama. |

## 3. Sistem White-Label: Identitas Perusahaan, Cabang & Rekening Bank
## A. Profil Induk Perusahaan (Master Brand)
** Nama perusahaan/merek dagang, subjudul/tagline, logo/monogram (1–2 huruf atau unggah logo).**
** Tema warna korporat (misalnya Corporate Blue, Executive Slate, Private Banking Emerald, Global Indigo, Boardroom Crimson).**
** Telepon pusat (HQ), email korporat, situs web, alamat terdaftar HQ.**
** Nomor registrasi badan usaha (misalnya SSM / NIB / UEN / HRB) dan Tax ID pusat.**
## B. Profil per Entitas Legal & Cabang
**Setiap entitas atau cabang wajib dapat diatur mandiri dan ditambah tanpa ubah kode:**
** Kode cabang (⁠MY-01⁠, ⁠SG-02⁠, ⁠ID-03⁠, ⁠EU-04⁠, dll.), nama legal cabang, mata uang dasar, zona waktu, kalender fiskal.**
** Nomor telepon/hotline cabang, email billing cabang, alamat lengkap cabang.**
** Tax ID lokal (LHDN TIN, UEN, NPWP, VAT EU) dan adapter e-invoicing yang aktif.**
** Rekening Bank Penerima khusus cabang: Nama Bank, Nama Pemilik Rekening, Nomor Rekening / IBAN, dan Kode SWIFT/Routing (mendukung lebih dari satu rekening per cabang dengan satu rekening default).**
## C. Aturan Propagasi Otomatis
**Setiap perubahan di profil perusahaan/cabang wajib langsung tampil otomatis pada:**
** Header navigasi, sidebar, dan switcher entitas.**
** Dokumen Quotation / Proforma, Sales Order, dan Tax Invoice / E-Invoice.**
** Tombol Salin Instruksi Transfer Bank untuk mencegah staf salah mengirim nomor rekening ke pelanggan.**
## 4. Sistem Katalog Produk, Kuantitas Stok & Kontrol Kualitas (QM)
**1. Master Produk & Foto: Nama produk, kode SKU unik, kategori, satuan ukur (*UoM*: pcs, box, kg, set), varian (ukuran/warna/kemasan), foto utama, thumbnail otomatis, dan galeri pendukung di object storage.**
**2. Ekonomi Unit per Produk: Harga modal (*unit cost* / moving weighted-average COGS), harga jual standar, dan Margin Lantai (*Floor Margin %*) untuk mengunci profitabilitas.**
**3. Manajemen Kuantitas & Gudang: Stok tersedia (*on-hand*), stok dipesan (*reserved*), stok karantina, batas pesan ulang (*reorder point*), serta peringatan otomatis stok menipis per cabang/gudang.**
**4. Kualitas & Inspeksi (QC):**
** Tingkat kualitas (Grade A, Grade B, Grade C, Reject).**
** Status inspeksi (QC Passed, Pending QC, Quarantine / Hold).**
** Nomor *Batch / Lot*, tanggal inspeksi, catatan spesifikasi/sertifikat (misalnya ISO), dan foto bukti fisik.**
** Aturan Proteksi: Barang berstatus Quarantine otomatis diblokir dari pengiriman (*dispatch*) dan pembuatan surat jalan sampai dirilis oleh peran Quality/Operations.**
**5. Keterhubungan Lintas Modul: SKU yang sama otomatis mengalir ke *Quote & Margin Calculator*, *Sales Order*, *Warehouse Receiving*, *Klaim Pemasok* (foto bukti rusak/kurang), dan *Flash Sale* (stok diam ≥ 45 hari).**
## 5. Struktur Menu & Submenu Lengkap (11 Domain, 44+ Modul)
**Setiap domain otomatis disaring berdasarkan RBAC per entitas/cabang dan dilengkapi pencarian cepat global (⁠Ctrl+K⁠) serta switcher Holding / Subsidiary / Cabang.**
## I. Core Operations
**1. Executive Command *(Existing + Refined)***
** Executive Cockpit (KPI, revenue, EBITDA, runway, matriks cabang/bank)**
** Priority Alerts & Business Rules (⁠vexra_v31_akal.py⁠)**
** Liquidity & FX Forecast (⁠vexra_v31_wargame.py⁠)**
**2. Revenue & CRM *(Existing)***
** Omnichannel Inbox — WhatsApp, Telegram & Voice Transcript (⁠vexra_v31_base.py⁠, ⁠vexra_v31_telegram.py⁠, ⁠vexra_v31_suara.py⁠)**
** Accounts, Leads & RFM Scoring (⁠vexra_v31_base.py⁠)**
** Opportunity Pipeline 6 Tahap (⁠vexra_v31_peluang.html⁠)**
** Campaigns & A/B Opener Testing (⁠vexra_v31_base.py⁠)**
** Global Tender Radar — TED EU, UK Contracts Finder, SAM.gov, World Bank (⁠vexra_v31_growth.py⁠, ⁠titan.py⁠)**
**3. Order-to-Cash (Sales) *(Existing + Enhanced)***
** Quote & Margin Floor Calculator (⁠vexra_v31_nego.py⁠)**
** Sales Orders (⁠vexra_v31_base.py⁠)**
** E-Invoice Compliance Hub & Live Branded Preview — MyInvois LHDN & Peppol BIS 3.0 (⁠vexra_v31_einvois.py⁠)**
** Payment Links, Collections & AR Dunning (⁠vexra_v31_billplz.py⁠)**
** Inventory Liquidation / Flash Sale stok diam ≥ 45 hari (⁠vexra_v31_flash.py⁠)**
**4. Procurement & Supply Chain *(Existing + New)***
** Products, Stock & Quality Control (Baru — Backend Wajib)**
** Vendor Master (⁠vexra_v31_erp.py⁠)**
** Purchase Orders (⁠vexra_v31_erp.py⁠)**
** Inventory Moves & Weighted COGS (⁠vexra_v31_erp.py⁠)**
** Supplier Claims & 7-Day Auto-Hold (⁠vexra_v31_klaim_pemasok.py⁠)**
** WMS / Bin, Rack, Picking Waves & Freight TMS (Baru)**
** Logistics & Maritime Strait Risk — IMF PortWatch (⁠vexra_v31_komando.py⁠)**
**5. Manufacturing & Asset Maintenance *(Baru)***
** Production Planning, Bill of Materials (BOM) & Work Orders (MRP/PP)**
** Asset Maintenance / Plant Maintenance (EAM/PM) — servis berkala, spare parts, downtime**
**6. Projects & Milestone Billing *(Baru)***
** Project Budgets, Timesheets, Milestone Billing & Revenue Recognition**
**7. Customer & Field Service *(Baru)***
** Service Desk, Ticketing SLA & Technician Dispatch**
** Warranty Claims & RMA Returns**
## II. Finance, People & Risk
**1. Finance & Treasury *(Existing + New)***
** Universal Journal / GL (⁠vexra_v31_erp.py⁠)**
** Financial Statements — P&L, Neraca, Trial Balance (⁠vexra_v31_enterprise.py⁠)**
** Petty Cash Controls & Monthly Cap (⁠vexra_v31_kas.py⁠)**
** Bank Reconciliation — ISO 11649 ⁠pay_ref⁠ & ISO 20022 ⁠camt.053⁠ (⁠vexra_v31_rujukan.py⁠)**
** Multilateral / Triangular Intercompany Netting (⁠vexra_v31_netting.py⁠)**
** Multi-Entity Consolidation IAS 21 & FX Reserve 3910 (⁠vexra_v31_enterprise.py⁠)**
** Fixed Assets & Automated Depreciation (FI-AA) (Baru)**
** Budgeting, Planning & Variance Analysis (EPM) (Baru)**
** Period Close & Lock (⁠vexra_v31_enterprise.py⁠)**
**2. Human Capital & Payroll *(Existing + New)***
** Employees & Org Structure (⁠vexra_v31_erp.py⁠)**
** Time, Attendance & Shifts (⁠vexra_v31_erp.py⁠)**
** Payroll Processing & Payslips (⁠vexra_v31_erp.py⁠)**
** Sales Commissions (sinkron ke invoice lunas) (⁠vexra_v31_base.py⁠)**
** Employee Expenses & Reimbursements (Baru)**
** Leave Management, Recruitment & Onboarding (Baru)**
**3. Risk, GRC & Audit *(Existing)***
** Approval Governance Queue / Maker-Checker SoD (⁠vexra_v31_enterprise.py⁠)**
** Sanctions Screening — OFAC, UN, UK (⁠vexra_v31_enterprise.py⁠)**
** Liquidity & Supply Chain Stress Test (⁠vexra_v31_wargame.py⁠)**
** Immutable Cryptographic Audit Trail — HMAC Chain, Merkle RFC 6962, Ed25519 (⁠vexra_v31_chain.cpp⁠, ⁠vexra_v31_merkle.py⁠, ⁠vexra_v31_saksi.py⁠)**
## III. Platform & White-Label
**1. Company & System Setup *(Existing + Expanded)***
** Company Identity, Branding, Branches & Bank Accounts (⁠vexra_v31_setelan.py⁠)**
** Users, Entity-Scoped RBAC, SSO (SAML/OIDC) & MFA TOTP (⁠vexra_v31_enterprise.py⁠)**
** Clean Core Module Hub / Add-On Registry (⁠vexra_v31_modul.py⁠)**
** API Keys, Signed Webhooks & Outbox/DLQ Monitor (⁠vexra_v31_gateway.go⁠)**
** Subscription, Multi-Tier Pricing & Usage Metering (⁠vexra_v31_langganan.py⁠)**
** Localization, Tax Rules & Document Numbering (⁠vexra_v31_setelan.py⁠)**
## 6. 10 Pilar "Mesin Uang & Pelindung Kas"
**1. Tender-to-Quote-to-Cash Otomatis: Radar tender global langsung masuk ke pipeline peluang dan alur penawaran.**
**2. Dynamic Margin-Floor & Dead-Stock Liquidation: Tidak ada diskon atau promo flash (stok diam ≥ 45 hari) yang menembus margin lantai tanpa persetujuan.**
**3. Universal One-Ledger & Full Multi-Entity: ⁠entity_id⁠ wajib di seluruh tabel operasional agar tutup buku grup cepat dan akurat.**
**4. Pluggable Country Tax & E-Invoicing: Adapter pajak per negara (MyInvois LHDN, Peppol BIS 3.0) lengkap dengan penandatanganan digital XAdES.**
**5. Automated Treasury & Multilateral Netting: Rekonsiliasi mutasi bank ⁠camt.053⁠, pengingat AR bertingkat, dan pembersihan utang-piutang berputar antar cabang.**
**6. Supplier Payout Protection & Strait Risk: Klaim barang kurang/rusak otomatis menahan pembayaran PO (⁠erp.po_pay⁠) ditambah radar risiko selat maritim.**
**7. Clean Core Extension Ecosystem: Modul industri dan analitik kuantitatif dijual sebagai add-on terpisah tanpa merusak stabilitas inti.**
**8. Event-Driven Outbox & Async Workers: Transaksi inti tetap cepat karena pekerjaan berat diproses asinkron di belakang layar.**
**9. Zero-Trust Security & Verifiable Audit: SSO, MFA, SoD, enkripsi field sensitif, dan rantai bukti audit kriptografis untuk lolos pengadaan korporat/bank.**
**10. Monetization & Tenant Control Plane: Harga berbasis entitas/kursi/add-on dengan provisioning otomatis silo database dan backup per klien.**
## 7. Penambahan Domain Data / Tabel Wajib di Backend (Konseptual)
** White-Label & Cabang: ⁠org_brand_profile⁠, ⁠ent_branches⁠, ⁠ent_bank_accounts⁠ (relasi 1-ke-banyak per cabang), ⁠ent_document_series⁠.**
** Katalog Produk, Stok & Kualitas: ⁠prod_items⁠, ⁠prod_variants⁠, ⁠prod_media⁠ (metadata URL object storage), ⁠inv_balances_by_branch⁠, ⁠qm_inspections⁠ (batch/lot, grade, status, bukti foto).**
** Fixed Assets (FI-AA): ⁠fa_assets⁠, ⁠fa_depreciation_schedule⁠, ⁠fa_disposals⁠.**
** Budgeting & EPM: ⁠epm_budgets⁠, ⁠epm_budget_lines⁠, ⁠epm_commitments⁠ (untuk cek sebelum PO disetujui).**
** Manufacturing (MRP/PP): ⁠mfg_bom_headers⁠, ⁠mfg_bom_lines⁠, ⁠mfg_work_orders⁠.**
** Asset Maintenance (EAM): ⁠eam_schedules⁠, ⁠eam_work_requests⁠, ⁠eam_spare_usage⁠.**
** WMS/TMS: ⁠wms_locations⁠ (bin/rack), ⁠wms_picking_waves⁠, ⁠tms_shipments⁠.**
** Projects: ⁠prj_projects⁠, ⁠prj_milestones⁠, ⁠prj_timesheets⁠, ⁠prj_billing_schedules⁠.**
** Service & RMA: ⁠srv_tickets⁠, ⁠srv_sla_policies⁠, ⁠srv_rma_claims⁠.**
** HR Self-Service: ⁠hr_expense_claims⁠, ⁠hr_leave_requests⁠, ⁠hr_job_openings⁠.**
** Platform Reliability: ⁠sys_outbox_events⁠, ⁠sys_idempotency_keys⁠, ⁠sys_dlq_events⁠, ⁠sys_storage_objects⁠.**
***Aturan wajib:* Seluruh tabel operasional harus menyertakan ⁠entity_id⁠, ⁠branch_id⁠ (bila relevan), ⁠created_by⁠, ⁠updated_by⁠, timestamp UTC, dan kebijakan PostgreSQL Row-Level Security (RLS).**
**8. Matriks Hak Akses (RBAC) per Peran**

| Peran | Domain yang Terlihat | Pembatasan Utama |
| ----------------------------- | ------------------------------------------------------------------------------------------- | -------------------------------------------------------------- |
| Executive / Managing Director | Semua 11 domain (lintas entitas & konsolidasi) | Maker-checker tetap berlaku untuk jurnal manual besar |
| Finance & Treasury | Command, O2C (baca/tagih), Finance, Fixed Assets, Budgeting, HR Payroll, Risk/Approvals | Tidak dapat mengubah rekening bank cabang tanpa approval ganda |
| Commercial & Sales | Command (ringkas), Revenue & CRM, O2C (Quotes, Orders, E-Invoice) | Tidak bisa meloloskan diskon di bawah margin floor sendiri |
| Procurement & Operations | Command (ringkas), Catalog & QC, Procurement, WMS/TMS, Manufacturing, EAM, Projects, Claims | Tidak bisa melepas payout hold klaim pemasok sendiri (SoD) |
| Quality Inspector (QC) | Products, Stock & Quality, Receiving Verification, RMA | Berwenang mengubah status Pending QC ↔ QC Passed / Quarantine |
| Auditor (Read-Only) | Seluruh laporan, GL, Audit Trail, Approvals | Tidak memiliki akses tulis di modul mana pun |

## 9. Checklist Keamanan, Kepatuhan & Hardening Wajib
** [ ] Terapkan Redis terpusat untuk rate limiting dan IP blocking (hilangkan state in-memory per worker di ⁠vexra_v31.py⁠).**
** [ ] Tutup celah DNS rebinding SSRF pada ⁠vexra_v31_url.py⁠ (IP pinning saat koneksi atau egress proxy terkontrol).**
** [ ] Implementasikan XAdES digital signing pada ⁠vexra_v31_einvois.py⁠ hingga status ⁠siap_kirim=True⁠ dengan validasi MyInvois SDK v1.1 & Peppol Schematron.**
** [ ] Tambahkan SSO (SAML 2.0 / OIDC) di samping MFA TOTP (⁠ent_mfa⁠).**
** [ ] Enkripsi field sensitif (data rekening bank, gaji, dokumen pajak) serta aktifkan audit trail perubahan per field (nilai lama vs baru).**
** [ ] Terapkan object storage privat dengan *presigned URL* untuk foto produk, bukti QC, dan dokumen klaim.**
** [ ] Lengkapi observabilitas (structured logging, distributed tracing, metrics, alerting queue/DLQ).**
** [ ] Jalankan live sandbox testing untuk Meta WhatsApp, Telegram, Billplz, Creem, bank feed ⁠camt.053⁠, MyInvois/Peppol, sumber tender, dan build Docker.**
** [ ] Tutup dengan load testing, penetration testing, dan disaster recovery (DR) drill (restore backup + verifikasi rantai HMAC/Merkle).**
## 10. Urutan Eksekusi (Roadmap 4 Fase)
**1. Fase 1 — Pondasi Bersih & Multi-Entity Penuh: Rapikan batas layanan dari ⁠vexra_app.py⁠, aktifkan Redis + Transactional Outbox, turunkan ⁠entity_id⁠ + RLS ke seluruh tabel operasional, serta selesaikan *White-Label Company/Branch/Bank* dan *Catalog + Foto + Stok + QC*.**
**2. Fase 2 — Kepatuhan & Integrasi Live: Aktifkan XAdES signing di ⁠vexra_v31_einvois.py⁠, tutup celah SSRF di ⁠vexra_v31_url.py⁠, pasang object storage untuk media, dan uji live seluruh integrasi eksternal di staging.**
**3. Fase 3 — Perluasan 8 Modul Enterprise Global: Bangun backend bertahap sesuai prioritas bisnis: (a) Fixed Assets & Budgeting/EPM → (b) WMS/TMS & Expenses/Leave → (c) Manufacturing/MRP, EAM, Projects, serta Service/RMA.**
**4. Fase 4 — Hardening & Skala Komersial: Tambahkan SSO, selesaikan load test/pentest/DR drill, pisahkan modul eksperimental ke *Clean Core Plugin Hub*, dan aktifkan billing multi-tier per entitas/pengguna/add-on.**

