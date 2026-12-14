"""Opt-in HTTP smoke check. This consumes the server's signed-in Codex allowance."""

import argparse
from uuid import uuid4

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Allow two actual Codex calls")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    if not args.live:
        parser.error("Explicitly pass --live to run two real chat turns")
    code = "devbox-" + uuid4().hex
    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=150) as client:
        client.get("/health").raise_for_status()
        first = client.post(
            "/v1/chat/completions",
            json={
                "model": "codex",
                "messages": [{"role": "user", "content": f"Remember this code: {code}. Reply OK."}],
            },
        )
        first.raise_for_status()
        cid = first.json()["conversation_id"]
        second = client.post(
            "/v1/chat/completions",
            json={
                "model": "codex",
                "conversation_id": cid,
                "messages": [{"role": "user", "content": "What code did I ask you to remember?"}],
            },
        )
        second.raise_for_status()
        if code not in second.json()["choices"][0]["message"]["content"]:
            raise SystemExit("FAIL: the resumed conversation did not recall the synthetic code")
        history = client.get(f"/v1/conversations/{cid}")
        history.raise_for_status()
        if len(history.json()["messages"]) != 4:
            raise SystemExit("FAIL: expected four persisted messages")
    print(f"OK: two real turns, conversation resume and persisted history ({cid})")


if __name__ == "__main__":
    main()
