"""Server MCP (Model Context Protocol) di POST /mcp.

Acuan: modelcontextprotocol.io/specification/2026-07-28 (Streamable HTTP, tools); klien lama memakai
handshake initialize (revisi 2025-11-25). Tidak ada jalur data kedua: daftar alat = vexra_v31_katalog,
eksekusi = erp.web_dispatch (sesi, MFA, peran, cabang). Aksi tulis hanya untuk API key bercakupan tulis,
wajib kunci_idempoten. Kredensial: API key atau token sesi (Bearer). Env MCP_ORIGINS: daftar Origin peramban yang diizinkan.
Tes: python test_mcp.py
"""
import asyncio
import base64
import hashlib
import json
import re

from fastapi import Request
from fastapi.responses import JSONResponse, Response

import vexra_v31_base as v
import vexra_v31_erp as erp
import vexra_v31_katalog as katalog
import vexra_v31_sekali as sekali

MODERN = "2026-07-28"
LAMA = ("2025-11-25", "2025-06-18")
INFO = {"name": "vexra", "version": "31"}
MAKS_BADAN = 65536
META = "io.modelcontextprotocol/"


def alat(u: dict) -> list:
    """Aksi yang boleh dijalankan pemanggil, urutan tetap. Sesi manusia hanya mendapat alat baca."""
    tulis = bool(u.get("kunci") and u["kunci"]["tulis"])
    hasil = []
    for a in katalog.a_katalog({}, u):
        if not (a["baca"] or tulis):
            continue
        skema = {"type": "object", "properties": {k: {} for k in a["isian"]}}
        if not a["baca"]:
            skema["properties"]["kunci_idempoten"] = {"type": "string", "minLength": 16, "maxLength": 128}
            skema["required"] = ["kunci_idempoten"]
        hasil.append({
            "name": a["aksi"],
            "description": f"{'Baca' if a['baca'] else 'Ubah'} data modul {a['modul']}: {a['aksi']}",
            "inputSchema": skema,
            "annotations": {"readOnlyHint": a["baca"], "destructiveHint": not a["baca"]},
        })
    return hasil


def _galat(idx, kode: int, pesan: str, status: int = 200, data=None) -> JSONResponse:
    e = {"code": kode, "message": pesan}
    if data is not None:
        e["data"] = data
    return JSONResponse({"jsonrpc": "2.0", "id": idx, "error": e}, status_code=status)


def _nama_kepala(x: str) -> str:
    m = re.fullmatch(r"=\?base64\?(.*)\?=", x)
    if not m:
        return x
    try:
        return base64.b64decode(m[1], validate=True).decode()
    except ValueError:
        return ""


async def tangani(request: Request) -> Response:
    asal = request.headers.get("origin")
    izin = {x.strip() for x in v.E("MCP_ORIGINS", "").split(",") if x.strip()}
    if asal is not None and asal not in izin:
        return _galat(None, -32600, "Origin tidak diizinkan", 403)
    token = erp.token_bearer(request)
    u, tolak = await asyncio.to_thread(erp.gerbang, "katalog", erp.API["katalog"], token)
    if tolak:
        r = _galat(None, -32600, tolak[1]["error"], tolak[0])
        if tolak[0] == 401:
            r.headers["WWW-Authenticate"] = "Bearer"
        return r
    if await asyncio.to_thread(v.limited, "mcp:" + hashlib.sha256(u["name"].encode()).hexdigest(), 120, 60):
        return _galat(None, -32600, "terlalu banyak permintaan", 429)
    badan = bytearray()
    async for potong in request.stream():
        badan += potong
        if len(badan) > MAKS_BADAN:
            return _galat(None, -32600, "permintaan terlalu besar", 413)
    try:
        m = json.loads(badan)
    except ValueError:
        return _galat(None, -32700, "JSON tidak valid", 400)
    if not isinstance(m, dict) or m.get("jsonrpc") != "2.0" or not isinstance(m.get("method"), str):
        return _galat(None, -32600, "permintaan JSON-RPC tidak sah", 400)
    metode, idx, p = m["method"], m.get("id"), m.get("params") or {}
    if "id" not in m:  # notifikasi
        return Response(status_code=202)
    if not isinstance(p, dict) or not isinstance(p.get("_meta") or {}, dict):
        return _galat(idx, -32602, "params tidak sah", 400)

    versi_meta = (p.get("_meta") or {}).get(META + "protocolVersion")
    versi = versi_meta or request.headers.get("mcp-protocol-version")
    modern = versi_meta is not None or versi == MODERN
    if modern:
        if versi_meta != request.headers.get("mcp-protocol-version") or request.headers.get("mcp-method") != metode:
            return _galat(idx, -32020, "header tidak cocok dengan isi", 400)
        if metode == "tools/call" and _nama_kepala(request.headers.get("mcp-name", "")) != p.get("name"):
            return _galat(idx, -32020, "header Mcp-Name tidak cocok dengan isi", 400)
        if versi != MODERN:
            return _galat(idx, -32022, "versi protokol tidak didukung", 400,
                          {"supported": [MODERN, *LAMA], "requested": versi})

    def hasil(isi: dict, cache: bool = False) -> JSONResponse:
        if modern:
            isi = {"resultType": "complete", **isi, "_meta": {META + "serverInfo": INFO}}
            if cache:
                isi.update(ttlMs=0, cacheScope="private")
        return JSONResponse({"jsonrpc": "2.0", "id": idx, "result": isi})

    if metode == "server/discover" and modern:
        return hasil({"supportedVersions": [MODERN, *LAMA], "capabilities": {"tools": {}}}, cache=True)
    if metode == "initialize" and not modern:
        minta = p.get("protocolVersion")
        return hasil({"protocolVersion": minta if minta in LAMA else LAMA[0],
                      "capabilities": {"tools": {}}, "serverInfo": INFO})
    if metode == "ping" and not modern:
        return hasil({})
    if metode == "tools/list":
        return hasil({"tools": await asyncio.to_thread(alat, u)}, cache=True)
    if metode == "tools/call":
        nama, arg = p.get("name"), p.get("arguments") or {}
        daftar = {a["name"]: a for a in await asyncio.to_thread(alat, u)}
        if not isinstance(arg, dict) or nama not in daftar:
            return _galat(idx, -32602, f"alat tidak dikenal: {nama}")
        if daftar[nama]["annotations"]["readOnlyHint"]:
            kode, badan_hasil = await erp.web_dispatch(nama, arg, token)
        else:
            arg = dict(arg)
            ulang = str(arg.pop("kunci_idempoten", ""))
            kode, badan_hasil = await sekali.jalankan(
                ulang, u["name"], u["role"], nama, arg, lambda: erp.web_dispatch(nama, arg, token))
        if kode != 200:
            return hasil({"content": [{"type": "text", "text": badan_hasil["error"]}], "isError": True})
        teks = json.dumps(badan_hasil["result"], ensure_ascii=False, default=str)
        return hasil({"content": [{"type": "text", "text": teks}], "isError": False})
    return _galat(idx, -32601, "metode tidak dikenal", 404 if modern else 200)


def pasang(app) -> None:
    app.add_api_route("/mcp", tangani, methods=["POST"])

