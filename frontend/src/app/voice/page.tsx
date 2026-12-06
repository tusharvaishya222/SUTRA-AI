"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Mic, MicOff, Send, Square } from "lucide-react";
import { ConfirmationCard } from "@/components/ConfirmationCard";
import { AGENT_SAMPLE_RATE, makeTonePcm16, pcm16ToWav, peakToDbfs } from "@/lib/audio-test";
import { NoiseSimulatorToggle } from "@/components/NoiseSimulatorToggle";
import { ProofPill } from "@/components/ProofPill";
import { RoleSwitcherBanner } from "@/components/RoleSwitcherBanner";
import type {
  ActionProposalEvent,
  Role,
  VoiceTurnMessage,
} from "@/lib/types";
import { SutraVoiceClient, type VoiceServerEvent } from "@/lib/ws-client";

const TENANTS = [
  { id: "finbank", label: "FinBank (PAM 5.4)" },
  { id: "acmebank", label: "AcmeBank (PAM 5.4)" },
  { id: "metrotel", label: "MetroTel (PAM 5.3)" },
  { id: "induspay", label: "IndusPay (PAM 5.4)" },
];

export default function VoicePage() {
  const [role, setRole] = useState<Role>("support_engineer");
  const [tenantId, setTenantId] = useState<string>("finbank");
  const [noiseProfile, setNoiseProfile] = useState<string>("hvac_rack_70db");
  const [connected, setConnected] = useState<boolean>(false);
  const [micActive, setMicActive] = useState<boolean>(false);
  const [inputText, setInputText] = useState<string>("");
  const [messages, setMessages] = useState<VoiceTurnMessage[]>([]);
  const [activeProposal, setActiveProposal] =
    useState<ActionProposalEvent | null>(null);
  const [ttfaMs, setTtfaMs] = useState<number | null>(null);
  const [bargeInMs, setBargeInMs] = useState<number | null>(null);
  const [bargeInSource, setBargeInSource] = useState<string | null>(null);
  const [voiceMode, setVoiceMode] = useState<string>("text_engine");

  const clientRef = useRef<SutraVoiceClient | null>(null);
  const playbackNodeRef = useRef<AudioWorkletNode | null>(null);
  const playbackCtxRef = useRef<AudioContext | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  // Native-audio evidence: bytes of agent PCM received vs samples actually rendered.
  const [audioStats, setAudioStats] = useState({ receivedBytes: 0, playedSamples: 0 });
  // Speaker self-test: tone samples go through the same worklet, so they are subtracted
  // from the agent "played" figure; the meter shows the level the worklet actually renders.
  const testSamplesRef = useRef(0);
  const [outputDb, setOutputDb] = useState<number>(-90);
  const meterResetRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [soundTest, setSoundTest] = useState<string | null>(null);

  // Agent audio is 24 kHz PCM16. It gets its own playback context, independent of the mic,
  // so replies are audible with the mic off. The context runs at the device's native rate
  // and the worklet resamples from 24 kHz (a context forced to 24 kHz was silent on some
  // Windows outputs). Created on the first user gesture (browser autoplay policy).
  const ensurePlayback = useCallback(async () => {
    if (playbackCtxRef.current) {
      if (playbackCtxRef.current.state === "suspended") await playbackCtxRef.current.resume();
      return;
    }
    const ctx = new AudioContext();
    await ctx.audioWorklet.addModule("/worklets/pcm-processor.js");
    const node = new AudioWorkletNode(ctx, "sutra-playback-processor", {
      outputChannelCount: [1],
      processorOptions: { inputRate: AGENT_SAMPLE_RATE },
    });
    node.port.onmessage = (evt) => {
      if (evt.data?.type === "played") {
        setAudioStats((s) => ({ ...s, playedSamples: evt.data.samples as number }));
        setOutputDb(peakToDbfs(Number(evt.data.peak ?? 0)));
        if (meterResetRef.current) clearTimeout(meterResetRef.current);
        meterResetRef.current = setTimeout(() => setOutputDb(-90), 600);
      }
    };
    node.connect(ctx.destination);
    playbackCtxRef.current = ctx;
    playbackNodeRef.current = node;
  }, []);

  useEffect(
    () => () => {
      void playbackCtxRef.current?.close();
      playbackCtxRef.current = null;
      playbackNodeRef.current = null;
    },
    [],
  );

  const handleServerEvent = useCallback((event: VoiceServerEvent) => {
    if (event.type === "session.ready") {
      setConnected(true);
      if (event.voice_mode) setVoiceMode(event.voice_mode);
      return;
    }
    if (event.type === "session.degraded") {
      setVoiceMode("text_engine");
      setMessages((prev) => [
        ...prev,
        {
          id: `degraded-${Date.now()}-${prev.length}`,
          speaker: "system",
          text: `Gemini Live unavailable (${event.reason}); answering with the offline text engine.`,
        },
      ]);
      return;
    }
    if (event.type === "transcript.final") {
      setMessages((prev) => [
        ...prev,
        {
          id: `${event.turn_id}-${event.speaker}-${prev.length}`,
          speaker: event.speaker,
          text: event.text,
        },
      ]);
      return;
    }
    if (event.type === "proof.citation") {
      setMessages((prev) => {
        const next = [...prev];
        for (let i = next.length - 1; i >= 0; i -= 1) {
          if (next[i].speaker === "agent") {
            next[i] = {
              ...next[i],
              citations: event.citations,
              provenance_dev: event.provenance_dev,
            };
            break;
          }
        }
        return next;
      });
      return;
    }
    if (event.type === "action.proposal") {
      setActiveProposal(event);
      return;
    }
    if (event.type === "action.result") {
      setActiveProposal(null);
      if (event.brief_url) {
        setMessages((prev) => [
          ...prev,
          {
            id: `res-${Date.now()}-${prev.length}`,
            speaker: "system",
            text: `Verified brief sent & staged (${event.brief_id}).`,
            brief_url: event.brief_url,
          },
        ]);
      } else if (event.ok) {
        const ticketId = event.ticket?.ticket_id;
        setMessages((prev) => [
          ...prev,
          {
            id: `exec-${Date.now()}-${prev.length}`,
            speaker: "system",
            text: ticketId
              ? `Done! Action execute ho gaya (${ticketId}).`
              : "Done! Action execute ho gaya.",
          },
        ]);
      } else if (event.status === "superseded") {
        setMessages((prev) => [
          ...prev,
          {
            id: `void-${Date.now()}-${prev.length}`,
            speaker: "system",
            text: "Pending action voided by interruption — zero changes applied.",
          },
        ]);
      } else if (event.status === "cancelled") {
        setMessages((prev) => [
          ...prev,
          {
            id: `cancel-${Date.now()}-${prev.length}`,
            speaker: "system",
            text: "Action cancelled — zero changes applied.",
          },
        ]);
      }
      return;
    }
    if (event.type === "agent.barge_in") {
      playbackNodeRef.current?.port.postMessage({ type: "flush" });
      // Gemini's own "interrupted" signal carries no timing; keep the measured local value.
      if (event.barge_in_cancel_ms !== null) {
        setBargeInMs(event.barge_in_cancel_ms);
        setBargeInSource(event.source ?? null);
      }
      return;
    }
    if (event.type === "metrics.turn") {
      setTtfaMs(event.ttfa_ms);
    }
  }, []);

  useEffect(() => {
    // Unique per page load so two reviewers (or two tabs) never share pending actions.
    const sessionId = `web-${Math.random().toString(36).slice(2, 10)}-${role}-${tenantId}`;
    const client = new SutraVoiceClient({
      onOpen: () => setConnected(true),
      onClose: () => setConnected(false),
      onAuthError: (message) =>
        setMessages((prev) => [
          ...prev,
          { id: `auth-${Date.now()}`, speaker: "system", text: `Not connected: ${message}.` },
        ]),
      onEvent: handleServerEvent,
      onAudioChunk: (buf) => {
        const n = buf.byteLength;
        setAudioStats((s) => ({ ...s, receivedBytes: s.receivedBytes + n }));
        playbackNodeRef.current?.port.postMessage(buf, [buf]);
      },
    });
    client.connect(sessionId, role, tenantId, noiseProfile);
    clientRef.current = client;
    return () => {
      client.disconnect();
    };
  }, [role, tenantId, noiseProfile, handleServerEvent]);

  const toggleMic = async () => {
    if (micActive) {
      mediaStreamRef.current?.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current = null;
      await audioCtxRef.current?.close();
      audioCtxRef.current = null;
      setMicActive(false);
      return;
    }
    try {
      await ensurePlayback();
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          noiseSuppression: true,
          echoCancellation: true,
          autoGainControl: true,
        },
      });
      const ctx = new AudioContext({ sampleRate: 16000 });
      await ctx.audioWorklet.addModule("/worklets/pcm-processor.js");
      const source = ctx.createMediaStreamSource(stream);
      const captureNode = new AudioWorkletNode(ctx, "sutra-capture-processor");
      captureNode.port.onmessage = (evt) => {
        if (evt.data instanceof ArrayBuffer) {
          clientRef.current?.sendPcmChunk(evt.data);
        }
      };
      // Keep the capture node in the rendered graph without echoing the mic to speakers.
      const mute = ctx.createGain();
      mute.gain.value = 0;
      source.connect(captureNode);
      captureNode.connect(mute);
      mute.connect(ctx.destination);

      mediaStreamRef.current = stream;
      audioCtxRef.current = ctx;
      setMicActive(true);
    } catch {
      setMessages((prev) => [
        ...prev,
        {
          id: `mic-err-${Date.now()}`,
          speaker: "system",
          text: "Microphone unavailable in this browser; use text or quick demo buttons below.",
        },
      ]);
    }
  };

  const describeOutput = (ctx: AudioContext) => {
    const sink = (ctx as AudioContext & { sinkId?: string }).sinkId;
    return `context ${ctx.state}, ${ctx.sampleRate} Hz, latency ${Math.round(
      ((ctx.baseLatency ?? 0) + ((ctx as AudioContext & { outputLatency?: number }).outputLatency ?? 0)) * 1000,
    )} ms, output ${sink ? sink : "system default"}`;
  };

  const testAgentPathSound = async () => {
    try {
      await ensurePlayback();
      const ctx = playbackCtxRef.current;
      const node = playbackNodeRef.current;
      if (!ctx || !node) throw new Error("playback not ready");
      const tone = makeTonePcm16(1.2, 440, 0.3);
      testSamplesRef.current += tone.byteLength / 2;
      node.port.postMessage(tone, [tone]);
      setSoundTest(`Agent path: 440 Hz tone sent (${describeOutput(ctx)}). Watch the meter.`);
    } catch (err) {
      setSoundTest(`Agent path failed: ${(err as Error).message}`);
    }
  };

  const testPlainAudioSound = async () => {
    try {
      const url = URL.createObjectURL(
        new Blob([pcm16ToWav(makeTonePcm16(1.2, 660, 0.3))], { type: "audio/wav" }),
      );
      const el = new Audio(url);
      el.onended = () => URL.revokeObjectURL(url);
      await el.play();
      setSoundTest("Plain <audio> path: 660 Hz tone playing (same route YouTube uses).");
    } catch (err) {
      setSoundTest(`Plain audio failed: ${(err as Error).message}`);
    }
  };

  const sendUtterance = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed) return;
    void ensurePlayback();
    clientRef.current?.sendUtterance(trimmed);
    setInputText("");
  };

  const handleBargeIn = () => {
    playbackNodeRef.current?.port.postMessage({ type: "flush" });
    clientRef.current?.triggerBargeIn();
  };

  const tenantLabel = TENANTS.find((t) => t.id === tenantId)?.label ?? tenantId;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <RoleSwitcherBanner
        role={role}
        onRoleChange={setRole}
        activePage="voice"
      />

      <main className="mx-auto max-w-2xl space-y-4 p-4">
        {/* Slide 6 Phone Header */}
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-800 bg-slate-900 px-4 py-3">
          <div>
            <p className="text-sm font-semibold text-white">
              Sutra · Hinglish · {tenantLabel}
            </p>
            <p className="text-xs text-slate-400">
              {connected ? "WebSocket Connected (PCM16)" : "Connecting..."}
              {connected && (
                <span data-testid="voice-mode-badge" className="ml-2 text-slate-500">
                  · {voiceMode === "gemini_live" ? "Gemini Live" : "Text engine"}
                </span>
              )}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <select
              aria-label="Active Tenant"
              value={tenantId}
              onChange={(e) => setTenantId(e.target.value)}
              className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
            >
              {TENANTS.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.label}
                </option>
              ))}
            </select>
            <span
              data-testid="ttfa-badge"
              className="rounded-full bg-sky-500/15 px-2.5 py-1 text-xs font-medium text-sky-300"
            >
              {ttfaMs !== null ? `${(ttfaMs / 1000).toFixed(2)} s to first audio` : "— s to first audio"}
            </span>
            {bargeInMs !== null && (
              <span
                data-testid="barge-in-badge"
                data-source={bargeInSource ?? ""}
                className="rounded-full bg-amber-500/15 px-2 py-1 text-[11px] text-amber-300"
              >
                {bargeInSource === "button"
                  ? `Ruko: stopped in ${bargeInMs} ms`
                  : `Barge-in: playback stopped ${bargeInMs} ms after you spoke`}
              </span>
            )}
          </div>
        </div>

        {/* Conversation Transcript */}
        <div
          data-testid="voice-transcript"
          className="min-h-[260px] space-y-3 rounded-2xl border border-slate-800 bg-slate-900/50 p-4"
        >
          {messages.length === 0 && (
            <p className="text-center text-xs text-slate-400">
              Ask in Hinglish, Hindi, or English — e.g. &quot;PG 16 scram-sha-256 rotation chalega?&quot;
            </p>
          )}
          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`rounded-xl p-3 text-sm ${
                msg.speaker === "user"
                  ? "ml-8 bg-sky-500/20 text-sky-100"
                  : msg.speaker === "system"
                  ? "border border-emerald-500/40 bg-emerald-950/30 text-emerald-200"
                  : "mr-6 border border-slate-800 bg-slate-900 text-slate-100"
              }`}
            >
              <p>{msg.text}</p>
              {msg.brief_url && (
                <Link
                  href={msg.brief_url}
                  data-testid="generated-brief-link"
                  className="mt-1.5 inline-block text-xs font-semibold text-sky-400 underline hover:text-sky-300"
                >
                  Open Verified Client Brief ({msg.brief_url})
                </Link>
              )}
              {(msg.citations || msg.provenance_dev) && (
                <ProofPill
                  citations={msg.citations ?? []}
                  provenanceDev={msg.provenance_dev ?? []}
                />
              )}
            </div>
          ))}
        </div>

        {/* Spoken Read-Back Confirmation Gate Card */}
        {activeProposal && (
          <ConfirmationCard
            proposal={activeProposal}
            onConfirm={(id) => {
              void ensurePlayback();
              clientRef.current?.confirmUi(id, "confirm");
            }}
            onCancel={(id) => clientRef.current?.confirmUi(id, "cancel")}
          />
        )}

        {/* Controls: Text Input + Mic + Barge-In */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendUtterance(inputText);
          }}
          className="flex items-center gap-2"
        >
          <input
            type="text"
            aria-label="Voice or Hinglish Utterance"
            data-testid="utterance-input"
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            placeholder="Type or speak Hinglish / English..."
            className="flex-1 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
          />
          <button
            type="submit"
            data-testid="send-utterance-btn"
            className="inline-flex items-center gap-1.5 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 hover:bg-sky-400"
          >
            <Send className="h-4 w-4" />
            Ask
          </button>
          <button
            type="button"
            onClick={handleBargeIn}
            data-testid="barge-in-btn"
            className="inline-flex items-center gap-1 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2.5 text-xs font-medium text-amber-300 hover:bg-amber-500/20"
          >
            <Square className="h-3.5 w-3.5" />
            Ruko
          </button>
          <button
            type="button"
            onClick={toggleMic}
            aria-label="Toggle Microphone"
            className={`rounded-full p-3 transition ${
              micActive
                ? "bg-rose-600 text-white"
                : "border border-slate-700 bg-slate-900 text-slate-200 hover:border-sky-500"
            }`}
          >
            {micActive ? <MicOff className="h-5 w-5" /> : <Mic className="h-5 w-5" />}
          </button>
        </form>

        <p
          data-testid="audio-stats"
          data-received-bytes={audioStats.receivedBytes}
          data-played-samples={audioStats.playedSamples}
          className="text-[11px] text-slate-500"
        >
          Agent audio: {(audioStats.receivedBytes / 48000).toFixed(1)} s received ·{" "}
          {(Math.max(0, audioStats.playedSamples - testSamplesRef.current) / AGENT_SAMPLE_RATE).toFixed(1)} s played
        </p>

        <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
          <button
            type="button"
            data-testid="test-sound-agent-btn"
            onClick={() => void testAgentPathSound()}
            className="rounded-lg border border-slate-700 px-2 py-1 hover:bg-slate-800"
          >
            Test sound (agent path)
          </button>
          <button
            type="button"
            data-testid="test-sound-plain-btn"
            onClick={() => void testPlainAudioSound()}
            className="rounded-lg border border-slate-700 px-2 py-1 hover:bg-slate-800"
          >
            Test sound (plain audio)
          </button>
          <span className="ml-1">Output level</span>
          <span
            data-testid="output-level-meter"
            data-dbfs={Math.round(outputDb)}
            className="relative inline-block h-2 w-32 overflow-hidden rounded bg-slate-800"
            aria-label={`Output level ${Math.round(outputDb)} dBFS`}
          >
            <span
              className="absolute inset-y-0 left-0 bg-emerald-400 transition-[width] duration-100"
              style={{ width: `${Math.max(0, Math.min(100, ((outputDb + 60) / 60) * 100))}%` }}
            />
          </span>
          <span className="tabular-nums">{outputDb <= -90 ? "silent" : `${Math.round(outputDb)} dBFS`}</span>
        </div>
        {soundTest && (
          <p data-testid="sound-test-status" className="text-[11px] text-slate-500">
            {soundTest}
          </p>
        )}

        <NoiseSimulatorToggle
          noiseProfile={noiseProfile}
          onNoiseChange={setNoiseProfile}
          onQuickUtterance={sendUtterance}
          onBargeIn={handleBargeIn}
        />
      </main>
    </div>
  );
}
