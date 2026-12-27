"use client";

import Link from "next/link";
import { FormEvent, useEffect, useEffectEvent, useRef, useState } from "react";
import { useGenieVoice } from "./use-genie-voice";
import { readGenieStream } from "./genie-stream";
import OrderSwoosh from "./order-swoosh";

type Result = { id: string; name: string; city: string; cuisine: string; rating: number; min_dish_price: number | null; estimated_eta_minutes: number | null; travel_minutes?: number | null; featured_dish?: { id: string; name: string; price: number; quantity?: number; estimated_total?: number } | null };
type Preview = {
  eta_minutes?: number; eta_basis?: string;
  items: { dish_id: string; dish_name: string; quantity: number; line_total: number }[];
  subtotal: number; tax_amount: number; delivery_fee: number; total_amount: number;
  requires_second_confirmation: boolean;
  max_total?: number | null; exceeds_default_budget?: boolean;
};
type Response = {
  tool_calls?: string[];
  reply: string; trace?: string[]; restaurants?: Result[]; action?: string; state?: Record<string, string>;
  placed_order_id?: string | null; cart_updated?: boolean; detail?: string;
  preview?: Preview | null;
  preview_restaurant?: string | null;
};
type ChatMessage = { id: number; role: "user" | "assistant"; content: string; response?: Response };

function OrderPreview({ preview, restaurant }: { preview: Preview; restaurant?: string | null }) {
  return <section className="genie-receipt" aria-label="Order preview">
    <strong>Order preview</strong>
    {restaurant && <small>{restaurant}</small>}
    {preview.items.map(item => <div key={item.dish_id}>
      <span>{item.quantity} × {item.dish_name}</span><b>₹{item.line_total}</b>
    </div>)}
    <div className="genie-subtotal"><span>Subtotal</span><span>₹{preview.subtotal}</span></div>
    <div><span>Tax</span><span>₹{preview.tax_amount}</span></div>
    <div><span>Delivery</span><span>{preview.delivery_fee ? "₹" + preview.delivery_fee : "Free"}</span></div>
    <div className="genie-total"><b>Total</b><b>₹{preview.total_amount}</b></div>
    {preview.eta_minutes != null && <small>{preview.eta_minutes} min · {preview.eta_basis === "city_center" ? "city-centre delivery estimate" : preview.eta_basis === "prep_only" ? "preparation only" : "estimated delivery"}</small>}
    {preview.max_total != null && <small>Order limit including fees · ₹{preview.max_total}</small>}
    {preview.exceeds_default_budget && <small>This total exceeds your saved budget.</small>}
    <p>{preview.requires_second_confirmation
      ? "This total is above ₹2,000. Reply yes to continue, then confirm again to place it."
      : "Place this order? Reply yes or haan to confirm."}</p>
  </section>;
}

function spokenReply(data: Response) {
  const dishes = (data.restaurants ?? []).slice(0, 3).map(r =>
    r.featured_dish ? (r.featured_dish.quantity ?? 1) + " " + r.featured_dish.name + " from " + r.name + " for " + (r.featured_dish.estimated_total ?? r.featured_dish.price) + " rupees." : r.name
  );
  const lead = data.placed_order_id
    ? "Okay, your order is placed."
    : data.preview
      ? "Okay, I prepared your order preview."
      : "";
  return [lead, data.reply, ...dishes].filter(Boolean).join(" ");
}

export default function GenieChat({ latitude, longitude }: { latitude?: string; longitude?: string }) {
  const [open, setOpen] = useState(false);
  const [prompt, setPrompt] = useState("");
  const voice = useGenieVoice(open, setPrompt, text => { void send(text, undefined, true); });
  const thread = useRef<HTMLDivElement>(null);
  const modal = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = modal.current;
    if (!open || !dialog) return;
    dialog.showModal();
    return () => dialog.close();
  }, [open]);
  const [answer, setAnswer] = useState<Response | null>(null);
  const [celebrate, setCelebrate] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [liveTrace, setLiveTrace] = useState<string[]>([]);
  const [draft, setDraft] = useState("");
  const followReply = useRef(true);
  const conversation = useRef<Record<string, string>>({});
  const autoSpokenResponse = useRef(false);
  const suggestions = useRef<{ id: string; name: string; rating: number; restaurant_name: string; price: number }[]>([]);
  const [watch, setWatch] = useState("");
  const [status, setStatus] = useState("");
  useEffect(() => {
    if (open && thread.current && followReply.current) thread.current.scrollTop = thread.current.scrollHeight;
  }, [open, messages, answer, error, status, draft, liveTrace]);
  const readReply = useEffectEvent((reply: Response) => {
    if (!open || !voice.readAloud) return;
    if (autoSpokenResponse.current) {
      autoSpokenResponse.current = false;
      return;
    }
    voice.speak(spokenReply(reply));
  });
  useEffect(() => {
    if (answer) readReply(answer);
  }, [answer]);
  useEffect(() => {
    if (!watch || !open) return;
    const controller = new AbortController();
    async function stream() {
      try {
        const token = sessionStorage.getItem("twiggy_access_token");
        if (!token) return;
        const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL || ""}/api/orders/${watch}/stream`, {
          headers: { Authorization: "Bearer " + token }, cache: "no-store", signal: controller.signal,
        });
        if (!response.ok || !response.body) throw new Error();
        const reader = response.body.getReader(); const decoder = new TextDecoder(); let buffer = "";
        while (!controller.signal.aborted) {
          const chunk = await reader.read();
          buffer += decoder.decode(chunk.value || new Uint8Array(), { stream: !chunk.done });
          const blocks = buffer.split("\n\n"); buffer = blocks.pop() || "";
          for (const block of blocks) {
            const line = block.split("\n").find(item => item.startsWith("data: ")); if (!line) continue;
            try {
              const order = JSON.parse(line.slice(6)) as { status: string; eta_minutes: number };
              if (block.includes("event: update")) setStatus(`Order #${watch.slice(0, 8)} · ${order.status.replaceAll("_", " ").toLowerCase()} · ${order.eta_minutes} min estimated`);
            } catch { /* ignore malformed events */ }
          }
          if (chunk.done) break;
        }
      } catch {
        if (controller.signal.aborted) return;
        setStatus("Live tracking disconnected. Ask Genie to track your order again.");
      }
    }
    void stream();
    return () => { controller.abort(); };
  }, [open, watch]);

  async function ask(event: FormEvent) {
    event.preventDefault();
    await send(prompt.trim());
  }

  async function send(requestedPrompt: string, fromCard?: Response, fromVoice = false) {
    if (loading || (!fromVoice && voice.listening) || !requestedPrompt) return;
    voice.silence();
    voice.setNotice("");
    followReply.current = true;
    setDraft("");
    setLoading(true); setError("");
    setAnswer(null);
    setLiveTrace([]);
    setPrompt("");
    setMessages(previous => [
      ...previous,
      ...(answer ? [{ id: Date.now() - 1, role: "assistant" as const, content: answer.reply, response: answer }] : []),
      { id: Date.now(), role: "user", content: requestedPrompt },
    ]);
    try {
      const token = sessionStorage.getItem("twiggy_access_token") || "";
      if (!token) { window.location.assign("/login"); return; }
      const requestState = { ...conversation.current };
      if (fromCard) {
        suggestions.current = displayedCards(fromCard);
        delete requestState.pending_quantity;
        const limit = Number(fromCard.state?.max_total);
        if (limit && (!requestState.max_total || limit < Number(requestState.max_total))) {
          requestState.max_total = String(limit);
        }
      }
      // The latest reply is rendered separately until the next send. Exclude
      // menus, account records, tool traces and checkout state from chat history.
      const turns = messages.flatMap((message, index) => {
        if (message.role !== "user") return [];
        const reply = index === messages.length - 1 ? answer : messages[index + 1].response;
        return [{ prompt: message.content, reply: reply?.action === "conversation" ? reply.reply : "" }];
      }).slice(-8);
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? ""}/api/genie/agent/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify({
          prompt: requestedPrompt,
          ...(latitude && longitude ? { latitude: Number(latitude), longitude: Number(longitude) } : {}),
          context: turns.map(turn => turn.prompt),
          replies: turns.map(turn => turn.reply),
          recommendations: suggestions.current,
          card_search: fromCard?.state?.search,
          state: requestState,
        }),
      });
      if (!response.ok || !response.body) {
        const raw = await response.text();
        let detail = "Genie is unavailable right now.";
        try { detail = (JSON.parse(raw) as { detail?: string }).detail || detail; } catch { /* keep the friendly fallback */ }
        throw new Error(detail);
      }
      const data = await readGenieStream<Response>(
        response.body, message => setLiveTrace(previous => [...previous, message]),
        setDraft, window.matchMedia("(prefers-reduced-motion: reduce)").matches,
      );
      conversation.current = data.state || {};
      const tracked = data.state?.tracked_order_id || "";
      if (tracked !== watch) setStatus("");
      setWatch(tracked);
      if (data.cart_updated || data.placed_order_id || ["change_quantity", "swap_dish", "remove_from_cart", "clear_cart"].includes(data.action || "")) {
        window.dispatchEvent(new Event("twiggy-cart-updated"));
      }
      if (data.placed_order_id) suggestions.current = [];
      if (data.action === "search") {
        suggestions.current = displayedCards(data);
      }
      setLiveTrace([]);
      setCelebrate(!!data.placed_order_id);
      setAnswer(data);
      if (fromVoice) {
        autoSpokenResponse.current = true;
        voice.speak(spokenReply(data));
      }
    } catch (reason) {
      const { max_total, search, tracked_order_id, last_dish } = conversation.current;
      conversation.current = { max_total, search, tracked_order_id, last_dish };
      setError(reason instanceof Error ? reason.message : "Genie is unavailable right now.");
    } finally { setDraft(""); setLoading(false); }
  }

  function displayedCards(response: Response) {
    return (response.restaurants ?? []).flatMap(r =>
      r.featured_dish ? [{ ...r.featured_dish, rating: r.rating, restaurant_name: r.name }] : []);
  }

  function renderResults(response: Response) {
    if (!response.restaurants?.length) return null;
    return <div className="genie-results">
      {response.restaurants.map((result, index) => {
        const dish = result.featured_dish;
        return <article className="genie-result" key={result.id}>
          <Link href={`/restaurants/${result.id}`} onClick={closeChat}>
            <span><b>{index + 1}. {result.name}</b><small>{result.cuisine} · {result.city}</small></span>
            <strong>★ {result.rating.toFixed(1)}</strong>
          </Link>
          {dish && <div className="genie-pick">
            <span><span>{(dish.quantity ?? 1) > 1 ? dish.quantity + " × " : ""}{dish.name}</span>
              <b>₹{dish.price} each</b>
              {dish.estimated_total != null && <small>₹{dish.estimated_total} with tax and delivery</small>}
              {result.estimated_eta_minutes != null && <small>{result.estimated_eta_minutes} min {result.travel_minutes == null ? "prep" : "estimated delivery"}</small>}
            </span>
            <button type="button" onClick={() => send(`Add option ${index + 1}`, response)}
              aria-label={`Add ${dish.quantity ?? 1} × ${dish.name} from ${result.name}`}
              disabled={busy}>+ Add{(dish.quantity ?? 1) > 1 ? " " + dish.quantity : ""}</button>
          </div>}
        </article>;
      })}
    </div>;
  }

  function closeChat() {
    setOpen(false);
    setCelebrate(false);
  }

  const busy = loading || voice.listening;
  const approval = !error && answer?.state?.confirmation_id && answer.state;
  const canReview = answer?.cart_updated && !approval;

  return <>
    <button id="genie-chat-trigger" className="floating-genie" type="button" onClick={() => setOpen(true)}><span>✦</span> Ask Genie</button>
    {open && <dialog ref={modal} className="genie-overlay" aria-labelledby="genie-title"
      onCancel={closeChat} onClick={event => { if (event.target === event.currentTarget) closeChat(); }}>
      <section className="genie-chat">
        <header className="genie-chat-head">
          <div className="genie-agent"><span className="genie-agent-orb" aria-hidden="true">✦</span>
            <div><strong id="genie-title">Twiggy Genie</strong><small>Food assistant · English & Hinglish</small></div>
          </div>
          <button className="genie-close" type="button" aria-label="Close Genie" onClick={closeChat}>×</button>
        </header>
        <div ref={thread} className="genie-conversation" aria-live="polite" onScroll={event => {
          const el = event.currentTarget;
          followReply.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
        }}>
          {messages.length === 0 && <div className="genie-welcome">
            <span className="genie-welcome-icon">✦</span><h2>Hi, I’m Genie.</h2>
            <p>Ask in English or Hinglish, or tap the mic to dictate your order.</p>
            <button type="button" className="genie-suggestion" disabled={voice.listening} onClick={() => send("What should I eat now?")}>Suggest a meal for right now →</button>
            <button type="button" className="genie-suggestion" disabled={voice.listening} onClick={() => send("What should I eat based on the weather?")}>Suggest for today’s weather →</button>
            <button type="button" className="genie-suggestion" disabled={voice.listening} onClick={() => send("Mumbai mein ₹300 ke andar veg dosa dikhao")}>Mumbai mein ₹300 ke andar veg dosa dikhao</button>
          </div>}
          {messages.map((message, index) => <div className={"genie-message " + message.role + (index === messages.length - 1 ? " incoming" : "")} key={message.id}><div className="genie-bubble">{message.content}{message.response && renderResults(message.response)}</div></div>)}
          {(loading || answer) && <div className="genie-message assistant" aria-busy={loading}>
            <div className="genie-bubble genie-answer">
              {loading && (draft
                ? <p className="genie-draft" aria-hidden="true">{draft}</p>
                : <div className="genie-typing"><span /><span /><span /> <em>Genie is working</em></div>)}
              {loading && liveTrace.length > 0 && <div className="genie-live-trace">
                {liveTrace.map((step, index) => <span key={index}><i>{index + 1}</i>{step}</span>)}
              </div>}
              {answer && <>
                {answer.placed_order_id && <OrderSwoosh animate={celebrate} />}
                {answer.preview ? <OrderPreview preview={answer.preview} restaurant={answer.preview_restaurant} /> : <p role="status">{answer.reply}</p>}
                {answer.placed_order_id && <Link className="cart-restaurant-link" href="/orders">Track your order →</Link>}
                {!!(answer.trace?.length || answer.tool_calls?.length) && <details className="genie-trace-details">
                  <summary>Show Genie’s actions</summary>
                  <div className="genie-trace-list" aria-label="Genie actions">
                    {answer.trace?.map((step, index) => <span key={index}><i>{index + 1}</i>{step}</span>)}
                    {!!answer.tool_calls?.length && <small>Tools used · {answer.tool_calls.join(" → ")}</small>}
                  </div>
                </details>}
                {renderResults(answer)}
              </>}
            </div>
          </div>}
          {error && <div className="genie-message assistant"><div className="genie-bubble genie-error" role="alert">{error}</div></div>}
          {canReview && <div className="genie-checkout-actions">
            <button type="button" disabled={busy} onClick={() => send("Review my cart")}>Review cart →</button>
          </div>}
          {approval && <div className="genie-checkout-actions">
            <button type="button" disabled={busy} onClick={() => send("Yes")}>
              {approval.high_value === "true" && !approval.second_confirmation_id ? "Yes, continue" : "Yes, place order"}
            </button>
            <button type="button" disabled={busy} onClick={() => send("No")}>Not now</button>
          </div>}
        </div>
        {voice.listening && <div className="genie-voice-capture" role="status" aria-live="polite">
          <div className="genie-voice-card">
            <span className="genie-voice-mic" aria-hidden="true">
              <svg width="30" height="30" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" fill="none">
                <rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3M9 22h6"/>
              </svg>
            </span>
            <strong>Listening…</strong>
            <small>Speak naturally, then tap stop when you’re finished.</small>
            <p className={voice.transcript ? "" : "genie-voice-placeholder"}>
              {voice.transcript || "Your words will appear here…"}
            </p>
            <button type="button" onClick={voice.dictate}>Stop &amp; send</button>
          </div>
        </div>}
        {watch && status && <div role="status" className="genie-tracking-status"><span className="genie-tracking-dot" />{status}</div>}
        <div className="voice-tools">
          <button type="button" aria-pressed={voice.readAloud} onClick={voice.toggle}>Read replies aloud {voice.readAloud ? "· On" : "· Off"}</button>
          {answer && !voice.listening && <button type="button" onClick={() => voice.speak(spokenReply(answer))}>▶ Play reply</button>}
          {answer && <button type="button" onClick={voice.silence}>Stop audio</button>}
        </div>
        {voice.notice && !voice.listening && <small className="voice-note" role="status">
          {voice.notice}
        </small>}
        <form className="genie-input" onSubmit={ask}>
          <button type="button" className="mic-button" disabled={loading} aria-pressed={voice.listening}
            aria-label={voice.listening ? "Stop recording" : "Dictate message"} onClick={voice.dictate}>
            <svg width="21" height="21" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" fill="none" aria-hidden="true">
              <rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3M9 22h6"/>
            </svg>
          </button>
          <input aria-label="Ask Genie" maxLength={300} value={prompt} readOnly={voice.listening} onChange={event => setPrompt(event.target.value)} placeholder="Message Genie" />
          <button type="submit" aria-label="Send message" disabled={busy || !prompt.trim()}>{loading ? "…" : "↑"}</button>
        </form>
        <small className="genie-disclaimer">Genie uses your saved diet, allergens, budget, and delivery preferences.</small>
      </section>
    </dialog>}
  </>;
}
