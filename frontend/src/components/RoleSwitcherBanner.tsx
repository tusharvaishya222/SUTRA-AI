"use client";

import Link from "next/link";
import { ShieldCheck } from "lucide-react";
import { ALL_ROLES, type Role } from "@/lib/types";

interface RoleSwitcherBannerProps {
  role: Role;
  onRoleChange: (nextRole: Role) => void;
  activePage: "voice" | "console" | "brief";
}

export function RoleSwitcherBanner({
  role,
  onRoleChange,
  activePage,
}: RoleSwitcherBannerProps) {
  return (
    <header className="border-b border-slate-800 bg-slate-900/90 px-4 py-3 backdrop-blur">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-4">
          <Link href="/" className="flex items-center gap-2 font-semibold text-white">
            <ShieldCheck className="h-5 w-5 text-sky-400" />
            <span>Sutra</span>
          </Link>
          <nav className="flex items-center gap-2 text-sm">
            <Link
              href="/voice"
              className={`rounded-md px-3 py-1.5 transition ${
                activePage === "voice"
                  ? "bg-sky-500 font-medium text-slate-950"
                  : "text-slate-300 hover:bg-slate-800"
              }`}
            >
              Voice Agent
            </Link>
            <Link
              href="/console"
              className={`rounded-md px-3 py-1.5 transition ${
                activePage === "console"
                  ? "bg-sky-500 font-medium text-slate-950"
                  : "text-slate-300 hover:bg-slate-800"
              }`}
            >
              Governance Console
            </Link>
          </nav>
        </div>

        <div className="flex items-center gap-2 text-xs">
          <span className="text-slate-400">Active Role (Demo ACL):</span>
          <select
            aria-label="Active Role"
            data-testid="role-selector"
            value={role}
            onChange={(e) => onRoleChange(e.target.value as Role)}
            className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100 focus:border-sky-500 focus:outline-none"
          >
            {ALL_ROLES.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </div>
      </div>
    </header>
  );
}
