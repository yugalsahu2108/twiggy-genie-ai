import assert from "node:assert/strict";
import test from "node:test";
import { readGenieStream } from "../src/app/genie-stream.ts";

function event(type, data) {
  return "event: " + type + "\r\ndata: " + JSON.stringify(data) + "\r\n\r\n";
}

function receive(payload, splitBytes = false, reduced = true) {
  const bytes = new TextEncoder().encode(payload);
  const stream = new ReadableStream({
    start(controller) {
      if (splitBytes) {
        for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      } else controller.enqueue(bytes);
      controller.close();
    },
  });
  const trace = [], drafts = [];
  const result = readGenieStream(stream, step => trace.push(step), text => drafts.push(text), reduced);
  return { trace, drafts, result };
}

test("handles split UTF-8 and never treats reply text as an event header", async () => {
  const reply = "₹300 · हाँ event: error";
  const { result, trace, drafts } = receive(
    event("trace", { message: "Checking" }) + event("delta", { text: "₹300" }) +
    event("delta", { text: " · हाँ event: error" }) + event("complete", { reply, state: { ready: true } }), true,
  );
  assert.deepEqual(await result, { reply, state: { ready: true } });
  assert.deepEqual(trace, ["Checking"]);
  assert.deepEqual(drafts, ["₹300", reply]);
});

test("renders buffered updates in order and discards queued text on retry", async () => {
  const { result, drafts } = receive(
    event("delta", { text: "Old" }) + event("delta", { text: " draft" }) + event("reset", {}) +
    event("delta", { text: "Try" }) + event("delta", { text: " a" }) + event("delta", { text: " dosa" }) +
    event("complete", { reply: "Try a dosa" }), false, false,
  );
  assert.equal((await result).reply, "Try a dosa");
  assert.deepEqual(drafts, ["Old", "", "Try", "Try a", "Try a dosa"]);
});

test("clears partial text when a stream fails or disconnects", async () => {
  for (const ending of ["", event("error", { message: "Cart changed" })]) {
    const { result, drafts } = receive(event("delta", { text: "Draft" }) + ending);
    await assert.rejects(result, /stream ended|Cart changed/);
    assert.deepEqual(drafts, ["Draft", ""]);
  }
});
