"""Passkey (WebAuthn): required at sign-in once registered. Env: VEXRA_RP_ID, VEXRA_ORIGIN."""

import hashlib
import json
import os
import secrets
import time

import webauthn as W
from webauthn.helpers.structs import PublicKeyCredentialDescriptor as Cred
from webauthn.helpers.structs import UserVerificationRequirement as UV

import vexra_v31_base as v
import vexra_v31_erp as erp

RP = os.getenv("VEXRA_RP_ID", "localhost")
ORIGIN = os.getenv("VEXRA_ORIGIN", "http://localhost:8000")


if hasattr(v, "_db"):
    v._db.executescript("CREATE TABLE IF NOT EXISTS web_passkey(id TEXT PRIMARY KEY, name TEXT, pub TEXT, hitung BIGINT);")


def _keys(name):
    return erp.all_("SELECT id,pub,hitung FROM web_passkey WHERE name=%s", (name,))


def register_options(d, u):
    o = W.generate_registration_options(rp_id=RP, rp_name="VEXRA", user_name=u["name"])
    v.kv_set("pk:reg:" + u["name"], W.base64url_to_bytes(json.loads(W.options_to_json(o))["challenge"]).hex())
    return json.loads(W.options_to_json(o))


def register(d, u):
    c = v.kv_get("pk:reg:" + u["name"])
    v.kv_set("pk:reg:" + u["name"], "")
    try:
        r = W.verify_registration_response(credential=d["cred"], expected_challenge=bytes.fromhex(c or ""),
            expected_rp_id=RP, expected_origin=ORIGIN, require_user_verification=True)
    except Exception as err:
        raise erp.Bad("Passkey registration failed") from err
    v.sql("INSERT INTO web_passkey VALUES(%s,%s,%s,%s)", (r.credential_id.hex(), u["name"], r.credential_public_key.hex(), r.sign_count))
    return "Passkey registered"


def challenge(tok, name):
    """Called after password+OTP succeed. Returns None if no passkey, else holds the session back."""
    keys = _keys(name)
    if not keys:
        return None
    v.sql("DELETE FROM erp_tokens WHERE h=%s", (hashlib.sha256(tok.encode()).hexdigest(),))
    o = json.loads(W.options_to_json(W.generate_authentication_options(rp_id=RP, user_verification=UV.REQUIRED,
        allow_credentials=[Cred(id=bytes.fromhex(k["id"])) for k in keys])))
    ticket = secrets.token_urlsafe(32)
    v.kv_set("pk:t:" + ticket, json.dumps({"name": name, "c": o["challenge"], "exp": time.time() + 120}))
    return {"ticket": ticket, "options": o}


def finish(d):
    key = "pk:t:" + str(d.get("ticket", ""))[:64]
    s = json.loads(v.kv_get(key) or "null")
    v.kv_set(key, "")  # single use
    try:
        assert s and s["exp"] > time.time()
        cid = W.base64url_to_bytes(d["cred"]["id"]).hex()
        k = next(k for k in _keys(s["name"]) if k["id"] == cid)
        r = W.verify_authentication_response(credential=d["cred"], expected_challenge=W.base64url_to_bytes(s["c"]),
            expected_rp_id=RP, expected_origin=ORIGIN, credential_public_key=bytes.fromhex(k["pub"]),
            credential_current_sign_count=k["hitung"], require_user_verification=True)
    except Exception as err:
        raise erp.Bad("Passkey verification failed") from err
    v.sql("UPDATE web_passkey SET hitung=%s WHERE id=%s", (r.new_sign_count, cid))
    tok = secrets.token_urlsafe(32)
    v.sql("INSERT INTO erp_tokens VALUES(%s,%s,%s)", (hashlib.sha256(tok.encode()).hexdigest(), s["name"], time.time() + 8 * 3600))
    return tok

