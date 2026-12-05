"use client";

import { Volume2 } from "lucide-react";

interface NoiseSimulatorToggleProps {
  noiseProfile: string;
  onNoiseChange: (profile: string) => void;
  onQuickUtterance: (text: string) => void;
  onBargeIn: () => void;
}

const NOISE_OPTIONS = [
  { value: "clean", label: "Clean Headset" },
  { value: "fan_hum_65db", label: "Fan Hum 65 dB" },
  { value: "hvac_rack_70db", label: "HVAC Rack 70 dB" },
  { value: "loud_dc_75db", label: "Loud Datacenter 75 dB" },
];

const DEMO_UTTERANCES = [
  { label: "PG 16 MD5/TLS", text: "PG 16 md5_tls rotation chalega?" },
  { label: "Barge-In: SCRAM-SHA-256", text: "Ruko—auth scram-sha-256 hai!", isBargeIn: true },
  { label: "Spoken Haan", text: "Haan bhej do" },
  { label: "Spoken Nahi", text: "Nahi" },
  { label: "Unverified Edge Case", text: "CockroachDB 24 kerberos_fips rotation FinBank pe milega?" },
  { label: "Field Note (2-Way Learn)", text: "Field note: FinBank PG 16 TLS verify-full requires ca_bundle_pem flag." },
];

export function NoiseSimulatorToggle({
  noiseProfile,
  onNoiseChange,
  onQuickUtterance,
  onBargeIn,
}: NoiseSimulatorToggleProps) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-slate-300">
          <Volume2 className="h-4 w-4 text-sky-400" />
          <span className="font-medium">Server-Room Noise Profile:</span>
        </div>
        <select
          aria-label="Noise Profile"
          value={noiseProfile}
          onChange={(e) => onNoiseChange(e.target.value)}
          className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
        >
          {NOISE_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
      </div>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {DEMO_UTTERANCES.map((item) => (
          <button
            key={item.label}
            type="button"
            onClick={() => {
              if (item.isBargeIn) {
                onBargeIn();
              }
              onQuickUtterance(item.text);
            }}
            className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-200 transition hover:border-sky-500 hover:text-sky-300"
          >
            {item.label}
          </button>
        ))}
      </div>
    </div>
  );
}
