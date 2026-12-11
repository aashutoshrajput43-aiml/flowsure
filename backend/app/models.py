from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


Role = Literal["planner", "manager", "supplier", "admin"]
RiskLevel = Literal["Critical", "High", "Medium", "Low"]
DecisionStatus = Literal[
    "proposed", "pending_manager", "approved", "rejected", "undone", "stale"
]


class UserOut(BaseModel):
    id: str
    org_id: str
    email: str
    name: str
    role: Role
    supplier_id: Optional[str] = None
    is_demo_org: bool = False


class LoginRequest(BaseModel):
    email: str
    password: str


class DemoSwitchRequest(BaseModel):
    role: Role
    supplier_id: Optional[str] = None


class ScenarioEvent(BaseModel):
    id: str
    preset_type: str = "labour_strike"
    title: str
    start_date: str
    duration_days: int = Field(ge=1, le=90)
    affected_type: Literal["supplier", "warehouse", "route", "component", "demand"]
    affected_code: str
    capacity_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    cost_multiplier: float = Field(default=1.0, ge=0.5, le=5.0)
    demand_multiplier: float = Field(default=1.0, ge=0.5, le=4.0)
    notes: str = ""


class RegisterRequest(BaseModel):
    org_name: str
    name: str
    email: str
    password: str


class ManualStockEntryRequest(BaseModel):
    sku: str
    warehouse_code: str = "WH-MAIN"
    on_hand_qty: float = Field(ge=0)
    daily_demand: float = Field(gt=0)
    start_date: str
    safety_stock_qty: Optional[float] = Field(default=None, ge=0)
    unit_cost: Optional[float] = Field(default=None, ge=0)
    selling_price: Optional[float] = Field(default=None, ge=0)
    product_name: Optional[str] = None


class ScenarioInput(BaseModel):
    id: Optional[str] = None
    name: str
    description: str = ""
    preset_type: str = "custom"
    horizon_start: str = "2026-10-01"
    horizon_days: int = Field(default=30, ge=7, le=90)
    events: list[ScenarioEvent] = Field(default_factory=list)
    demand_multiplier: float = Field(default=1.0, ge=0.5, le=4.0)
    parent_scenario_id: Optional[str] = None
    version: int = 1
    pinned_dataset_version: Optional[str] = None
    is_pinned: bool = False
    is_active: bool = False
    is_baseline: bool = False


class DailyStockPoint(BaseModel):
    date: str
    opening_stock: float
    arrivals: float
    demand: float
    fulfilled_demand: float
    unfulfilled_demand: float
    closing_stock: float
    safety_stock: float
    status: Literal["healthy", "safety_breach", "shortage"]
    action_opening_stock: float
    action_arrivals: float
    action_fulfilled_demand: float
    action_unfulfilled_demand: float
    action_closing_stock: float
    action_status: Literal["healthy", "safety_breach", "shortage"]


class OrderExposure(BaseModel):
    order_ref: str
    customer_name: str
    warehouse_code: str
    sku: str
    product_name: str
    qty: float
    due_date: str
    priority: Literal["critical", "high", "standard"]
    unit_price: float
    revenue: float
    days_late_no_action: int
    late_units_no_action: float
    days_late_with_action: int
    late_units_with_action: float
    penalty_cost_no_action: float
    penalty_cost_with_action: float
    explaining_component: Optional[str] = None


class ProductRunway(BaseModel):
    sku: str
    name: str
    warehouse_code: str
    warehouse_name: str
    unit: str
    current_stock: float
    safety_stock: float
    avg_daily_demand: float
    days_of_stock: float
    risk_level: RiskLevel
    safety_breach_date: Optional[str] = None
    last_units_consumed_date: Optional[str] = None
    first_unfulfilled_demand_date: Optional[str] = None
    no_stockout_label: Optional[str] = None
    action_first_unfulfilled_date: Optional[str] = None
    action_no_stockout_label: Optional[str] = None
    total_unfulfilled_units: float
    action_unfulfilled_units: float
    exposed_revenue: float
    projected_saved_revenue: float
    affected_orders: list[str] = Field(default_factory=list)
    dependent_components: list[str] = Field(default_factory=list)
    series: list[DailyStockPoint] = Field(default_factory=list)


class ExplanationEvidence(BaseModel):
    shortage_key: str
    component_sku: str
    warehouse_code: str
    shortfall_qty: float
    constraints_quoted: list[str]
    solver_method: str
    preference_influence: dict[str, float]
    emissions_basis: str
    linked_records: list[dict[str, str]]


class DecisionOption(BaseModel):
    option_code: str
    option_label: str
    action_type: Literal[
        "transfer",
        "activate_backup",
        "expedite",
        "allocate_priority",
        "do_nothing",
        "policy_safety_stock",
    ]
    is_policy_recommendation: bool = False
    supplier_code: Optional[str] = None
    supplier_name: Optional[str] = None
    source_warehouse: Optional[str] = None
    target_warehouse: str
    sku: str
    qty: float
    lot_size: int = 1
    transport_mode: Literal["road", "air", "sea", "none"]
    expected_delivery_date: Optional[str] = None
    late_units: float
    incremental_cost: float
    margin_effect: float
    co2_kg: float
    confidence: Literal["High", "Medium", "Low"]
    confidence_basis: str
    required_role: Literal["planner", "manager"]
    objective_weights: dict[str, float]
    why_this: str
    evidence: ExplanationEvidence
    feasible: bool = True


class ComponentShortage(BaseModel):
    shortage_key: str
    component_sku: str
    component_name: str
    warehouse_code: str
    warehouse_name: str
    last_units_consumed_date: Optional[str] = None
    first_shortage_date: str
    shortfall_qty: float
    risk_level: RiskLevel
    single_point_of_failure: bool
    affected_products: list[str]
    affected_orders: list[str]
    explaining_suppliers: list[str]
    options: list[DecisionOption] = Field(default_factory=list)


class WeeklyHeatmapCell(BaseModel):
    sku: str
    product_name: str
    warehouse_code: str
    week_label: str
    week_start: str
    min_closing_stock: float
    unfulfilled_units: float
    safety_breaches: int
    risk_level: RiskLevel


class SimulationKPIs(BaseModel):
    currency: str
    horizon_days: int
    revenue_at_risk: float
    projected_revenue_saved: float
    realized_loss_no_action: float
    incremental_cost: float
    net_margin_effect: float
    total_co2_kg_no_action: float
    total_co2_kg_action: float
    products_at_risk_count: int
    total_products_count: int
    open_shortages_count: int
    exposed_orders_count: int


class SimulationResult(BaseModel):
    workspace_stage: Literal["empty", "coverage_only", "populated"] = "empty"
    is_demo_org: bool = False
    needs_prices: bool = False
    needs_order_dates: bool = False
    is_pinned_snapshot: bool = False
    pinned_dataset_version: Optional[str] = None
    last_sync_at: Optional[str] = None
    data_sources: list[dict[str, Any]] = Field(default_factory=list)
    dataset_version: str
    model_version: str
    random_seed: int
    scenario: ScenarioInput
    horizon_label: str
    briefing_headline: str
    briefing_subtext: str
    briefing_evidence: dict[str, Any]
    overlapping_events_explanation: str
    kpis: SimulationKPIs
    product_runways: list[ProductRunway]
    component_shortages: list[ComponentShortage]
    weekly_heatmap: list[WeeklyHeatmapCell]
    exposed_orders: list[OrderExposure]
    network_graph: dict[str, Any]
    gantt_timeline: list[dict[str, Any]]
    supplier_health: list[dict[str, Any]]
    warehouses: list[dict[str, Any]] = Field(default_factory=list)
    risk_thresholds: dict[str, Any]
    active_decisions_applied: int


class DecisionSubmitRequest(BaseModel):
    scenario_id: str
    scenario_version: int
    shortage_key: str
    option_code: str
    option_label: str
    action_type: str
    supplier_code: Optional[str] = None
    source_warehouse: Optional[str] = None
    target_warehouse: str
    sku: str
    qty: float = Field(ge=0)
    transport_mode: Literal["road", "air", "sea", "none"] = "road"
    reason: str = ""
    idempotency_key: Optional[str] = None


class DecisionActionRequest(BaseModel):
    reason: str = ""
    idempotency_key: Optional[str] = None


class DecisionModifyRequest(BaseModel):
    supplier_code: Optional[str] = None
    source_warehouse: Optional[str] = None
    qty: float = Field(ge=0)
    transport_mode: Literal["road", "air", "sea", "none"] = "road"
    reason: str = ""


class DeterministicFixtureRequest(BaseModel):
    initial_stock: float = 100.0
    daily_demand: float = 20.0
    start_date: str = "2026-10-01"
    horizon_days: int = 12
    transfer_qty: float = 0.0
    transfer_arrival_date: str = "2026-10-06"


BusinessType = Literal[
    "retail shop",
    "wholesaler/distributor",
    "manufacturer",
    "restaurant/food",
    "pharmacy",
    "agriculture",
    "e-commerce",
    "service",
    "unknown",
]


class BusinessProfileSchema(BaseModel):
    id: Optional[str] = None
    name: str = "Primary Business"
    businessType: BusinessType = "unknown"
    sector: str = "general supply"
    scale: Literal["small", "medium", "large"] = "small"
    city_region: Optional[str] = None
    typical_items: list[str] = Field(default_factory=list)
    perishable: bool = False
    seasonal: bool = False
    regulated: bool = False
    made_from_components: bool = False
    summary_line: str = ""
    is_default: bool = False
    is_user_edited: bool = False


class BusinessProfileUpsertRequest(BaseModel):
    id: Optional[str] = None
    name: Optional[str] = None
    businessType: Optional[BusinessType] = None
    sector: Optional[str] = None
    scale: Optional[Literal["small", "medium", "large"]] = None
    city_region: Optional[str] = None
    typical_items: Optional[list[str]] = None
    perishable: Optional[bool] = None
    seasonal: Optional[bool] = None
    regulated: Optional[bool] = None
    made_from_components: Optional[bool] = None
    summary_line: Optional[str] = None
    is_default: Optional[bool] = None


ProblemTypeLabel = Literal[
    "supplier stopped",
    "late delivery",
    "price increase",
    "demand spike/festival rush",
    "stock running out",
    "quality/expiry",
    "transport/port issue",
    "cash shortage for purchasing",
    "order deadline question",
]


class ProblemQuantitiesSchema(BaseModel):
    requested_qty: Optional[float] = None
    on_hand_qty: Optional[float] = None
    daily_usage: Optional[float] = None
    unit: str = "units"


class ProblemDatesSchema(BaseModel):
    deadline_date: Optional[str] = None
    deadline_label: Optional[str] = None
    days_until_stockout_hint: Optional[float] = None
    duration_days: Optional[int] = None


class ProblemExtractionSchema(BaseModel):
    language: Literal["en", "hi", "hinglish"] = "en"
    translated_english: str = ""
    problemType: ProblemTypeLabel = "stock running out"
    items: list[str] = Field(default_factory=list)
    supplier: Optional[str] = None
    quantities: ProblemQuantitiesSchema = Field(default_factory=ProblemQuantitiesSchema)
    dates: ProblemDatesSchema = Field(default_factory=ProblemDatesSchema)
    location: Optional[str] = None
    severity: Optional[Literal["critical", "high", "medium", "low", "full_stop", "partial"]] = None
