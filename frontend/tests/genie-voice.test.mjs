import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { useGenieVoice } from "../src/app/use-genie-voice.ts";

function microphone(t) {
  const sent = [], drafts = [];
  let voice, mic;
  class Recognition {
    start() { mic = this; }
    stop() { this.onend(); }
    result(...segments) {
      this.onresult({ results: segments.map(([transcript, isFinal]) =>
        Object.assign([{ transcript }], { isFinal })) });
    }
  }
  globalThis.window = { isSecureContext: true, SpeechRecognition: Recognition, setTimeout: fn => fn() };
  t.after(() => { delete globalThis.window; });
  function Harness() {
    voice = useGenieVoice(true, text => drafts.push(text), text => sent.push(text));
    return null;
  }
  renderToStaticMarkup(createElement(Harness));
  voice.dictate();
  return { get mic() { return mic; }, stop: voice.dictate, sent, drafts };
}

test("replaces interim guesses and keeps finalized words across a microphone restart", t => {
  const session = microphone(t);
  session.mic.result(["Show me dosa", true], ["in Mum", false]);
  session.mic.result(["Show me dosa", true], ["in Mumbai", true]);
  const old = session.mic;
  old.onend();
  old.result(["ignore this stale event", true]);
  session.mic.result(["without peanuts", true], ["under 300", false]);
  session.stop();
  const expected = "Show me dosa in Mumbai without peanuts under 300";
  assert.equal(session.drafts.at(-1), expected);
  assert.deepEqual(session.sent, [expected]);
});

test("an overlong recording cannot send an earlier incomplete command", t => {
  const session = microphone(t);
  session.mic.result(["yes", false]);
  session.mic.result(["yes but wait ".repeat(30), true]);
  assert.deepEqual(session.sent, []);
});

test("losing microphone access never submits a partial request", t => {
  const session = microphone(t);
  session.mic.result(["yes", false]);
  session.mic.onerror({ error: "not-allowed" });
  session.mic.onend();
  assert.deepEqual(session.sent, []);
});
