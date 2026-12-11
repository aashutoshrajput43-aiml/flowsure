-- Relay Supply Planning — PostgreSQL Schema Migration 001
-- Run against PostgreSQL 15+ when DATABASE_URL is configured.

CREATE TABLE IF NOT EXISTS organizations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    is_demo BOOLEAN NOT NULL DEFAULT FALSE,
    currency TEXT NOT NULL DEFAULT 'INR',
    timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
    freshness_threshold_minutes INTEGER NOT NULL DEFAULT 60,
    dataset_version TEXT NOT NULL DEFAULT 'v1.0.0',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    email TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('planner', 'manager', 'supplier', 'admin')),
    supplier_id TEXT,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    org_id TEXT NOT NULL REFERENCES organizations(id),
    role TEXT NOT NULL,
    supplier_id TEXT,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS warehouses (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    country TEXT NOT NULL,
    lat DOUBLE PRECISION NOT NULL,
    lng DOUBLE PRECISION NOT NULL,
    is_assembly BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (org_id, code)
);

CREATE TABLE IF NOT EXISTS suppliers (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    country TEXT NOT NULL,
    lat DOUBLE PRECISION NOT NULL,
    lng DOUBLE PRECISION NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'qualified_inactive', 'suspended')),
    otd_score DOUBLE PRECISION NOT NULL,
    quality_score DOUBLE PRECISION NOT NULL,
    cost_score DOUBLE PRECISION NOT NULL,
    capacity_headroom DOUBLE PRECISION NOT NULL,
    lead_time_days INTEGER NOT NULL,
    UNIQUE (org_id, code)
);

CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    sku TEXT NOT NULL,
    name TEXT NOT NULL,
    item_type TEXT NOT NULL CHECK (item_type IN ('finished_product', 'subassembly', 'component')),
    unit TEXT NOT NULL DEFAULT 'units',
    unit_cost DOUBLE PRECISION NOT NULL,
    selling_price DOUBLE PRECISION NOT NULL DEFAULT 0,
    safety_stock_days INTEGER NOT NULL DEFAULT 5,
    weight_kg DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    UNIQUE (org_id, sku)
);

CREATE TABLE IF NOT EXISTS bom_edges (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    parent_sku TEXT NOT NULL,
    child_sku TEXT NOT NULL,
    qty_per_parent DOUBLE PRECISION NOT NULL CHECK (qty_per_parent > 0),
    is_substitute BOOLEAN NOT NULL DEFAULT FALSE,
    substitute_for_sku TEXT
);

CREATE TABLE IF NOT EXISTS supplier_items (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    supplier_code TEXT NOT NULL,
    sku TEXT NOT NULL,
    qualification_status TEXT NOT NULL CHECK (qualification_status IN ('active', 'qualified_inactive', 'disqualified')),
    unit_cost DOUBLE PRECISION NOT NULL,
    lead_time_days INTEGER NOT NULL,
    expedite_lead_time_days INTEGER NOT NULL,
    expedite_cost_multiplier DOUBLE PRECISION NOT NULL DEFAULT 1.35,
    moq INTEGER NOT NULL DEFAULT 1,
    lot_size INTEGER NOT NULL DEFAULT 1,
    weekly_capacity INTEGER NOT NULL,
    activation_cost DOUBLE PRECISION NOT NULL DEFAULT 0,
    co2_kg_per_unit_sea DOUBLE PRECISION NOT NULL DEFAULT 4.5,
    co2_kg_per_unit_road DOUBLE PRECISION NOT NULL DEFAULT 2.1,
    co2_kg_per_unit_air DOUBLE PRECISION NOT NULL DEFAULT 11.8
);

CREATE TABLE IF NOT EXISTS inventory (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    warehouse_code TEXT NOT NULL,
    sku TEXT NOT NULL,
    on_hand_qty DOUBLE PRECISION NOT NULL CHECK (on_hand_qty >= 0),
    reserved_qty DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (reserved_qty >= 0),
    safety_stock_qty DOUBLE PRECISION NOT NULL CHECK (safety_stock_qty >= 0),
    source TEXT NOT NULL DEFAULT 'manual',
    observation_time TIMESTAMPTZ,
    sync_time TIMESTAMPTZ,
    actor_id TEXT,
    dataset_version TEXT NOT NULL DEFAULT 'v1',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (org_id, warehouse_code, sku)
);

CREATE TABLE IF NOT EXISTS demand_baselines (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    warehouse_code TEXT NOT NULL,
    sku TEXT NOT NULL,
    daily_demand DOUBLE PRECISION NOT NULL CHECK (daily_demand >= 0),
    start_date DATE NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    observation_time TIMESTAMPTZ,
    sync_time TIMESTAMPTZ,
    actor_id TEXT,
    dataset_version TEXT NOT NULL DEFAULT 'v1',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (org_id, warehouse_code, sku)
);

CREATE TABLE IF NOT EXISTS data_sources (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    provider TEXT NOT NULL,
    label TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'not_connected',
    last_sync_at TIMESTAMPTZ,
    last_error TEXT,
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    field_ownership_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (org_id, provider)
);

CREATE TABLE IF NOT EXISTS import_batches (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    entity_kind TEXT NOT NULL,
    filename TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    rows_committed INTEGER NOT NULL,
    actor_id TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS transport_routes (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    from_code TEXT NOT NULL,
    to_code TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('road', 'air', 'sea')),
    lead_time_days INTEGER NOT NULL,
    cost_per_unit DOUBLE PRECISION NOT NULL,
    co2_kg_per_unit DOUBLE PRECISION NOT NULL,
    daily_capacity INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS inbound_deliveries (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    delivery_ref TEXT NOT NULL,
    supplier_code TEXT NOT NULL,
    warehouse_code TEXT NOT NULL,
    sku TEXT NOT NULL,
    qty DOUBLE PRECISION NOT NULL CHECK (qty >= 0),
    expected_date DATE NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled'
);

CREATE TABLE IF NOT EXISTS customer_orders (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    order_ref TEXT NOT NULL,
    customer_name TEXT NOT NULL,
    warehouse_code TEXT NOT NULL,
    sku TEXT NOT NULL,
    qty DOUBLE PRECISION NOT NULL CHECK (qty > 0),
    due_date DATE NOT NULL,
    priority TEXT NOT NULL CHECK (priority IN ('critical', 'high', 'standard')),
    unit_price DOUBLE PRECISION NOT NULL,
    penalty_per_day_late DOUBLE PRECISION NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS historical_demand (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    warehouse_code TEXT NOT NULL,
    sku TEXT NOT NULL,
    demand_date DATE NOT NULL,
    qty DOUBLE PRECISION NOT NULL CHECK (qty >= 0),
    is_festival BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS scenarios (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    preset_type TEXT NOT NULL DEFAULT 'custom',
    horizon_start DATE NOT NULL,
    horizon_days INTEGER NOT NULL DEFAULT 30,
    events_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    demand_multiplier DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    parent_scenario_id TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    pinned_snapshot_json JSONB,
    pinned_dataset_version TEXT,
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    is_baseline BOOLEAN NOT NULL DEFAULT FALSE,
    created_by TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    scenario_id TEXT NOT NULL REFERENCES scenarios(id),
    scenario_version INTEGER NOT NULL,
    shortage_key TEXT NOT NULL,
    option_code TEXT NOT NULL,
    option_label TEXT NOT NULL,
    action_type TEXT NOT NULL,
    supplier_code TEXT,
    source_warehouse TEXT,
    target_warehouse TEXT NOT NULL,
    sku TEXT NOT NULL,
    qty DOUBLE PRECISION NOT NULL,
    transport_mode TEXT NOT NULL,
    computed_cost DOUBLE PRECISION NOT NULL,
    computed_margin_effect DOUBLE PRECISION NOT NULL,
    computed_co2_kg DOUBLE PRECISION NOT NULL,
    computed_delivery_date DATE,
    computed_late_units DOUBLE PRECISION NOT NULL DEFAULT 0,
    required_role TEXT NOT NULL CHECK (required_role IN ('planner', 'manager')),
    status TEXT NOT NULL CHECK (status IN ('proposed', 'pending_manager', 'approved', 'rejected', 'undone', 'stale')),
    reason TEXT NOT NULL DEFAULT '',
    evidence_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT NOT NULL,
    approved_by TEXT,
    parent_decision_id TEXT,
    idempotency_key TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (org_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS approval_rules (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    max_incremental_cost DOUBLE PRECISION NOT NULL DEFAULT 25000,
    allowed_risk_levels_json JSONB NOT NULL DEFAULT '["Low"]'::jsonb,
    require_qualified_only BOOLEAN NOT NULL DEFAULT TRUE,
    updated_by TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS preference_weights (
    org_id TEXT PRIMARY KEY REFERENCES organizations(id),
    w_cost DOUBLE PRECISION NOT NULL DEFAULT 0.45,
    w_service DOUBLE PRECISION NOT NULL DEFAULT 0.40,
    w_co2 DOUBLE PRECISION NOT NULL DEFAULT 0.15,
    approvals_count INTEGER NOT NULL DEFAULT 0,
    rejections_count INTEGER NOT NULL DEFAULT 0,
    history_influence_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS alerts (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    severity TEXT NOT NULL,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    lat DOUBLE PRECISION,
    lng DOUBLE PRECISION,
    distance_km DOUBLE PRECISION,
    verification_status TEXT NOT NULL,
    linked_supplier_code TEXT,
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS integration_configs (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    provider TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'fixture_demo',
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    last_sync_at TIMESTAMPTZ,
    last_status TEXT NOT NULL DEFAULT 'not_configured',
    last_error TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    UNIQUE (org_id, provider)
);

CREATE TABLE IF NOT EXISTS comments (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    author_id TEXT NOT NULL,
    author_name TEXT NOT NULL,
    author_role TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    actor_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    scenario_version INTEGER,
    details_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    job_type TEXT NOT NULL,
    status TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    result_json JSONB,
    error TEXT,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS business_profiles (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL,
    business_type TEXT NOT NULL DEFAULT 'unknown',
    sector TEXT NOT NULL DEFAULT '',
    scale TEXT NOT NULL DEFAULT 'small',
    city_region TEXT NOT NULL DEFAULT '',
    typical_items_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    item_traits_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    summary_line TEXT NOT NULL DEFAULT '',
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    is_user_edited BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS cases (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    created_by TEXT NOT NULL,
    business_id TEXT,
    title TEXT NOT NULL,
    problem_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'analyzed',
    assumptions_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    matched_entities_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    latest_version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS case_versions (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES cases(id),
    org_id TEXT NOT NULL REFERENCES organizations(id),
    version INTEGER NOT NULL,
    dataset_version TEXT NOT NULL,
    source_sync_at TIMESTAMPTZ,
    verdict_status TEXT NOT NULL CHECK (verdict_status IN ('feasible', 'conditional', 'infeasible')),
    verdict_text TEXT NOT NULL,
    brief_json JSONB NOT NULL,
    trigger_reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (case_id, version)
);

CREATE TABLE IF NOT EXISTS oauth_tokens (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    provider TEXT NOT NULL,
    encrypted_access_token TEXT NOT NULL,
    encrypted_refresh_token TEXT,
    expires_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'active',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (org_id, provider)
);

CREATE TABLE IF NOT EXISTS sync_conflicts (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    provider TEXT NOT NULL,
    entity_key TEXT NOT NULL,
    field_name TEXT NOT NULL,
    manual_value TEXT NOT NULL,
    sheet_value TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS uploaded_file_snapshots (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    filename TEXT NOT NULL,
    row_count INTEGER NOT NULL DEFAULT 0,
    detected_columns_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    analysis_json JSONB NOT NULL,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS custom_dataset_uploads (
    org_id TEXT NOT NULL REFERENCES organizations(id),
    kind TEXT NOT NULL CHECK (kind IN ('sales', 'inventory', 'suppliers')),
    filename TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    headers_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    mapping_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    rows_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (org_id, kind)
);

CREATE TABLE IF NOT EXISTS custom_dataset_decisions (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    recommendation_key TEXT NOT NULL,
    product TEXT NOT NULL,
    location TEXT NOT NULL,
    action_label TEXT NOT NULL,
    qty REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected')),
    actor_id TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (org_id, recommendation_key)
);
