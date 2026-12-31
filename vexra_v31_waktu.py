"""Tanggal bisnis menurut zona toko (env TZ_NAME, bawaan Asia/Kuala_Lumpur), tidak tergantung zona server.

Server/kontainer lazimnya UTC: tanpa ini, pukul 00.00-07.59 waktu Malaysia masih terhitung kemarin."""

import os
from datetime import date, datetime
from zoneinfo import ZoneInfo


def hari_ini(kini: datetime | None = None) -> date:
    zona = ZoneInfo(os.getenv("TZ_NAME", "Asia/Kuala_Lumpur"))
    return kini.astimezone(zona).date() if kini else datetime.now(zona).date()

