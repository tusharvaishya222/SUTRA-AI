import { getSessionToken, wsBaseUrl } from "./api-client";
import type { BriefPreview, Role } from "./types";

export type VoiceServerEvent =
  | { type: "session.ready"; session_id: string; role: Role; tenant_id: string; voice_mode?: "gemini_live" | "text_engine" }
  | { type: "session.degraded"; fallback: "text"; reason: string }
  | { type: "transcript.final"; speaker: "user" | "agent"; turn_id: string; text: string; language?: string }
  | { type: "proof.citation"; turn_id: string; citations: string[]; provenance_dev: string[]; role_safe: boolean }
  | {
      type: "action.proposal";
      action_id: string;
      action_type: "stage_pack" | "send_compat_brief" | "create_rfe_ticket";
      readback_text: string;
      expires_at: string;
      preview?: BriefPreview | null;
      edited?: boolean;
      redacted?: boolean;
    }
  | { type: "action.editing"; action_id: string; preview: BriefPreview }
  | { type: "action.edit_error"; action_id: string; error: string; message: string }
  | {
      type: "action.result";
      ok?: boolean;
      status?: string;
      action_id?: string;
      error?: string;
      brief_id?: string;
      brief_url?: string;
      ticket?: { ticket_id?: string };
    }
  | { type: "agent.barge_in"; cancelled_turn_id: string | null; barge_in_cancel_ms: number | null; source?: "speech" | "button" | "gemini" }
  | { type: "metrics.turn"; turn_id: string | null; ttfa_ms: number; mode?: string; barge_in_cancel_ms: number | null; tool_latency_ms: number; estimated_cost_inr: number; breakdown?: TurnLatencyBreakdown };

/** Where a Gemini Live turn's time to first audio went, in ms after the caller stopped speaking. */
export interface TurnLatencyBreakdown {
  silence_window_ms: number | null;
  first_transcript_ms: number | null;
  tools: { name: string; start_ms: number; end_ms: number | null; duration_ms: number | null }[];
  tool_ms_total: number;
  first_audio_ms: number | null;
}

export interface VoiceClientCallbacks {
  onOpen?: () => void;
  onClose?: () => void;
  onEvent: (event: VoiceServerEvent) => void;
  onAudioChunk?: (pcm24kBuffer: ArrayBuffer) => void;
  onAuthError?: (message: string) => void;
}

export class SutraVoiceClient {
  private ws: WebSocket | null = null;
  private generation = 0;
  private readonly callbacks: VoiceClientCallbacks;

  constructor(callbacks: VoiceClientCallbacks) {
    this.callbacks = callbacks;
  }

  connect(sessionId: string, role: Role, tenantId: string, noiseProfile: string): void {
    this.disconnect();
    const generation = ++this.generation;
    void getSessionToken(role)
      .then((token) => {
        if (generation !== this.generation) return; // superseded by a newer connect()
        this.open(sessionId, token, tenantId, noiseProfile);
      })
      .catch((err: unknown) => {
        this.callbacks.onAuthError?.(err instanceof Error ? err.message : String(err));
      });
  }

  private open(sessionId: string, token: string, tenantId: string, noiseProfile: string): void {
    // The token goes in the first message, not the URL, so it never lands in proxy logs.
    const url = `${wsBaseUrl()}/ws/voice/${encodeURIComponent(sessionId)}`;
    const socket = new WebSocket(url);
    socket.binaryType = "arraybuffer";

    socket.onopen = () => {
      socket.send(JSON.stringify({ type: "auth", token }));
      this.callbacks.onOpen?.();
      this.sendJson({
        type: "session.start",
        tenant_id: tenantId,
        language_hint: "hi-Latn",
        noise_profile: noiseProfile,
        stream_chunk_delay_ms: 15,
      });
    };

    socket.onmessage = (msg) => {
      if (msg.data instanceof ArrayBuffer) {
        this.callbacks.onAudioChunk?.(msg.data);
        return;
      }
      if (typeof msg.data === "string") {
        try {
          const parsed = JSON.parse(msg.data) as VoiceServerEvent;
          this.callbacks.onEvent(parsed);
        } catch {
          // Ignore malformed frame
        }
      }
    };

    socket.onclose = () => {
      if (this.ws !== socket) return;
      this.ws = null;
      this.callbacks.onClose?.();
    };

    this.ws = socket;
  }

  disconnect(): void {
    this.generation += 1;
    if (this.ws) {
      const socket = this.ws;
      this.ws = null;
      socket.close();
      this.callbacks.onClose?.();
    }
  }

  sendJson(payload: Record<string, unknown>): boolean {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return false;
    this.ws.send(JSON.stringify(payload));
    return true;
  }

  sendPcmChunk(pcm16Buffer: ArrayBuffer): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(pcm16Buffer);
    }
  }

  sendUtterance(text: string): boolean {
    return this.sendJson({ type: "text.utterance", text });
  }

  triggerBargeIn(): void {
    this.sendJson({ type: "audio.vad_speech_start" });
  }

  confirmUi(actionId: string, decision: "confirm" | "cancel"): void {
    this.sendJson({ type: "action.confirm_ui", action_id: actionId, decision });
  }

  /** Hold a client brief on the server so it can't be sent while it is being edited. */
  startBriefEdit(actionId: string): void {
    this.sendJson({ type: "action.edit_start", action_id: actionId });
  }

  /** Re-propose the held brief with edited points, or unchanged when points is null. */
  saveBriefEdit(actionId: string, summaryPoints: string[] | null): void {
    this.sendJson({ type: "action.edit_save", action_id: actionId, summary_points: summaryPoints });
  }
}
