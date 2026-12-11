import os
import re
from functools import wraps

import jwt
from flask import Blueprint, jsonify, request
import requests

blacklist_bp = Blueprint("blacklist", __name__)

from ids.settings import SUPABASE_URL, SUPABASE_KEY, HEADERS, JWT_SECRET_KEY, diagnose

headers = HEADERS

_IP_RE = re.compile(r"^[0-9a-fA-F.:]{3,45}$")  # IPv4/IPv6 literal, nothing else


def _require_admin(fn):
    """Only an admin holding a real backend login token may view or change the blacklist."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        auth = request.headers.get("Authorization", "")
        token = auth.split(" ", 1)[1].strip() if auth.lower().startswith("bearer ") else ""
        if not token or not JWT_SECRET_KEY:
            return jsonify({"error": "admin login required"}), 401
        try:
            claims = jwt.decode(token, JWT_SECRET_KEY, algorithms=["HS256"])
        except Exception:
            return jsonify({"error": "invalid or expired token"}), 401
        if claims.get("role") != "admin":
            return jsonify({"error": "admin access required"}), 403
        return fn(*args, **kwargs)
    return wrapper


# Get all blacklisted IPs
@blacklist_bp.route("/blacklisted", methods=["GET"])
@_require_admin
def get_blacklisted():
    url = f"{SUPABASE_URL}/rest/v1/blacklisted_ips?select=*"

    try:
        response = requests.get(url, headers=headers, timeout=20)
        data = response.json()
        if response.status_code == 200:
            return jsonify(data)
    except Exception as e:
        print("Supabase read failed:", type(e).__name__, e)
    # Explain the problem instead of a bare 500 (details also at /health/supabase)
    return jsonify(diagnose()), 502


SUGGEST_AFTER = 3  # logged attacks from one address before it is put up for review


def _get_rows(table, params):
    response = requests.get(f"{SUPABASE_URL}/rest/v1/{table}", headers=headers,
                            params=params, timeout=20)
    if response.status_code != 200:
        raise RuntimeError(f"Supabase answered {response.status_code}")
    return response.json()


# Addresses an admin should look at. Nothing here is blocked yet.
@blacklist_bp.route("/suggested-blocks", methods=["GET"])
@_require_admin
def suggested_blocks():
    try:
        logs = _get_rows("intrusion_logs", {"select": "ip_address,attack_type",
                                            "order": "id.desc", "limit": "1000"})
        blocked = {r["ip_address"] for r in _get_rows("blacklisted_ips", {"select": "ip_address"})}
    except Exception as e:
        print("Suggested blocks failed:", type(e).__name__, e)
        return jsonify(diagnose()), 502

    seen = {}
    for row in logs:
        ip = row.get("ip_address")
        if ip and ip not in blocked:
            entry = seen.setdefault(ip, {"ip_address": ip, "attempts": 0, "attack_types": set()})
            entry["attempts"] += 1
            entry["attack_types"].add(row.get("attack_type") or "unknown")
    return jsonify([
        {**e, "attack_types": sorted(e["attack_types"])}
        for e in sorted(seen.values(), key=lambda e: -e["attempts"])
        if e["attempts"] >= SUGGEST_AFTER
    ])


# The only way an address gets blocked: an admin says so.
@blacklist_bp.route("/block", methods=["POST"])
@_require_admin
def block_ip():
    ip_address = (request.get_json(silent=True) or {}).get("ip_address", "")

    if not isinstance(ip_address, str) or not _IP_RE.match(ip_address):
        return jsonify({"error": "invalid ip_address"}), 400

    try:
        response = requests.post(f"{SUPABASE_URL}/rest/v1/blacklisted_ips", headers=headers,
                                 json={"ip_address": ip_address}, timeout=20)
    except Exception as e:
        return jsonify({"error": f"could not reach Supabase: {e}"}), 502

    # 409: it is already on the list
    if response.status_code not in (200, 201, 204, 409):
        return jsonify({"error": f"Supabase refused the block (HTTP {response.status_code})"}), 502

    return jsonify({"message": f"{ip_address} blocked"})


# Remove blocked IP
@blacklist_bp.route("/unblock", methods=["DELETE"])
@_require_admin
def unblock_ip():
    ip_address = (request.json or {}).get("ip_address", "")

    if not _IP_RE.match(ip_address or ""):
        return jsonify({"error": "invalid ip_address"}), 400

    url = f"{SUPABASE_URL}/rest/v1/blacklisted_ips?ip_address=eq.{ip_address}"

    try:
        response = requests.delete(url, headers=headers, timeout=20)
    except Exception as e:
        return jsonify({"error": f"could not reach Supabase: {e}"}), 502

    if response.status_code not in (200, 204):
        return jsonify({"error": f"Supabase refused the delete (HTTP {response.status_code})"}), 502

    return jsonify({
        "message": f"{ip_address} unblocked successfully"
    })