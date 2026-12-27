// The server can send several events in a single network read, or split one
// event (including a UTF-8 character) across many reads.
export async function readGenieStream<T extends { reply: string }>(
  stream: ReadableStream<Uint8Array>,
  onTrace: (message: string) => void,
  onDraft: (text: string) => void,
  reduceMotion: boolean,
): Promise<T> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let draft = "";
  const pending: string[] = [];
  let timer: ReturnType<typeof setTimeout> | undefined;
  let finish: (() => void) | undefined;
  let framesLeft = 10;

  // Render the first delta immediately. Smooth bursts from buffering proxies
  // without slowing network reads or delaying longer answers word by word.
  function paint() {
    timer = undefined;
    if (!pending.length) return;
    const count = Math.ceil(pending.length / (finish ? framesLeft-- : 6));
    draft += pending.splice(0, count).join("");
    onDraft(draft);
    if (finish && !pending.length) {
      finish();
      return;
    }
    timer = setTimeout(paint, 28);
  }

  function reset() {
    clearTimeout(timer);
    timer = undefined;
    pending.length = 0;
    draft = "";
    onDraft("");
  }

  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() || "";
      for (const block of blocks) {
        const lines = block.split(/\r?\n/);
        const type = lines.find(line => line.startsWith("event:"))?.slice(6).trim();
        const raw = lines.filter(line => line.startsWith("data:")).map(line => line.slice(5)).join("\n");
        if (!type || !raw) continue;
        const event = JSON.parse(raw);
        if (type === "error") throw new Error(event.message || "Genie is unavailable right now.");
        if (type === "trace" && event.message) onTrace(event.message);
        if (type === "reset") reset();
        if (type === "delta" && typeof event.text === "string") {
          if (reduceMotion) {
            draft += event.text;
            onDraft(draft);
          } else {
            pending.push(event.text);
            if (timer === undefined) paint();
          }
        }
        if (type === "complete" && typeof event.reply === "string") {
          // Bound catch-up time even when the whole reply arrived at once.
          if (pending.length && !globalThis.document?.hidden) {
            await new Promise<void>(resolve => { finish = resolve; });
          }
          return event as T;
        }
      }
      if (done) throw new Error("Genie stream ended before a response was received.");
    }
  } catch (error) {
    reset();
    throw error;
  } finally {
    clearTimeout(timer);
    await reader.cancel().catch(() => {});
  }
}
