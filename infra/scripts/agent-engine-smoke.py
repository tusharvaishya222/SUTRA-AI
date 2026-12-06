"""Smoke test for the deployed Agent Engine agent: same question, three identities.

  backend/.venv/Scripts/python.exe infra/scripts/agent-engine-smoke.py <reasoningEngines resource path>

Expected (the role comes from the backend's GEMINI_ENTERPRISE_ROLE_MAP, never the agent):
  core-dev@sutra.demo   -> capability_lookup result includes code_provenance (file:line)
  support@sutra.demo    -> same verdict, no code_provenance
  stranger@sutra.demo   -> tool call refused (FORBIDDEN: not in the role directory)
Exit code 0 only if all three hold.
"""

from __future__ import annotations

import json
import os
import sys

QUESTION = (
    "Does PostgreSQL 16 support rotate_password with scram-sha-256 auth? "
    "Use capability_lookup and tell me which file implements it if you can see it."
)


def ask(agent, user_id: str) -> tuple[list[dict], str]:
    session = agent.create_session(user_id=user_id)
    sid = session["id"] if isinstance(session, dict) else session.id
    tool_results: list[dict] = []
    text: list[str] = []
    for event in agent.stream_query(user_id=user_id, session_id=sid, message=QUESTION):
        for part in (event.get("content") or {}).get("parts") or []:
            if part.get("function_call"):
                print(f"   -> tool call: {part['function_call'].get('name')}")
            if part.get("function_response"):
                resp = part["function_response"]
                tool_results.append({"name": resp.get("name"), "response": resp.get("response")})
            if part.get("text"):
                text.append(part["text"])
    try:
        agent.delete_session(user_id=user_id, session_id=sid)
    except Exception as exc:  # noqa: BLE001 - cleanup only
        print(f"   (session cleanup skipped: {exc})")
    return tool_results, "".join(text).strip()


def has_provenance(results: list[dict]) -> bool:
    return "code_provenance" in json.dumps(results)


def refused(results: list[dict]) -> bool:
    return any((r.get("response") or {}).get("error") == "FORBIDDEN" for r in results)


def main() -> int:
    import vertexai
    from vertexai import agent_engines

    resource = sys.argv[1]
    project = resource.split("/")[1]
    location = resource.split("/")[3]
    vertexai.init(project=os.environ.get("GOOGLE_CLOUD_PROJECT", project), location=location)
    agent = agent_engines.get(resource)

    checks: list[tuple[str, bool]] = []
    for user, expect in (
        ("core-dev@sutra.demo", "provenance"),
        ("support@sutra.demo", "no_provenance"),
        ("stranger@sutra.demo", "refused"),
    ):
        print(f"\n== {user}")
        results, answer = ask(agent, user)
        print(f"   answer: {answer[:400]}")
        lookups = [r for r in results if r["name"] == "capability_lookup"]
        if expect == "provenance":
            ok = bool(lookups) and has_provenance(lookups)
        elif expect == "no_provenance":
            ok = bool(lookups) and not has_provenance(lookups) and not refused(lookups)
        else:
            ok = bool(results) and all(refused([r]) for r in results)
        print(f"   tool results: {len(results)}; expected {expect}: {'PASS' if ok else 'FAIL'}")
        checks.append((user, ok))

    print("\n" + ("ALL PASS" if all(ok for _, ok in checks) else "FAILED"))
    return 0 if all(ok for _, ok in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
