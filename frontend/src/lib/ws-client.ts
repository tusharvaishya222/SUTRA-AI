import { WS_URL } from "./api-client";
import type { Role } from "./types";

export type VoiceServerEvent =
  | { type: "session.ready"; session_id: string; role: Role; tenant_id: string }
  | { type: "transcript.final"; speaker: "user" | "agent"; turn_id: string; text: string; language?: string }
  | { type: "proof.citation"; turn_id: string; citations: string[]; provenance_dev: string[]; role_safe: boolean }
  | { type: "action.proposal"; action_id: string; action_type: "stage_pack" | "send_compat_brief" | "create_rfe_ticket"; readback_text: string; expires_at: string }
  | {
      type: "action.result";
      ok?: boolean;
      status?: string;
      brief_id?: string;
      brief_url?: string;
      ticket?: { ticket_id?: string };
    }
  | { type: "agent.barge_in"; cancelled_turn_id: string | null; barge_in_cancel_ms: number }
  | { type: "metrics.turn"; turn_id: string; ttfa_ms: number; barge_in_cancel_ms: number | null; tool_latency_ms: number; estimated_cost_inr: number };

export interface VoiceClientCallbacks {
  onOpen?: () => void;
  onClose?: () => void;
  onEvent: (event: VoiceServerEvent) => void;
  onAudioChunk?: (pcm24kBuffer: ArrayBuffer) => void;
}

export class SutraVoiceClient {
  private ws: WebSocket | null = null;
  private readonly callbacks: VoiceClientCallbacks;

  constructor(callbacks: VoiceClientCallbacks) {
    this.callbacks = callbacks;
  }

  connect(sessionId: string, role: Role, tenantId: string, noiseProfile: string): void {
    this.disconnect();
    const url = `${WS_URL}/ws/voice/${encodeURIComponent(sessionId)}?role=${encodeURIComponent(role)}`;
    const socket = new WebSocket(url);
    socket.binaryType = "arraybuffer";

    socket.onopen = () => {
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
      this.callbacks.onClose?.();
    };

    this.ws = socket;
  }

  disconnect(): void {
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
  }

  sendJson(payload: Record<string, unknown>): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(payload));
    }
  }

  sendPcmChunk(pcm16Buffer: ArrayBuffer): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(pcm16Buffer);
    }
  }

  sendUtterance(text: string): void {
    this.sendJson({ type: "text.utterance", text });
  }

  triggerBargeIn(): void {
    this.sendJson({ type: "audio.vad_speech_start" });
  }

  confirmUi(actionId: string, decision: "confirm" | "cancel"): void {
    this.sendJson({ type: "action.confirm_ui", action_id: actionId, decision });
  }
}
