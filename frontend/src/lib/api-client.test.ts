import { describe, expect, it } from "vitest";

import { wsBaseUrl } from "./api-client";

describe("wsBaseUrl", () => {
  it("uses the explicit WebSocket URL when set", () => {
    expect(wsBaseUrl("http://127.0.0.1:8000", "ws://example.test:9000/")).toBe(
      "ws://example.test:9000",
    );
  });

  it("derives ws:// or wss:// from the backend URL", () => {
    expect(wsBaseUrl("http://127.0.0.1:8000", undefined)).toBe("ws://127.0.0.1:8000");
    expect(wsBaseUrl("https://sutra.example.app", undefined)).toBe("wss://sutra.example.app");
  });

  it("falls back to the page origin for the same-origin hosted build", () => {
    expect(wsBaseUrl("", undefined, { protocol: "https:", host: "sutra-live.a.run.app" })).toBe(
      "wss://sutra-live.a.run.app",
    );
    expect(wsBaseUrl("", undefined, { protocol: "http:", host: "127.0.0.1:8080" })).toBe(
      "ws://127.0.0.1:8080",
    );
  });
});
