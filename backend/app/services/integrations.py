from __future__ import annotations

import json
import time
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
import pg8000

from .config import INTEGRATION_CATALOG, get_env
from .gemini_ai import test_gemini_connection

# Simple in-memory TTL cache (15 min) to respect external API rate limits
_CACHE: dict[str, tuple[float, Any]] = {}
_LAST_GEOCODE_TS = 0.0
CACHE_TTL_SEC = 900.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _cache_get(key: str) -> Optional[Any]:
    entry = _CACHE.get(key)
    if entry and (time.time() - entry[0]) < CACHE_TTL_SEC:
        return entry[1]
    return None


def _cache_set(key: str, val: Any) -> Any:
    _CACHE[key] = (time.time(), val)
    return val


def get_integrations_overview(conn, org_id: str) -> list[dict[str, Any]]:
    """Return every integration's status (Connected / Not configured / Error) without leaking secrets."""
    ds_map = {
        r["provider"]: dict(r)
        for r in conn.execute("SELECT * FROM data_sources WHERE org_id = ?", (org_id,)).fetchall()
    }
    has_oauth_tok = bool(
        conn.execute(
            "SELECT id FROM oauth_tokens WHERE org_id = ? AND provider = 'google_sheets' AND status = 'active'",
            (org_id,),
        ).fetchone()
    )

    items = []
    for entry in INTEGRATION_CATALOG:
        key = entry["key"]
        envs = entry["env_vars"]
        configured = all(bool(get_env(e)) for e in envs) if envs else True
        status = "connected" if configured else "not_configured"
        detail = entry["hint"]
        last_checked = None

        if key == "database":
            if get_env("DATABASE_URL"):
                status = "connected"
                detail = "DATABASE_URL configured (PostgreSQL)."
            else:
                status = "not_configured"
                detail = "DATABASE_URL not set; running local SQLite fallback."
        elif key == "auth_secret":
            if get_env("AUTH_SECRET"):
                status = "connected"
                detail = "AUTH_SECRET configured for HMAC session signing."
            else:
                status = "not_configured"
                detail = "AUTH_SECRET not set; using ephemeral per-process dev secret."
        elif key == "google_sheets_sa":
            ds = ds_map.get("google_sheets")
            if ds and ds["status"] in ("stale", "failed", "revoked"):
                status = "error" if ds["status"] == "failed" else "stale"
                detail = ds.get("last_error") or "Google Sheets connection stale."
                last_checked = ds.get("last_sync_at")
            elif (get_env("GOOGLE_SERVICE_ACCOUNT_JSON") and get_env("GOOGLE_SHEET_ID")) or (
                ds and ds["status"] == "current"
            ) or has_oauth_tok:
                status = "connected"
                detail = "Google Sheets configured."
                last_checked = ds.get("last_sync_at") if ds else None
            else:
                status = "not_configured"
        elif key == "weather_open_meteo":
            status = "connected"
            detail = "Open-Meteo public forecast endpoint ready (no key needed)."
        elif key == "news_gdelt":
            status = "connected"
            detail = "NewsAPI + GDELT ready." if get_env("NEWS_API_KEY") else "GDELT free feed ready (no key needed); add NEWS_API_KEY for NewsAPI."
        elif key == "maps":
            status = "connected"
            detail = "Mapbox + Leaflet ready." if get_env("MAPBOX_TOKEN") else "Leaflet + OpenStreetMap tiles active (no key needed)."
        elif key == "geocoding":
            status = "connected"
            detail = "Google Maps Geocoding ready." if get_env("GOOGLE_MAPS_API_KEY") else "Nominatim geocoding ready (no key needed, 1 req/s rate limit)."
        elif key == "carbon_climatiq":
            status = "connected"
            detail = "Climatiq API active." if get_env("CLIMATIQ_API_KEY") else "Using documented GLEC/DEFRA per-km factors (add CLIMATIQ_API_KEY for live Climatiq API)."

        missing_keys = [e for e in envs if not get_env(e)]
        items.append(
            {
                "key": key,
                "tier": entry["tier"],
                "label": entry["label"],
                "status": status,
                "missing_keys": missing_keys,
                "detail": detail,
                "last_checked": last_checked,
            }
        )
    return items


def fetch_supplier_weather(lat: float, lng: float, city: str) -> dict[str, Any]:
    cache_key = f"weather:{lat:.2f}:{lng:.2f}"
    cached = _cache_get(cache_key)
    if cached:
        return cached
    try:
        resp = httpx.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lng,
                "daily": "precipitation_sum,windspeed_10m_max",
                "forecast_days": 3,
                "timezone": "auto",
            },
            timeout=3.5,
        )
        if resp.status_code == 200:
            d = resp.json().get("daily", {})
            precip = max(d.get("precipitation_sum") or [0.0])
            wind = max(d.get("windspeed_10m_max") or [0.0])
            advisory = "storm_watch" if (precip >= 40.0 or wind >= 55.0) else "nominal"
            note_txt = (
                f"Weather signal near {city}: {precip}mm precip, {wind} km/h wind (advisory only — not proof of shutdown)."
            )
            res = {
                "status": "ok",
                "source": "Open-Meteo API",
                "timestamp": _now(),
                "observed_at": _now(),
                "city": city,
                "max_precip_mm": precip,
                "max_wind_kmh": wind,
                "advisory": advisory,
                "summary": note_txt,
                "note": note_txt,
            }
            return _cache_set(cache_key, res)
    except Exception as exc:
        return {
            "status": "error",
            "source": "Open-Meteo API",
            "timestamp": _now(),
            "city": city,
            "note": f"Open-Meteo unreachable: {exc}",
        }
    return {"status": "error", "source": "Open-Meteo API", "timestamp": _now(), "city": city, "note": "Open-Meteo non-200 response."}


def fetch_supplier_news(query: str) -> dict[str, Any]:
    cache_key = f"news:{query.lower()}"
    cached = _cache_get(cache_key)
    if cached:
        return cached

    news_key = get_env("NEWS_API_KEY")
    if news_key:
        try:
            resp = httpx.get(
                "https://newsapi.org/v2/everything",
                params={"q": query, "pageSize": 3, "sortBy": "publishedAt", "apiKey": news_key},
                timeout=6.0,
            )
            if resp.status_code == 200:
                arts = [
                    {"title": a.get("title"), "source": (a.get("source") or {}).get("name"), "publishedAt": a.get("publishedAt"), "url": a.get("url")}
                    for a in resp.json().get("articles", [])[:3]
                ]
                return _cache_set(cache_key, {"status": "ok", "source": "NewsAPI", "timestamp": _now(), "articles": arts})
        except Exception:
            pass

    # Fallback: free keyless GDELT 2.0 Doc API
    try:
        resp = httpx.get(
            "https://api.gdeltproject.org/api/v2/doc/doc",
            params={"query": query, "mode": "ArtList", "maxrecords": 3, "format": "json"},
            timeout=3.5,
        )
        if resp.status_code == 200:
            arts = [
                {"title": a.get("title"), "source": a.get("domain"), "publishedAt": a.get("seendate"), "url": a.get("url")}
                for a in resp.json().get("articles", [])[:3]
            ]
            return _cache_set(cache_key, {"status": "ok", "source": "GDELT 2.0", "timestamp": _now(), "articles": arts})
    except Exception as exc:
        return {"status": "error", "source": "GDELT 2.0", "timestamp": _now(), "articles": [], "note": str(exc)}
    return {"status": "error", "source": "GDELT 2.0", "timestamp": _now(), "articles": [], "note": "Feed returned empty/non-200."}


def geocode_address(address: str) -> dict[str, Any]:
    global _LAST_GEOCODE_TS
    cache_key = f"geo:{address.lower()}"
    cached = _cache_get(cache_key)
    if cached:
        return cached

    gmaps_key = get_env("GOOGLE_MAPS_API_KEY")
    if gmaps_key:
        try:
            resp = httpx.get(
                "https://maps.googleapis.com/maps/api/geocode/json",
                params={"address": address, "key": gmaps_key},
                timeout=6.0,
            )
            data = resp.json()
            if data.get("results"):
                loc = data["results"][0]["geometry"]["location"]
                return _cache_set(cache_key, {"status": "ok", "source": "Google Maps Geocoding", "lat": loc["lat"], "lng": loc["lng"]})
        except Exception:
            pass

    # Nominatim (free, rate-limited 1 req/sec)
    elapsed = time.time() - _LAST_GEOCODE_TS
    if elapsed < 1.05:
        time.sleep(1.05 - elapsed)
    _LAST_GEOCODE_TS = time.time()
    try:
        resp = httpx.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": address, "format": "json", "limit": 1},
            headers={"User-Agent": "RelaySupplyPlanning/1.0"},
            timeout=6.0,
        )
        arr = resp.json()
        if arr:
            return _cache_set(cache_key, {"status": "ok", "source": "OpenStreetMap Nominatim", "lat": float(arr[0]["lat"]), "lng": float(arr[0]["lon"])})
        return {"status": "not_found", "source": "OpenStreetMap Nominatim"}
    except Exception as exc:
        return {"status": "error", "source": "OpenStreetMap Nominatim", "note": str(exc)}


def send_alert_channel(channel: str, recipient: str, subject: str, body: str, is_demo_org: bool) -> dict[str, Any]:
    if is_demo_org:
        return {"status": "blocked_in_demo", "message": "External notifications are disabled in Sample Data demo mode."}

    if channel == "email":
        key = get_env("RESEND_API_KEY")
        sender = get_env("ALERT_FROM_EMAIL")
        if not key or not sender:
            return {"status": "not_configured", "message": "Add RESEND_API_KEY and ALERT_FROM_EMAIL to enable email alerts."}
        resp = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {key}"},
            json={"from": sender, "to": [recipient], "subject": subject, "text": body},
            timeout=8.0,
        )
        return {"status": "sent" if resp.status_code in (200, 201) else "error", "http_status": resp.status_code}

    if channel == "slack":
        url = get_env("SLACK_WEBHOOK_URL")
        if not url:
            return {"status": "not_configured", "message": "Add SLACK_WEBHOOK_URL to enable Slack alerts."}
        resp = httpx.post(url, json={"text": f"*{subject}*\n{body}"}, timeout=8.0)
        return {"status": "sent" if resp.status_code == 200 else "error", "http_status": resp.status_code}

    if channel == "whatsapp":
        sid = get_env("TWILIO_ACCOUNT_SID")
        tok = get_env("TWILIO_AUTH_TOKEN")
        frm = get_env("TWILIO_WHATSAPP_FROM")
        if not (sid and tok and frm):
            return {"status": "not_configured", "message": "Add TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, and TWILIO_WHATSAPP_FROM to enable WhatsApp alerts."}
        resp = httpx.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
            auth=(sid, tok),
            data={"From": frm, "To": recipient, "Body": f"{subject}: {body}"},
            timeout=8.0,
        )
        return {"status": "sent" if resp.status_code in (200, 201) else "error", "http_status": resp.status_code}

    return {"status": "error", "message": f"Unknown channel {channel}"}


def test_integration_connection(key: str, conn, org_id: str) -> dict[str, Any]:
    from ..engine.sheets_sync import test_service_account_sheet_connection

    if key == "database":
        db_url = get_env("DATABASE_URL")
        if not db_url:
            return {"key": key, "status": "not_configured", "message": "Add DATABASE_URL=postgresql://... to connect Neon/Supabase (currently using local SQLite)."}
        try:
            u = urllib.parse.urlparse(db_url)
            c = pg8000.connect(
                host=u.hostname,
                port=u.port or 5432,
                database=u.path.lstrip("/"),
                user=urllib.parse.unquote(u.username or ""),
                password=urllib.parse.unquote(u.password or ""),
                ssl_context=True if "sslmode=require" in db_url or "neon" in (u.hostname or "") or "supabase" in (u.hostname or "") else None,
                timeout=6,
            )
            c.close()
            return {"key": key, "status": "connected", "message": "PostgreSQL connection succeeded."}
        except Exception as exc:
            return {"key": key, "status": "error", "message": f"PostgreSQL connection failed: {exc}"}

    if key == "auth_secret":
        sec = get_env("AUTH_SECRET")
        if not sec:
            return {"key": key, "status": "not_configured", "message": "Add AUTH_SECRET (32+ chars) in .env."}
        return {"key": key, "status": "connected", "message": "AUTH_SECRET is configured."}

    if key == "google_sheets_sa":
        return {"key": key, **test_service_account_sheet_connection()}

    if key == "sheets_webhook":
        sec = get_env("SHEETS_WEBHOOK_SECRET")
        if not sec:
            return {"key": key, "status": "not_configured", "message": "Add SHEETS_WEBHOOK_SECRET in .env to verify Apps Script webhooks."}
        return {"key": key, "status": "connected", "message": "SHEETS_WEBHOOK_SECRET is configured."}

    if key == "gemini":
        return {"key": key, **test_gemini_connection()}

    if key == "weather_open_meteo":
        res = fetch_supplier_weather(18.5204, 73.8567, "Pune")
        return {"key": key, "status": "connected" if res["status"] == "ok" else "error", "message": res.get("note", "")}

    if key == "news_gdelt":
        res = fetch_supplier_news("supply chain port")
        return {"key": key, "status": "connected" if res["status"] == "ok" else "error", "message": f"{res['source']} returned {len(res.get('articles', []))} headline(s)."}

    if key == "maps":
        tok = get_env("MAPBOX_TOKEN")
        if not tok:
            return {"key": key, "status": "connected", "message": "OpenStreetMap tiles active (no key needed). Add MAPBOX_TOKEN for Mapbox."}
        return {"key": key, "status": "connected", "message": "MAPBOX_TOKEN configured."}

    if key == "geocoding":
        res = geocode_address("Pune, India")
        return {"key": key, "status": "connected" if res["status"] == "ok" else "error", "message": f"Geocoded via {res.get('source')}"}

    if key == "email_resend":
        if not (get_env("RESEND_API_KEY") and get_env("ALERT_FROM_EMAIL")):
            return {"key": key, "status": "not_configured", "message": "Add RESEND_API_KEY and ALERT_FROM_EMAIL in .env to enable."}
        return {"key": key, "status": "connected", "message": "Resend email credentials configured."}

    if key == "slack_webhook":
        if not get_env("SLACK_WEBHOOK_URL"):
            return {"key": key, "status": "not_configured", "message": "Add SLACK_WEBHOOK_URL in .env to enable."}
        return {"key": key, "status": "connected", "message": "Slack webhook configured."}

    if key == "whatsapp_twilio":
        if not (get_env("TWILIO_ACCOUNT_SID") and get_env("TWILIO_AUTH_TOKEN") and get_env("TWILIO_WHATSAPP_FROM")):
            return {"key": key, "status": "not_configured", "message": "Add TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, and TWILIO_WHATSAPP_FROM in .env to enable."}
        return {"key": key, "status": "connected", "message": "Twilio WhatsApp credentials configured."}

    if key == "carbon_climatiq":
        ckey = get_env("CLIMATIQ_API_KEY")
        if not ckey:
            return {"key": key, "status": "connected", "message": "Documented GLEC/DEFRA emission factors active (add CLIMATIQ_API_KEY for live Climatiq API)."}
        try:
            r = httpx.post(
                "https://api.climatiq.io/data/v1/estimate",
                headers={"Authorization": f"Bearer {ckey}"},
                json={"emission_factor": {"activity_id": "freight_vehicle-vehicle_type_hgv-fuel_source_diesel-vehicle_weight_na-percentage_load_na", "data_version": "^1"}, "parameters": {"weight": 1, "weight_unit": "t", "distance": 100, "distance_unit": "km"}},
                timeout=6.0,
            )
            return {"key": key, "status": "connected" if r.status_code == 200 else "error", "message": f"Climatiq HTTP {r.status_code}"}
        except Exception as exc:
            return {"key": key, "status": "error", "message": str(exc)}

    return {"key": key, "status": "error", "message": "Unknown integration key."}
