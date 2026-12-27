import asyncio
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import httpx
from fastapi import HTTPException

from app.modules.genie import ai, router
from app.modules.genie.schemas import GenieAgentRequest


def frame(arguments, **fields):
    delta = {"tool_calls": [{"function": fields | {"arguments": arguments}}]}
    return ("data: " + json.dumps({"choices": [{"delta": delta}]}) + "\n\n").encode()


class Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks

    async def __aiter__(self):
        for chunk in self.chunks:
            if isinstance(chunk, asyncio.Event):
                await asyncio.wait_for(chunk.wait(), 2)
            else:
                yield chunk


async def events(prompt):
    response = await router.genie_agent_stream(GenieAgentRequest(prompt=prompt), Mock(id=1), AsyncMock())
    async for event in response.body_iterator:
        name, data = event.splitlines()[:2]
        yield name.removeprefix("event: "), json.loads(data.removeprefix("data: "))


class GenieStreaming(IsolatedAsyncioTestCase):
    def providers(self, *streams):
        responses = iter(streams)

        def handle(request):
            self.assertTrue(json.loads(request.content)["stream"])
            return httpx.Response(200, stream=Chunks(next(responses)))

        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.enterContext(patch.object(ai.httpx, "AsyncClient", return_value=client))
        self.enterContext(patch.object(ai.ProviderTurn, "available", return_value=[
            (f"test{i}", "unused", "model", "https://provider.invalid/") for i in range(len(streams))
        ]))

    async def test_first_delta_arrives_before_provider_finishes(self):
        resume = asyncio.Event()
        self.providers([
            frame('{"action":"conversation","message":"Try', name="genie_action"),
            resume,
            frame(r' \"idli\" for \u20'),
            frame(r'b9100."}'),
            b'data: {"usage":{"total_tokens":42},"choices":[]}\n\n',
            b"data: [DONE]\n\n",
        ])
        text = ""
        results = []
        async for kind, payload in events("What goes well with sambar?"):
            if kind == "delta":
                if not text:
                    self.assertEqual(payload, {"text": "Try"})
                    resume.set()
                text += payload["text"]
            results.append((kind, payload))
        self.assertEqual(text, 'Try "idli" for ₹100.')
        self.assertEqual(results[-1][0], "complete")
        self.assertEqual(results[-1][1]["reply"], text)
        self.assertEqual(results[-1][1]["estimated_tokens"], 42)

    async def test_retry_discards_draft_and_never_exposes_tool_arguments(self):
        self.providers([
            frame('{"action":"conversation","message":"Partial', name="genie_action"),
            b'data: {"error":{"message":"private diagnostic"}}\n\n',
        ], [
            frame('{"action":"conversation","order_id":"internal-id","message":"Hello!"}', name="genie_action"),
            b"data: [DONE]\n\n",
        ])
        results = [item async for item in events("What goes well with sambar?")]
        self.assertEqual([(k, v) for k, v in results if k in {"delta", "reset"}], [
            ("delta", {"text": "Partial"}), ("reset", {}), ("delta", {"text": "Hello!"}),
        ])
        self.assertNotIn("internal-id", str(results))
        self.assertNotIn("private diagnostic", str(results))
        self.assertEqual(results[-1][1]["reply"], "Hello!")

    async def test_local_reply_reassembles_exactly(self):
        results = [item async for item in events("Hi")]
        self.assertEqual(results[0][0], "trace")
        parts = [value["text"] for kind, value in results if kind == "delta"]
        self.assertGreater(len(parts), 1)
        self.assertEqual("".join(parts), results[-1][1]["reply"])
        self.assertEqual([kind for kind, _ in results].count("complete"), 1)

    async def test_tool_failure_never_announces_success(self):
        self.providers([
            frame('{"action":"preview_order","message":"Fake success!"}', name="genie_action"),
            b"data: [DONE]\n\n",
        ])
        with patch.object(router, "preview_user_order", side_effect=HTTPException(409, "Cart changed.")):
            results = [item async for item in events("Could I check my basket total?")]
        self.assertEqual(results[-1], ("error", {"message": "Cart changed."}))
        self.assertFalse(any(kind in {"delta", "complete"} for kind, _ in results))
