import { Check, FileCode2, Lock, X } from "lucide-react";
import type { CapabilityItem } from "@/lib/types";

interface CapabilityMatrixTableProps {
  product: string;
  connector: string;
  canViewCodeProvenance: boolean;
  items: CapabilityItem[];
  onProductConnectorChange: (product: string, connector: string) => void;
}

const CONNECTOR_OPTIONS = [
  { label: "PostgreSQL 16 (pg-connector)", product: "PostgreSQL 16", connector: "pg-connector" },
  { label: "Oracle 19c (oracle-connector)", product: "Oracle 19c", connector: "oracle-connector" },
  { label: "MySQL 8 (mysql-connector)", product: "MySQL 8", connector: "mysql-connector" },
  { label: "Linux SSH (ssh-connector)", product: "Linux SSH", connector: "ssh-connector" },
  { label: "Cassandra 4 (cassandra-connector)", product: "Cassandra 4", connector: "cassandra-connector" },
  { label: "Valkey 7 (valkey-connector)", product: "Valkey 7", connector: "valkey-connector" },
];

const VERSIONS = ["v3.6", "v3.7", "v3.8", "v3.9"];

export function CapabilityMatrixTable({
  product,
  connector,
  canViewCodeProvenance,
  items,
  onProductConnectorChange,
}: CapabilityMatrixTableProps) {
  const rowMap = new Map<string, CapabilityItem[]>();
  for (const item of items) {
    const key = `${item.capability_key} (${item.auth_mode})`;
    const list = rowMap.get(key) ?? [];
    list.push(item);
    rowMap.set(key, list);
  }

  const uniqueProvenance = Array.from(
    new Set(
      items
        .map((i) => i.code_provenance?.file_line)
        .filter((v): v is string => Boolean(v))
    )
  );

  return (
    <section
      data-testid="capability-matrix-panel"
      className="rounded-xl border border-slate-800 bg-slate-900/70 p-4"
    >
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">
            Connector Matrix: {product}
          </h2>
          <p className="text-xs text-slate-400">
            Synced from openbao/openbao plugins &amp; release manifests
          </p>
        </div>
        <select
          aria-label="Connector Matrix Selector"
          value={`${product}|${connector}`}
          onChange={(e) => {
            const [p, c] = e.target.value.split("|");
            onProductConnectorChange(p, c);
          }}
          className="rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
        >
          {CONNECTOR_OPTIONS.map((opt) => (
            <option key={opt.connector} value={`${opt.product}|${opt.connector}`}>
              {opt.label}
            </option>
          ))}
        </select>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-sm">
          <thead>
            <tr className="border-b border-slate-800 bg-slate-950/70 text-xs uppercase text-slate-400">
              <th className="px-3 py-2.5">Capability ({product})</th>
              {VERSIONS.map((v) => (
                <th key={v} className="px-3 py-2.5 text-center">
                  {v}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Array.from(rowMap.entries()).map(([rowLabel, rowItems]) => {
              const byVer = new Map(rowItems.map((r) => [r.connector_version, r]));
              return (
                <tr key={rowLabel} className="border-b border-slate-800/70">
                  <td className="px-3 py-2.5 font-medium text-slate-200">{rowLabel}</td>
                  {VERSIONS.map((v) => {
                    const cell = byVer.get(v);
                    const supported = cell?.status === "supported";
                    return (
                      <td key={v} className="px-3 py-2.5 text-center">
                        {supported ? (
                          <Check className="mx-auto h-4 w-4 text-emerald-400" aria-label="supported" />
                        ) : (
                          <X className="mx-auto h-4 w-4 text-rose-400" aria-label="unsupported" />
                        )}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div
        data-testid="matrix-provenance-footer"
        className="mt-3 rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2 text-xs"
      >
        {canViewCodeProvenance ? (
          <div className="flex flex-wrap items-center gap-2 font-mono text-amber-300">
            <FileCode2 className="h-4 w-4 shrink-0" />
            <span>Authorized Dev Provenance:</span>
            <span>{uniqueProvenance.join(" · ") || "No code links"}</span>
          </div>
        ) : (
          <div className="flex items-center gap-2 text-slate-300">
            <Lock className="h-4 w-4 shrink-0 text-emerald-400" />
            <span>
              Role-safe provenance: support &amp; field roles see release manifest proof only (raw source paths hidden).
            </span>
          </div>
        )}
      </div>
    </section>
  );
}
