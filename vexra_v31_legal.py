"""Halaman publik untuk penjualan dan peninjauan Merchant of Record: harga, syarat, privasi, refund, AUP.

Draf operasional, bukan nasihat hukum. Acuan syarat peninjauan:
https://docs.creem.io/merchant-of-record/account-reviews/account-reviews
"""

import os

EMAIL = os.getenv("SUPPORT_EMAIL", "ririfkq@gmail.com")
HARGA = os.getenv("HARGA_BULANAN_USD", "49")
TANGGAL = "22 December 2026"

HALAMAN = {
    "pricing": (
        "Pricing",
        f"""<p>VEXRA is a sales assistant and back office for WhatsApp and Telegram: chat ordering, shared inbox,
proforma invoices and receipts, stock, bookkeeping and a web dashboard.</p>
<h2>USD {HARGA} / month</h2><ul><li>One business, on its own database</li><li>14-day free trial</li>
<li>Cancel any time</li></ul><p>WhatsApp message fees charged by Meta are not included. Taxes are added at
checkout where required.</p><p><a href="mailto:{EMAIL}?subject=VEXRA%20trial">Start your trial: email us</a></p>""",
    ),
    "terms": (
        "Terms of Service",
        f"""<h2>Service</h2><p>VEXRA provides the software described on the pricing page as a monthly subscription
of USD {HARGA}. Payments are processed by Creem as merchant of record.</p>
<h2>Your responsibilities</h2><p>You keep your credentials safe, obtain consent before messaging your customers,
follow WhatsApp and Telegram policies, and check prices, taxes, invoices and AI replies before relying on them.</p>
<h2>AI output</h2><p>Automated replies and suggestions can be wrong. They are not legal, tax or financial advice.</p>
<h2>Billing and cancellation</h2><p>The subscription renews monthly until cancelled. After it ends the account
becomes read-only. Ask us for an export of your data within 30 days.</p>
<h2>Liability</h2><p>The service is provided as is. To the extent the law allows, our total liability is limited to
the fees you paid in the previous 3 months.</p>
<h2>Law</h2><p>Malaysian law applies. Rights that consumers cannot waive under their local law are not affected.</p>""",
    ),
    "privacy": (
        "Privacy Policy",
        """<h2>Data we process</h2><p>Account details, business records, and your customers' chat messages, phone or
chat ID, addresses, orders and payment proofs.</p><h2>Why</h2><p>To run the service, secure it, support you and meet
legal duties. We do not sell personal data. For your customers' data you are the controller and we process it on
your instructions.</p><h2>Who receives it</h2><p>Meta (WhatsApp), Telegram, the AI model providers configured for
your deployment, our hosting provider and Creem (payments). They may process data outside your country.</p>
<h2>Retention and rights</h2><p>Data is kept while your account is active and deleted on request unless the law
requires us to keep it. You may ask to access, correct, export or delete it.</p>""",
    ),
    "refund": (
        "Refund Policy",
        """<p>You may request a full refund within <b>14 days</b> of your first subscription payment. Renewals are not
refunded for partial months, but you can cancel any time and keep access until the paid period ends. Charges made
in error are always refunded. Statutory consumer rights are not affected. Creem, as merchant of record, may also
issue refunds under its own terms. Email us; we reply within 3 business days.</p>""",
    ),
    "aup": (
        "Acceptable Use Policy",
        """<p>Do not use VEXRA to generate or sell sexual, hateful, violent or illegal content; to send spam or
messages without consent; to deceive or impersonate; to sell prohibited goods or evade sanctions; or to attack or
overload the service. We may suspend accounts that break these rules.</p>""",
    ),
}


def halaman(nama: str) -> str:
    judul, isi = HALAMAN[nama]
    tautan = " · ".join(f'<a href="/{k}">{v[0]}</a>' for k, v in HALAMAN.items())
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>VEXRA · {judul}</title>'
        "<style>:root{color-scheme:light dark}body{font:16px/1.6 system-ui;max-width:680px;margin:auto;padding:16px}"
        f"</style><nav>{tautan}</nav><h1>VEXRA · {judul}</h1>{isi}"
        f'<hr><p>Support: <a href="mailto:{EMAIL}">{EMAIL}</a><br>Last updated {TANGGAL}</p></html>'
    )


def pasang(app) -> None:
    from fastapi.responses import HTMLResponse

    for nama in HALAMAN:
        app.get("/" + nama, response_class=HTMLResponse)(lambda n=nama: halaman(n))

