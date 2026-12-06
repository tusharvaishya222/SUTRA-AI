"use client";

const NOISE_OPTIONS = [
  { value: "clean", label: "Clean headset" },
  { value: "fan_hum_65db", label: "Fan hum, 65 dB" },
  { value: "hvac_rack_70db", label: "HVAC rack, 70 dB" },
  { value: "loud_dc_75db", label: "Loud data centre, 75 dB" },
];

interface DiagnosticsDrawerProps {
  connected: boolean;
  voiceMode: string;
  noiseProfile: string;
  onNoiseChange: (profile: string) => void;
  receivedSeconds: number;
  playedSeconds: number;
  receivedBytes: number;
  playedSamples: number;
  outputDb: number;
  soundTest: string | null;
  onTestAgentPath: () => void;
  onTestPlainAudio: () => void;
}

/** Developer-only audio and transport checks. Rendered only with ?debug=1. */
export function DiagnosticsDrawer(props: DiagnosticsDrawerProps) {
  const level = Math.max(0, Math.min(100, ((props.outputDb + 60) / 60) * 100));
  return (
    <details
      data-testid="diagnostics-drawer"
      className="border border-dashed border-line-strong bg-surface text-xs text-fg-muted"
    >
      <summary className="cursor-pointer px-4 py-2.5 font-medium text-fg">
        Diagnostics
      </summary>
      <div className="space-y-3 border-t border-line px-4 py-3">
        <p>
          Transport: {props.connected ? "WebSocket connected (PCM16)" : "WebSocket connecting"} ·
          Mode: {props.voiceMode}
        </p>

        <label className="flex flex-wrap items-center gap-2">
          <span>Simulated background noise (mock engine)</span>
          <select
            aria-label="Noise Profile"
            value={props.noiseProfile}
            onChange={(e) => props.onNoiseChange(e.target.value)}
            className="rounded border border-line-strong bg-surface px-2 py-1 text-fg"
          >
            {NOISE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </label>

        <p
          data-testid="audio-stats"
          data-received-bytes={props.receivedBytes}
          data-played-samples={props.playedSamples}
        >
          Agent audio: {props.receivedSeconds.toFixed(1)} s received ·{" "}
          {props.playedSeconds.toFixed(1)} s played
        </p>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            data-testid="test-sound-agent-btn"
            onClick={props.onTestAgentPath}
            className="rounded border border-line-strong px-2 py-1 text-fg hover:bg-sunken"
          >
            Test tone (agent path)
          </button>
          <button
            type="button"
            data-testid="test-sound-plain-btn"
            onClick={props.onTestPlainAudio}
            className="rounded border border-line-strong px-2 py-1 text-fg hover:bg-sunken"
          >
            Test tone (plain audio)
          </button>
          <span>Output</span>
          <span
            data-testid="output-level-meter"
            data-dbfs={Math.round(props.outputDb)}
            aria-label={`Output level ${Math.round(props.outputDb)} dBFS`}
            className="relative inline-block h-2 w-28 overflow-hidden bg-line"
          >
            <span
              className="absolute inset-y-0 left-0 bg-ok transition-[width] duration-100"
              style={{ width: `${level}%` }}
            />
          </span>
          <span className="tabular-nums">
            {props.outputDb <= -90 ? "silent" : `${Math.round(props.outputDb)} dBFS`}
          </span>
        </div>
        {props.soundTest && <p data-testid="sound-test-status">{props.soundTest}</p>}
      </div>
    </details>
  );
}
