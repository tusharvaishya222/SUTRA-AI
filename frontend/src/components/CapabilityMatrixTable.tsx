import { Check, Minus } from "lucide-react";
import type { CapabilityItem } from "@/lib/types";

interface CapabilityMatrixTableProps {
  product: string;
  connector: string;
  canViewCodeProvenance: boolean;
  items: CapabilityItem[];
  onProductConnectorChange: (product: string, connector: string) => void;
}

const CONNECTOR_OPTIONS = [
  { label: "PostgreSQL 16", product: "PostgreSQL 16", connector: "pg-connector" },
  { label: "Oracle 19c", product: "Oracle 19c", connector: "oracle-connector" },
  { label: "MySQL 8", product: "MySQL 8", connector: "mysql-connector" },
  { label: "Linux SSH", product: "Linux SSH", connector: "ssh-connector" },
  { label: "Cassandra 4", product: "Cassandra 4", connector: "cassandra-connector" },
  { label: "Valkey 7", product: "Valkey 7", connector: "valkey-connector" },
];

const VERSIONS = ["v3.6", "v3.7", "v3.8", "v3.9"];

export function CapabilityMatrixTable({
  product,
  connector,
  canViewCodeProvenance,
  items,
  onProductConnectorChange,
}: CapabilityMatrixTableProps) {
  const rowMap = new Map<string, { capability: string; auth: string; items: CapabilityItem[] }>();
  for (const item of items) {
    const key = `${item.capability_key}|${item.auth_mode}`;
    const row = rowMap.get(key) ?? { capability: item.capability_key, auth: item.auth_mode, items: [] };
    row.items.push(item);
    rowMap.set(key, row);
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
      aria-labelledby="matrix-title"
      className="border border-line bg-surface"
    >
      <div className="flex flex-col gap-3 border-b border-line px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <h2 id="matrix-title" className="text-base font-semibold">
            What each connector version supports
          </h2>
          <p className="mt-0.5 text-xs text-fg-muted">
            Built from the openbao/openbao source and release manifests, not from the docs.
          </p>
        </div>
        <label className="flex shrink-0 items-center gap-2 text-sm">
          <span className="text-fg-muted">Product</span>
          <select
            aria-label="Connector Matrix Selector"
            value={`${product}|${connector}`}
            onChange={(e) => {
              const [p, c] = e.target.value.split("|");
              onProductConnectorChange(p, c);
            }}
            className="rounded border border-line-strong bg-surface px-2 py-1.5 text-sm"
          >
            {CONNECTOR_OPTIONS.map((opt) => (
              <option key={opt.connector} value={`${opt.product}|${opt.connector}`}>
                {opt.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[480px] border-collapse text-left text-sm">
          <caption className="sr-only">
            {product} capabilities by {connector} version
          </caption>
          <thead>
            <tr className="border-b border-line bg-sunken text-xs text-fg-muted">
              <th scope="col" className="px-4 py-2 font-medium">
                Capability
              </th>
              {VERSIONS.map((v) => (
                <th key={v} scope="col" className="px-3 py-2 text-center font-mono font-medium">
                  {v}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Array.from(rowMap.entries()).map(([key, row]) => {
              const byVer = new Map(row.items.map((r) => [r.connector_version, r]));
              return (
                <tr key={key} className="border-b border-line last:border-b-0">
                  <th scope="row" className="px-4 py-2.5 font-normal">
                    <span className="block">{row.capability.replaceAll("_", " ")}</span>
                    <span className="font-mono text-xs text-fg-subtle">{row.auth}</span>
                  </th>
                  {VERSIONS.map((v) => {
                    const supported = byVer.get(v)?.status === "supported";
                    return (
                      <td key={v} className="px-3 py-2.5 text-center">
                        {supported ? (
                          <Check className="mx-auto h-4 w-4 text-ok" aria-label="supported" />
                        ) : (
                          <Minus className="mx-auto h-4 w-4 text-fg-subtle" aria-label="unsupported" />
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
        className="border-t border-line bg-sunken px-4 py-2.5 text-xs"
      >
        {canViewCodeProvenance ? (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-fg-muted">Source code (developers only):</span>
            {uniqueProvenance.length === 0 ? (
              <span>No code links</span>
            ) : (
              uniqueProvenance.map((p) => (
                <span key={p} className="break-all font-mono text-accent-fg">
                  {p}
                </span>
              ))
            )}
          </div>
        ) : (
          <p className="text-fg-muted">
            Source file paths are hidden for your role; you get release manifest proof only.
          </p>
        )}
      </div>
    </section>
  );
}
