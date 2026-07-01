from __future__ import annotations

import pytest

from nekoclaw.provider import ModelInfo, StreamOptions
from nekoclaw.providers import openai_compat
from nekoclaw.providers.openai_compat import OpenAICompatProvider


def test_build_payload_converts_messages_and_tools() -> None:
    payload = openai_compat._build_payload(
        ModelInfo(id="demo-model", provider="openai"),
        {
            "system_prompt": "system text",
            "messages": [
                {"role": "user", "content": "hello"},
                {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "thinking"},
                        {"type": "tool_call", "id": "call-1", "name": "read", "arguments": {"path": "README.md"}},
                    ],
                },
                {"role": "tool", "tool_call_id": "call-1", "content": "file body"},
            ],
            "tools": [
                {
                    "name": "read",
                    "description": "Read a file",
                    "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
                }
            ],
        },
        StreamOptions(max_tokens=512, temperature=0.2, reasoning="medium"),
    )

    assert payload["model"] == "demo-model"
    assert payload["stream"] is True
    assert payload["enable_thinking"] is True
    assert payload["messages"][0] == {"role": "system", "content": "system text"}
    assert payload["messages"][2]["tool_calls"][0]["function"]["name"] == "read"
    assert payload["tools"][0]["function"]["name"] == "read"


@pytest.mark.asyncio
async def test_openai_provider_stream_emits_text_deltas_and_text_end(monkeypatch) -> None:
    def fake_iter_sse_events(url: str, api_key: str, payload: dict[str, object], timeout: float):
        assert url == "https://example.test/v1/chat/completions"
        assert api_key == "demo-key"
        assert payload["model"] == "demo-model"
        assert payload["enable_thinking"] is True
        yield {"choices": [{"delta": {"reasoning_content": "let me think"}, "finish_reason": None}]}
        yield {"choices": [{"delta": {"content": "he"}, "finish_reason": None}]}
        yield {"choices": [{"delta": {"content": "llo"}, "finish_reason": None}]}
        yield {"choices": [{"delta": {}, "finish_reason": "stop"}]}

    monkeypatch.setattr(openai_compat, "_iter_sse_events", fake_iter_sse_events)
    provider = OpenAICompatProvider(api_key="demo-key", base_url="https://example.test/v1")
    events = []
    async for event in provider.stream(
        ModelInfo(id="demo-model", provider="openai"),
        {"system_prompt": "sys", "messages": [], "tools": []},
        StreamOptions(max_tokens=256, reasoning="medium"),
    ):
        events.append(event)

    assert events == [
        {"type": "thinking_delta", "delta": "let me think"},
        {"type": "text_delta", "delta": "he"},
        {"type": "text_delta", "delta": "llo"},
        {"type": "text_end", "content": "hello"},
    ]


@pytest.mark.asyncio
async def test_openai_provider_stream_emits_tool_calls(monkeypatch) -> None:
    def fake_iter_sse_events(url: str, api_key: str, payload: dict[str, object], timeout: float):
        yield {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call-1",
                                "function": {"name": "write", "arguments": "{\"path\":\""},
                            }
                        ]
                    },
                    "finish_reason": None,
                }
            ]
        }
        yield {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "function": {"arguments": "notes.txt\"}"},
                            }
                        ]
                    },
                    "finish_reason": None,
                }
            ]
        }
        yield {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}

    monkeypatch.setattr(openai_compat, "_iter_sse_events", fake_iter_sse_events)
    provider = OpenAICompatProvider(api_key="demo-key", base_url="https://example.test/v1")
    events = []
    async for event in provider.stream(
        ModelInfo(id="demo-model", provider="openai"),
        {"system_prompt": "sys", "messages": [], "tools": []},
        StreamOptions(max_tokens=256),
    ):
        events.append(event)

    assert events == [
        {
            "type": "toolcall_end",
            "tool_call": {"id": "call-1", "name": "write", "arguments": {"path": "notes.txt"}},
        }
    ]
