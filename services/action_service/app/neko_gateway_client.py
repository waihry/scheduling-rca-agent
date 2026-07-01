from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import uuid4

import websockets


class NekoGatewayError(RuntimeError):
    pass


async def run_neko_chat(
    *,
    url: str,
    token: str | None,
    message: str,
    session_key: str,
    timeout_seconds: int = 180,
) -> dict[str, Any]:
    """Send one chat request to NekoClaw gateway and wait for the final answer."""
    events: list[dict[str, Any]] = []
    final_text = ""
    run_id = ""
    tool_call_count = 0
    rca_tool_call_count = 0

    async with websockets.connect(url, max_size=2 * 1024 * 1024) as ws:
        await _connect(ws, token)
        response = await _request(
            ws,
            "chat.send",
            {"sessionKey": session_key, "message": message},
        )
        if isinstance(response, dict):
            run_id = str(response.get("runId") or "")

        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise NekoGatewayError("NekoClaw analysis timed out.")

            raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
            frame = json.loads(raw)
            if frame.get("type") != "event":
                continue

            event_name = str(frame.get("event") or "")
            payload = frame.get("payload") or {}
            if event_name == "agent":
                safe_payload = _safe_payload(payload)
                events.append({"event": event_name, **safe_payload})
                if safe_payload.get("type") == "tool_execution_start":
                    tool_call_count += 1
                    tool_name = str(safe_payload.get("tool_name") or "")
                    if tool_name in RCA_TOOL_NAMES:
                        rca_tool_call_count += 1
                continue

            if event_name != "chat":
                continue

            state = str(payload.get("state") or "")
            if payload.get("runId") and run_id and payload.get("runId") != run_id:
                continue
            events.append({"event": event_name, **_safe_payload(payload)})
            if state == "final":
                final_text = str(payload.get("text") or "")
                break
            if state == "error":
                raise NekoGatewayError(str(payload.get("error") or "NekoClaw analysis failed."))

    if rca_tool_call_count == 0:
        raise NekoGatewayError(
            "NekoClaw did not execute any RCA tool. "
            "The model returned plain text or only non-RCA tool calls."
        )

    return {
        "run_id": run_id,
        "session_key": session_key,
        "answer": final_text,
        "events": events,
        "tool_call_count": tool_call_count,
        "rca_tool_call_count": rca_tool_call_count,
    }


async def _connect(ws: Any, token: str | None) -> None:
    raw = await ws.recv()
    frame = json.loads(raw)
    if frame.get("type") != "event" or frame.get("event") != "connect.challenge":
        raise NekoGatewayError("NekoClaw gateway did not send connect.challenge.")
    nonce = (frame.get("payload") or {}).get("nonce")
    await _request(ws, "connect", {"token": token, "nonce": nonce})


async def _request(ws: Any, method: str, params: dict[str, Any]) -> Any:
    request_id = str(uuid4())
    await ws.send(json.dumps({
        "type": "req",
        "id": request_id,
        "method": method,
        "params": params,
    }, ensure_ascii=False))

    while True:
        raw = await ws.recv()
        frame = json.loads(raw)
        if frame.get("type") != "res" or frame.get("id") != request_id:
            continue
        if not frame.get("ok"):
            error = frame.get("error") or {}
            raise NekoGatewayError(str(error.get("message") or f"{method} failed"))
        return frame.get("payload")


def _safe_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"payload": payload}
    return dict(payload)


RCA_TOOL_NAMES = {
    "start_rca_session",
    "get_current_context",
    "execute_entity_action",
    "jump_to_entity",
    "backtrack_focus",
    "get_reasoning_graph",
    "synthesize_current_evidence",
}
