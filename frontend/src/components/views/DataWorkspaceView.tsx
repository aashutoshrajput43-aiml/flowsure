"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Download, Upload } from "lucide-react";
import { api, downloadBlankTemplate } from "@/lib/api";

export function DataWorkspaceView({
  onDataChanged,
  initialFile,
  hasUserData = true,
}: {
  onDataChanged: () => Promise<void>;
  initialFile?: File | null;
  hasUserData?: boolean;
}) {
  const [master, setMaster] = useState<Record<string, Array<Record<string, unknown>>> | null>(null);
  const [guide, setGuide] = useState<Record<string, { title: string; unlocks: string; notes: string }>>({});
  const [tab, setTab] = useState<"products" | "suppliers" | "inventory" | "bom" | "import">("import");

  // Import state
  const [entityKind, setEntityKind] = useState<"inventory" | "products" | "suppliers" | "bom" | "demand" | "orders">("inventory");
  const [dupPolicy, setDupPolicy] = useState<"error" | "keep_last">("error");
  const [file, setFile] = useState<File | null>(initialFile || null);

  useEffect(() => {
    if (initialFile) {
      setFile(initialFile);
      setTab("import");
    }
  }, [initialFile]);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<Record<string, unknown> | null>(null);
  const [importMsg, setImportMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  async function loadMaster() {
    const [data, g] = await Promise.all([api.getMasterData(), api.getTemplatesGuide()]);
    setMaster(data);
    setGuide(g);
  }

  useEffect(() => {
    loadMaster();
  }, []);

  async function handleSaveItem(row: Record<string, unknown>) {
    await api.updateItem(String(row.sku), {
      name: String(row.name),
      unit_cost: Number(row.unit_cost),
      selling_price: Number(row.selling_price),
      safety_stock_days: Number(row.safety_stock_days),
    });
    await loadMaster();
    await onDataChanged();
  }

  async function handleSaveSupplier(row: Record<string, unknown>) {
    await api.updateSupplier(String(row.code), {
      status: String(row.status),
      lead_time_days: Number(row.lead_time_days),
      otd_score: Number(row.otd_score),
    });
    await loadMaster();
    await onDataChanged();
  }

  async function handlePreviewImport() {
    if (!file) return;
    setImportMsg(null);
    const fd = new FormData();
    fd.append("entity_kind", entityKind);
    fd.append("duplicate_policy", dupPolicy);
    fd.append("column_mapping_json", JSON.stringify(mapping));
    fd.append("file", file);
    const res = await api.previewImport(fd);
    setPreview(res);
    if (res.suggested_mapping && Object.keys(mapping).length === 0) {
      setMapping(res.suggested_mapping as Record<string, string>);
    }
  }

  async function handleCommitImport() {
    if (!file) return;
    setImportMsg(null);
    const fd = new FormData();
    fd.append("entity_kind", entityKind);
    fd.append("duplicate_policy", dupPolicy);
    fd.append("column_mapping_json", JSON.stringify(mapping));
    fd.append("file", file);
    try {
      const res = await api.commitImport(fd);
      setImportMsg({
        kind: "ok",
        text: `Committed ${String(res.rows_committed)} rows into ${entityKind}. Simulation refreshed.`,
      });
      await loadMaster();
      await onDataChanged();
    } catch (e) {
      setImportMsg({
        kind: "err",
        text: `Import rejected — last valid dataset preserved intact. Error: ${(e as Error).message}`,
      });
    }
  }

  const items = master?.items || [];
  const suppliers = master?.suppliers || [];
  const inventory = master?.inventory || [];
  const bom = master?.bom_edges || [];

  const previewErrors = (preview?.errors || []) as Array<{ row: number; column: string; message: string }>;
  const previewRows = (preview?.preview_rows || []) as Array<Record<string, unknown>>;
  const previewHeaders = (preview?.headers || []) as string[];

  return (
    <div className="space-y-6">
      <header className="supply-card flex flex-wrap items-center justify-between gap-3 p-4 sm:p-5">
        <div>
          <h1 className="text-lg font-bold tracking-tight text-[var(--ink)]">Master Data &amp; Spreadsheet Import</h1>
          <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
            Editable workspace master tables &amp; validated CSV/XLSX snapshot import.
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5 text-xs">
          {(hasUserData
            ? [
                { id: "products", label: "Products & SKUs" },
                { id: "suppliers", label: "Suppliers" },
                { id: "inventory", label: "Inventory" },
                { id: "bom", label: "Multi-level BOM" },
                { id: "import", label: "CSV / XLSX Import" },
              ]
            : [{ id: "import", label: "CSV / XLSX Import" }]
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id as typeof tab)}
              className={`rounded-[8px] border px-3 py-1.5 font-medium transition ${
                tab === t.id
                  ? "border-[var(--petrol)] bg-[var(--petrol)] text-white shadow-sm"
                  : "border-[var(--border)] bg-[var(--bg)] text-[var(--ink)] hover:border-[var(--petrol)]"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </header>

      {tab === "products" && (
        <div className="overflow-x-auto border border-[var(--border)] bg-[var(--bg-panel)]">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[var(--border)] bg-[var(--bg-elevated)] text-[var(--ink-muted)]">
                <th className="px-3 py-2">SKU</th>
                <th className="px-3 py-2">Name</th>
                <th className="px-3 py-2">Type</th>
                <th className="px-3 py-2 text-right">Unit Cost (₹)</th>
                <th className="px-3 py-2 text-right">Selling Price (₹)</th>
                <th className="px-3 py-2 text-right">Safety Days</th>
                <th className="px-3 py-2 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)] font-mono-tabular">
              {items.map((it, idx) => (
                <tr key={String(it.sku)}>
                  <td className="px-3 py-2 font-semibold">{String(it.sku)}</td>
                  <td className="px-3 py-2 font-sans">
                    <input
                      aria-label={`Name for ${it.sku}`}
                      value={String(it.name)}
                      onChange={(e) => {
                        const next = [...items];
                        next[idx] = { ...it, name: e.target.value };
                        setMaster({ ...master!, items: next });
                      }}
                      className="w-full border border-[var(--border)] bg-[var(--bg)] px-2 py-1 text-xs"
                    />
                  </td>
                  <td className="px-3 py-2">{String(it.item_type)}</td>
                  <td className="px-3 py-2 text-right">
                    <input
                      aria-label={`Unit cost for ${it.sku}`}
                      type="number"
                      value={Number(it.unit_cost)}
                      onChange={(e) => {
                        const next = [...items];
                        next[idx] = { ...it, unit_cost: parseFloat(e.target.value) || 0 };
                        setMaster({ ...master!, items: next });
                      }}
                      className="w-24 border border-[var(--border)] bg-[var(--bg)] px-2 py-1 text-right text-xs"
                    />
                  </td>
                  <td className="px-3 py-2 text-right">
                    <input
                      aria-label={`Selling price for ${it.sku}`}
                      type="number"
                      value={Number(it.selling_price)}
                      onChange={(e) => {
                        const next = [...items];
                        next[idx] = { ...it, selling_price: parseFloat(e.target.value) || 0 };
                        setMaster({ ...master!, items: next });
                      }}
                      className="w-24 border border-[var(--border)] bg-[var(--bg)] px-2 py-1 text-right text-xs"
                    />
                  </td>
                  <td className="px-3 py-2 text-right">
                    <input
                      aria-label={`Safety days for ${it.sku}`}
                      type="number"
                      value={Number(it.safety_stock_days)}
                      onChange={(e) => {
                        const next = [...items];
                        next[idx] = { ...it, safety_stock_days: parseInt(e.target.value, 10) || 0 };
                        setMaster({ ...master!, items: next });
                      }}
                      className="w-16 border border-[var(--border)] bg-[var(--bg)] px-2 py-1 text-right text-xs"
                    />
                  </td>
                  <td className="px-3 py-2 text-right font-sans">
                    <button
                      type="button"
                      onClick={() => handleSaveItem(it)}
                      className="border border-[var(--petrol)] px-2.5 py-1 text-[11px] font-medium text-[var(--petrol)] hover:bg-[var(--petrol-soft)]"
                    >
                      Save
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "suppliers" && (
        <div className="overflow-x-auto border border-[var(--border)] bg-[var(--bg-panel)]">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[var(--border)] bg-[var(--bg-elevated)] text-[var(--ink-muted)]">
                <th className="px-3 py-2">Code</th>
                <th className="px-3 py-2">Supplier</th>
                <th className="px-3 py-2">City</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2 text-right">Lead Time (d)</th>
                <th className="px-3 py-2 text-right">OTD (0–1)</th>
                <th className="px-3 py-2 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)] font-mono-tabular">
              {suppliers.map((s, idx) => (
                <tr key={String(s.code)}>
                  <td className="px-3 py-2 font-semibold">{String(s.code)}</td>
                  <td className="px-3 py-2 font-sans">{String(s.name)}</td>
                  <td className="px-3 py-2 font-sans">{String(s.city)}</td>
                  <td className="px-3 py-2">
                    <select
                      value={String(s.status)}
                      onChange={(e) => {
                        const next = [...suppliers];
                        next[idx] = { ...s, status: e.target.value };
                        setMaster({ ...master!, suppliers: next });
                      }}
                      className="border border-[var(--border)] bg-[var(--bg)] px-1.5 py-1 text-xs"
                    >
                      <option value="active">active</option>
                      <option value="qualified_inactive">qualified_inactive</option>
                      <option value="suspended">suspended</option>
                    </select>
                  </td>
                  <td className="px-3 py-2 text-right">
                    <input
                      type="number"
                      value={Number(s.lead_time_days)}
                      onChange={(e) => {
                        const next = [...suppliers];
                        next[idx] = { ...s, lead_time_days: parseInt(e.target.value, 10) || 1 };
                        setMaster({ ...master!, suppliers: next });
                      }}
                      className="w-16 border border-[var(--border)] bg-[var(--bg)] px-2 py-1 text-right text-xs"
                    />
                  </td>
                  <td className="px-3 py-2 text-right">
                    <input
                      type="number"
                      step={0.01}
                      min={0}
                      max={1}
                      value={Number(s.otd_score)}
                      onChange={(e) => {
                        const next = [...suppliers];
                        next[idx] = { ...s, otd_score: parseFloat(e.target.value) || 0 };
                        setMaster({ ...master!, suppliers: next });
                      }}
                      className="w-16 border border-[var(--border)] bg-[var(--bg)] px-2 py-1 text-right text-xs"
                    />
                  </td>
                  <td className="px-3 py-2 text-right font-sans">
                    <button
                      type="button"
                      onClick={() => handleSaveSupplier(s)}
                      className="border border-[var(--petrol)] px-2.5 py-1 text-[11px] font-medium text-[var(--petrol)]"
                    >
                      Save
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "inventory" && (
        <div className="overflow-x-auto border border-[var(--border)] bg-[var(--bg-panel)]">
          <table className="w-full text-left text-xs font-mono-tabular">
            <thead>
              <tr className="border-b border-[var(--border)] bg-[var(--bg-elevated)] font-sans text-[var(--ink-muted)]">
                <th className="px-3 py-2">Warehouse</th>
                <th className="px-3 py-2">SKU</th>
                <th className="px-3 py-2 text-right">On-Hand</th>
                <th className="px-3 py-2 text-right">Safety Stock</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {inventory.map((inv) => (
                <tr key={String(inv.id)}>
                  <td className="px-3 py-2">{String(inv.warehouse_code)}</td>
                  <td className="px-3 py-2 font-semibold">{String(inv.sku)}</td>
                  <td className="px-3 py-2 text-right">{String(inv.on_hand_qty)}</td>
                  <td className="px-3 py-2 text-right">{String(inv.safety_stock_qty)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "bom" && (
        <div className="overflow-x-auto border border-[var(--border)] bg-[var(--bg-panel)]">
          <table className="w-full text-left text-xs font-mono-tabular">
            <thead>
              <tr className="border-b border-[var(--border)] bg-[var(--bg-elevated)] font-sans text-[var(--ink-muted)]">
                <th className="px-3 py-2">Parent Assembly / Product</th>
                <th className="px-3 py-2">Child Component / Subassembly</th>
                <th className="px-3 py-2 text-right">Qty per Parent</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {bom.map((b) => (
                <tr key={String(b.id)}>
                  <td className="px-3 py-2 font-semibold">{String(b.parent_sku)}</td>
                  <td className="px-3 py-2">{String(b.child_sku)}</td>
                  <td className="px-3 py-2 text-right">{String(b.qty_per_parent)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "import" && (
        <div className="space-y-4">
          {/* Blank Downloadable Templates (zero fake rows) & Field Unlock Guide */}
          <div className="border border-[var(--border)] bg-[var(--bg-panel)] p-4 text-xs">
            <div className="mb-2 font-semibold text-[var(--ink)]">
              Blank Templates & Field Guide (headers only — zero fake rows)
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {Object.entries(guide).map(([kind, meta]) => (
                <div key={kind} className="border border-[var(--border)] bg-[var(--bg-elevated)]/50 p-2.5">
                  <div className="font-semibold text-[var(--ink)]">{meta.title}</div>
                  <div className="mt-0.5 text-[11px] text-[var(--petrol)]">Unlocks: {meta.unlocks}</div>
                  <div className="mt-1 text-[10px] text-[var(--ink-muted)]">{meta.notes}</div>
                  <div className="mt-2 flex gap-2">
                    <button
                      type="button"
                      onClick={() =>
                        downloadBlankTemplate(
                          kind as "inventory" | "products" | "suppliers" | "bom" | "demand" | "orders",
                          "csv"
                        )
                      }
                      className="inline-flex items-center gap-1 border border-[var(--border)] bg-[var(--bg-panel)] px-2 py-0.5 text-[10px] hover:border-[var(--petrol)]"
                    >
                      <Download className="h-3 w-3" /> CSV
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        downloadBlankTemplate(
                          kind as "inventory" | "products" | "suppliers" | "bom" | "demand" | "orders",
                          "xlsx"
                        )
                      }
                      className="inline-flex items-center gap-1 border border-[var(--border)] bg-[var(--bg-panel)] px-2 py-0.5 text-[10px] hover:border-[var(--petrol)]"
                    >
                      <Download className="h-3 w-3" /> XLSX
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="space-y-4 border border-[var(--border)] bg-[var(--bg-panel)] p-4 text-xs">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label className="block text-[11px] font-semibold text-[var(--ink-muted)]">Target Table</label>
                <select
                  value={entityKind}
                  onChange={(e) => {
                    setEntityKind(e.target.value as typeof entityKind);
                    setMapping({});
                    setPreview(null);
                  }}
                  className="mt-1 w-full border border-[var(--border)] bg-[var(--bg)] px-2 py-1.5"
                >
                  <option value="inventory">Inventory Snapshot (warehouse_code, sku, on_hand_qty, safety_stock_qty)</option>
                  <option value="demand">Expected Daily Demand (warehouse_code, sku, daily_demand, start_date)</option>
                  <option value="products">Products (sku, name, item_type, unit, unit_cost, selling_price)</option>
                  <option value="orders">Customer Orders (order_ref, customer_name, warehouse_code, sku, qty, due_date, priority)</option>
                  <option value="suppliers">Suppliers (code, name, city, country, status, lead_time_days)</option>
                  <option value="bom">BOM Edges (parent_sku, child_sku, qty_per_parent)</option>
                </select>
              </div>
            <div>
              <label className="block text-[11px] font-semibold text-[var(--ink-muted)]">Duplicate Handling</label>
              <select
                value={dupPolicy}
                onChange={(e) => setDupPolicy(e.target.value as typeof dupPolicy)}
                className="mt-1 w-full border border-[var(--border)] bg-[var(--bg)] px-2 py-1.5"
              >
                <option value="error">Reject duplicates with row error</option>
                <option value="keep_last">Keep last duplicate row</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-[var(--ink-muted)]">Upload CSV or XLSX</label>
              <input
                type="file"
                accept=".csv,.xlsx,.xlsm"
                onChange={(e) => {
                  setFile(e.target.files?.[0] || null);
                  setPreview(null);
                  setMapping({});
                }}
                className="mt-1 w-full text-xs"
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={!file}
              onClick={handlePreviewImport}
              className="inline-flex items-center gap-1 border border-[var(--petrol)] px-3 py-1.5 font-medium text-[var(--petrol)] disabled:opacity-50"
            >
              <Upload className="h-3.5 w-3.5" /> Validate & Preview
            </button>
            <button
              type="button"
              disabled={!file || !preview || !preview.valid}
              onClick={handleCommitImport}
              className="inline-flex items-center gap-1 border border-[var(--evergreen)] bg-[var(--evergreen)] px-3 py-1.5 font-medium text-white disabled:opacity-40"
            >
              <CheckCircle2 className="h-3.5 w-3.5" /> Commit Validated Import
            </button>
          </div>

          {importMsg && (
            <div
              className={`border-l-2 px-3 py-2 ${
                importMsg.kind === "err"
                  ? "border-l-[var(--brick)] bg-[var(--brick-soft)] text-[var(--brick)]"
                  : "border-l-[var(--evergreen)] bg-[var(--evergreen-soft)] text-[var(--evergreen)]"
              }`}
            >
              {importMsg.text}
            </div>
          )}

          {preview && (
            <div className="space-y-3 border-t border-[var(--border)] pt-3">
              {previewHeaders.length > 0 && (
                <div>
                  <div className="mb-1 font-semibold">Column Mapping</div>
                  <div className="flex flex-wrap gap-3">
                    {Object.entries((preview.suggested_mapping as Record<string, string>) || {}).map(([target, src]) => (
                      <div key={target} className="flex items-center gap-1">
                        <span className="font-mono-tabular">{target} ←</span>
                        <select
                          value={mapping[target] ?? src}
                          onChange={(e) => setMapping({ ...mapping, [target]: e.target.value })}
                          className="border border-[var(--border)] bg-[var(--bg)] px-1.5 py-0.5 font-mono-tabular"
                        >
                          {previewHeaders.map((h) => (
                            <option key={h} value={h}>
                              {h}
                            </option>
                          ))}
                        </select>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {previewErrors.length > 0 && (
                <div className="border border-[var(--brick)] bg-[var(--brick-soft)] p-3">
                  <div className="mb-1 flex items-center gap-1 font-semibold text-[var(--brick)]">
                    <AlertTriangle className="h-4 w-4" />
                    Validation Errors ({previewErrors.length}) — Commit blocked; existing dataset preserved
                  </div>
                  <ul className="list-disc space-y-0.5 pl-4 font-mono-tabular text-[11px] text-[var(--brick)]">
                    {previewErrors.map((er, i) => (
                      <li key={i}>
                        Row {er.row}, Column [{er.column}]: {er.message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {previewRows.length > 0 && (
                <div className="overflow-x-auto border border-[var(--border)]">
                  <table className="w-full text-left font-mono-tabular text-[11px]">
                    <thead className="bg-[var(--bg-elevated)]">
                      <tr>
                        {Object.keys(previewRows[0]).map((col) => (
                          <th key={col} className="px-2 py-1">
                            {col}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {previewRows.map((row, idx) => (
                        <tr key={idx} className="border-t border-[var(--border)]/60">
                          {Object.values(row).map((v, j) => (
                            <td key={j} className="px-2 py-1">
                              {String(v)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
          </div>
        </div>
      )}
    </div>
  );
}
