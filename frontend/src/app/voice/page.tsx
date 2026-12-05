"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Mic, MicOff, Send, Square } from "lucide-react";
import { ConfirmationCard } from "@/components/ConfirmationCard";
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

  const clientRef = useRef<SutraVoiceClient | null>(null);
  const playbackNodeRef = useRef<AudioWorkletNode | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);

  const handleServerEvent = useCallback((event: VoiceServerEvent) => {
    if (event.type === "session.ready") {
      setConnected(true);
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
      setBargeInMs(event.barge_in_cancel_ms);
      return;
    }
    if (event.type === "metrics.turn") {
      setTtfaMs(event.ttfa_ms);
    }
  }, []);

  useEffect(() => {
    const sessionId = `web-${role}-${tenantId}`;
    const client = new SutraVoiceClient({
      onOpen: () => setConnected(true),
      onClose: () => setConnected(false),
      onEvent: handleServerEvent,
      onAudioChunk: (buf) => {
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
      playbackNodeRef.current = null;
      setMicActive(false);
      return;
    }
    try {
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
      const playbackNode = new AudioWorkletNode(ctx, "sutra-playback-processor");
      playbackNode.connect(ctx.destination);
      source.connect(captureNode);

      mediaStreamRef.current = stream;
      audioCtxRef.current = ctx;
      playbackNodeRef.current = playbackNode;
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

  const sendUtterance = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed) return;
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
              {ttfaMs !== null ? `${(ttfaMs / 1000).toFixed(2)} s audio` : "0.7 s target"}
            </span>
            {bargeInMs !== null && (
              <span className="rounded-full bg-amber-500/15 px-2 py-1 text-[11px] text-amber-300">
                Barge-in {bargeInMs}ms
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
            onConfirm={(id) => clientRef.current?.confirmUi(id, "confirm")}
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
