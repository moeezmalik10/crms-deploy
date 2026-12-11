import os
from flask import Blueprint, request, jsonify, current_app
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash
from app import db
from app.models import User, Node, NodeMetrics, TaskRequest
from flask_jwt_extended import create_access_token, jwt_required, get_jwt_identity # NEW
import requests


auth_bp = Blueprint("auth", __name__)

# =====================
# BASIC & HEALTH
# =====================

@auth_bp.route("/")
def index():
    return "HRL-CRMS Backend Running"

@auth_bp.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})


@auth_bp.route("/health/ids", methods=["GET"])
def health_ids():
    """Shows whether IDS_BASE is configured on this service and whether that address
    actually answers - never shows a secret. See ids/app.py's /health/supabase for the
    same idea on the IDS side."""
    ids_base = current_app.config.get("IDS_BASE")
    mode = {"fail_mode": _fail_mode(), "logins_not_screened": _screening["skipped"],
            "last_not_screened_at": _screening["last_skipped_at"]}
    if not ids_base:
        return jsonify({"result": "FAIL: IDS_BASE is empty on crms-backend - logins are not screened", **mode}), 200
    try:
        r = requests.get(f"{ids_base}/health", timeout=4)
        return jsonify({
            **mode,
            "ids_base": ids_base,
            "ids_health_status": r.status_code,
            "result": "OK: crms-backend can reach the IDS" if r.status_code == 200
                       else f"FAIL: IDS answered HTTP {r.status_code}",
        })
    except Exception as e:
        return jsonify({**mode, "ids_base": ids_base, "result": f"FAIL: cannot reach {ids_base} ({type(e).__name__}: {e})"})


# What happens to a login when the IDS cannot be reached (it sleeps on a free Render plan).
#   open   (default): the login goes ahead without screening; each skip is counted and logged
#   closed: the login is refused with 503 until the IDS answers - safer, but every login fails
#           for the minute or so it takes the IDS to wake up
# Set IDS_FAIL_MODE=closed on crms-backend to choose the second.
_screening = {"skipped": 0, "last_skipped_at": None}


class ScreeningUnavailable(Exception):
    pass


def _fail_mode():
    return "closed" if (os.environ.get("IDS_FAIL_MODE") or "").strip().lower() == "closed" else "open"


def _screening_failed(why):
    _screening["skipped"] += 1
    _screening["last_skipped_at"] = datetime.utcnow().isoformat() + "Z"
    print(f"WARNING: login not screened, IDS unavailable ({why}); mode={_fail_mode()}")
    if _fail_mode() == "closed":
        raise ScreeningUnavailable(why)


def _ids_block_reason(email, password):
    """Ask the IDS service to screen a login server-side, so the check can't be
    skipped by calling this API directly instead of going through the website.
    Returns a reason string to block on, or None to let the login proceed
    (including when the IDS is unreachable - it's defense in depth, not the
    only gate: the password is still checked normally either way)."""
    ids_base = current_app.config.get("IDS_BASE")
    if not ids_base:
        return None
    try:
        resp = requests.post(
            f"{ids_base}/detect",
            json={"email": email, "password": password},
            headers={
                "X-Internal-Secret": current_app.config["JWT_SECRET_KEY"],
                "X-Original-IP": request.remote_addr or "",
            },
            timeout=4,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}")
        prediction = (resp.json() or {}).get("prediction", "BENIGN")
    except Exception as e:
        _screening_failed(type(e).__name__)
        return None
    if prediction and prediction != "BENIGN":
        return prediction
    return None


# =====================
# AUTH ROUTES
# =====================

@auth_bp.route("/auth/login", methods=["POST"])
def login():
    data = request.get_json()
    email = data.get("email")
    password = data.get("password")

    try:
        block_reason = _ids_block_reason(email, password)
    except ScreeningUnavailable:
        return jsonify({"error": "The security check is not available right now. Try again in a minute."}), 503
    if block_reason:
        return jsonify({"error": f"Suspicious activity detected: {block_reason}"}), 403

    user = User.query.filter_by(email=email).first()

    if not user or not check_password_hash(user.password, password):
        return jsonify({"error": "invalid credentials"}), 401

    # Create an access token for the user
    # We include the user ID and role in the token identity
    access_token = create_access_token(identity=str(user.id), additional_claims={"role": user.role})

    return jsonify({
        "access_token": access_token, # This is what the frontend must save
        "user": {
            "id": user.id,
            "username": user.username,
            "role": user.role
        }
    }), 200

@auth_bp.route("/auth/change_password", methods=["POST"])
@jwt_required()
def change_password():
    current_user_id = get_jwt_identity()
    data = request.get_json()
    user = User.query.filter_by(email=data.get("email")).first()
    
    if not user or str(user.id) != current_user_id:
        return jsonify({"error": "Unauthorized"}), 403
    
    if not check_password_hash(user.password, data.get("old_password")):
        return jsonify({"error": "Invalid current password"}), 400
    
    user.password = generate_password_hash(data.get("new_password"))
    db.session.commit()
    return jsonify({"message": "Password changed successfully"})


        
