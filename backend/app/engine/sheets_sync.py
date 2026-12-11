from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from ..db import db_session
from ..services.config import get_env
from ..services.gemini_ai import polish_grounded_text
from .cases import recalculate_active_cases

# Ephemeral fallback secret if AUTH_SECRET / RELAY_TOKEN_SECRET is not set in env (never exposed to browser)
_SERVER_SECRET = get_env("AUTH_SECRET") or get_env("RELAY_TOKEN_SECRET") or secrets.token_hex(32)


def _load_service_account_dict() -> Optional[dict[str, Any]]:
    raw = get_env("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not raw:
        return None
    if raw.startswith("{"):
        return json.loads(raw)
    p = Path(raw)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return None


def get_service_account_access_token() -> tuple[str, str]:
    """Generate an RS256 JWT and exchange it for a Google Sheets read-only access token."""
    sa = _load_service_account_dict()
    if not sa:
        raise ValueError("GOOGLE_SERVICE_ACCOUNT_JSON is not configured.")
    now_ts = int(time.time())
    header = base64.urlsafe_b64encode(json.dumps({"alg": "RS256", "typ": "JWT"}).encode("utf-8")).rstrip(b"=")
    claim = {
        "iss": sa["client_email"],
        "scope": "https://www.googleapis.com/auth/spreadsheets.readonly",
        "aud": "https://oauth2.googleapis.com/token",
        "iat": now_ts,
        "exp": now_ts + 3600,
    }
    payload = base64.urlsafe_b64encode(json.dumps(claim).encode("utf-8")).rstrip(b"=")
    signing_input = header + b"." + payload
    private_key = serialization.load_pem_private_key(sa["private_key"].encode("utf-8"), password=None)
    sig = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    jwt_assertion = (signing_input + b"." + base64.urlsafe_b64encode(sig).rstrip(b"=")).decode("ascii")

    resp = httpx.post(
        "https://oauth2.googleapis.com/token",
        data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": jwt_assertion},
        timeout=10.0,
    )
    if resp.status_code != 200:
        raise PermissionError(f"Service account token exchange failed ({resp.status_code}): {resp.text[:160]}")
    return resp.json()["access_token"], sa["client_email"]


def test_service_account_sheet_connection() -> dict[str, Any]:
    sheet_id = get_env("GOOGLE_SHEET_ID")
    if not (get_env("GOOGLE_SERVICE_ACCOUNT_JSON") and sheet_id):
        return {
            "status": "not_configured",
            "message": "Set GOOGLE_SERVICE_ACCOUNT_JSON and GOOGLE_SHEET_ID in .env (share sheet as Viewer).",
        }
    try:
        tok, sa_email = get_service_account_access_token()
        r = httpx.get(
            f"https://sheets.googleapis.com/v4/spreadsheets/{urllib.parse.quote(sheet_id)}",
            params={"fields": "properties.title,sheets.properties.title"},
            headers={"Authorization": f"Bearer {tok}"},
            timeout=10.0,
        )
        if r.status_code == 200:
            title = (r.json().get("properties") or {}).get("title", sheet_id)
            return {"status": "connected", "message": f"Read sheet '{title}' via {sa_email}."}
        return {"status": "error", "message": f"Sheets API returned HTTP {r.status_code} (ensure shared with {sa_email})."}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Authenticated Token Encryption at Rest (HMAC-SHA256 + XOR keystream)
# ---------------------------------------------------------------------------
def encrypt_secret(plaintext: str) -> str:
    nonce = secrets.token_bytes(16)
    key = hashlib.sha256(_SERVER_SECRET.encode("utf-8") + nonce).digest()
    pt_bytes = plaintext.encode("utf-8")
    ct = bytes(b ^ key[i % len(key)] for i, b in enumerate(pt_bytes))
    mac = hmac.new(_SERVER_SECRET.encode("utf-8"), nonce + ct, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(nonce + mac + ct).decode("ascii")


def decrypt_secret(token_blob: str) -> str:
    raw = base64.urlsafe_b64decode(token_blob.encode("ascii"))
    nonce, mac, ct = raw[:16], raw[16:48], raw[48:]
    expected_mac = hmac.new(_SERVER_SECRET.encode("utf-8"), nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, expected_mac):
        raise ValueError("Encrypted token integrity check failed.")
    key = hashlib.sha256(_SERVER_SECRET.encode("utf-8") + nonce).digest()
    pt = bytes(b ^ key[i % len(key)] for i, b in enumerate(ct))
    return pt.decode("utf-8")


# ---------------------------------------------------------------------------
# In-Process SSE Broadcast Bus (updates open browser sessions without reload)
# ---------------------------------------------------------------------------
class OrgEventBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[str, list[list[dict[str, Any]]]] = {}

    def subscribe(self, org_id: str) -> list[dict[str, Any]]:
        q: list[dict[str, Any]] = []
        with self._lock:
            self._subscribers.setdefault(org_id, []).append(q)
        return q

    def unsubscribe(self, org_id: str, q: list[dict[str, Any]]) -> None:
        with self._lock:
            subs = self._subscribers.get(org_id, [])
            if q in subs:
                subs.remove(q)

    def publish(self, org_id: str, event_type: str, payload: dict[str, Any]) -> None:
        evt = {"type": event_type, "timestamp": _now(), **payload}
        with self._lock:
            for q in self._subscribers.get(org_id, []):
                q.append(evt)


EVENT_BUS = OrgEventBus()


# ---------------------------------------------------------------------------
# Google OAuth 2.0 Read-Only Helpers
# ---------------------------------------------------------------------------
def build_google_oauth_url(org_id: str, redirect_uri: str) -> dict[str, Any]:
    client_id = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    if not client_id:
        return {
            "configured": False,
            "auth_url": None,
            "message": "GOOGLE_OAUTH_CLIENT_ID is not configured on this server. Set GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET, and redirect URI to authorize private Google Sheets.",
        }
    state_payload = f"{org_id}:{int(time.time())}"
    sig = hmac.new(_SERVER_SECRET.encode("utf-8"), state_payload.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
    state = base64.urlsafe_b64encode(f"{state_payload}:{sig}".encode("utf-8")).decode("ascii")
    params = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "https://www.googleapis.com/auth/spreadsheets.readonly",
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
    )
    return {
        "configured": True,
        "auth_url": f"https://accounts.google.com/o/oauth2/v2/auth?{params}",
    }


def verify_oauth_state(state: str) -> str:
    decoded = base64.urlsafe_b64decode(state.encode("ascii")).decode("utf-8")
    org_id, ts_s, sig = decoded.split(":", 2)
    expected = hmac.new(_SERVER_SECRET.encode("utf-8"), f"{org_id}:{ts_s}".encode("utf-8"), hashlib.sha256).hexdigest()[:16]
    if not hmac.compare_digest(sig, expected):
        raise ValueError("Invalid OAuth state signature.")
    return org_id


def exchange_google_oauth_code(conn, org_id: str, code: str, redirect_uri: str) -> dict[str, Any]:
    client_id = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise ValueError("Google OAuth client credentials missing on server.")

    resp = httpx.post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=10.0,
    )
    if resp.status_code != 200:
        raise ValueError(f"OAuth token exchange failed ({resp.status_code}).")
    tok_data = resp.json()
    access_token = tok_data["access_token"]
    refresh_token = tok_data.get("refresh_token")
    expires_in = int(tok_data.get("expires_in", 3600))
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
    now = _now()

    conn.execute(
        """
        INSERT INTO oauth_tokens (id, org_id, provider, encrypted_access_token, encrypted_refresh_token, expires_at, status, updated_at)
        VALUES (?, ?, 'google_sheets', ?, ?, ?, 'active', ?)
        ON CONFLICT(org_id, provider) DO UPDATE SET
            encrypted_access_token = excluded.encrypted_access_token,
            encrypted_refresh_token = COALESCE(excluded.encrypted_refresh_token, oauth_tokens.encrypted_refresh_token),
            expires_at = excluded.expires_at,
            status = 'active',
            updated_at = excluded.updated_at
        """,
        (
            f"{org_id}-TOK-sheets",
            org_id,
            encrypt_secret(access_token),
            encrypt_secret(refresh_token) if refresh_token else None,
            expires_at,
            now,
        ),
    )
    return {"status": "authorized", "expires_at": expires_at}


def _fetch_google_sheet_values(access_token: str, spreadsheet_id: str, sheet_name: str) -> list[list[Any]]:
    """Real Google Sheets REST API v4 read with bounded retries on 429/5xx."""
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{urllib.parse.quote(spreadsheet_id)}/values/{urllib.parse.quote(sheet_name)}"
    last_err = None
    for attempt in range(3):
        resp = httpx.get(
            url,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10.0,
        )
        if resp.status_code == 200:
            return resp.json().get("values", [])
        if resp.status_code in (401, 403):
            raise PermissionError(f"Google Sheets access denied or revoked ({resp.status_code}).")
        if resp.status_code == 429 or resp.status_code >= 500:
            last_err = f"Sheets API quota/transient error ({resp.status_code})"
            time.sleep(0.5 * (2 ** attempt))
            continue
        raise ValueError(f"Sheets API error ({resp.status_code}): {resp.text[:160]}")
    raise RuntimeError(last_err or "Sheets API failed after retries.")


def run_sheets_sync_for_org(
    conn,
    org_id: str,
    actor_id: str = "system-scheduler",
    fetch_rows_fn: Optional[Callable[[str, str], list[list[Any]]]] = None,
    spreadsheet_id_override: Optional[str] = None,
) -> dict[str, Any]:
    """
    Execute an authorized read & snapshot diff from Google Sheets using stable keys (warehouse_code, sku).
    Preserves manual overrides/conflicts, never erases missing rows silently, and triggers active case recalculation.
    """
    ds = conn.execute(
        "SELECT * FROM data_sources WHERE org_id = ? AND provider = 'google_sheets'", (org_id,)
    ).fetchone()
    if not ds:
        raise ValueError("Google Sheets is not configured for this workspace.")
    if ds["status"] == "revoked":
        conn.execute(
            "UPDATE data_sources SET status = 'stale', last_error = 'Access revoked; last valid data retained.' WHERE id = ?",
            (ds["id"],),
        )
        EVENT_BUS.publish(org_id, "source_status", {"provider": "google_sheets", "status": "stale"})
        return {"status": "stale", "records_preserved": True}

    cfg = json.loads(ds["config_json"] or "{}") if ds else {}
    ownership = json.loads(ds["field_ownership_json"] or "{}") if ds else {}
    spreadsheet_id = spreadsheet_id_override or cfg.get("spreadsheet_id") or get_env("GOOGLE_SHEET_ID")
    sheet_name = cfg.get("sheet_name") or "Sheet1"
    col_map = cfg.get("column_mapping") or {}
    if not spreadsheet_id:
        raise ValueError("Spreadsheet ID is missing. Configure GOOGLE_SHEET_ID or Spreadsheet ID in Settings.")

    try:
        if fetch_rows_fn is not None:
            raw_values = fetch_rows_fn(spreadsheet_id, sheet_name)
        else:
            tok_row = conn.execute(
                "SELECT * FROM oauth_tokens WHERE org_id = ? AND provider = 'google_sheets' AND status = 'active'",
                (org_id,),
            ).fetchone()
            if tok_row:
                access_token = decrypt_secret(tok_row["encrypted_access_token"])
            elif get_env("GOOGLE_SERVICE_ACCOUNT_JSON"):
                access_token, _ = get_service_account_access_token()
            else:
                if ds:
                    conn.execute(
                        "UPDATE data_sources SET status = 'credentials_missing', last_error = 'Configure GOOGLE_SERVICE_ACCOUNT_JSON or authorize OAuth.' WHERE id = ?",
                        (ds["id"],),
                    )
                return {"status": "credentials_missing", "message": "Configure GOOGLE_SERVICE_ACCOUNT_JSON + GOOGLE_SHEET_ID or authorize OAuth."}
            raw_values = _fetch_google_sheet_values(access_token, spreadsheet_id, sheet_name)
    except PermissionError as exc:
        conn.execute(
            "UPDATE data_sources SET status = 'stale', last_error = ? WHERE id = ?",
            (str(exc), ds["id"]),
        )
        EVENT_BUS.publish(org_id, "source_status", {"provider": "google_sheets", "status": "stale", "error": str(exc)})
        return {"status": "stale", "last_error": str(exc), "records_preserved": True}
    except Exception as exc:
        conn.execute(
            "UPDATE data_sources SET status = 'failed', last_error = ? WHERE id = ?",
            (str(exc), ds["id"]),
        )
        EVENT_BUS.publish(org_id, "source_status", {"provider": "google_sheets", "status": "failed", "error": str(exc)})
        return {"status": "failed", "last_error": str(exc), "records_preserved": True}

    if not raw_values or len(raw_values) < 2:
        raise ValueError("Spreadsheet tab has no data rows.")

    headers = [str(h).strip() for h in raw_values[0]]
    sku_col = col_map.get("sku", "sku")
    wh_col = col_map.get("warehouse_code", "warehouse_code")
    oh_col = col_map.get("on_hand_qty", "on_hand_qty")
    res_col = col_map.get("reserved_qty", "reserved_qty")
    ss_col = col_map.get("safety_stock_qty", "safety_stock_qty")
    obs_col = col_map.get("observation_time", "observation_time")

    for req_c in (sku_col, wh_col, oh_col):
        if req_c not in headers:
            raise ValueError(f"Mapped column '{req_c}' not found in spreadsheet headers {headers}.")

    now = _now()
    org = conn.execute("SELECT dataset_version FROM organizations WHERE id = ?", (org_id,)).fetchone()
    cur_v = org["dataset_version"] if org else "v0"
    new_v = f"v{int(cur_v[1:]) + 1}" if cur_v.startswith("v") and cur_v[1:].isdigit() else f"{cur_v}+1"

    changed_count = 0
    conflicts_created = 0
    errors: list[dict[str, Any]] = []
    parsed_rows: list[dict[str, Any]] = []

    for r_idx, vals in enumerate(raw_values[1:], start=2):
        rec = {headers[i]: (str(vals[i]).strip() if i < len(vals) else "") for i in range(len(headers))}
        sku = rec.get(sku_col, "").strip().upper()
        wh = rec.get(wh_col, "").strip().upper()
        if not sku or not wh:
            errors.append({"row": r_idx, "column": sku_col, "message": "Missing SKU or warehouse_code"})
            continue
        try:
            oh = float(rec.get(oh_col, ""))
            if oh < 0:
                raise ValueError("Negative on_hand_qty")
        except Exception:
            errors.append({"row": r_idx, "column": oh_col, "message": f"Invalid on_hand_qty '{rec.get(oh_col)}'"})
            continue
        try:
            res_q = float(rec.get(res_col, "0") or 0)
            ss_q = float(rec.get(ss_col, "0") or 0)
        except Exception:
            errors.append({"row": r_idx, "column": res_col, "message": "Invalid numeric reserved/safety stock"})
            continue
        obs_t = rec.get(obs_col) or now
        parsed_rows.append({"sku": sku, "wh": wh, "on_hand": oh, "reserved": res_q, "safety": ss_q, "obs": obs_t})

    if errors:
        conn.execute(
            "UPDATE data_sources SET status = 'failed', last_error = ? WHERE id = ?",
            (f"Validation errors on {len(errors)} row(s); preserved prior valid snapshot.", ds["id"]),
        )
        return {"status": "failed", "errors": errors, "records_preserved": True}

    # Apply atomic snapshot diff by stable key (warehouse_code, sku)
    row_deltas: list[dict[str, Any]] = []
    for r in parsed_rows:
        conn.execute(
            "INSERT OR IGNORE INTO warehouses (id, org_id, code, name, city, country, lat, lng, is_assembly) VALUES (?, ?, ?, ?, ?, 'India', 18.52, 73.86, 0)",
            (f"{org_id}-{r['wh']}", org_id, r["wh"], f"{r['wh']} Facility", r["wh"]),
        )
        conn.execute(
            "INSERT OR IGNORE INTO items (id, org_id, sku, name, item_type, unit, unit_cost, selling_price, safety_stock_days, weight_kg) VALUES (?, ?, ?, ?, 'component', 'units', 0.0, 0.0, 5, 1.0)",
            (f"{org_id}-{r['sku']}", org_id, r["sku"], r["sku"]),
        )
        existing = conn.execute(
            "SELECT * FROM inventory WHERE org_id = ? AND warehouse_code = ? AND sku = ?",
            (org_id, r["wh"], r["sku"]),
        ).fetchone()

        if existing and existing["source"] == "manual" and ownership.get("on_hand_qty") == "manual":
            if float(existing["on_hand_qty"]) != r["on_hand"]:
                conn.execute(
                    """
                    INSERT INTO sync_conflicts (id, org_id, provider, entity_key, field_name, manual_value, sheet_value, status, created_at)
                    VALUES (?, ?, 'google_sheets', ?, 'on_hand_qty', ?, ?, 'open', ?)
                    """,
                    (
                        f"CNF-{uuid.uuid4().hex[:8].upper()}",
                        org_id,
                        f"{r['wh']}:{r['sku']}",
                        str(existing["on_hand_qty"]),
                        str(r["on_hand"]),
                        now,
                    ),
                )
                conflicts_created += 1
            continue

        old_oh = float(existing["on_hand_qty"]) if existing else None
        if (
            not existing
            or old_oh != r["on_hand"]
            or float(existing["reserved_qty"]) != r["reserved"]
        ):
            changed_count += 1
            row_deltas.append(
                {
                    "key": f"{r['wh']}:{r['sku']}",
                    "old_on_hand": old_oh,
                    "new_on_hand": r["on_hand"],
                    "reserved": r["reserved"],
                }
            )

        conn.execute(
            """
            INSERT INTO inventory (
                id, org_id, warehouse_code, sku, on_hand_qty, reserved_qty, safety_stock_qty,
                source, observation_time, sync_time, actor_id, dataset_version, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'google_sheets', ?, ?, ?, ?, ?)
            ON CONFLICT(org_id, warehouse_code, sku) DO UPDATE SET
                on_hand_qty = excluded.on_hand_qty,
                reserved_qty = excluded.reserved_qty,
                safety_stock_qty = excluded.safety_stock_qty,
                source = 'google_sheets',
                observation_time = excluded.observation_time,
                sync_time = excluded.sync_time,
                actor_id = excluded.actor_id,
                dataset_version = excluded.dataset_version,
                updated_at = excluded.updated_at
            """,
            (
                f"{org_id}-INV-{r['wh']}-{r['sku']}",
                org_id,
                r["wh"],
                r["sku"],
                r["on_hand"],
                r["reserved"],
                r["safety"],
                r["obs"],
                now,
                actor_id,
                new_v,
                now,
            ),
        )

    if changed_count > 0:
        conn.execute("UPDATE organizations SET dataset_version = ? WHERE id = ?", (new_v, org_id))
        updated_cases = recalculate_active_cases(conn, org_id, trigger_reason="sheets_sync_change")
        fallback_note = "; ".join(
            f"{d['key']} stock changed from {d['old_on_hand'] if d['old_on_hand'] is not None else 'new'} to {d['new_on_hand']:g} units"
            for d in row_deltas[:5]
        )
        change_note, note_mode = polish_grounded_text(
            "Write a concise 1-sentence operational change note summarizing what changed in this Google Sheets sync.",
            {"deltas": row_deltas, "updated_cases": updated_cases, "sync_time": now},
            fallback_note,
        )
        conn.execute(
            """
            INSERT INTO audit_logs (id, org_id, actor_id, actor_role, action, entity_type, entity_id, scenario_version, details_json, created_at)
            VALUES (?, ?, ?, 'system', 'SHEETS_SYNC_CHANGED', 'data_source', 'google_sheets', NULL, ?, ?)
            """,
            (
                f"AUD-SYNC-{uuid.uuid4().hex[:8]}",
                org_id,
                actor_id,
                json.dumps({"deltas": row_deltas, "change_note": change_note, "note_mode": note_mode, "updated_cases": updated_cases}),
                now,
            ),
        )
    else:
        updated_cases = []
        change_note = "No balance changes detected."
        note_mode = "deterministic_evidence_summary"

    if ds:
        conn.execute(
            "UPDATE data_sources SET status = 'current', last_sync_at = ?, last_error = NULL WHERE id = ?",
            (now, ds["id"]),
        )
    EVENT_BUS.publish(
        org_id,
        "workspace_updated",
        {
            "provider": "google_sheets",
            "status": "current",
            "last_sync_at": now,
            "changed_rows": changed_count,
            "deltas": row_deltas,
            "change_note": change_note,
            "updated_cases": updated_cases,
            "dataset_version": new_v if changed_count > 0 else cur_v,
        },
    )
    return {
        "status": "current",
        "last_sync_at": now,
        "rows_read": len(parsed_rows),
        "changed_rows": changed_count,
        "deltas": row_deltas,
        "change_note": change_note,
        "note_mode": note_mode,
        "conflicts_created": conflicts_created,
        "updated_cases": updated_cases,
        "dataset_version": new_v if changed_count > 0 else cur_v,
    }


# ---------------------------------------------------------------------------
# Server-Side Background Scheduler (independent of browsers)
# ---------------------------------------------------------------------------
_SCHEDULER_STARTED = False


def start_sheets_scheduler() -> None:
    global _SCHEDULER_STARTED
    if _SCHEDULER_STARTED:
        return
    _SCHEDULER_STARTED = True

    def _loop() -> None:
        while True:
            time.sleep(15)
            try:
                with db_session() as conn:
                    rows = conn.execute(
                        "SELECT * FROM data_sources WHERE provider = 'google_sheets' AND status IN ('current', 'connected_oauth')"
                    ).fetchall()
                    now_dt = datetime.now(timezone.utc)
                    for r in rows:
                        cfg = json.loads(r["config_json"] or "{}")
                        sched_min = max(1, int(cfg.get("schedule_minutes", 5)))
                        last_sync = r["last_sync_at"]
                        due = True
                        if last_sync:
                            try:
                                dt = datetime.fromisoformat(last_sync.replace("Z", "+00:00"))
                                due = (now_dt - dt) >= timedelta(minutes=sched_min)
                            except Exception:
                                due = True
                        if due:
                            run_sheets_sync_for_org(conn, r["org_id"], actor_id="server-scheduler")
            except Exception:
                pass

    threading.Thread(target=_loop, daemon=True).start()
