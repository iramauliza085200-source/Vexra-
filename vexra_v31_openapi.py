"""Dokumen OpenAPI 3.1 untuk pihak luar, sesuai izin pemanggil. Penerbitan API key: vexra_v31_pengaturan.

Acuan: OpenAPI 3.1.1, RFC 6750 (Bearer), OWASP API Security 2023. Tes: python test_apikey.py
"""
import asyncio

from fastapi import Request
from fastapi.responses import JSONResponse

import vexra_v31_erp as erp
import vexra_v31_katalog as katalog


def openapi(u: dict) -> dict:
    """Hanya aksi yang boleh dijalankan pemanggil. Tipe isian belum diketahui, jadi dibiarkan bebas."""
    jalur = {}
    for a in katalog.a_katalog({}, u):
        op = {
            "operationId": a["aksi"],
            "tags": [a["modul"]],
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object", "properties": {k: {} for k in a["isian"]}}}}},
            "responses": {
                "200": {"description": "berhasil", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"result": {}}}}}},
                **{k: {"description": t} for k, t in (
                    ("400", "isian ditolak"), ("401", "kunci tidak sah"),
                    ("403", "di luar izin"), ("429", "terlalu banyak permintaan"))},
            },
        }
        if not a["baca"]:
            op["parameters"] = [{"name": "Idempotency-Key", "in": "header", "required": False,
                                 "schema": {"type": "string", "minLength": 16, "maxLength": 128}}]
        jalur["/api/" + a["aksi"]] = {"post": op}
    return {
        "openapi": "3.1.1",
        "info": {"title": "Vexra API", "version": "31"},
        "components": {"securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}}},
        "security": [{"bearer": []}],
        "paths": jalur,
    }


async def _dokumen(request: Request):
    u, tolak = await asyncio.to_thread(erp.gerbang, "katalog", erp.API["katalog"], erp.token_bearer(request))
    if tolak:
        return JSONResponse(tolak[1], status_code=tolak[0])
    return JSONResponse(await asyncio.to_thread(openapi, u))


def pasang(app) -> None:
    app.add_api_route("/mitra/openapi.json", _dokumen, methods=["GET"])

