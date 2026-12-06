"use client";

import Link from "next/link";
import { ALL_ROLES, ROLE_HINTS, type Role } from "@/lib/types";

interface RoleSwitcherBannerProps {
  role: Role;
  onRoleChange: (nextRole: Role) => void;
  activePage: "voice" | "console" | "brief";
}

const NAV = [
  { href: "/voice", key: "voice", label: "Ask Sutra" },
  { href: "/console", key: "console", label: "What Sutra knows" },
] as const;

export function RoleSwitcherBanner({
  role,
  onRoleChange,
  activePage,
}: RoleSwitcherBannerProps) {
  return (
    <header className="border-b border-line bg-surface">
      <div className="mx-auto flex max-w-6xl flex-col gap-3 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-5">
          <Link href="/" className="text-base font-semibold tracking-tight text-fg">
            Sutra
          </Link>
          <nav aria-label="Main" className="flex items-center gap-1 text-sm">
            {NAV.map((item) => {
              const active = activePage === item.key;
              return (
                <Link
                  key={item.key}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={`border-b-2 px-2 py-1.5 transition-colors ${
                    active
                      ? "border-accent font-medium text-fg"
                      : "border-transparent text-fg-muted hover:text-fg"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="flex flex-col gap-1 sm:items-end">
          <label className="flex items-center gap-2 text-sm">
            <span className="shrink-0 text-fg-muted">Viewing as</span>
            <select
              aria-label="Active Role"
              data-testid="role-selector"
              value={role}
              onChange={(e) => onRoleChange(e.target.value as Role)}
              className="min-w-0 flex-1 rounded border border-line-strong bg-surface px-2 py-1.5 text-sm text-fg sm:flex-none"
            >
              {ALL_ROLES.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </label>
          {activePage === "console" && (
            <p data-testid="role-hint" className="text-xs text-fg-subtle">
              {ROLE_HINTS[role]}
            </p>
          )}
        </div>
      </div>
    </header>
  );
}
