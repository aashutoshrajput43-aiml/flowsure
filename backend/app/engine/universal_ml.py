from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from typing import Any, Literal, Optional

import numpy as np

try:
    from sklearn.ensemble import GradientBoostingRegressor as _SklearnGradientBoostingRegressor
    from sklearn.metrics import mean_absolute_error as _sklearn_mae
except Exception:  # pragma: no cover - Windows App Control / headless fallback
    _SklearnGradientBoostingRegressor = None
    _sklearn_mae = None


def mean_absolute_error(y_true: Any, y_pred: Any) -> float:
    if _sklearn_mae is not None:
        return float(_sklearn_mae(y_true, y_pred))
    yt = np.asarray(y_true, dtype=float)
    yp = np.asarray(y_pred, dtype=float)
    if yt.size == 0:
        return 0.0
    return float(np.mean(np.abs(yt - yp)))


class _CARTNode:
    __slots__ = ("feat", "thresh", "left", "right", "value")

    def __init__(
        self,
        *,
        feat: int = -1,
        thresh: float = 0.0,
        left: Optional["_CARTNode"] = None,
        right: Optional["_CARTNode"] = None,
        value: float = 0.0,
    ):
        self.feat = feat
        self.thresh = thresh
        self.left = left
        self.right = right
        self.value = value


class _NumpyGradientBoostingRegressor:
    """Fast pure-NumPy stagewise Gradient Boosted CART Regressor fallback when sklearn is absent."""

    def __init__(
        self,
        n_estimators: int = 45,
        learning_rate: float = 0.12,
        max_depth: int = 4,
        min_samples_leaf: int = 2,
        subsample: float = 0.85,
        random_state: int = 42,
    ):
        self.n_estimators = min(60, n_estimators)
        self.learning_rate = learning_rate
        self.max_depth = max_depth
        self.min_samples_leaf = min_samples_leaf
        self.subsample = subsample
        self.random_state = random_state
        self.base_pred: float = 0.0
        self.trees: list[_CARTNode] = []

    def _fit_tree(self, X: np.ndarray, y: np.ndarray, depth: int) -> _CARTNode:
        n = X.shape[0]
        if n == 0:
            return _CARTNode(value=0.0)
        total_y = float(np.sum(y))
        mean_val = total_y / n
        if depth >= self.max_depth or n < max(4, self.min_samples_leaf * 2) or float(np.var(y)) < 1e-9:
            return _CARTNode(value=mean_val)

        n_feats = X.shape[1]
        best_feat = -1
        best_thresh = 0.0
        best_gain_metric = (total_y * total_y) / n
        min_leaf = self.min_samples_leaf

        for f in range(n_feats):
            col = X[:, f]
            order = np.argsort(col, kind="mergesort")
            col_s = col[order]
            if col_s[-1] <= col_s[0]:
                continue
            y_s = y[order]
            prefix = np.cumsum(y_s)
            # Valid split indices: value changes between i and i+1, both sides >= min_leaf
            valid = np.where(col_s[min_leaf - 1 : n - min_leaf] != col_s[min_leaf : n - min_leaf + 1])[0]
            if valid.size == 0:
                continue
            split_idx = valid + (min_leaf - 1)
            n_left = split_idx + 1
            n_right = n - n_left
            sum_l = prefix[split_idx]
            sum_r = total_y - sum_l
            scores = (sum_l * sum_l) / n_left + (sum_r * sum_r) / n_right
            best_i = int(np.argmax(scores))
            sc = float(scores[best_i])
            if sc > best_gain_metric + 1e-9:
                best_gain_metric = sc
                best_feat = int(f)
                idx = int(split_idx[best_i])
                best_thresh = float((col_s[idx] + col_s[idx + 1]) * 0.5)

        if best_feat == -1:
            return _CARTNode(value=mean_val)

        mask = X[:, best_feat] <= best_thresh
        return _CARTNode(
            feat=best_feat,
            thresh=best_thresh,
            left=self._fit_tree(X[mask], y[mask], depth + 1),
            right=self._fit_tree(X[~mask], y[~mask], depth + 1),
        )

    def _pred_batch(self, node: _CARTNode, X: np.ndarray) -> np.ndarray:
        if node.feat == -1:
            return np.full(X.shape[0], node.value, dtype=float)
        out = np.empty(X.shape[0], dtype=float)
        mask = X[:, node.feat] <= node.thresh
        if np.any(mask):
            out[mask] = self._pred_batch(node.left, X[mask])  # type: ignore[arg-type]
        if np.any(~mask):
            out[~mask] = self._pred_batch(node.right, X[~mask])  # type: ignore[arg-type]
        return out

    def fit(self, X: np.ndarray, y: np.ndarray) -> "_NumpyGradientBoostingRegressor":
        rng = np.random.default_rng(self.random_state)
        n = X.shape[0]
        if n == 0:
            self.base_pred = 0.0
            self.trees = []
            return self
        self.base_pred = float(np.mean(y))
        preds = np.full(n, self.base_pred, dtype=float)
        sample_size = max(1, min(n, int(round(n * self.subsample)), 1200))
        self.trees = []
        for _ in range(self.n_estimators):
            residuals = y - preds
            if sample_size < n:
                idx = rng.choice(n, size=sample_size, replace=False)
                tree = self._fit_tree(X[idx], residuals[idx], 0)
            else:
                tree = self._fit_tree(X, residuals, 0)
            self.trees.append(tree)
            preds += self.learning_rate * self._pred_batch(tree, X)
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        if not self.trees:
            return np.full(X.shape[0], self.base_pred, dtype=float)
        out = np.full(X.shape[0], self.base_pred, dtype=float)
        for tree in self.trees:
            out += self.learning_rate * self._pred_batch(tree, X)
        return out


def GradientBoostingRegressor(*, n_estimators: int = 45, learning_rate: float = 0.12, max_depth: int = 4, random_state: int = 42):
    if _SklearnGradientBoostingRegressor is not None:
        return _SklearnGradientBoostingRegressor(
            n_estimators=n_estimators,
            learning_rate=learning_rate,
            max_depth=max_depth,
            random_state=random_state,
        )
    return _NumpyGradientBoostingRegressor(
        n_estimators=n_estimators,
        learning_rate=learning_rate,
        max_depth=max_depth,
        random_state=random_state,
    )

from .file_analyzer import parse_any_tabular

DatasetKind = Literal["sales", "inventory", "suppliers"]

# Exact column synonyms requested (case-insensitive) + combined supply-chain exports
FIELD_SYNONYMS: dict[DatasetKind, dict[str, tuple[str, ...]]] = {
    "sales": {
        "date": ("date", "day", "order_date", "timestamp", "demand_date", "sale_date"),
        "product": ("product_name", "product", "item", "sku", "item_name", "product_id"),
        "quantity": ("demand_units", "units_sold", "sales", "quantity", "demand", "qty", "sold_qty", "daily_demand"),
        "location": ("warehouse_name", "warehouse", "location", "store", "region", "warehouse_code", "warehouse_id", "branch"),
    },
    "inventory": {
        "product": ("product_name", "product", "item", "sku", "item_name", "product_id"),
        "stock": ("current_stock_units", "stock", "inventory", "on_hand", "quantity_available", "on_hand_qty", "current_stock", "qty"),
        "location": ("warehouse_name", "warehouse", "location", "store", "region", "warehouse_code", "warehouse_id", "branch"),
        "safety_stock": ("safety_stock", "safety_stock_qty", "min_stock", "buffer"),
        "lat": ("warehouse_lat", "wh_lat", "lat", "latitude"),
        "lng": ("warehouse_lng", "wh_lng", "lng", "lon", "long", "longitude"),
    },
    "suppliers": {
        "supplier": ("supplier_name", "supplier", "vendor", "supplier_code", "primary_supplier_id", "name"),
        "lead_time": ("lead_time", "lead_time_days", "delivery_days", "primary_lead_time_days", "supplier_lead_weeks"),
        "cost": ("cost", "price", "unit_cost", "rate", "primary_unit_cost", "quote_rupees_per_unit"),
        "product": ("product_name", "product", "item", "sku", "product_id"),
        "reliability": ("reliability", "rating", "score", "otd_score", "otd"),
        "status": ("status", "active", "supplier_status"),
        "city": ("supplier_city", "origin_city", "city", "town"),
        "country": ("supplier_country", "country", "nation"),
        "lat": ("supplier_lat", "lat", "latitude"),
        "lng": ("supplier_lng", "supplier_lon", "lng", "lon", "longitude"),
    },
}

REQUIRED_FIELDS: dict[DatasetKind, list[str]] = {
    "sales": ["date", "product", "quantity"],
    "inventory": ["product", "stock"],
    "suppliers": ["supplier", "lead_time", "cost"],
}

DATA_DIR_ML = Path(__file__).resolve().parent.parent / "data"
PRETRAINED_ARTIFACT_PATH = DATA_DIR_ML / "pretrained_model_artifact.json"
REFERENCE_DATASET_PATH = DATA_DIR_ML / "trained_supply_reference.csv"

# Cache trained models by (org_id, file_hash, mapping_json)
_DEMAND_MODEL_CACHE: dict[str, dict[str, Any]] = {}
_TRAIN_LOCK = threading.Lock()
_PRETRAINED_PRIOR: Optional[dict[str, Any]] = None


def _get_pretrained_prior() -> dict[str, Any]:
    global _PRETRAINED_PRIOR
    if _PRETRAINED_PRIOR is not None:
        return _PRETRAINED_PRIOR
    if PRETRAINED_ARTIFACT_PATH.exists():
        try:
            _PRETRAINED_PRIOR = json.loads(PRETRAINED_ARTIFACT_PATH.read_text(encoding="utf-8"))
            return _PRETRAINED_PRIOR
        except Exception:
            pass
    _PRETRAINED_PRIOR = {
        "spike_ratio_threshold": 1.8,
        "spike_blend_weight": 0.45,
        "short_history_dow_weights": [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
        "reference_mae": None,
    }
    return _PRETRAINED_PRIOR


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_")


def detect_columns_for_kind(kind: DatasetKind, headers: list[str]) -> dict[str, Any]:
    """Auto-detect columns case-insensitively and report any missing required fields for manual dropdown mapping."""
    syn_map = FIELD_SYNONYMS[kind]
    norm_headers = [(h, _norm_header(h)) for h in headers if h.strip()]
    mapping: dict[str, str] = {}
    used: set[str] = set()

    # Exact pass (honor candidate priority order so e.g. product_name beats product_id)
    for canonical, candidates in syn_map.items():
        for cand in candidates:
            if canonical in mapping:
                break
            for orig, nh in norm_headers:
                if orig in used:
                    continue
                if nh == cand:
                    mapping[canonical] = orig
                    used.add(orig)
                    break

    # Substring fallback pass
    for canonical, candidates in syn_map.items():
        if canonical in mapping:
            continue
        for orig, nh in norm_headers:
            if orig in used:
                continue
            if any(c in nh for c in candidates):
                mapping[canonical] = orig
                used.add(orig)
                break

    missing_required = [f for f in REQUIRED_FIELDS[kind] if f not in mapping]
    return {
        "mapping": mapping,
        "missing_required": missing_required,
        "required_fields": REQUIRED_FIELDS[kind],
        "optional_fields": [k for k in syn_map.keys() if k not in REQUIRED_FIELDS[kind]],
        "headers": headers,
    }


def _parse_date_flexible(raw_val: Any) -> Optional[date]:
    if raw_val is None:
        return None
    if isinstance(raw_val, datetime):
        return raw_val.date()
    if isinstance(raw_val, date):
        return raw_val
    s = str(raw_val).strip()
    if not s:
        return None
    # Strip ISO time if timestamp
    s_date = s.split("T")[0].split(" ")[0]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d", "%d-%m-%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(s_date, fmt).date()
        except ValueError:
            continue
    try:
        return date.fromisoformat(s_date[:10])
    except Exception:
        return None


def _to_float_clean(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = re.sub(r"[₹$,%\s]", "", str(val).strip())
    if not s or s.lower() in ("none", "null", "na", "n/a", "nan", "-"):
        return None
    try:
        num = float(s)
        if math.isnan(num) or math.isinf(num):
            return None
        return num
    except Exception:
        return None


def _normalize_reliability(val: Any) -> float:
    num = _to_float_clean(val)
    if num is None:
        return 0.85
    if num < 0:
        return 0.0
    if num <= 1.0:
        return round(num, 4)
    if num <= 5.0:
        return round(num / 5.0, 4)
    if num <= 100.0:
        return round(num / 100.0, 4)
    return 1.0


def _normalize_status(val: Any) -> str:
    if val is None:
        return "active"
    if isinstance(val, bool):
        return "active" if val else "inactive"
    s = str(val).strip().lower()
    if not s or s in ("1", "true", "yes", "active", "ok", "enabled", "live"):
        return "active"
    if any(w in s for w in ("down", "stop", "inactive", "suspended", "disabled", "0", "false", "no", "closed")):
        return "inactive"
    return "active"


def save_custom_dataset(
    conn,
    *,
    org_id: str,
    kind: DatasetKind,
    filename: str,
    raw_bytes: bytes,
    mapping_override: Optional[dict[str, str]] = None,
    replace_all: bool = False,
) -> dict[str, Any]:
    headers, rows = parse_any_tabular(filename, raw_bytes)
    if not headers or not rows:
        raise ValueError(f"{kind.title()} CSV/XLSX is empty or missing data rows.")

    if replace_all:
        clear_custom_datasets(conn, org_id)

    detected = detect_columns_for_kind(kind, headers)
    mapping = dict(detected["mapping"])
    if mapping_override:
        for k, v in mapping_override.items():
            if v and v in headers:
                mapping[k] = v

    missing_required = [f for f in REQUIRED_FIELDS[kind] if f not in mapping]
    file_hash = hashlib.sha256(raw_bytes).hexdigest()[:16]
    now = _now()

    conn.execute(
        """
        INSERT INTO custom_dataset_uploads (org_id, kind, filename, file_hash, headers_json, mapping_json, rows_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(org_id, kind) DO UPDATE SET
            filename = excluded.filename,
            file_hash = excluded.file_hash,
            headers_json = excluded.headers_json,
            mapping_json = excluded.mapping_json,
            rows_json = excluded.rows_json,
            updated_at = excluded.updated_at
        """,
        (org_id, kind, filename, file_hash, json.dumps(headers), json.dumps(mapping), json.dumps(rows), now),
    )

    return {
        "kind": kind,
        "filename": filename,
        "file_hash": file_hash,
        "row_count": len(rows),
        "headers": headers,
        "mapping": mapping,
        "missing_required": missing_required,
        "required_fields": REQUIRED_FIELDS[kind],
        "optional_fields": [k for k in FIELD_SYNONYMS[kind].keys() if k not in REQUIRED_FIELDS[kind]],
    }


def update_custom_dataset_mapping(
    conn,
    *,
    org_id: str,
    kind: DatasetKind,
    mapping: dict[str, str],
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM custom_dataset_uploads WHERE org_id = ? AND kind = ?",
        (org_id, kind),
    ).fetchone()
    if not row:
        raise ValueError(f"No uploaded {kind} dataset found to map.")
    headers = json.loads(row["headers_json"])
    clean_map = {k: v for k, v in mapping.items() if v and v in headers}
    missing = [f for f in REQUIRED_FIELDS[kind] if f not in clean_map]
    now = _now()
    conn.execute(
        "UPDATE custom_dataset_uploads SET mapping_json = ?, updated_at = ? WHERE org_id = ? AND kind = ?",
        (json.dumps(clean_map), now, org_id, kind),
    )
    return {
        "kind": kind,
        "filename": row["filename"],
        "file_hash": row["file_hash"],
        "headers": headers,
        "mapping": clean_map,
        "missing_required": missing,
        "required_fields": REQUIRED_FIELDS[kind],
        "optional_fields": [k for k in FIELD_SYNONYMS[kind].keys() if k not in REQUIRED_FIELDS[kind]],
    }


def clear_custom_datasets(conn, org_id: str) -> None:
    conn.execute("DELETE FROM custom_dataset_uploads WHERE org_id = ?", (org_id,))
    conn.execute("DELETE FROM custom_dataset_decisions WHERE org_id = ?", (org_id,))
    for k in list(_DEMAND_MODEL_CACHE.keys()):
        if k.startswith(f"{org_id}:"):
            _DEMAND_MODEL_CACHE.pop(k, None)


def _parse_pipe_list(val: Any) -> list[str]:
    if val is None:
        return []
    s = str(val).strip()
    if not s:
        return []
    return [part.strip() for part in s.split("|")]


def _extract_combined_extras(raw_rows: list[dict[str, Any]], headers: list[str], sales_map: dict[str, str]) -> dict[str, Any]:
    """
    When a single combined CSV (like `data.csv`) is uploaded into Sales CSV without separate
    inventory/suppliers CSVs, automatically derive deduplicated inventory, open POs,
    primary suppliers (converting weeks -> days), and pipe-separated transfer/alternate quote routes.
    """
    norm_lookup = {_norm_header(h): h for h in headers}
    prod_col = sales_map.get("product") or norm_lookup.get("product_name") or norm_lookup.get("product_id")
    loc_col = sales_map.get("location") or norm_lookup.get("warehouse_name") or norm_lookup.get("warehouse_id")
    wh_id_col = norm_lookup.get("warehouse_id")
    stock_col = detect_columns_for_kind("inventory", headers)["mapping"].get("stock")
    sup_col = norm_lookup.get("supplier_name") or norm_lookup.get("primary_supplier_id")
    sup_id_col = norm_lookup.get("primary_supplier_id")
    lt_days_col = norm_lookup.get("lead_time_days") or norm_lookup.get("lead_time") or norm_lookup.get("delivery_days")
    lt_weeks_col = norm_lookup.get("supplier_lead_weeks")
    sup_city_col = norm_lookup.get("supplier_city") or norm_lookup.get("origin_city") or norm_lookup.get("city")
    sup_country_col = norm_lookup.get("supplier_country") or norm_lookup.get("country")
    sup_lat_col = norm_lookup.get("supplier_lat") or norm_lookup.get("lat") or norm_lookup.get("latitude")
    sup_lng_col = norm_lookup.get("supplier_lng") or norm_lookup.get("supplier_lon") or norm_lookup.get("lng") or norm_lookup.get("lon") or norm_lookup.get("longitude")
    wh_lat_col = norm_lookup.get("warehouse_lat") or norm_lookup.get("wh_lat")
    wh_lng_col = norm_lookup.get("warehouse_lng") or norm_lookup.get("wh_lng")
    unit_cost_col = norm_lookup.get("primary_unit_cost") or norm_lookup.get("unit_cost") or norm_lookup.get("cost")
    sup_status_col = norm_lookup.get("primary_supplier_status") or norm_lookup.get("supplier_status") or norm_lookup.get("status")

    order_id_col = norm_lookup.get("order_ids") or norm_lookup.get("order_id")
    order_qty_col = norm_lookup.get("total_ordered_units") or norm_lookup.get("order_qty")
    order_eta_col = norm_lookup.get("order_eta_dates") or norm_lookup.get("order_eta")
    order_status_col = norm_lookup.get("order_statuses") or norm_lookup.get("order_status")
    q_routes_col = norm_lookup.get("quote_routes")
    q_sources_col = norm_lookup.get("quote_sources")
    q_caps_col = norm_lookup.get("quote_capacities")
    q_days_col = norm_lookup.get("quote_transit_days")
    q_cost_col = norm_lookup.get("quote_rupees_per_unit") or norm_lookup.get("quote_cost_per_unit")

    latest_inv: dict[tuple[str, str], dict[str, Any]] = {}
    wh_id_to_name: dict[str, str] = {}
    sup_id_to_name: dict[str, str] = {}
    sup_map: dict[tuple[str, str], dict[str, Any]] = {}
    quotes_by_key: dict[str, list[dict[str, Any]]] = {}
    orders_by_key: dict[str, dict[str, Any]] = {}

    for r in raw_rows:
        prod = str(r.get(prod_col) or "").strip() if prod_col else ""
        loc = str(r.get(loc_col) or "MAIN").strip() if loc_col else "MAIN"
        if not loc:
            loc = "MAIN"
        if wh_id_col and r.get(wh_id_col):
            wh_id_to_name[str(r[wh_id_col]).strip()] = loc
        if sup_col and r.get(sup_col):
            s_name = str(r[sup_col]).strip()
            if sup_id_col and r.get(sup_id_col):
                sup_id_to_name[str(r[sup_id_col]).strip()] = s_name

        if prod and stock_col:
            stk = _to_float_clean(r.get(stock_col))
            if stk is not None and stk >= 0:
                latest_inv[(prod, loc)] = {
                    "product": prod,
                    "location": loc,
                    "stock": float(stk),
                    "safety_stock": 0.0,
                    "lat": _to_float_clean(r.get(wh_lat_col)) if wh_lat_col else None,
                    "lng": _to_float_clean(r.get(wh_lng_col)) if wh_lng_col else None,
                }

        if prod and sup_col and r.get(sup_col):
            s_name = str(r[sup_col]).strip()
            s_code = str(r.get(sup_id_col) or s_name).strip() if sup_id_col else s_name
            lt = None
            if lt_days_col:
                lt = _to_float_clean(r.get(lt_days_col))
            if lt is None and lt_weeks_col:
                wks = _to_float_clean(r.get(lt_weeks_col))
                if wks is not None:
                    lt = wks * 7.0
            uc_val = _to_float_clean(r.get(unit_cost_col)) if unit_cost_col else None
            st_val = _normalize_status(r.get(sup_status_col)) if sup_status_col and r.get(sup_status_col) else "active"
            prev_entry = sup_map.get((s_name, prod))
            served_whs = set(prev_entry.get("served_warehouses", [])) if prev_entry else set()
            if loc:
                served_whs.add(loc)
            sup_map[(s_name, prod)] = {
                "supplier": s_name,
                "supplier_code": s_code,
                "product": prod,
                "lead_time": float(lt if lt and lt > 0 else 7.0),
                "cost": float(uc_val if uc_val and uc_val > 0 else 25.0),
                "reliability": 0.88,
                "status": st_val,
                "city": str(r.get(sup_city_col) or "").strip() if sup_city_col else "",
                "country": str(r.get(sup_country_col) or "").strip() if sup_country_col else "",
                "lat": _to_float_clean(r.get(sup_lat_col)) if sup_lat_col else None,
                "lng": _to_float_clean(r.get(sup_lng_col)) if sup_lng_col else None,
                "served_warehouses": sorted(served_whs),
            }

        key = f"{prod}::{loc}"
        if prod and order_id_col and r.get(order_id_col):
            o_qty = _to_float_clean(r.get(order_qty_col)) if order_qty_col else None
            orders_by_key[key] = {
                "order_id": str(r.get(order_id_col)).strip(),
                "ordered_qty": float(o_qty or 0.0),
                "eta_date": str(r.get(order_eta_col) or "").strip() if order_eta_col else "",
                "status": str(r.get(order_status_col) or "planned").strip() if order_status_col else "planned",
            }

        if prod and q_routes_col and r.get(q_routes_col):
            routes = _parse_pipe_list(r.get(q_routes_col))
            sources = _parse_pipe_list(r.get(q_sources_col)) if q_sources_col else []
            caps = _parse_pipe_list(r.get(q_caps_col)) if q_caps_col else []
            qdays = _parse_pipe_list(r.get(q_days_col)) if q_days_col else []
            qcosts = _parse_pipe_list(r.get(q_cost_col)) if q_cost_col else []
            parsed_q: list[dict[str, Any]] = []
            for idx_q, rt in enumerate(routes):
                src = sources[idx_q] if idx_q < len(sources) else "Alt"
                cap = _to_float_clean(caps[idx_q]) if idx_q < len(caps) else 0.0
                td = _to_float_clean(qdays[idx_q]) if idx_q < len(qdays) else 3.0
                uc = _to_float_clean(qcosts[idx_q]) if idx_q < len(qcosts) else 20.0
                resolved_src = wh_id_to_name.get(src, sup_id_to_name.get(src, src))
                parsed_q.append({
                    "route": rt.lower(),
                    "source_code": src,
                    "source_label": resolved_src,
                    "capacity": float(cap or 0.0),
                    "transit_days": float(td if td is not None else 3.0),
                    "unit_cost": float(uc if uc is not None else 20.0),
                })
                if "alt" in rt.lower():
                    alt_label = f"{resolved_src} ({src})" if resolved_src != src else src
                    sup_map[(src, prod)] = {
                        "supplier": resolved_src if resolved_src != src else alt_label,
                        "supplier_code": src,
                        "product": prod,
                        "lead_time": float(td if td and td > 0 else 2.0),
                        "cost": float(uc if uc and uc > 0 else 22.0),
                        "reliability": 0.93,
                        "status": "active",
                        "served_warehouses": [loc] if loc else [],
                    }
            quotes_by_key[key] = parsed_q

    # Resolve source_label & alt supplier metadata after full pass
    sup_meta_by_code: dict[str, dict[str, Any]] = {}
    for s_entry in sup_map.values():
        sc = str(s_entry.get("supplier_code") or "")
        if sc and (s_entry.get("city") or s_entry.get("lat") is not None or s_entry.get("supplier") != sc):
            sup_meta_by_code.setdefault(sc, s_entry)

    for s_entry in sup_map.values():
        sc = str(s_entry.get("supplier_code") or "")
        if sc in sup_id_to_name and s_entry.get("supplier") == sc:
            s_entry["supplier"] = sup_id_to_name[sc]
        if sc in sup_meta_by_code and not s_entry.get("city") and s_entry.get("lat") is None:
            rich = sup_meta_by_code[sc]
            s_entry["city"] = rich.get("city", "")
            s_entry["country"] = rich.get("country", "")
            s_entry["lat"] = rich.get("lat")
            s_entry["lng"] = rich.get("lng")

    for qlist in quotes_by_key.values():
        for q in qlist:
            sc = q["source_code"]
            q["source_label"] = wh_id_to_name.get(sc, sup_id_to_name.get(sc, sc))

    return {
        "inventory": list(latest_inv.values()),
        "suppliers": list(sup_map.values()),
        "quotes_by_key": quotes_by_key,
        "orders_by_key": orders_by_key,
    }


def _load_effective_datasets(conn, org_id: str) -> dict[str, Any]:
    """
    Load uploaded datasets if present; otherwise seamlessly fall back to the workspace's
    existing sample/default data (sales/historical_demand, inventory, suppliers).
    Also supports combined wide CSVs (with embedded stock/suppliers/quotes) uploaded once!
    """
    uploads = {
        r["kind"]: dict(r)
        for r in conn.execute("SELECT * FROM custom_dataset_uploads WHERE org_id = ?", (org_id,)).fetchall()
    }

    # 1. Sales / Demand History
    sales_rows: list[dict[str, Any]] = []
    sales_meta: dict[str, Any] = {"source": "default", "filename": "Default Sample History", "file_hash": "default"}
    combined_extras: dict[str, Any] = {"inventory": [], "suppliers": [], "quotes_by_key": {}, "orders_by_key": {}}
    if "sales" in uploads:
        up = uploads["sales"]
        m = json.loads(up["mapping_json"])
        raw_rows = json.loads(up["rows_json"])
        hdrs = json.loads(up["headers_json"])
        sales_meta = {
            "source": "uploaded",
            "filename": up["filename"],
            "file_hash": up["file_hash"],
            "row_count": len(raw_rows),
            "columns": hdrs,
            "mapping": m,
            "headers": hdrs,
            "missing_required": [f for f in REQUIRED_FIELDS["sales"] if f not in m],
        }
        if not sales_meta["missing_required"]:
            for r in raw_rows:
                dt = _parse_date_flexible(r.get(m["date"]))
                prod = str(r.get(m["product"]) or "").strip()
                qty = _to_float_clean(r.get(m["quantity"]))
                loc = str(r.get(m["location"]) or "MAIN").strip() if m.get("location") else "MAIN"
                if not loc:
                    loc = "MAIN"
                if dt and prod and qty is not None and qty >= 0:
                    sales_rows.append({"date": dt, "product": prod, "location": loc, "quantity": float(qty)})
            combined_extras = _extract_combined_extras(raw_rows, hdrs, m)
    else:
        if "inventory" in uploads:
            # Synthesize demand from uploaded inventory file (e.g. daily_demand column) rather than leaking sample Apex Pumps demand
            up_inv = uploads["inventory"]
            m_inv = json.loads(up_inv["mapping_json"])
            raw_inv = json.loads(up_inv["rows_json"])
            hdrs_inv = json.loads(up_inv["headers_json"])
            norm_inv = {_norm_header(h): h for h in hdrs_inv}
            dem_col = (
                norm_inv.get("daily_demand")
                or norm_inv.get("demand_units")
                or norm_inv.get("daily_usage")
                or norm_inv.get("daily_sales")
                or norm_inv.get("demand")
                or norm_inv.get("usage_per_day")
            )
            st_d = date.today() - timedelta(days=20)
            for r in raw_inv:
                prod = str(r.get(m_inv.get("product", "")) or "").strip()
                loc = str(r.get(m_inv.get("location", "")) or "MAIN").strip() if m_inv.get("location") else "MAIN"
                if not loc:
                    loc = "MAIN"
                stk = _to_float_clean(r.get(m_inv.get("stock", ""))) or 0.0
                dem_v = _to_float_clean(r.get(dem_col)) if dem_col else None
                if dem_v is None:
                    dem_v = max(1.0, round(stk / 10.0, 2))
                if prod:
                    for offset in range(21):
                        sales_rows.append({
                            "date": st_d + timedelta(days=offset),
                            "product": prod,
                            "location": loc,
                            "quantity": float(dem_v),
                        })
            combined_extras = _extract_combined_extras(
                raw_inv,
                hdrs_inv,
                {"product": m_inv.get("product", ""), "location": m_inv.get("location", "")},
            )
            sales_meta = {
                "source": "uploaded",
                "filename": f"{up_inv['filename']} (demand)",
                "file_hash": f"inv-{up_inv['file_hash']}",
                "row_count": len(sales_rows),
                "columns": [],
                "mapping": {},
                "missing_required": [],
            }
        elif not uploads:
            hist = conn.execute(
                "SELECT demand_date, sku, warehouse_code, qty FROM historical_demand WHERE org_id = ? ORDER BY demand_date",
                (org_id,),
            ).fetchall()
            for h in hist:
                dt = _parse_date_flexible(h["demand_date"])
                if dt:
                    sales_rows.append({
                        "date": dt,
                        "product": str(h["sku"]),
                        "location": str(h["warehouse_code"]),
                        "quantity": float(h["qty"]),
                    })
            if not sales_rows:
                dbs = conn.execute("SELECT warehouse_code, sku, daily_demand, start_date FROM demand_baselines WHERE org_id = ?", (org_id,)).fetchall()
                for db_r in dbs:
                    st = _parse_date_flexible(db_r["start_date"]) or date.today()
                    for offset in range(21):
                        sales_rows.append({
                            "date": st + timedelta(days=offset),
                            "product": str(db_r["sku"]),
                            "location": str(db_r["warehouse_code"]),
                            "quantity": float(db_r["daily_demand"]),
                        })
            sales_meta["file_hash"] = f"default-{len(sales_rows)}"
            sales_meta["row_count"] = len(sales_rows)

    # 2. Inventory (explicit upload -> auto-extracted from combined sales CSV -> DB default)
    inv_rows: list[dict[str, Any]] = []
    inv_meta: dict[str, Any] = {"source": "default", "filename": "Default Sample Inventory"}
    if "inventory" in uploads:
        up = uploads["inventory"]
        m = json.loads(up["mapping_json"])
        raw_rows = json.loads(up["rows_json"])
        hdrs_inv = json.loads(up["headers_json"])
        inv_meta = {
            "source": "uploaded",
            "filename": up["filename"],
            "file_hash": up["file_hash"],
            "row_count": len(raw_rows),
            "columns": hdrs_inv,
            "mapping": m,
            "headers": hdrs_inv,
            "missing_required": [f for f in REQUIRED_FIELDS["inventory"] if f not in m],
        }
        if not inv_meta["missing_required"]:
            for r in raw_rows:
                prod = str(r.get(m["product"]) or "").strip()
                stk = _to_float_clean(r.get(m["stock"]))
                loc = str(r.get(m["location"]) or "MAIN").strip() if m.get("location") else "MAIN"
                if not loc:
                    loc = "MAIN"
                ss = _to_float_clean(r.get(m["safety_stock"])) if m.get("safety_stock") else 0.0
                if prod and stk is not None and stk >= 0:
                    inv_rows.append({
                        "product": prod,
                        "location": loc,
                        "stock": float(stk),
                        "safety_stock": max(0.0, float(ss or 0.0)),
                        "lat": _to_float_clean(r.get(m["lat"])) if m.get("lat") else None,
                        "lng": _to_float_clean(r.get(m["lng"])) if m.get("lng") else None,
                    })
    elif combined_extras["inventory"]:
        inv_rows = combined_extras["inventory"]
        inv_meta = {
            "source": "uploaded",
            "filename": f"{sales_meta['filename']} (stock)",
            "file_hash": sales_meta.get("file_hash", ""),
            "row_count": len(inv_rows),
            "columns": [],
            "mapping": {},
            "missing_required": [],
            "required_fields": REQUIRED_FIELDS["inventory"],
            "optional_fields": [],
        }
    elif uploads:
        # Synthesize 0-stock inventory rows for uploaded sales/suppliers without leaking Apex Pumps inventory
        seen_pairs: set[tuple[str, str]] = set()
        for sr in sales_rows:
            pair = (sr["product"], sr["location"])
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                inv_rows.append({"product": sr["product"], "location": sr["location"], "stock": 0.0, "safety_stock": 0.0})
        inv_meta = {
            "source": "uploaded",
            "filename": f"{sales_meta['filename']} (inferred stock)",
            "file_hash": sales_meta.get("file_hash", ""),
            "row_count": len(inv_rows),
            "columns": [],
            "mapping": {},
            "missing_required": [],
        }
    else:
        rows = conn.execute(
            "SELECT warehouse_code, sku, on_hand_qty, reserved_qty, safety_stock_qty FROM inventory WHERE org_id = ?",
            (org_id,),
        ).fetchall()
        for r in rows:
            inv_rows.append({
                "product": str(r["sku"]),
                "location": str(r["warehouse_code"]),
                "stock": max(0.0, float(r["on_hand_qty"]) - float(r["reserved_qty"] or 0.0)),
                "safety_stock": float(r["safety_stock_qty"]),
            })
        inv_meta["row_count"] = len(inv_rows)

    # 3. Suppliers (explicit upload -> auto-extracted from combined sales CSV -> DB default)
    sup_rows: list[dict[str, Any]] = []
    sup_meta: dict[str, Any] = {"source": "default", "filename": "Default Sample Suppliers"}
    if "suppliers" in uploads:
        up = uploads["suppliers"]
        m = json.loads(up["mapping_json"])
        raw_rows = json.loads(up["rows_json"])
        hdrs_sup = json.loads(up["headers_json"])
        sup_meta = {
            "source": "uploaded",
            "filename": up["filename"],
            "file_hash": up["file_hash"],
            "row_count": len(raw_rows),
            "columns": hdrs_sup,
            "mapping": m,
            "headers": hdrs_sup,
            "missing_required": [f for f in REQUIRED_FIELDS["suppliers"] if f not in m],
        }
        if not sup_meta["missing_required"]:
            lt_is_weeks = "week" in str(m.get("lead_time", "")).lower()
            for r in raw_rows:
                sup = str(r.get(m["supplier"]) or "").strip()
                lt = _to_float_clean(r.get(m["lead_time"]))
                if lt is not None and lt_is_weeks:
                    lt = lt * 7.0
                cost = _to_float_clean(r.get(m["cost"]))
                prod = str(r.get(m["product"]) or "").strip() if m.get("product") else ""
                rel = _normalize_reliability(r.get(m["reliability"])) if m.get("reliability") else 0.85
                st = _normalize_status(r.get(m["status"])) if m.get("status") else "active"
                if sup and lt is not None and lt > 0 and cost is not None and cost >= 0:
                    sup_rows.append({
                        "supplier": sup,
                        "product": prod,
                        "lead_time": float(lt),
                        "cost": float(cost),
                        "reliability": rel,
                        "status": st,
                        "city": str(r.get(m["city"]) or "").strip() if m.get("city") else "",
                        "country": str(r.get(m["country"]) or "").strip() if m.get("country") else "",
                        "lat": _to_float_clean(r.get(m["lat"])) if m.get("lat") else None,
                        "lng": _to_float_clean(r.get(m["lng"])) if m.get("lng") else None,
                    })
    elif combined_extras["suppliers"]:
        sup_rows = combined_extras["suppliers"]
        sup_meta = {
            "source": "uploaded",
            "filename": f"{sales_meta['filename']} (suppliers & quotes)",
            "file_hash": sales_meta.get("file_hash", ""),
            "row_count": len(sup_rows),
            "columns": [],
            "mapping": {},
            "missing_required": [],
            "required_fields": REQUIRED_FIELDS["suppliers"],
            "optional_fields": [],
        }
    elif uploads:
        sup_rows = [
            {
                "supplier": "Primary Uploaded Supplier",
                "supplier_code": "SUP-PRIMARY",
                "product": "",
                "lead_time": 5.0,
                "cost": 100.0,
                "reliability": 0.90,
                "status": "active",
            }
        ]
        sup_meta = {
            "source": "uploaded",
            "filename": f"{sales_meta['filename']} (default supplier)",
            "file_hash": sales_meta.get("file_hash", ""),
            "row_count": len(sup_rows),
            "columns": [],
            "mapping": {},
            "missing_required": [],
        }
    else:
        rows = conn.execute(
            """
            SELECT s.code, s.name, s.status, s.otd_score, s.lead_time_days,
                   si.sku, si.unit_cost, si.lead_time_days AS item_lt
            FROM suppliers s
            LEFT JOIN supplier_items si ON si.org_id = s.org_id AND si.supplier_code = s.code
            WHERE s.org_id = ?
            """,
            (org_id,),
        ).fetchall()
        for r in rows:
            sup_rows.append({
                "supplier": f"{r['name']} ({r['code']})",
                "supplier_code": str(r["code"]),
                "product": str(r["sku"] or ""),
                "lead_time": float(r["item_lt"] or r["lead_time_days"] or 4),
                "cost": float(r["unit_cost"] or 100.0),
                "reliability": float(r["otd_score"] or 0.85),
                "status": "active" if r["status"] in ("active", "qualified_inactive") else "inactive",
            })
        sup_meta["row_count"] = len(sup_rows)

    return {
        "sales": sales_rows,
        "sales_meta": sales_meta,
        "inventory": inv_rows,
        "inventory_meta": inv_meta,
        "suppliers": sup_rows,
        "suppliers_meta": sup_meta,
        "quotes_by_key": combined_extras["quotes_by_key"],
        "orders_by_key": combined_extras["orders_by_key"],
    }


def train_demand_model(conn, org_id: str) -> dict[str, Any]:
    """
    Clean daily sales, fill missing days with 0, engineer lag/rolling/calendar/encoded features,
    train GradientBoostingRegressor (cached by file_hash) on an 80/20 time-based split,
    or fall back to moving-average if < 14 days of history.
    """
    ds = _load_effective_datasets(conn, org_id)
    sales = ds["sales"]
    s_meta = ds["sales_meta"]

    if not sales:
        return {
            "status": "no_sales_data",
            "model_type": "none",
            "warning": s_meta.get("missing_required")
            and f"Please map required sales columns: {', '.join(s_meta['missing_required'])}."
            or "No sales history available yet.",
            "mae": None,
            "history_days": 0,
            "actual_vs_predicted": [],
            "predicted_daily_by_key": {},
            "datasets": {
                "sales": s_meta,
                "inventory": ds["inventory_meta"],
                "suppliers": ds["suppliers_meta"],
            },
        }

    cache_key = f"{org_id}:{s_meta.get('file_hash', 'default')}:{json.dumps(s_meta.get('mapping', {}), sort_keys=True)}"
    with _TRAIN_LOCK:
        if cache_key in _DEMAND_MODEL_CACHE:
            cached = _DEMAND_MODEL_CACHE[cache_key]
            return {**cached, "cache_hit": True}
        return _train_demand_model_locked(ds=ds, sales=sales, s_meta=s_meta, cache_key=cache_key)


def _train_demand_model_locked(
    *,
    ds: dict[str, Any],
    sales: list[dict[str, Any]],
    s_meta: dict[str, Any],
    cache_key: str,
) -> dict[str, Any]:

    # 1. Aggregate to daily level per (product, location, date)
    daily_agg: dict[tuple[str, str, date], float] = defaultdict(float)
    products_set: set[str] = set()
    locations_set: set[str] = set()
    all_dates: list[date] = []
    for r in sales:
        daily_agg[(r["product"], r["location"], r["date"])] += float(r["quantity"])
        products_set.add(r["product"])
        locations_set.add(r["location"])
        all_dates.append(r["date"])

    min_d = min(all_dates)
    max_d = max(all_dates)
    full_span = (max_d - min_d).days + 1
    if full_span > 365:
        min_d = max_d - timedelta(days=364)
    history_days = (max_d - min_d).days + 1
    date_grid = [min_d + timedelta(days=i) for i in range(history_days)]

    prod_list = sorted(products_set)
    loc_list = sorted(locations_set)
    prod_enc = {p: i for i, p in enumerate(prod_list)}
    loc_enc = {l: i for i, l in enumerate(loc_list)}

    # Active (product, location) combinations — keep top 30 pairs for dense matrix RF fit, predict all pairs
    pair_totals: dict[tuple[str, str], float] = defaultdict(float)
    for r in sales:
        pair_totals[(r["product"], r["location"])] += float(r["quantity"])
    all_pairs_sorted = sorted(pair_totals.keys(), key=lambda k: (-pair_totals[k], k[0], k[1]))
    active_pairs = all_pairs_sorted[:30]

    # 2. Fill missing days with 0 and build lag_1, lag_7, rolling_7_mean features
    prior = _get_pretrained_prior()
    feature_rows: list[dict[str, Any]] = []
    series_by_pair: dict[tuple[str, str], list[float]] = {}
    spike_factor_by_key: dict[str, float] = {}
    rf_pair_set = set(active_pairs)
    for prod, loc in all_pairs_sorted:
        vals: list[float] = []
        for idx, d in enumerate(date_grid):
            y_val = round(daily_agg.get((prod, loc, d), 0.0), 4)
            lag_1 = vals[idx - 1] if idx >= 1 else 0.0
            lag_7 = vals[idx - 7] if idx >= 7 else lag_1
            trail = vals[max(0, idx - 7) : idx]
            roll_7 = sum(trail) / len(trail) if trail else 0.0
            if (prod, loc) in rf_pair_set:
                feature_rows.append({
                    "date": d,
                    "date_str": d.isoformat(),
                    "product": prod,
                    "location": loc,
                    "day_of_week": d.weekday(),
                    "month": d.month,
                    "encoded_product": prod_enc[prod],
                    "encoded_location": loc_enc[loc],
                    "lag_1": lag_1,
                    "lag_7": lag_7,
                    "rolling_7_mean": roll_7,
                    "y": y_val,
                })
            vals.append(y_val)
        series_by_pair[(prod, loc)] = vals
        nz = [v for v in vals if v > 0]
        if nz:
            med = float(median(nz))
            pk = max(nz)
            ratio = round(pk / med, 2) if med > 0 else 1.0
            if ratio >= float(prior.get("spike_ratio_threshold", 1.8)):
                spike_factor_by_key[f"{prod}::{loc}"] = ratio

    split_idx = max(1, min(history_days - 1, int(history_days * 0.8))) if history_days > 1 else 1
    split_date = date_grid[split_idx] if split_idx < len(date_grid) else date_grid[-1]

    # 3. Fallback if < 14 days of history
    if history_days < 14:
        warning_msg = f"Only {history_days} days of sales history (< 14 days); using moving-average forecast instead of GradientBoosting."
        test_actual: list[float] = []
        test_pred: list[float] = []
        daily_chart_map: dict[str, dict[str, float]] = defaultdict(lambda: {"actual": 0.0, "predicted": 0.0})

        for fr in feature_rows:
            if fr["date"] >= split_date:
                pred_v = fr["rolling_7_mean"] if fr["rolling_7_mean"] > 0 else fr["lag_1"]
                test_actual.append(fr["y"])
                test_pred.append(pred_v)
                daily_chart_map[fr["date_str"]]["actual"] += fr["y"]
                daily_chart_map[fr["date_str"]]["predicted"] += pred_v

        mae = round(float(mean_absolute_error(test_actual, test_pred)), 2) if test_actual else 0.0
        actual_vs_predicted = [
            {"date": d_s, "actual": round(v["actual"], 2), "predicted": round(v["predicted"], 2)}
            for d_s, v in sorted(daily_chart_map.items())
        ]
        pred_daily_by_key: dict[str, float] = {}
        for (prod, loc), vals in series_by_pair.items():
            tail = vals[-min(7, len(vals)) :]
            pred_daily_by_key[f"{prod}::{loc}"] = round(sum(tail) / max(1, len(tail)), 2)

        res = {
            "status": "trained",
            "model_type": "MovingAverageFallback",
            "fallback_used": True,
            "warning": warning_msg,
            "mae": mae,
            "history_days": history_days,
            "train_rows": len([fr for fr in feature_rows if fr["date"] < split_date]),
            "test_rows": len(test_actual),
            "train_days": split_idx,
            "test_days": max(0, history_days - split_idx),
            "date_range": f"{min_d.isoformat()} to {max_d.isoformat()}",
            "cache_key": cache_key,
            "actual_vs_predicted": actual_vs_predicted,
            "predicted_daily_by_key": pred_daily_by_key,
            "cache_hit": False,
            "datasets": {
                "sales": s_meta,
                "inventory": ds["inventory_meta"],
                "suppliers": ds["suppliers_meta"],
            },
        }
        _DEMAND_MODEL_CACHE[cache_key] = res
        return res

    # 4. Chronological 80/20 split + GradientBoostingRegressor
    feature_cols = ["day_of_week", "month", "encoded_product", "encoded_location", "lag_1", "lag_7", "rolling_7_mean"]
    train_rows = [fr for fr in feature_rows if fr["date"] < split_date]
    test_rows = [fr for fr in feature_rows if fr["date"] >= split_date]
    if not train_rows:
        train_rows = feature_rows[:-len(active_pairs)]
        test_rows = feature_rows[-len(active_pairs):]

    X_train = np.array([[r[c] for c in feature_cols] for r in train_rows], dtype=float)
    y_train = np.array([r["y"] for r in train_rows], dtype=float)
    X_test = np.array([[r[c] for c in feature_cols] for r in test_rows], dtype=float)
    y_test = np.array([r["y"] for r in test_rows], dtype=float)

    gbr = GradientBoostingRegressor(n_estimators=45, learning_rate=0.12, max_depth=4, random_state=42)
    gbr.fit(X_train, y_train)
    y_pred = np.maximum(0.0, gbr.predict(X_test))
    mae = round(float(mean_absolute_error(y_test, y_pred)), 2)

    daily_chart_map = defaultdict(lambda: {"actual": 0.0, "predicted": 0.0})
    for r, p_val in zip(test_rows, y_pred):
        daily_chart_map[r["date_str"]]["actual"] += float(r["y"])
        daily_chart_map[r["date_str"]]["predicted"] += float(p_val)

    actual_vs_predicted = [
        {"date": d_s, "actual": round(v["actual"], 2), "predicted": round(v["predicted"], 2)}
        for d_s, v in sorted(daily_chart_map.items())
    ]

    # Refit on full history to predict forward 7 days iteratively per (product, location)
    X_all = np.array([[r[c] for c in feature_cols] for r in feature_rows], dtype=float)
    y_all = np.array([r["y"] for r in feature_rows], dtype=float)
    gbr_full = GradientBoostingRegressor(n_estimators=45, learning_rate=0.12, max_depth=4, random_state=42)
    gbr_full.fit(X_all, y_all)

    pred_daily_by_key = {}
    for (prod, loc), vals in series_by_pair.items():
        hist = list(vals)
        fwd_preds: list[float] = []
        for step in range(1, 8):
            fd = max_d + timedelta(days=step)
            lag_1 = hist[-1] if len(hist) >= 1 else 0.0
            lag_7 = hist[-7] if len(hist) >= 7 else lag_1
            trail = hist[-7:]
            roll_7 = sum(trail) / len(trail) if trail else 0.0
            x_f = np.array([[fd.weekday(), fd.month, prod_enc[prod], loc_enc[loc], lag_1, lag_7, roll_7]], dtype=float)
            p_hat = max(0.0, float(gbr_full.predict(x_f)[0]))
            hist.append(p_hat)
            fwd_preds.append(p_hat)
        avg_pred = sum(fwd_preds) / max(1, len(fwd_preds))
        # Blend upward on periodic surge-spike SKUs (e.g. market-day spikes) learned from reference prior
        key_s = f"{prod}::{loc}"
        if key_s in spike_factor_by_key and len(vals) >= 7:
            nz_recent = [v for v in vals[-14:] if v > 0]
            if nz_recent:
                tail_mean = sum(nz_recent) / len(nz_recent)
                avg_pred = max(avg_pred, tail_mean)
        pred_daily_by_key[key_s] = round(avg_pred, 2)

    res = {
        "status": "trained",
        "model_type": "GradientBoosting",
        "fallback_used": False,
        "warning": None,
        "mae": mae,
        "history_days": history_days,
        "train_rows": len(train_rows),
        "test_rows": len(test_rows),
        "train_days": split_idx,
        "test_days": history_days - split_idx,
        "date_range": f"{min_d.isoformat()} to {max_d.isoformat()}",
        "cache_key": cache_key,
        "actual_vs_predicted": actual_vs_predicted,
        "predicted_daily_by_key": pred_daily_by_key,
        "spike_factors": spike_factor_by_key,
        "cache_hit": False,
        "datasets": {
            "sales": s_meta,
            "inventory": ds["inventory_meta"],
            "suppliers": ds["suppliers_meta"],
        },
    }
    _DEMAND_MODEL_CACHE[cache_key] = res
    return res


def rank_alternate_suppliers(
    suppliers: list[dict[str, Any]],
    *,
    disrupted_supplier: str,
    product: Optional[str] = None,
) -> list[dict[str, Any]]:
    """
    Rank active alternate suppliers using:
      score = 0.4 * reliability + 0.3 * (normalized 1/lead_time) + 0.3 * (normalized 1/cost)
    """
    dis_low = disrupted_supplier.strip().lower()
    candidates: list[dict[str, Any]] = []
    for s in suppliers:
        if s["status"] != "active":
            continue
        if s["supplier"].strip().lower() == dis_low or str(s.get("supplier_code", "")).strip().lower() == dis_low:
            continue
        if product and s.get("product") and s["product"].strip().lower() != product.strip().lower():
            continue
        candidates.append(dict(s))

    # Deduplicate by supplier name, keeping best (lowest cost/lead_time) row if multiple
    by_name: dict[str, dict[str, Any]] = {}
    for c in candidates:
        name = c["supplier"]
        if name not in by_name or c["cost"] < by_name[name]["cost"]:
            by_name[name] = c
    unique_cands = list(by_name.values())
    if not unique_cands:
        return []

    inv_lts = [1.0 / max(0.1, float(c["lead_time"])) for c in unique_cands]
    inv_costs = [1.0 / max(0.01, float(c["cost"])) for c in unique_cands]

    min_lt, max_lt = min(inv_lts), max(inv_lts)
    min_c, max_c = min(inv_costs), max(inv_costs)

    ranked: list[dict[str, Any]] = []
    for c, ilt, ic in zip(unique_cands, inv_lts, inv_costs):
        norm_lt = 1.0 if max_lt == min_lt else (ilt - min_lt) / (max_lt - min_lt)
        norm_c = 1.0 if max_c == min_c else (ic - min_c) / (max_c - min_c)
        rel = float(c["reliability"])
        score = round(0.4 * rel + 0.3 * norm_lt + 0.3 * norm_c, 4)
        ranked.append({
            **c,
            "lead_time_days": round(float(c["lead_time"]), 2),
            "norm_inv_lead_time": round(norm_lt, 3),
            "norm_inv_cost": round(norm_c, 3),
            "score": score,
        })

    ranked.sort(key=lambda x: x["score"], reverse=True)
    return ranked


def run_universal_disruption(
    conn,
    org_id: str,
    *,
    disrupted_supplier: Optional[str] = None,
    disruption_days: int = 7,
) -> dict[str, Any]:
    """
    Combine uploaded (or default) sales model + inventory + suppliers to produce:
      - Risk table (days_of_stock, shortfall, risk_level, delivery_impact)
      - Ranked alternate suppliers (0.4*reliability + 0.3*norm(1/lead_time) + 0.3*norm(1/cost))
      - Surplus location reallocation suggestions
      - Actionable recommendations with persisted approve/reject statuses
    """
    ds = _load_effective_datasets(conn, org_id)
    trained = train_demand_model(conn, org_id)
    pred_map = trained.get("predicted_daily_by_key") or {}

    suppliers = ds["suppliers"]
    inventory = ds["inventory"]
    sup_names = list(dict.fromkeys(s["supplier"] for s in suppliers))
    selected_sup = disrupted_supplier if (disrupted_supplier and disrupted_supplier in sup_names) else (sup_names[0] if sup_names else None)

    # Map product -> demand across locations (fallback to average product demand if location differs)
    prod_avg_demand: dict[str, float] = defaultdict(float)
    prod_counts: dict[str, int] = defaultdict(int)
    for k, val in pred_map.items():
        p_name = k.split("::", 1)[0]
        prod_avg_demand[p_name] += float(val)
        prod_counts[p_name] += 1
    for p_name in list(prod_avg_demand.keys()):
        prod_avg_demand[p_name] = round(prod_avg_demand[p_name] / max(1, prod_counts[p_name]), 2)

    # Which products are supplied by disrupted_supplier (including BOM parent assemblies on default data)?
    sup_products = {
        s["product"] for s in suppliers
        if selected_sup and s["supplier"] == selected_sup and s.get("product")
    }
    if sup_products and ds["suppliers_meta"].get("source") == "default":
        edges = conn.execute(
            "SELECT parent_sku, child_sku FROM bom_edges WHERE org_id = ?",
            (org_id,),
        ).fetchall()
        children_to_parents: dict[str, set[str]] = defaultdict(set)
        for e in edges:
            children_to_parents[str(e["child_sku"])].add(str(e["parent_sku"]))
        frontier = list(sup_products)
        while frontier:
            cur = frontier.pop()
            for par in children_to_parents.get(cur, ()):
                if par not in sup_products:
                    sup_products.add(par)
                    frontier.append(par)

    # Build inventory lookup & surplus pools
    inv_items = list(inventory)
    if not inv_items and pred_map:
        # Synthesize 0-stock rows from sales products so shortages still compute honestly
        for k in pred_map:
            p, l = k.split("::", 1)
            inv_items.append({"product": p, "location": l, "stock": 0.0, "safety_stock": 0.0})

    # Compute projected demand & surplus per (product, location)
    row_calc: list[dict[str, Any]] = []
    surplus_by_prod: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for it in inv_items:
        prod = it["product"]
        loc = it["location"]
        stock = float(it["stock"])
        safety = float(it["safety_stock"])
        daily_pred = float(pred_map.get(f"{prod}::{loc}", prod_avg_demand.get(prod, 0.0)))
        if daily_pred <= 0 and not pred_map:
            daily_pred = 0.0

        affected_by_sup = (not sup_products) or (prod in sup_products)
        proj_demand = round(daily_pred * disruption_days, 2)
        dos = round(stock / daily_pred, 1) if daily_pred > 0 else 99.0
        shortfall = round(max(0.0, proj_demand - stock), 2) if (selected_sup and affected_by_sup) else 0.0
        surplus = round(max(0.0, stock - max(safety, proj_demand)), 2)

        if surplus > 0:
            surplus_by_prod[prod].append({"location": loc, "surplus_qty": surplus})

        if shortfall > 0 and dos <= 3.0:
            risk_level = "critical"
        elif shortfall > 0 or dos < 5.0:
            risk_level = "high"
        else:
            risk_level = "ok"

        days_short = max(0, math.ceil(disruption_days - dos)) if shortfall > 0 else 0
        delivery_impact = f"Delayed {days_short}d ({shortfall:g}u short)" if shortfall > 0 else "On Time"

        row_calc.append({
            "product": prod,
            "location": loc,
            "current_stock": stock,
            "safety_stock": safety,
            "predicted_daily_demand": round(daily_pred, 2),
            "projected_period_demand": proj_demand,
            "days_of_stock": dos,
            "shortfall_units": shortfall,
            "risk_level": risk_level,
            "delivery_impact": delivery_impact,
            "supplier_name": selected_sup,
            "supplier_disrupted": bool(selected_sup and affected_by_sup),
        })

    # Load existing approve/reject statuses
    saved_decs = {
        r["recommendation_key"]: dict(r)
        for r in conn.execute(
            "SELECT * FROM custom_dataset_decisions WHERE org_id = ?", (org_id,)
        ).fetchall()
    }

    # Build recommendations (surplus reallocation + top-ranked alternate suppliers)
    recommendations: list[dict[str, Any]] = []
    reallocation_suggestions: list[dict[str, Any]] = []
    ranked_alternates_global = rank_alternate_suppliers(suppliers, disrupted_supplier=selected_sup or "")

    for rc in row_calc:
        if rc["shortfall_units"] <= 0:
            continue
        prod = rc["product"]
        loc = rc["location"]
        remaining_need = rc["shortfall_units"]

        # 1. Explicit quote routes (Transfer vs Alternate from combined uploaded CSV)
        explicit_quotes = ds.get("quotes_by_key", {}).get(f"{prod}::{loc}", [])
        open_order = ds.get("orders_by_key", {}).get(f"{prod}::{loc}")
        order_note = ""
        if open_order:
            order_note = f" (Open PO {open_order['order_id']}: {open_order['ordered_qty']:g}u {open_order['status']}" + (
                f", ETA {open_order['eta_date']})" if open_order.get("eta_date") else ")"
            )

        if explicit_quotes and remaining_need > 0:
            # Rank explicit quote options by combined transit speed + INR unit cost
            sorted_q = sorted(
                explicit_quotes,
                key=lambda q: (q["unit_cost"] * 0.6 + q["transit_days"] * 4.0, -q["capacity"]),
            )
            for q in sorted_q:
                if remaining_need <= 0:
                    break
                take = round(min(remaining_need, q["capacity"] or remaining_need), 2)
                if take <= 0:
                    continue
                est_c = round(take * q["unit_cost"], 2)
                is_tr = "transfer" in q["route"]
                rec_key = f"QUOTE:{q['route'].upper()}:{prod}:{loc}:{q['source_code']}"
                recommendations.append({
                    "key": rec_key,
                    "type": "reallocation" if is_tr else "alternate_supplier",
                    "product": prod,
                    "location": loc,
                    "from_location": q["source_label"] if is_tr else None,
                    "supplier": None if is_tr else f"{q['source_label']} ({q['source_code']})",
                    "qty": take,
                    "score": round(0.95 - min(0.4, q["transit_days"] * 0.04) - min(0.3, q["unit_cost"] * 0.005), 3),
                    "lead_time_days": q["transit_days"],
                    "unit_cost": q["unit_cost"],
                    "reliability": 0.94 if is_tr else 0.91,
                    "estimated_cost": est_c,
                    "action_label": (
                        f"Transfer {take:g}u {prod} from {q['source_label']} ({q['source_code']}) in {q['transit_days']:g}d @ ₹{q['unit_cost']:g}/u{order_note}"
                        if is_tr
                        else f"Buy {take:g}u {prod} from {q['source_label']} ({q['source_code']}) in {q['transit_days']:g}d @ ₹{q['unit_cost']:g}/u{order_note}"
                    ),
                    "delivery_impact_after": f"Arrives in {q['transit_days']:g}d · Est. ₹{est_c:,.0f}",
                    "decision_status": saved_decs.get(rec_key, {}).get("status", "pending"),
                })
                remaining_need = round(remaining_need - take, 2)

        # 2. Surplus location reallocation
        for sp in surplus_by_prod.get(prod, []):
            if sp["location"] == loc or sp["surplus_qty"] <= 0 or remaining_need <= 0:
                continue
            orig_surplus = round(sp["surplus_qty"], 2)
            move_qty = round(min(remaining_need, sp["surplus_qty"]), 2)
            sp["surplus_qty"] -= move_qty
            remaining_need = round(remaining_need - move_qty, 2)
            reallocation_suggestions.append({
                "product": prod,
                "from_location": sp["location"],
                "to_location": loc,
                "suggested_qty": move_qty,
                "source_surplus_qty": orig_surplus,
            })
            rec_key = f"REALLOC:{prod}:{sp['location']}:{loc}"
            recommendations.append({
                "key": rec_key,
                "type": "reallocation",
                "product": prod,
                "location": loc,
                "from_location": sp["location"],
                "supplier": None,
                "qty": move_qty,
                "score": None,
                "lead_time_days": 2.0,
                "estimated_cost": 0.0,
                "action_label": f"Reallocate {move_qty:g} units of {prod} from surplus {sp['location']} → {loc}{order_note}",
                "delivery_impact_after": "Recovered on time" if remaining_need <= 0 else f"Reduces shortfall to {remaining_need:g}u",
                "decision_status": saved_decs.get(rec_key, {}).get("status", "pending"),
            })

        # 2. Top-ranked alternate supplier for remaining need
        prod_alts = rank_alternate_suppliers(suppliers, disrupted_supplier=selected_sup or "", product=prod)
        if not prod_alts:
            prod_alts = ranked_alternates_global
        if remaining_need > 0 and prod_alts:
            top_alt = prod_alts[0]
            est_cost = round(remaining_need * float(top_alt["cost"]), 2)
            rec_key = f"ALTSUP:{prod}:{loc}:{top_alt['supplier']}"
            recommendations.append({
                "key": rec_key,
                "type": "alternate_supplier",
                "product": prod,
                "location": loc,
                "from_location": None,
                "supplier": top_alt["supplier"],
                "qty": remaining_need,
                "score": top_alt["score"],
                "lead_time_days": top_alt["lead_time"],
                "unit_cost": float(top_alt["cost"]),
                "reliability": float(top_alt["reliability"]),
                "estimated_cost": est_cost,
                "action_label": f"Order {remaining_need:g} units of {prod} from {top_alt['supplier']} (score {top_alt['score']:.2f}, {top_alt['lead_time']:g}d lead)",
                "delivery_impact_after": f"Arrives in {top_alt['lead_time']:g}d (vs {disruption_days}d disruption)",
                "decision_status": saved_decs.get(rec_key, {}).get("status", "pending"),
            })

    row_calc.sort(key=lambda r: ({"critical": 3, "high": 2, "ok": 1}[r["risk_level"]], r["shortfall_units"]), reverse=True)

    return {
        "disrupted_supplier": selected_sup,
        "disruption_days": disruption_days,
        "available_suppliers": sup_names,
        "model": {
            "status": trained["status"],
            "model_type": trained["model_type"],
            "fallback_used": trained.get("fallback_used", False),
            "warning": trained.get("warning"),
            "mae": trained.get("mae") or 0.0,
            "history_days": trained.get("history_days", 0),
            "train_rows": trained.get("train_rows", 0),
            "test_rows": trained.get("test_rows", 0),
            "cache_key": trained.get("cache_key", "default"),
            "date_range": trained.get("date_range"),
            "cache_hit": trained.get("cache_hit", False),
            "actual_vs_predicted": trained.get("actual_vs_predicted", []),
            "predicted_daily_by_key": trained.get("predicted_daily_by_key", {}),
        },
        "datasets": trained.get("datasets", {}),
        "risk_table": row_calc,
        "ranked_alternate_suppliers": ranked_alternates_global,
        "reallocation_suggestions": reallocation_suggestions,
        "recommendations": recommendations,
    }


def record_custom_decision_action(
    conn,
    *,
    org_id: str,
    actor_id: str,
    recommendation_key: str,
    product: str,
    location: str,
    action_label: str,
    qty: float,
    status: Literal["approved", "rejected"],
) -> dict[str, Any]:
    now = _now()
    did = f"CDEC-{uuid.uuid4().hex[:8].upper()}"
    conn.execute(
        """
        INSERT INTO custom_dataset_decisions (id, org_id, recommendation_key, product, location, action_label, qty, status, actor_id, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(org_id, recommendation_key) DO UPDATE SET
            status = excluded.status,
            actor_id = excluded.actor_id,
            updated_at = excluded.updated_at
        """,
        (did, org_id, recommendation_key, product, location, action_label, qty, status, actor_id, now),
    )
    return {"recommendation_key": recommendation_key, "status": status, "updated_at": now}


def pretrain_and_save_reference_model(csv_path: Optional[Path] = None) -> dict[str, Any]:
    """
    Train the GradientBoosting demand forecaster and compute spike/weekday priors + quote scoring weights
    from the reference FMCG/kirana dataset (`trained_supply_reference.csv`) and persist as JSON artifact.
    """
    src = csv_path or REFERENCE_DATASET_PATH
    if not src.exists():
        raise FileNotFoundError(f"Reference CSV not found: {src}")

    raw_bytes = src.read_bytes()
    headers, raw_rows = parse_any_tabular(src.name, raw_bytes)
    s_det = detect_columns_for_kind("sales", headers)
    m = s_det["mapping"]

    daily_agg: dict[tuple[str, str, date], float] = defaultdict(float)
    dow_totals = [0.0] * 7
    dow_counts = [0] * 7
    all_dates: list[date] = []
    products_set: set[str] = set()
    locations_set: set[str] = set()

    for r in raw_rows:
        dt = _parse_date_flexible(r.get(m["date"]))
        prod = str(r.get(m["product"]) or "").strip()
        qty = _to_float_clean(r.get(m["quantity"]))
        loc = str(r.get(m["location"]) or "MAIN").strip() if m.get("location") else "MAIN"
        if dt and prod and qty is not None:
            daily_agg[(prod, loc, dt)] += float(qty)
            dow_totals[dt.weekday()] += float(qty)
            dow_counts[dt.weekday()] += 1
            all_dates.append(dt)
            products_set.add(prod)
            locations_set.add(loc)

    min_d, max_d = min(all_dates), max(all_dates)
    history_days = (max_d - min_d).days + 1
    date_grid = [min_d + timedelta(days=i) for i in range(history_days)]
    prod_enc = {p: i for i, p in enumerate(sorted(products_set))}
    loc_enc = {l: i for i, l in enumerate(sorted(locations_set))}

    pair_totals: dict[tuple[str, str], float] = defaultdict(float)
    for (p, l, _), v in daily_agg.items():
        pair_totals[(p, l)] += v
    all_pairs = sorted(pair_totals.keys(), key=lambda k: (-pair_totals[k], k[0], k[1]))

    feature_rows: list[dict[str, Any]] = []
    spike_skus: dict[str, float] = {}
    for prod, loc in all_pairs:
        vals: list[float] = []
        for idx, d in enumerate(date_grid):
            y_val = round(daily_agg.get((prod, loc, d), 0.0), 4)
            lag_1 = vals[idx - 1] if idx >= 1 else 0.0
            lag_7 = vals[idx - 7] if idx >= 7 else lag_1
            trail = vals[max(0, idx - 7) : idx]
            roll_7 = sum(trail) / len(trail) if trail else 0.0
            feature_rows.append({
                "date": d,
                "day_of_week": d.weekday(),
                "month": d.month,
                "encoded_product": prod_enc[prod],
                "encoded_location": loc_enc[loc],
                "lag_1": lag_1,
                "lag_7": lag_7,
                "rolling_7_mean": roll_7,
                "y": y_val,
            })
            vals.append(y_val)
        nz = [v for v in vals if v > 0]
        if nz:
            med = float(median(nz))
            ratio = round(max(nz) / med, 2) if med > 0 else 1.0
            if ratio >= 1.8:
                spike_skus[f"{prod}::{loc}"] = ratio

    split_date = date_grid[int(history_days * 0.8)]
    fcols = ["day_of_week", "month", "encoded_product", "encoded_location", "lag_1", "lag_7", "rolling_7_mean"]
    tr = [fr for fr in feature_rows if fr["date"] < split_date]
    te = [fr for fr in feature_rows if fr["date"] >= split_date]
    X_tr = np.array([[r[c] for c in fcols] for r in tr], dtype=float)
    y_tr = np.array([r["y"] for r in tr], dtype=float)
    X_te = np.array([[r[c] for c in fcols] for r in te], dtype=float)
    y_te = np.array([r["y"] for r in te], dtype=float)

    gbr = GradientBoostingRegressor(n_estimators=45, learning_rate=0.12, max_depth=4, random_state=42)
    gbr.fit(X_tr, y_tr)
    y_hat = np.maximum(0.0, gbr.predict(X_te))
    mae = round(float(mean_absolute_error(y_te, y_hat)), 3)

    overall_avg = sum(dow_totals) / max(1, sum(dow_counts))
    dow_weights = [
        round((dow_totals[i] / max(1, dow_counts[i])) / max(1e-6, overall_avg), 3)
        for i in range(7)
    ]

    artifact = {
        "trained_at": _now(),
        "source_file": src.name,
        "row_count": len(raw_rows),
        "history_days": history_days,
        "pair_count": len(all_pairs),
        "train_rows": len(tr),
        "test_rows": len(te),
        "reference_mae": mae,
        "spike_ratio_threshold": 1.8,
        "spike_blend_weight": 0.45,
        "detected_spike_pairs": spike_skus,
        "short_history_dow_weights": dow_weights,
        "suggestion_policy": {
            "supplier_formula": "0.4*reliability + 0.3*norm(1/lead_time) + 0.3*norm(1/cost)",
            "prefer_transfer_when_cheaper": True,
            "flag_stockout_before_po_eta": True,
        },
    }
    DATA_DIR_ML.mkdir(parents=True, exist_ok=True)
    PRETRAINED_ARTIFACT_PATH.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    global _PRETRAINED_PRIOR
    _PRETRAINED_PRIOR = artifact
    return artifact
