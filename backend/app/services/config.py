from __future__ import annotations

import os
from pathlib import Path

_parents = Path(__file__).resolve().parents
ROOT_DIR = _parents[3] if len(_parents) > 3 else _parents[-1]
ENV_FILE = ROOT_DIR / ".env"


def load_env_file() -> None:
    """Load key=value pairs from .env at repo root if present (without overriding existing env)."""
    if not ENV_FILE.exists():
        return
    for raw_line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and v and k not in os.environ:
            os.environ[k] = v


load_env_file()


def get_env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


INTEGRATION_CATALOG = [
    {
        "key": "database",
        "env_vars": ["DATABASE_URL"],
        "tier": "required",
        "label": "PostgreSQL Database (Neon / Supabase)",
        "hint": "Set DATABASE_URL=postgresql://... in .env (using local SQLite fallback when unset).",
    },
    {
        "key": "auth_secret",
        "env_vars": ["AUTH_SECRET"],
        "tier": "required",
        "label": "Session & Token Signing Secret",
        "hint": "Set AUTH_SECRET to a 32+ character random secret.",
    },
    {
        "key": "google_sheets_sa",
        "env_vars": ["GOOGLE_SERVICE_ACCOUNT_JSON", "GOOGLE_SHEET_ID"],
        "tier": "required",
        "label": "Google Sheets Live Sync (Service Account)",
        "hint": "Share your sheet as Viewer with the service account email and set GOOGLE_SERVICE_ACCOUNT_JSON + GOOGLE_SHEET_ID.",
    },
    {
        "key": "sheets_webhook",
        "env_vars": ["SHEETS_WEBHOOK_SECRET"],
        "tier": "required",
        "label": "Apps Script Instant-Update Webhook",
        "hint": "Set SHEETS_WEBHOOK_SECRET and configure your Apps Script onEdit trigger to POST /api/webhooks/sheets.",
    },
    {
        "key": "gemini",
        "env_vars": ["GEMINI_API_KEY"],
        "tier": "required",
        "label": "Gemini AI (Understanding, Briefs & Summaries)",
        "hint": "Add GEMINI_API_KEY from Google AI Studio to enable AI entity extraction, decision briefs, and summaries.",
    },
    {
        "key": "weather_open_meteo",
        "env_vars": [],
        "tier": "optional",
        "label": "Open-Meteo Supplier Weather",
        "hint": "No key required. Fetches storm & flood signals near supplier coordinates (cached 15m).",
    },
    {
        "key": "news_gdelt",
        "env_vars": ["NEWS_API_KEY"],
        "tier": "optional",
        "label": "Supplier Disruption News (GDELT / NewsAPI)",
        "hint": "GDELT works with no key; add NEWS_API_KEY for NewsAPI/GNews coverage.",
    },
    {
        "key": "maps",
        "env_vars": ["MAPBOX_TOKEN"],
        "tier": "optional",
        "label": "Interactive Maps (Leaflet + OSM / Mapbox)",
        "hint": "OpenStreetMap tiles work with no key; add MAPBOX_TOKEN for Mapbox vector/raster tiles.",
    },
    {
        "key": "geocoding",
        "env_vars": ["GOOGLE_MAPS_API_KEY"],
        "tier": "optional",
        "label": "Supplier Geocoding (Nominatim / Google Maps)",
        "hint": "Nominatim works with no key (rate-limited); add GOOGLE_MAPS_API_KEY for Google Geocoding.",
    },
    {
        "key": "email_resend",
        "env_vars": ["RESEND_API_KEY", "ALERT_FROM_EMAIL"],
        "tier": "optional",
        "label": "Email Alerts (Resend)",
        "hint": "Add RESEND_API_KEY and ALERT_FROM_EMAIL in settings/.env to enable email delivery.",
    },
    {
        "key": "slack_webhook",
        "env_vars": ["SLACK_WEBHOOK_URL"],
        "tier": "optional",
        "label": "Slack Dispatch Alerts",
        "hint": "Add SLACK_WEBHOOK_URL in settings/.env to enable Slack channel alerts.",
    },
    {
        "key": "whatsapp_twilio",
        "env_vars": ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_WHATSAPP_FROM"],
        "tier": "optional",
        "label": "WhatsApp Alerts (Twilio)",
        "hint": "Add TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, and TWILIO_WHATSAPP_FROM to enable WhatsApp alerts.",
    },
    {
        "key": "carbon_climatiq",
        "env_vars": ["CLIMATIQ_API_KEY"],
        "tier": "optional",
        "label": "Carbon Emissions (Climatiq / GLEC Factors)",
        "hint": "Uses documented GLEC/DEFRA per-km factors by default; add CLIMATIQ_API_KEY for live Climatiq lookups.",
    },
]
