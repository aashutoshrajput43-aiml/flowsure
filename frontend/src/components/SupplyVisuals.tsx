"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import "leaflet/dist/leaflet.css";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatShortDate } from "@/lib/i18n";
import type { Locale, ProductRunway, SimulationResult, WeeklyHeatmapCell } from "@/lib/types";

/* 1. Before / After Inventory Chart (brick dashed no-action vs evergreen solid action) */
export function BeforeAfterInventoryChart({
  runway,
  locale,
}: {
  runway: ProductRunway;
  locale: Locale;
}) {
  const [showTable, setShowTable] = useState(false);
  const data = runway.series.map((pt) => ({
    date: formatShortDate(pt.date, locale),
    rawDate: pt.date,
    noAction: pt.closing_stock,
    withAction: pt.action_closing_stock,
    safetyStock: pt.safety_stock,
  }));

  return (
    <div className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--ink)]">
            Before / After Inventory Trajectory — {runway.sku} ({runway.warehouse_code})
          </h3>
          <p className="text-[11px] text-[var(--ink-muted)]">
            Brick dashed = Without action · Forest solid = With action · Amber dotted = Safety stock ({runway.safety_stock}u)
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowTable((v) => !v)}
          className="rounded-[6px] border border-[var(--border)] px-2 py-1 text-[11px] text-[var(--ink-muted)] hover:text-[var(--ink)]"
        >
          {showTable ? "Hide table" : "Accessible table"}
        </button>
      </div>

      <div className="h-64 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 12, right: 92, left: 4, bottom: 4 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="2 3" />
            <XAxis dataKey="date" tick={{ fontSize: 11, fill: "var(--ink-muted)" }} />
            <YAxis unit="u" tick={{ fontSize: 11, fill: "var(--ink-muted)" }} />
            <Tooltip
              formatter={(value: unknown, name: unknown) => [`${String(value)} units`, String(name)]}
              contentStyle={{
                backgroundColor: "var(--bg-panel)",
                border: "1px solid var(--border)",
                borderRadius: "6px",
                fontSize: "12px",
              }}
            />
            {data[0] && (
              <ReferenceLine
                x={data[0].date}
                stroke="var(--ink-muted)"
                strokeWidth={1.2}
                label={{ value: "Start", position: "insideTopLeft", fill: "var(--ink-muted)", fontSize: 10 }}
              />
            )}
            <ReferenceLine
              y={runway.safety_stock}
              stroke="var(--amber)"
              strokeDasharray="3 3"
              label={{ value: `Safety (${runway.safety_stock}u)`, position: "insideTopRight", fill: "var(--amber)", fontSize: 10 }}
            />
            <Line
              type="monotone"
              dataKey="noAction"
              name="Without action"
              stroke="var(--brick)"
              strokeWidth={2}
              strokeDasharray="5 4"
              dot={false}
              isAnimationActive={false}
              label={({ index, x, y }: { index?: number; x?: number; y?: number }) =>
                index === data.length - 1 && x != null && y != null ? (
                  <text x={x + 6} y={y + 3} fill="var(--brick)" fontSize={10} fontWeight={600}>
                    Without action
                  </text>
                ) : (
                  <g />
                )
              }
            />
            <Line
              type="monotone"
              dataKey="withAction"
              name="With action"
              stroke="var(--evergreen)"
              strokeWidth={2.5}
              dot={false}
              isAnimationActive={false}
              label={({ index, x, y }: { index?: number; x?: number; y?: number }) =>
                index === data.length - 1 && x != null && y != null ? (
                  <text x={x + 6} y={y - 6} fill="var(--evergreen)" fontSize={10} fontWeight={600}>
                    With action
                  </text>
                ) : (
                  <g />
                )
              }
            />
          </LineChart>
        </ResponsiveContainer>
      </div>

      {showTable && (
        <div className="mt-3 max-h-48 overflow-y-auto border-t border-[var(--border)] pt-2">
          <table className="w-full text-left text-[11px] font-mono-tabular">
            <thead>
              <tr className="border-b border-[var(--border)] text-[var(--ink-muted)]">
                <th className="py-1">Date</th>
                <th className="py-1 text-right">No Action Closing</th>
                <th className="py-1 text-right">With Action Closing</th>
                <th className="py-1 text-right">Safety Stock</th>
              </tr>
            </thead>
            <tbody>
              {data.map((d) => (
                <tr key={d.rawDate} className="border-b border-[var(--border)]/50">
                  <td className="py-1">{d.rawDate}</td>
                  <td className="py-1 text-right text-[var(--brick)]">{d.noAction}</td>
                  <td className="py-1 text-right text-[var(--evergreen)]">{d.withAction}</td>
                  <td className="py-1 text-right">{d.safetyStock}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/* 2. Selectable Product × Week Risk Heatmap */
export function ProductWeekHeatmap({
  cells,
  onSelectCell,
}: {
  cells: WeeklyHeatmapCell[];
  onSelectCell: (cell: WeeklyHeatmapCell) => void;
}) {
  const rowsMap = new Map<string, { label: string; cells: WeeklyHeatmapCell[] }>();
  for (const c of cells) {
    const k = `${c.warehouse_code}:${c.sku}`;
    if (!rowsMap.has(k)) {
      rowsMap.set(k, { label: `${c.sku} (${c.warehouse_code})`, cells: [] });
    }
    rowsMap.get(k)!.cells.push(c);
  }
  const allRows = Array.from(rowsMap.entries()).sort((a, b) => {
    const aUnf = a[1].cells.reduce((s, c) => s + Number(c.unfulfilled_units || 0), 0);
    const bUnf = b[1].cells.reduce((s, c) => s + Number(c.unfulfilled_units || 0), 0);
    if (bUnf !== aUnf) return bUnf - aUnf;
    const aMin = Math.min(...a[1].cells.map((c) => Number(c.min_closing_stock || 0)));
    const bMin = Math.min(...b[1].cells.map((c) => Number(c.min_closing_stock || 0)));
    return aMin - bMin;
  });
  const rows = allRows.slice(0, 10);
  const weekLabels = rows[0]?.[1].cells.map((c) => c.week_label) ?? [];

  return (
    <div className="border border-[var(--border)] bg-[var(--bg-panel)] p-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--ink)]">
            Product × Week Risk Heatmap
          </h3>
          <p className="text-[11px] text-[var(--ink-muted)]">
            Select any week cell to drill into unfulfilled demand and safety-buffer breaches.
          </p>
        </div>
        {allRows.length > 10 && (
          <span className="font-mono-tabular text-[10px] text-[var(--ink-muted)]">
            Top 10 of {allRows.length} SKU-locations
          </span>
        )}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="border-b border-[var(--border)] text-[var(--ink-muted)]">
              <th className="py-1.5 pr-3 text-left font-medium">SKU / Warehouse</th>
              {weekLabels.map((w) => (
                <th key={w} className="px-2 py-1.5 text-center font-mono-tabular font-medium">
                  {w}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(([k, r]) => (
              <tr key={k} className="border-b border-[var(--border)]/60">
                <td className="py-2 pr-3 font-mono-tabular font-semibold">{r.label}</td>
                {r.cells.map((c) => {
                  const style =
                    c.risk_level === "Critical"
                      ? "hatch-shortage border-[var(--brick)] text-[var(--brick)]"
                      : c.risk_level === "High"
                      ? "bg-[var(--brick-soft)] border-[var(--brick)] text-[var(--brick)]"
                      : c.risk_level === "Medium"
                      ? "hatch-caution border-[var(--amber)] text-[var(--amber)]"
                      : "bg-[var(--evergreen-soft)] border-[var(--evergreen)]/40 text-[var(--evergreen)]";
                  return (
                    <td key={c.week_start} className="p-1">
                      <button
                        type="button"
                        onClick={() => onSelectCell(c)}
                        className={`w-full border px-2 py-1.5 text-center font-mono-tabular text-[11px] font-semibold hover:ring-1 hover:ring-[var(--petrol)] ${style}`}
                      >
                        <div>{c.risk_level}</div>
                        <div className="text-[10px] font-normal">
                          {c.unfulfilled_units > 0 ? `-${c.unfulfilled_units}u` : `min ${c.min_closing_stock}u`}
                        </div>
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/* 3. Disruption Network DAG (Supplier -> Component -> Subassembly -> Product -> Order) */
export function DisruptionNetworkGraph({
  graph,
  onSelectNode,
}: {
  graph: SimulationResult["network_graph"];
  onSelectNode: (nodeId: string, type: string) => void;
}) {
  const pickTopNodes = (list: typeof graph.nodes, limit = 8) =>
    [...list]
      .sort((a, b) => {
        const aBad = a.status === "disrupted" || a.status === "shortage" || a.status === "late" ? 1 : 0;
        const bBad = b.status === "disrupted" || b.status === "shortage" || b.status === "late" ? 1 : 0;
        return bBad - aBad;
      })
      .slice(0, limit);

  const suppliers = pickTopNodes(graph.nodes.filter((n) => n.type === "supplier"), 8);
  const comps = pickTopNodes(graph.nodes.filter((n) => n.type === "component" || n.type === "subassembly"), 8);
  const prods = pickTopNodes(graph.nodes.filter((n) => n.type === "finished_product"), 8);
  const orders = pickTopNodes(graph.nodes.filter((n) => n.type === "order"), 8);

  const columns = [
    { title: "Suppliers", nodes: suppliers, x: 20 },
    { title: "Components & Subassemblies", nodes: comps, x: 270 },
    { title: "Finished Products", nodes: prods, x: 540 },
    { title: "Customer Orders", nodes: orders, x: 780 },
  ];

  const posMap = new Map<string, { x: number; y: number; w: number; h: number }>();
  columns.forEach((col) => {
    col.nodes.forEach((n, idx) => {
      const y = 44 + idx * 54;
      posMap.set(n.id, { x: col.x, y, w: 200, h: 38 });
    });
  });

  const maxRows = Math.max(...columns.map((c) => c.nodes.length), 4);
  const svgHeight = Math.max(320, 60 + maxRows * 54);

  return (
    <div className="border border-[var(--border)] bg-[var(--bg-panel)] p-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--ink)]">
            Cascading BOM & Order Exposure Network
          </h3>
          <p className="text-[11px] text-[var(--ink-muted)]">
            Brick traces show disrupted supplier path into shared components, pumps, and late customer orders. Unrelated Valve line remains green/clear.
          </p>
        </div>
      </div>

      <div className="overflow-x-auto">
        <svg
          viewBox={`0 0 1000 ${svgHeight}`}
          className="min-w-[860px] w-full"
          role="img"
          aria-label="Supply chain dependency graph highlighting disrupted suppliers and affected orders"
        >
          {columns.map((col) => (
            <text
              key={col.title}
              x={col.x}
              y={22}
              fill="var(--ink-muted)"
              fontSize="11"
              fontWeight="600"
            >
              {col.title.toUpperCase()}
            </text>
          ))}

          {graph.edges.map((e, idx) => {
            const p1 = posMap.get(e.from);
            const p2 = posMap.get(e.to);
            if (!p1 || !p2) return null;
            const x1 = p1.x + p1.w;
            const y1 = p1.y + p1.h / 2;
            const x2 = p2.x;
            const y2 = p2.y + p2.h / 2;
            const mx = (x1 + x2) / 2;
            return (
              <path
                key={`${e.from}-${e.to}-${idx}`}
                d={`M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`}
                fill="none"
                stroke={e.affected ? "var(--brick)" : "var(--border-strong)"}
                strokeWidth={e.affected ? 2.2 : 1}
                strokeDasharray={e.affected ? undefined : "3 3"}
                opacity={e.affected ? 0.95 : 0.65}
              />
            );
          })}

          {graph.nodes.map((n) => {
            const pos = posMap.get(n.id);
            if (!pos) return null;
            const isBad = n.status === "disrupted" || n.status === "shortage" || n.status === "late";
            const stroke = isBad ? "var(--brick)" : "var(--border-strong)";
            const fill = isBad ? "var(--brick-soft)" : "var(--bg-elevated)";
            return (
              <g
                key={n.id}
                className="cursor-pointer"
                onClick={() => onSelectNode(n.id, n.type)}
              >
                <rect
                  x={pos.x}
                  y={pos.y}
                  width={pos.w}
                  height={pos.h}
                  rx={3}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={isBad ? 1.8 : 1}
                />
                <text
                  x={pos.x + 8}
                  y={pos.y + 15}
                  fill={isBad ? "var(--brick)" : "var(--ink)"}
                  fontSize="10.5"
                  fontWeight="600"
                  fontFamily="var(--font-mono)"
                >
                  {n.id} {isBad ? "!" : ""}
                </text>
                <text
                  x={pos.x + 8}
                  y={pos.y + 29}
                  fill="var(--ink-muted)"
                  fontSize="9.5"
                >
                  {n.label.slice(0, 28)}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

type WarehousePinInput =
  | string
  | {
      code: string;
      name: string;
      city?: string;
      country?: string;
      lat: number;
      lng: number;
      coordinate_source?: string;
      sku_count?: number;
      total_stock?: number;
    };

type ResolvedWarehousePin = {
  code: string;
  name: string;
  city: string;
  country: string;
  lat: number;
  lng: number;
  coordinate_source: string;
  sku_count?: number;
  total_stock?: number;
};

const FALLBACK_HUB_COORDS: Array<[string, { city: string; country: string; lat: number; lng: number }]> = [
  ["wh-pune", { city: "Pune", country: "India", lat: 18.5204, lng: 73.8567 }],
  ["wh-blr", { city: "Bengaluru", country: "India", lat: 12.9716, lng: 77.5946 }],
  ["wh-main", { city: "Mumbai", country: "India", lat: 19.076, lng: 72.8777 }],
  ["delhi", { city: "Delhi", country: "India", lat: 28.6139, lng: 77.209 }],
  ["mumbai", { city: "Mumbai", country: "India", lat: 19.076, lng: 72.8777 }],
  ["bengaluru", { city: "Bengaluru", country: "India", lat: 12.9716, lng: 77.5946 }],
  ["bangalore", { city: "Bengaluru", country: "India", lat: 12.9716, lng: 77.5946 }],
  ["pune", { city: "Pune", country: "India", lat: 18.5204, lng: 73.8567 }],
  ["chennai", { city: "Chennai", country: "India", lat: 13.0827, lng: 80.2707 }],
  ["hyderabad", { city: "Hyderabad", country: "India", lat: 17.385, lng: 78.4867 }],
  ["kolkata", { city: "Kolkata", country: "India", lat: 22.5726, lng: 88.3639 }],
  ["ahmedabad", { city: "Ahmedabad", country: "India", lat: 23.0225, lng: 72.5714 }],
  ["indore", { city: "Indore", country: "India", lat: 22.7196, lng: 75.8577 }],
  ["rau", { city: "Rau, Indore", country: "India", lat: 22.6376, lng: 75.8054 }],
  ["pithampur", { city: "Pithampur", country: "India", lat: 22.6056, lng: 75.6939 }],
];

function coordBadgeLabel(src?: string): string {
  if (src === "exact") return "CSV/DB Coords";
  if (src === "city_match") return "City Pin";
  if (src === "geocoded") return "Geocoded";
  if (src === "country_match") return "Country Pin";
  return "Approx. Pin";
}

function validLatLng(lat: unknown, lng: unknown): boolean {
  return (
    typeof lat === "number" &&
    typeof lng === "number" &&
    Number.isFinite(lat) &&
    Number.isFinite(lng) &&
    !(Math.abs(lat) < 1e-6 && Math.abs(lng) < 1e-6) &&
    lat >= -90 &&
    lat <= 90 &&
    lng >= -180 &&
    lng <= 180
  );
}

/* 4. Geographic Supplier & Warehouse Map (Leaflet + OpenStreetMap / Mapbox + fallback) */
export function GeographicNetworkMap({
  suppliers,
  warehouses = [],
  mapboxToken = null,
  onSelectSupplier,
}: {
  suppliers: SimulationResult["supplier_health"];
  warehouses?: WarehousePinInput[];
  mapboxToken?: string | null;
  onSelectSupplier: (code: string) => void;
}) {
  const mapRef = useRef<HTMLDivElement | null>(null);
  const leafletMapRef = useRef<{
    fitBounds: (b: unknown, opts?: unknown) => void;
    flyTo: (latlng: [number, number], zoom: number, opts?: unknown) => void;
    invalidateSize: () => void;
    remove: () => void;
  } | null>(null);
  const boundsRef = useRef<unknown>(null);
  const markerLookupRef = useRef<Map<string, { openPopup: () => void; lat: number; lng: number }>>(new Map());
  const [leafletFailed, setLeafletFailed] = useState(false);

  const resolvedWarehouses = useMemo<ResolvedWarehousePin[]>(() => {
    return warehouses.map((w) => {
      if (typeof w !== "string" && validLatLng(w.lat, w.lng)) {
        return {
          code: w.code,
          name: w.name || w.code,
          city: w.city || w.name || w.code,
          country: w.country || "India",
          lat: w.lat,
          lng: w.lng,
          coordinate_source: w.coordinate_source || "exact",
          sku_count: w.sku_count,
          total_stock: w.total_stock,
        };
      }
      const code = typeof w === "string" ? w : w.code;
      const low = code.toLowerCase();
      for (const [k, info] of FALLBACK_HUB_COORDS) {
        if (low.includes(k)) {
          return {
            code,
            name: code,
            city: info.city,
            country: info.country,
            lat: info.lat,
            lng: info.lng,
            coordinate_source: "city_match",
          };
        }
      }
      return {
        code,
        name: code,
        city: code,
        country: "India",
        lat: 21.1458,
        lng: 79.0882,
        coordinate_source: "estimated",
      };
    });
  }, [warehouses]);

  const validSuppliers = useMemo(
    () => suppliers.filter((s) => validLatLng(s.lat, s.lng)),
    [suppliers]
  );

  const whKey = resolvedWarehouses.map((w) => `${w.code}:${w.lat.toFixed(4)},${w.lng.toFixed(4)}`).join("|");
  const supKey = validSuppliers
    .map((s) => `${s.code}:${s.lat.toFixed(4)},${s.lng.toFixed(4)}:${s.status}:${(s.served_warehouses || []).join(",")}`)
    .join("|");

  function focusPin(key: string, lat: number, lng: number) {
    const map = leafletMapRef.current;
    if (map) {
      map.flyTo([lat, lng], 7, { duration: 0.55 });
    }
    const marker = markerLookupRef.current.get(key);
    if (marker) {
      marker.openPopup();
    }
  }

  function resetBounds() {
    if (leafletMapRef.current && boundsRef.current) {
      leafletMapRef.current.fitBounds(boundsRef.current, { padding: [38, 38], maxZoom: 10 });
    }
  }

  useEffect(() => {
    let active = true;
    markerLookupRef.current.clear();

    async function initMap() {
      if (!mapRef.current) return;
      try {
        const L = (await import("leaflet")).default;
        if (!active || !mapRef.current) return;

        const allPoints: Array<[number, number]> = [
          ...resolvedWarehouses.map((w): [number, number] => [w.lat, w.lng]),
          ...validSuppliers.map((s): [number, number] => [s.lat, s.lng]),
        ];
        const centerLat = allPoints[0]?.[0] ?? 21.1458;
        const centerLng = allPoints[0]?.[1] ?? 79.0882;

        const map = L.map(mapRef.current, { zoomControl: true, attributionControl: true }).setView(
          [centerLat, centerLng],
          5
        );
        leafletMapRef.current = map;

        if (mapboxToken) {
          L.tileLayer(
            `https://api.mapbox.com/styles/v1/mapbox/light-v11/tiles/{z}/{x}/{y}?access_token=${mapboxToken}`,
            { maxZoom: 18, attribution: "© Mapbox © OpenStreetMap" }
          ).addTo(map);
        } else {
          L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
            maxZoom: 18,
            attribution: "© OpenStreetMap contributors",
          }).addTo(map);
        }

        const whByKey = new Map<string, ResolvedWarehousePin>();
        resolvedWarehouses.forEach((w) => {
          whByKey.set(w.code.toLowerCase(), w);
          whByKey.set(w.name.toLowerCase(), w);

          const marker = L.circleMarker([w.lat, w.lng], {
            radius: 9,
            color: "#ffffff",
            weight: 2.5,
            fillColor: "#0E4F5C",
            fillOpacity: 0.96,
          })
            .bindTooltip(w.name, { direction: "top", offset: [0, -8] })
            .bindPopup(
              `<b>Warehouse: ${w.name}</b><br/>${w.city}, ${w.country}<br/>Coords: ${w.lat.toFixed(4)}, ${w.lng.toFixed(4)} (${coordBadgeLabel(w.coordinate_source)})${
                w.sku_count != null ? `<br/>SKUs: ${w.sku_count} · Stock: ${w.total_stock ?? 0}u` : ""
              }`
            )
            .addTo(map);
          markerLookupRef.current.set(`wh:${w.code}`, { openPopup: () => marker.openPopup(), lat: w.lat, lng: w.lng });
        });

        validSuppliers.forEach((s) => {
          const isDisrupted = s.status === "disrupted";
          const color = isDisrupted ? "#A23B32" : s.status === "qualified_inactive" ? "#9E6319" : "#276444";
          const marker = L.circleMarker([s.lat, s.lng], {
            radius: isDisrupted ? 9 : 7,
            color: "#ffffff",
            weight: 2,
            fillColor: color,
            fillOpacity: 0.92,
          })
            .bindTooltip(`${s.name} (${s.city})`, { direction: "top", offset: [0, -6] })
            .bindPopup(
              `<b>${s.code} — ${s.name}</b><br/>${s.city}, ${s.country}<br/>Coords: ${s.lat.toFixed(4)}, ${s.lng.toFixed(4)} (${coordBadgeLabel(s.coordinate_source)})<br/>Status: ${s.status} (${s.effective_capacity_pct}% cap)<br/>Resilience: ${s.resilience_score}/100`
            )
            .addTo(map);
          marker.on("click", () => onSelectSupplier(s.code));
          markerLookupRef.current.set(`sup:${s.code}`, { openPopup: () => marker.openPopup(), lat: s.lat, lng: s.lng });

          // Draw corridors only to the warehouses this supplier actually serves
          const targetPins: ResolvedWarehousePin[] = [];
          const servedList = s.served_warehouses || [];
          for (const targetName of servedList) {
            const hit = whByKey.get(targetName.toLowerCase());
            if (hit && !targetPins.some((p) => p.code === hit.code)) {
              targetPins.push(hit);
            }
          }
          if (targetPins.length === 0 && resolvedWarehouses.length > 0) {
            targetPins.push(resolvedWarehouses[0]);
          }

          targetPins.forEach((whTarget) => {
            L.polyline(
              [
                [s.lat, s.lng],
                [whTarget.lat, whTarget.lng],
              ],
              {
                color,
                weight: isDisrupted ? 2.5 : 1.5,
                dashArray: isDisrupted ? "6 4" : undefined,
                opacity: 0.78,
              }
            ).addTo(map);
          });
        });

        if (allPoints.length > 1) {
          const bounds = L.latLngBounds(allPoints);
          boundsRef.current = bounds;
          map.fitBounds(bounds, { padding: [38, 38], maxZoom: 10 });
        } else if (allPoints.length === 1) {
          map.setView(allPoints[0], 8);
        }

        setTimeout(() => {
          if (active) map.invalidateSize();
        }, 120);
      } catch {
        setLeafletFailed(true);
      }
    }

    initMap();
    return () => {
      active = false;
      if (leafletMapRef.current) {
        leafletMapRef.current.remove();
        leafletMapRef.current = null;
      }
    };
  }, [whKey, supKey, mapboxToken]);

  return (
    <div className="border border-[var(--border)] bg-[var(--bg-panel)] p-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--ink)]">
            Geographic Supplier & Warehouse Corridor Map
          </h3>
          <p className="text-[11px] text-[var(--ink-muted)]">
            Petrol = Warehouses ({resolvedWarehouses.length}) · Evergreen = Active suppliers · Brick dashed = Disrupted corridor · Amber = Backup
          </p>
        </div>
        <button
          type="button"
          onClick={resetBounds}
          className="rounded-[6px] border border-[var(--border)] px-2 py-1 text-[11px] text-[var(--ink-muted)] hover:border-[var(--petrol)] hover:text-[var(--ink)]"
        >
          Fit all pins
        </button>
      </div>

      {!leafletFailed ? (
        <div
          ref={mapRef}
          className="h-72 w-full border border-[var(--border)] bg-[var(--bg-elevated)]"
          aria-label="Interactive supplier and warehouse geographic map"
        />
      ) : (
        <div className="border border-[var(--border)] bg-[var(--bg-elevated)] p-3 text-xs">
          Map tile renderer unavailable offline — listing resolved coordinates below.
        </div>
      )}

      {/* Warehouse Pins */}
      {resolvedWarehouses.length > 0 && (
        <div className="mt-3">
          <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
            Warehouses / Hubs
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {resolvedWarehouses.map((w) => (
              <button
                key={w.code}
                type="button"
                onClick={() => focusPin(`wh:${w.code}`, w.lat, w.lng)}
                className="flex items-center justify-between border border-[var(--border)] px-2.5 py-2 text-left text-xs hover:border-[var(--petrol)]"
              >
                <div>
                  <div className="font-mono-tabular font-semibold">{w.name}</div>
                  <div className="text-[11px] text-[var(--ink-muted)]">
                    {w.city}, {w.country} ({w.lat.toFixed(2)}, {w.lng.toFixed(2)})
                  </div>
                </div>
                <span className="bg-[var(--petrol)]/15 px-1.5 py-0.5 text-[10px] font-semibold text-[var(--petrol)]">
                  {coordBadgeLabel(w.coordinate_source)}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Supplier Pins */}
      <div className="mt-3">
        <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
          Suppliers
        </div>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {validSuppliers.map((s) => (
            <button
              key={s.code}
              type="button"
              onClick={() => {
                focusPin(`sup:${s.code}`, s.lat, s.lng);
                onSelectSupplier(s.code);
              }}
              className="flex items-center justify-between border border-[var(--border)] px-2.5 py-2 text-left text-xs hover:border-[var(--petrol)]"
            >
              <div>
                <div className="font-mono-tabular font-semibold">{s.name}</div>
                <div className="text-[11px] text-[var(--ink-muted)]">
                  {s.city}, {s.country} ({s.lat.toFixed(2)}, {s.lng.toFixed(2)}) · {coordBadgeLabel(s.coordinate_source)}
                </div>
              </div>
              <span
                className={`px-1.5 py-0.5 text-[10px] font-semibold ${
                  s.status === "disrupted"
                    ? "bg-[var(--brick-soft)] text-[var(--brick)]"
                    : s.status === "qualified_inactive"
                    ? "bg-[var(--amber-soft)] text-[var(--amber)]"
                    : "bg-[var(--evergreen-soft)] text-[var(--evergreen)]"
                }`}
              >
                {s.effective_capacity_pct}% cap
              </span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

/* 5. Disruption Gantt Timeline & Inventory Gauges */
export function GanttAndGauges({
  simulation,
}: {
  simulation: SimulationResult;
}) {
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      {/* Disruption Gantt */}
      <div className="border border-[var(--border)] bg-[var(--bg-panel)] p-4">
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-[var(--ink)]">
          Disruption & Mitigation Gantt Timeline
        </h3>
        {simulation.gantt_timeline.length === 0 ? (
          <div className="text-xs text-[var(--ink-muted)]">No disruption events or delayed shipments in active scenario.</div>
        ) : (
          <div className="space-y-2.5">
            {simulation.gantt_timeline.map((g) => (
              <div key={g.id} className="border-b border-[var(--border)]/60 pb-2 text-xs">
                <div className="flex justify-between font-medium">
                  <span>{g.label}</span>
                  <span className="font-mono-tabular text-[11px] text-[var(--ink-muted)]">
                    {g.start} → {g.end}
                  </span>
                </div>
                <div className="mt-1 flex items-center justify-between text-[11px]">
                  <span className="font-mono-tabular text-[var(--ink-muted)]">{g.target}</span>
                  <span
                    className={
                      g.kind === "mitigation"
                        ? "font-semibold text-[var(--evergreen)]"
                        : "font-semibold text-[var(--brick)]"
                    }
                  >
                    {g.detail}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Product Inventory Gauges */}
      <div className="border border-[var(--border)] bg-[var(--bg-panel)] p-4">
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-[var(--ink)]">
          Product Inventory Gauges vs Safety Threshold
        </h3>
        <div className="space-y-3">
          {simulation.product_runways.map((r) => {
            const maxRef = Math.max(r.safety_stock * 2.5, r.current_stock, 100);
            const stockPct = Math.min(100, Math.round((r.current_stock / maxRef) * 100));
            const safetyPct = Math.min(100, Math.round((r.safety_stock / maxRef) * 100));
            return (
              <div key={`${r.warehouse_code}:${r.sku}`} className="text-xs">
                <div className="flex justify-between font-mono-tabular">
                  <span className="font-semibold">
                    {r.sku} ({r.warehouse_code})
                  </span>
                  <span>
                    {r.current_stock}u / Safety {r.safety_stock}u · {r.days_of_stock}d
                  </span>
                </div>
                <div className="relative mt-1 h-3 w-full border border-[var(--border)] bg-[var(--bg-elevated)]">
                  <div
                    className={`h-full ${
                      r.risk_level === "Critical" || r.risk_level === "High"
                        ? "bg-[var(--brick)]"
                        : r.risk_level === "Medium"
                        ? "bg-[var(--amber)]"
                        : "bg-[var(--evergreen)]"
                    }`}
                    style={{ width: `${stockPct}%` }}
                  />
                  <div
                    title={`Safety threshold: ${r.safety_stock}u`}
                    className="absolute inset-y-0 w-0.5 bg-[var(--ink)]"
                    style={{ left: `${safetyPct}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
