"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { FileText, Mic, MicOff, Send, Square } from "lucide-react";
import { ConfirmationCard } from "@/components/ConfirmationCard";
import { DiagnosticsDrawer } from "@/components/DiagnosticsDrawer";
import { GuidedScript, NextStepPrompt, type ScriptStep } from "@/components/GuidedScript";
import { AGENT_SAMPLE_RATE, makeTonePcm16, pcm16ToWav, peakToDbfs } from "@/lib/audio-test";
import { takePendingProof } from "@/lib/pending-proof";
import { ProofPill } from "@/components/ProofPill";
import { RoleSwitcherBanner } from "@/components/RoleSwitcherBanner";
import type {
  ActionProposalEvent,
  Role,
  VoiceTurnMessage,
} from "@/lib/types";
import { SutraVoiceClient, type VoiceServerEvent } from "@/lib/ws-client";

// Demo customers (synthetic tenants from fixtures/synthetic-enterprise/tenants.json).
const TENANTS = [
  { id: "finbank", name: "FinBank", version: "PAM 5.4" },
  { id: "acmebank", name: "AcmeBank", version: "PAM 5.4" },
  { id: "metrotel", name: "MetroTel", version: "PAM 5.3" },
  { id: "induspay", name: "IndusPay", version: "PAM 5.4" },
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
  const [briefEditing, setBriefEditing] = useState<boolean>(false);
  const [briefError, setBriefError] = useState<string | null>(null);
  const proposalIdRef = useRef<string | null>(null);
  const pendingProofRef = useRef<{ citations: string[]; provenance_dev: string[] } | null>(null);
  const lastSpeakerRef = useRef<string | null>(null);
  const [ttfaMs, setTtfaMs] = useState<number | null>(null);
  const [toolMs, setToolMs] = useState<number | null>(null);
  const [bargeInMs, setBargeInMs] = useState<number | null>(null);
  const [voiceMode, setVoiceMode] = useState<string>("text_engine");
  // Read inside the socket callback, which is created once per connection.
  const voiceModeRef = useRef<string>("text_engine");
  useEffect(() => {
    voiceModeRef.current = voiceMode;
  }, [voiceMode]);
  const [thinking, setThinking] = useState<boolean>(false);
  const [doneSteps, setDoneSteps] = useState<Set<string>>(() => new Set());
  const [debug, setDebug] = useState<boolean>(false);

  const clientRef = useRef<SutraVoiceClient | null>(null);
  const playbackNodeRef = useRef<AudioWorkletNode | null>(null);
  const playbackCtxRef = useRef<AudioContext | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const transcriptEndRef = useRef<HTMLDivElement | null>(null);
  const thinkingTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Native-audio evidence: bytes of agent PCM received vs samples actually rendered.
  const [audioStats, setAudioStats] = useState({ receivedBytes: 0, playedSamples: 0 });
  // Diagnostics test tones go through the same worklet, so they are subtracted
  // from the agent "played" figure; the meter shows the level the worklet actually renders.
  const testSamplesRef = useRef(0);
  const [outputDb, setOutputDb] = useState<number>(-90);
  const meterResetRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [soundTest, setSoundTest] = useState<string | null>(null);

  const speaking = outputDb > -90;

  useEffect(() => {
    setDebug(new URLSearchParams(window.location.search).get("debug") === "1");
  }, []);

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [messages, activeProposal]);

  const stopThinking = useCallback(() => {
    setThinking(false);
    if (thinkingTimerRef.current) clearTimeout(thinkingTimerRef.current);
  }, []);

  const pushSystem = useCallback((text: string, extra: Partial<VoiceTurnMessage> = {}) => {
    setMessages((prev) => [
      ...prev,
      { id: `sys-${Date.now()}-${prev.length}`, speaker: "system", text, ...extra },
    ]);
  }, []);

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

  const handleServerEvent = useCallback(
    (event: VoiceServerEvent) => {
      if (event.type === "session.ready") {
        setConnected(true);
        if (event.voice_mode) setVoiceMode(event.voice_mode);
        return;
      }
      if (event.type === "session.degraded") {
        setVoiceMode("text_engine");
        pushSystem("Live voice isn't available right now. Sutra will answer in text.");
        return;
      }
      if (event.type === "transcript.final") {
        if (event.speaker !== "user") stopThinking();
        // Sources that arrived before this answer (Gemini Live sends them while its tools
        // run, before it speaks) belong to this answer, not to an older bubble. A cut-in
        // keeps them waiting for the reply that follows (see takePendingProof).
        const { attach: proof, pending } = takePendingProof(event.speaker, pendingProofRef.current);
        pendingProofRef.current = pending;
        lastSpeakerRef.current = event.speaker;
        setMessages((prev) => [
          ...prev,
          {
            id: `${event.turn_id}-${event.speaker}-${prev.length}`,
            speaker: event.speaker,
            text: event.text,
            ...(proof ?? {}),
          },
        ]);
        return;
      }
      if (event.type === "proof.citation") {
        const proof = { citations: event.citations, provenance_dev: event.provenance_dev };
        if (lastSpeakerRef.current !== "agent") {
          // The answer to this question hasn't arrived yet: attach the sources to it.
          pendingProofRef.current = proof;
          return;
        }
        setMessages((prev) => {
          const next = [...prev];
          for (let i = next.length - 1; i >= 0; i -= 1) {
            if (next[i].speaker === "agent") {
              next[i] = { ...next[i], ...proof };
              break;
            }
          }
          return next;
        });
        return;
      }
      if (event.type === "action.proposal") {
        proposalIdRef.current = event.action_id;
        setActiveProposal(event);
        setBriefEditing(false);
        setBriefError(null);
        if (event.edited) {
          pushSystem(
            event.redacted
              ? "Brief updated. File paths were removed from your edit. Say “Haan” to send it."
              : "Brief updated. Say “Haan” to send it.",
          );
        }
        return;
      }
      if (event.type === "action.editing") {
        setActiveProposal((prev) =>
          prev && prev.action_id === event.action_id ? { ...prev, preview: event.preview } : prev,
        );
        setBriefEditing(true);
        setBriefError(null);
        return;
      }
      if (event.type === "action.edit_error") {
        if (event.error === "BRIEF_EDIT_INVALID") {
          setBriefError(event.message);
          return;
        }
        proposalIdRef.current = null;
        setActiveProposal(null);
        setBriefEditing(false);
        pushSystem("This brief can't be edited any more. Nothing was sent; ask again.");
        return;
      }
      if (event.type === "action.result") {
        // A late failure for an older proposal must not close the current card.
        if (!event.ok && event.action_id && event.action_id !== proposalIdRef.current) return;
        stopThinking();
        proposalIdRef.current = null;
        setActiveProposal(null);
        setBriefEditing(false);
        if (event.brief_url) {
          pushSystem(`Upgrade staged and brief emailed (${event.brief_id}).`, {
            brief_url: event.brief_url,
          });
        } else if (event.ok) {
          const ticketId = event.ticket?.ticket_id;
          pushSystem(ticketId ? `RFE filed (${ticketId}).` : "Done.");
        } else if (event.status === "superseded") {
          pushSystem("You cut in, so the pending action was dropped. Nothing changed.");
        } else if (event.status === "cancelled") {
          pushSystem("Cancelled. Nothing changed.");
        }
        return;
      }
      if (event.type === "agent.barge_in") {
        playbackNodeRef.current?.port.postMessage({ type: "flush" });
        // Gemini's own "interrupted" signal carries no timing; keep the measured local value.
        if (event.barge_in_cancel_ms !== null) {
          setBargeInMs(event.barge_in_cancel_ms);
        }
        return;
      }
      if (event.type === "metrics.turn") {
        setTtfaMs(event.ttfa_ms);
        setToolMs(event.breakdown ? event.breakdown.tool_ms_total : null);
      }
    },
    [pushSystem, stopThinking],
  );

  useEffect(() => {
    // Unique per page load so two reviewers (or two tabs) never share pending actions.
    const sessionId = `web-${Math.random().toString(36).slice(2, 10)}-${role}-${tenantId}`;
    const client = new SutraVoiceClient({
      onOpen: () => setConnected(true),
      onClose: () => setConnected(false),
      onAuthError: (message) => pushSystem(`Not connected: ${message}.`),
      onEvent: handleServerEvent,
      onAudioChunk: (buf) => {
        const n = buf.byteLength;
        setAudioStats((s) => ({ ...s, receivedBytes: s.receivedBytes + n }));
        // Only Gemini Live sends real speech. The text engine's audio is a synthetic
        // placeholder (used for latency tests), so it is not played.
        if (voiceModeRef.current !== "gemini_live") return;
        playbackNodeRef.current?.port.postMessage(buf, [buf]);
      },
    });
    client.connect(sessionId, role, tenantId, noiseProfile);
    clientRef.current = client;
    return () => {
      client.disconnect();
      // A new role or customer starts a new session, and the server drops this session's
      // pending action with it. Close its card so nobody is left waiting on a dead "yes".
      if (proposalIdRef.current) {
        proposalIdRef.current = null;
        setActiveProposal(null);
        setBriefEditing(false);
        setBriefError(null);
        pushSystem("Switched, so the pending action was dropped. Nothing changed.");
      }
    };
  }, [role, tenantId, noiseProfile, handleServerEvent, pushSystem]);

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
      pushSystem(
        "This browser can't use the mic. Type, or tap a line under Try these.",
      );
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
      setSoundTest("Plain <audio> path: 660 Hz tone playing.");
    } catch (err) {
      setSoundTest(`Plain audio failed: ${(err as Error).message}`);
    }
  };

  const sendUtterance = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || !connected || !clientRef.current?.sendUtterance(trimmed)) return false;
    void ensurePlayback();
    setInputText("");
    setThinking(true);
    if (thinkingTimerRef.current) clearTimeout(thinkingTimerRef.current);
    thinkingTimerRef.current = setTimeout(() => setThinking(false), 15000);
    return true;
  };

  const handleBargeIn = () => {
    if (!connected) return;
    playbackNodeRef.current?.port.postMessage({ type: "flush" });
    clientRef.current?.triggerBargeIn();
  };

  const runStep = (step: ScriptStep, text: string) => {
    if (!connected) return;
    if (step.isBargeIn) handleBargeIn();
    if (sendUtterance(text)) {
      setDoneSteps((prev) => new Set(prev).add(step.id));
    }
  };

  const tenant = TENANTS.find((t) => t.id === tenantId) ?? TENANTS[0];

  const status = micActive
    ? "Listening. Speak in Hindi, English or a mix."
    : speaking
      ? "Sutra is speaking. Talk or tap Stop to cut in."
      : thinking
        ? `Checking the code and ${tenant.name}'s setup…`
        : "Tap the mic to talk, or type a question.";

  return (
    <div className="min-h-screen">
      <RoleSwitcherBanner role={role} onRoleChange={setRole} activePage="voice" />

      <main className="mx-auto grid max-w-6xl gap-4 px-4 py-4 sm:py-6 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start">
        <div className="flex min-w-0 flex-col gap-3">
          {/* Call context */}
          <section className="flex flex-col gap-3 border border-line bg-surface px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0">
              <p className="text-xs text-fg-muted">On a call with</p>
              <div className="flex flex-wrap items-baseline gap-x-2">
                <select
                  aria-label="Active Tenant"
                  value={tenantId}
                  onChange={(e) => setTenantId(e.target.value)}
                  className="-ml-1 rounded border border-transparent bg-transparent px-1 py-0.5 text-lg font-semibold text-fg hover:border-line-strong"
                >
                  {TENANTS.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
                <span className="text-sm text-fg-muted">{tenant.version}</span>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-fg-muted">
              <span
                data-testid="connection-status"
                data-state={connected ? "connected" : "connecting"}
                className="inline-flex items-center gap-1.5"
              >
                <span
                  aria-hidden
                  className={`h-2 w-2 rounded-full ${connected ? "bg-ok" : "bg-line-strong"}`}
                />
                {connected ? "Connected" : "Connecting…"}
              </span>
              {connected && (
                <span
                  data-testid="voice-mode-badge"
                  className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] ${
                    voiceMode === "gemini_live"
                      ? "bg-ok-soft font-medium text-ok"
                      : "bg-sunken text-fg-muted"
                  }`}
                >
                  {voiceMode === "gemini_live" ? "Gemini Live" : "Text fallback"}
                </span>
              )}
              {ttfaMs !== null && (
                <span data-testid="ttfa-badge" className="tabular-nums">
                  Answered in {(ttfaMs / 1000).toFixed(1)} s
                  {toolMs !== null && toolMs > 0 && <> (tools {(toolMs / 1000).toFixed(1)} s)</>}
                </span>
              )}
              {bargeInMs !== null && (
                <span data-testid="barge-in-badge" className="tabular-nums">
                  Stopped in {bargeInMs} ms
                </span>
              )}
            </div>
          </section>

          {/* Conversation */}
          <section
            data-testid="voice-transcript"
            aria-label="Conversation"
            aria-live="polite"
            className="flex min-h-[240px] flex-col gap-3 border border-line bg-surface p-4 sm:min-h-[320px] lg:max-h-[60vh] lg:overflow-y-auto"
          >
            {messages.length === 0 && (
              <div className="m-auto max-w-md space-y-3 py-8 text-center">
                <p className="text-base font-medium text-fg">Ask about {tenant.name}&apos;s setup</p>
                <p className="text-sm text-fg-muted">
                  Speak with the mic, type below, or start with a sample question:
                </p>
                <button
                  type="button"
                  data-testid="quick-start-btn"
                  disabled={!connected}
                  onClick={() => sendUtterance("PG 16 md5_tls rotation chalega?")}
                  className="inline-flex items-center rounded border border-line-strong bg-surface px-3.5 py-2 text-sm font-medium text-accent-fg transition-colors hover:border-accent hover:bg-accent-soft disabled:opacity-50"
                >
                  Try: “PG 16 md5_tls rotation chalega?”
                </button>
              </div>
            )}
            {messages.map((msg) =>
              msg.speaker === "system" ? (
                <div
                  key={msg.id}
                  data-speaker="system"
                  className={`border-l-2 px-3 py-2 text-sm ${
                    msg.brief_url ? "border-ok bg-ok-soft text-fg" : "border-line-strong bg-sunken text-fg-muted"
                  }`}
                >
                  <p>{msg.text}</p>
                  {msg.brief_url && (
                    <Link
                      href={msg.brief_url}
                      data-testid="generated-brief-link"
                      className="mt-1 inline-flex items-center gap-1 text-sm font-medium text-accent-fg underline-offset-2 hover:underline"
                    >
                      <FileText className="h-4 w-4" aria-hidden />
                      Open the client brief
                    </Link>
                  )}
                </div>
              ) : (
                <div
                  key={msg.id}
                  data-speaker={msg.speaker}
                  className={`max-w-[92%] text-sm sm:max-w-[85%] ${
                    msg.speaker === "user" ? "self-end" : "self-start"
                  }`}
                >
                  <p
                    className={`mb-1 text-xs text-fg-subtle ${msg.speaker === "user" ? "text-right" : ""}`}
                  >
                    {msg.speaker === "user" ? "You" : "Sutra"}
                  </p>
                  <div
                    className={`px-3 py-2 leading-relaxed ${
                      msg.speaker === "user"
                        ? "bg-accent-soft text-fg"
                        : "border border-line bg-surface text-fg"
                    }`}
                  >
                    <p className="whitespace-pre-wrap break-words">{msg.text}</p>
                    {(msg.citations || msg.provenance_dev) && (
                      <ProofPill
                        citations={msg.citations ?? []}
                        provenanceDev={msg.provenance_dev ?? []}
                      />
                    )}
                  </div>
                </div>
              ),
            )}
            <div ref={transcriptEndRef} />
          </section>

          {activeProposal && (
            <ConfirmationCard
              proposal={activeProposal}
              editing={briefEditing}
              editError={briefError}
              onConfirm={(id) => {
                void ensurePlayback();
                clientRef.current?.confirmUi(id, "confirm");
              }}
              onCancel={(id) => clientRef.current?.confirmUi(id, "cancel")}
              onEdit={(id) => clientRef.current?.startBriefEdit(id)}
              onSaveEdit={(id, points) => clientRef.current?.saveBriefEdit(id, points)}
            />
          )}

          <NextStepPrompt done={doneSteps} onRun={runStep} disabled={!connected} />

          {/* Composer */}
          <div className="border border-line bg-surface p-3">
            <p aria-live="polite" className="mb-2 flex items-center gap-2 text-xs text-fg-muted">
              {(micActive || speaking || thinking) && (
                <span aria-hidden className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />
              )}
              {connected ? status : "Connecting…"}
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                sendUtterance(inputText);
              }}
              className="flex items-center gap-2"
            >
              <button
                type="button"
                onClick={toggleMic}
                aria-label={micActive ? "Turn microphone off" : "Turn microphone on"}
                aria-pressed={micActive}
                className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full transition-colors ${
                  micActive
                    ? "bg-danger text-white"
                    : "bg-accent text-white hover:bg-accent-hover"
                }`}
              >
                {micActive ? <MicOff className="h-5 w-5" /> : <Mic className="h-5 w-5" />}
              </button>
              <input
                type="text"
                aria-label="Voice or Hinglish Utterance"
                data-testid="utterance-input"
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                placeholder="Ask in Hinglish or English…"
                className="h-11 min-w-0 flex-1 rounded border border-line-strong bg-surface px-3 text-sm text-fg placeholder:text-fg-subtle focus:border-accent focus:outline-none"
              />
              <button
                type="submit"
                data-testid="send-utterance-btn"
                aria-label="Ask"
                disabled={!connected}
                className="inline-flex h-11 shrink-0 items-center gap-1.5 rounded border border-line-strong px-3 text-sm font-medium text-fg hover:bg-sunken disabled:opacity-50"
              >
                <Send className="h-4 w-4" aria-hidden />
                <span className="hidden sm:inline">Ask</span>
              </button>
              <button
                type="button"
                onClick={handleBargeIn}
                data-testid="barge-in-btn"
                disabled={!connected}
                aria-label="Stop Sutra (Ruko)"
                title="Stop Sutra mid-sentence (Ruko)"
                className={`inline-flex h-11 shrink-0 items-center gap-1.5 rounded border px-3 text-sm font-medium transition-colors disabled:opacity-50 ${
                  speaking || thinking
                    ? "border-warn-edge bg-warn-soft text-warn"
                    : "border-line text-fg-muted hover:bg-sunken hover:text-fg"
                }`}
              >
                <Square className="h-4 w-4" aria-hidden />
                <span className="hidden sm:inline">Stop</span>
              </button>
            </form>
          </div>

          {debug && (
            <DiagnosticsDrawer
              connected={connected}
              voiceMode={voiceMode}
              noiseProfile={noiseProfile}
              onNoiseChange={setNoiseProfile}
              receivedBytes={audioStats.receivedBytes}
              playedSamples={audioStats.playedSamples}
              receivedSeconds={audioStats.receivedBytes / 48000}
              playedSeconds={
                Math.max(0, audioStats.playedSamples - testSamplesRef.current) / AGENT_SAMPLE_RATE
              }
              outputDb={outputDb}
              soundTest={soundTest}
              onTestAgentPath={() => void testAgentPathSound()}
              onTestPlainAudio={() => void testPlainAudioSound()}
            />
          )}
        </div>

        <aside className="hidden lg:sticky lg:top-4 lg:block">
          <GuidedScript done={doneSteps} onRun={runStep} disabled={!connected} />
        </aside>
      </main>
    </div>
  );
}
