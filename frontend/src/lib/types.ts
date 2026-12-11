export type Role = "planner" | "manager" | "supplier" | "admin";
export type RiskLevel = "Critical" | "High" | "Medium" | "Low";
export type Locale = "en" | "hi";

export type BusinessType =
  | "retail shop"
  | "wholesaler/distributor"
  | "manufacturer"
  | "restaurant/food"
  | "pharmacy"
  | "agriculture"
  | "e-commerce"
  | "service"
  | "unknown";

export interface BusinessProfile {
  id?: string | null;
  name: string;
  businessType: BusinessType;
  sector: string;
  scale: "small" | "medium" | "large";
  city_region?: string | null;
  typical_items: string[];
  perishable: boolean;
  seasonal: boolean;
  regulated: boolean;
  made_from_components: boolean;
  summary_line: string;
  is_default?: boolean;
  is_user_edited?: boolean;
}

export interface UserOut {
  id: string;
  org_id: string;
  email: string;
  name: string;
  role: Role;
  supplier_id?: string | null;
  is_demo_org: boolean;
}

export interface ScenarioEvent {
  id: string;
  preset_type: string;
  title: string;
  start_date: string;
  duration_days: number;
  affected_type: "supplier" | "warehouse" | "route" | "component" | "demand";
  affected_code: string;
  capacity_pct: number;
  cost_multiplier: number;
  demand_multiplier: number;
  notes: string;
}

export interface ScenarioInput {
  id?: string;
  name: string;
  description: string;
  preset_type: string;
  horizon_start: string;
  horizon_days: number;
  events: ScenarioEvent[];
  demand_multiplier: number;
  parent_scenario_id?: string | null;
  version: number;
  pinned_dataset_version?: string | null;
  is_pinned?: boolean;
  is_active: boolean;
  is_baseline: boolean;
}

export interface DailyStockPoint {
  date: string;
  opening_stock: number;
  arrivals: number;
  demand: number;
  fulfilled_demand: number;
  unfulfilled_demand: number;
  closing_stock: number;
  safety_stock: number;
  status: "healthy" | "safety_breach" | "shortage";
  action_opening_stock: number;
  action_arrivals: number;
  action_fulfilled_demand: number;
  action_unfulfilled_demand: number;
  action_closing_stock: number;
  action_status: "healthy" | "safety_breach" | "shortage";
}

export interface OrderExposure {
  order_ref: string;
  customer_name: string;
  warehouse_code: string;
  sku: string;
  product_name: string;
  qty: number;
  due_date: string;
  priority: "critical" | "high" | "standard";
  unit_price: number;
  revenue: number;
  days_late_no_action: number;
  late_units_no_action: number;
  days_late_with_action: number;
  late_units_with_action: number;
  penalty_cost_no_action: number;
  penalty_cost_with_action: number;
  explaining_component?: string | null;
}

export interface ProductRunway {
  sku: string;
  name: string;
  warehouse_code: string;
  warehouse_name: string;
  unit: string;
  current_stock: number;
  safety_stock: number;
  avg_daily_demand: number;
  days_of_stock: number;
  risk_level: RiskLevel;
  safety_breach_date?: string | null;
  last_units_consumed_date?: string | null;
  first_unfulfilled_demand_date?: string | null;
  no_stockout_label?: string | null;
  action_first_unfulfilled_date?: string | null;
  action_no_stockout_label?: string | null;
  total_unfulfilled_units: number;
  action_unfulfilled_units: number;
  exposed_revenue: number;
  projected_saved_revenue: number;
  affected_orders: string[];
  dependent_components: string[];
  series: DailyStockPoint[];
}

export interface DecisionOption {
  option_code: string;
  option_label: string;
  action_type:
    | "transfer"
    | "activate_backup"
    | "expedite"
    | "allocate_priority"
    | "do_nothing"
    | "policy_safety_stock";
  is_policy_recommendation: boolean;
  supplier_code?: string | null;
  supplier_name?: string | null;
  source_warehouse?: string | null;
  target_warehouse: string;
  sku: string;
  qty: number;
  lot_size: number;
  transport_mode: "road" | "air" | "sea" | "none";
  expected_delivery_date?: string | null;
  late_units: number;
  incremental_cost: number;
  margin_effect: number;
  co2_kg: number;
  confidence: "High" | "Medium" | "Low";
  confidence_basis: string;
  required_role: "planner" | "manager";
  objective_weights: Record<string, number>;
  why_this: string;
  evidence: {
    shortage_key: string;
    component_sku: string;
    warehouse_code: string;
    shortfall_qty: number;
    constraints_quoted: string[];
    solver_method: string;
    preference_influence: Record<string, number>;
    emissions_basis: string;
    linked_records: { type: string; id: string }[];
  };
  feasible: boolean;
}

export interface ComponentShortage {
  shortage_key: string;
  component_sku: string;
  component_name: string;
  warehouse_code: string;
  warehouse_name: string;
  last_units_consumed_date?: string | null;
  first_shortage_date: string;
  shortfall_qty: number;
  risk_level: RiskLevel;
  single_point_of_failure: boolean;
  affected_products: string[];
  affected_orders: string[];
  explaining_suppliers: string[];
  options: DecisionOption[];
}

export interface WeeklyHeatmapCell {
  sku: string;
  product_name: string;
  warehouse_code: string;
  week_label: string;
  week_start: string;
  min_closing_stock: number;
  unfulfilled_units: number;
  safety_breaches: number;
  risk_level: RiskLevel;
}

export interface SimulationResult {
  workspace_stage: "empty" | "coverage_only" | "populated";
  is_demo_org: boolean;
  needs_prices: boolean;
  needs_order_dates: boolean;
  is_pinned_snapshot: boolean;
  pinned_dataset_version?: string | null;
  last_sync_at?: string | null;
  data_sources: Array<{
    provider: string;
    label: string;
    status: string;
    last_sync_at?: string | null;
    last_error?: string | null;
  }>;
  dataset_version: string;
  model_version: string;
  random_seed: number;
  scenario: ScenarioInput;
  horizon_label: string;
  briefing_headline: string;
  briefing_subtext: string;
  briefing_evidence: Record<string, unknown>;
  overlapping_events_explanation: string;
  kpis: {
    currency: string;
    horizon_days: number;
    revenue_at_risk: number;
    projected_revenue_saved: number;
    realized_loss_no_action: number;
    incremental_cost: number;
    net_margin_effect: number;
    total_co2_kg_no_action: number;
    total_co2_kg_action: number;
    products_at_risk_count: number;
    total_products_count: number;
    open_shortages_count: number;
    exposed_orders_count: number;
  };
  product_runways: ProductRunway[];
  component_shortages: ComponentShortage[];
  weekly_heatmap: WeeklyHeatmapCell[];
  exposed_orders: OrderExposure[];
  network_graph: {
    nodes: Array<{
      id: string;
      label: string;
      type: string;
      status: string;
      city?: string;
      lat?: number;
      lng?: number;
    }>;
    edges: Array<{
      from: string;
      to: string;
      label: string;
      affected: boolean;
    }>;
  };
  gantt_timeline: Array<{
    id: string;
    label: string;
    kind: string;
    start: string;
    end: string;
    target: string;
    detail: string;
  }>;
  supplier_health: Array<{
    code: string;
    name: string;
    city: string;
    country: string;
    lat: number;
    lng: number;
    coordinate_source?: string;
    served_warehouses?: string[];
    status: string;
    effective_capacity_pct: number;
    otd_score: number;
    quality_score: number;
    cost_score: number;
    capacity_headroom: number;
    lead_time_days: number;
    resilience_score: number;
  }>;
  warehouses?: Array<{
    code: string;
    name: string;
    city: string;
    country: string;
    lat: number;
    lng: number;
    coordinate_source?: string;
    sku_count?: number;
    total_stock?: number;
  }>;
  risk_thresholds: Record<string, string>;
  active_decisions_applied: number;
}

export interface DecisionRecord {
  id: string;
  scenario_id: string;
  scenario_version: number;
  shortage_key: string;
  option_code: string;
  option_label: string;
  action_type: string;
  supplier_code?: string | null;
  source_warehouse?: string | null;
  target_warehouse: string;
  sku: string;
  qty: number;
  transport_mode: "road" | "air" | "sea" | "none";
  computed_cost: number;
  computed_margin_effect: number;
  computed_co2_kg: number;
  computed_delivery_date?: string | null;
  required_role: "planner" | "manager";
  status: "proposed" | "pending_manager" | "approved" | "rejected" | "undone" | "stale";
  reason: string;
  created_by: string;
  approved_by?: string | null;
  parent_decision_id?: string | null;
  created_at: string;
}

export type InspectorTarget =
  | { kind: "briefing" }
  | { kind: "runway"; runway: ProductRunway }
  | { kind: "shortage"; shortage: ComponentShortage }
  | { kind: "order"; order: OrderExposure }
  | { kind: "supplier"; supplierCode: string };

export type UniversalDatasetKind = "sales" | "inventory" | "suppliers";

export interface UniversalDatasetSlotMeta {
  kind: UniversalDatasetKind;
  source: "uploaded" | "default";
  filename?: string;
  file_hash?: string;
  row_count: number;
  columns: string[];
  mapping: Record<string, string>;
  missing_required: string[];
  required_fields: string[];
  optional_fields: string[];
  updated_at?: string;
}

export interface UniversalDatasetModelInfo {
  status: "trained" | "no_data";
  model_type: string;
  fallback_used: boolean;
  warning: string | null;
  mae: number;
  history_days: number;
  train_rows: number;
  test_rows: number;
  cache_key: string;
  actual_vs_predicted: Array<{
    date: string;
    product: string;
    location: string;
    actual: number;
    predicted: number;
  }>;
  predicted_daily_by_key: Record<string, number>;
}

export interface UniversalRiskRow {
  product: string;
  location: string;
  current_stock: number;
  predicted_daily_demand: number;
  projected_period_demand: number;
  days_of_stock: number;
  shortfall_units: number;
  delivery_impact: string;
  risk_level: "critical" | "high" | "ok";
  supplier_name: string | null;
  supplier_disrupted: boolean;
}

export interface UniversalAlternateSupplier {
  supplier: string;
  reliability: number;
  lead_time_days: number;
  cost: number;
  status: string;
  score: number;
  norm_inv_lead_time: number;
  norm_inv_cost: number;
}

export interface UniversalReallocationSuggestion {
  product: string;
  from_location: string;
  to_location: string;
  suggested_qty: number;
  source_surplus_qty: number;
}

export interface UniversalRecommendation {
  key: string;
  type: "alternate_supplier" | "reallocation";
  product: string;
  location: string;
  action_label: string;
  qty: number;
  supplier?: string;
  from_location?: string;
  score?: number;
  lead_time_days?: number;
  unit_cost?: number;
  reliability?: number;
  estimated_cost?: number;
  decision_status: "pending" | "approved" | "rejected";
  decided_at?: string | null;
}

export interface UniversalDisruptionAnalysis {
  disrupted_supplier: string | null;
  disruption_days: number;
  available_suppliers: string[];
  datasets: Record<UniversalDatasetKind, UniversalDatasetSlotMeta>;
  model: UniversalDatasetModelInfo;
  risk_table: UniversalRiskRow[];
  ranked_alternate_suppliers: UniversalAlternateSupplier[];
  reallocation_suggestions: UniversalReallocationSuggestion[];
  recommendations: UniversalRecommendation[];
}
