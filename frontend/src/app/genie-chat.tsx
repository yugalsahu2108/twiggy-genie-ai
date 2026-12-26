"use client";

import Link from "next/link";
import { FormEvent, useEffect, useRef, useState } from "react";

type Result = { id: string; name: string; city: string; cuisine: string; rating: number; min_dish_price: number | null; estimated_eta_minutes: number | null; featured_dish?: { id: string; name: string; price: number } | null };
type Response = { reply: string; trace?: string[]; restaurants?: Result[]; action?: string; state?: Record<string, string>; detail?: string };
type ChatMessage = { id: number; role: "user" | "assistant"; content: string; response?: Response };

export default function GenieChat() {
  const [open, setOpen] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [answer, setAnswer] = useState<Response | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [liveTrace, setLiveTrace] = useState<string[]>([]);
  const conversation = useRef<Record<string, string>>({});
  const suggestions = useRef<{ id: string; name: string; rating?: number }[]>([]);
  const [watch, setWatch] = useState("");
  const [status, setStatus] = useState("");
  useEffect(() => {
    if (!watch || !open) return;
    const controller = new AbortController();
    async function stream() {
      try {
        const token = sessionStorage.getItem("twiggy_access_token");
        if (!token || token !== conversation.current.token) return;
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
    if (loading || !prompt.trim()) return;
    const requestedPrompt = prompt.trim();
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
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? ""}/api/genie/agent/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify({
          prompt: requestedPrompt,
          context: messages.filter(m => m.role === "user").slice(-8).map(m => m.content),
          recommendations: suggestions.current,
          state: conversation.current,
        }),
      });
      if (!response.ok || !response.body) {
        const raw = await response.text();
        let detail = "Genie is unavailable right now.";
        try { detail = (JSON.parse(raw) as { detail?: string }).detail || detail; } catch { /* keep the friendly fallback */ }
        throw new Error(detail);
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let data: Response | null = null;
      let finished = false;
      while (!finished) {
        const chunk = await reader.read();
        buffer += decoder.decode(chunk.value || new Uint8Array(), { stream: !chunk.done });
        const blocks = buffer.split("\n\n");
        buffer = blocks.pop() || "";
        for (const block of blocks) {
          const line = block.split("\n").find(item => item.startsWith("data: "));
          if (!line) continue;
          let event: { message?: string; reply?: string; action?: string; state?: Record<string, string>; restaurants?: Result[]; trace?: string[] };
          try { event = JSON.parse(line.slice(6)); } catch { continue; }
          if (block.includes("event: error")) throw new Error(event.message || "Genie is unavailable right now.");
          if (block.includes("event: trace") && event.message) setLiveTrace(previous => [...previous, event.message]);
          if (block.includes("event: complete")) { data = event as Response; finished = true; break; }
        }
        if (chunk.done) break;
      }
      if (!data) throw new Error("Genie stream ended before a response was received.");
      conversation.current = data.state || {};
      setWatch(data.state?.tracked_order_id || "");
      if (["add_to_cart", "change_quantity", "swap_dish", "remove_from_cart", "clear_cart", "confirm_order", "cancel_order"].includes(data.action || "")) {
        window.dispatchEvent(new Event("twiggy-cart-updated"));
      }
      if ((data.restaurants ?? []).length > 0) {
        suggestions.current = (data.restaurants ?? []).flatMap(r => r.featured_dish ? [{ ...r.featured_dish, rating: r.rating }] : []);
      }
      setLiveTrace(data.trace ?? []);
      setAnswer(data);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Genie is unavailable right now.");
    } finally { setLoading(false); }
  }

  async function addDish(result: Result) {
    if (!result.featured_dish) return;
    const token = sessionStorage.getItem("twiggy_access_token");
    if (!token) { window.location.assign("/login"); return; }
    setAdding(result.featured_dish.id); setError("");
    try {
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? ""}/api/genie/cart`, {
        method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ dish_id: result.featured_dish.id, quantity: 1 }),
      });
      const raw = await response.text();
      let data: { detail?: string };
      try { data = JSON.parse(raw); } catch { throw new Error("The cart service is unavailable. Please make sure the backend server is running."); }
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Unable to add this dish.");
      window.dispatchEvent(new Event("twiggy-cart-updated"));
      conversation.current = { token, lastDish: result.featured_dish.id };
      setError(`${result.featured_dish.name} was added to your cart.`);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Unable to add this dish."); }
    finally { setAdding(""); }
  }

  function renderResults(response: Response) {
    return (response.restaurants ?? []).length > 0 && <div className="genie-results">{(response.restaurants ?? []).map(result => <div className="genie-result" key={result.id}><Link href={`/restaurants/${result.id}`} onClick={() => setOpen(false)}><span><b>{result.name}</b><small>{result.cuisine} · {result.city}</small></span><strong>★ {result.rating.toFixed(1)}</strong></Link>{result.featured_dish && <button type="button" onClick={() => addDish(result)} disabled={adding === result.featured_dish.id}>{adding === result.featured_dish.id ? "Adding…" : `Add ${result.featured_dish.name} · ₹${result.featured_dish.price}`}</button>}</div>)}</div>;
  }

  return <>
    <button id="genie-chat-trigger" className="floating-genie" type="button" onClick={() => setOpen(true)}><span>✦</span> Ask Genie</button>
    {open && <div className="genie-overlay" role="presentation" onClick={event => { if (event.target === event.currentTarget) setOpen(false); }}>
      <section className="genie-chat" role="dialog" aria-modal="true" aria-labelledby="genie-title">
        <header className="genie-chat-head"><div className="genie-agent"><span className="genie-agent-orb">✦</span><div><p className="eyebrow">TWIGGY GENIE</p><strong id="genie-title">Food assistant</strong><small>Usually replies in seconds</small></div></div><button className="genie-close" type="button" aria-label="Close Genie" onClick={() => setOpen(false)}>×</button></header>
        <div className="genie-conversation" aria-live="polite">
          {messages.length === 0 && <div className="genie-welcome"><span className="genie-welcome-icon">✦</span><h2>Hi, I’m Genie.</h2><p>Tell me what you’re craving and I’ll find dishes that fit your preferences.</p><div className="genie-suggestion">Try “vegetarian biryani under ₹300 in Mumbai”</div></div>}
          {messages.map(message => <div className={"genie-message " + message.role} key={message.id}><div className="genie-bubble">{message.content}{message.response && renderResults(message.response)}</div></div>)}
          {loading && <div className="genie-message assistant" role="status"><div className="genie-bubble genie-progress"><div className="genie-typing"><span /><span /><span /> <em>Genie is working</em></div>{liveTrace.length > 0 && <div className="genie-live-trace">{liveTrace.map((step, index) => <span key={`${step}-${index}`}><i>✓</i>{step}</span>)}</div>}</div></div>}
          {error && <div className="genie-message assistant"><div className={`genie-bubble ${error.includes("was added") ? "genie-success" : "genie-error"}`} role="alert">{error}</div></div>}
          {answer && <div className="genie-message assistant"><div className="genie-bubble genie-answer"><p role="status">{answer.reply}</p>{(answer.trace ?? []).length > 0 && <details className="genie-trace-details"><summary>Show Genie’s actions</summary><div className="genie-trace-list" aria-label="Genie actions">{(answer.trace ?? []).map((step, index) => <span key={step}><i>{index + 1}</i>{step}</span>)}</div></details>}{renderResults(answer)}</div></div>}
        </div>
        {watch && status && <div role="status" className="genie-tracking-status"><span className="genie-tracking-dot" />{status}</div>}
        <form className="genie-input" onSubmit={ask}><input aria-label="Ask Genie" value={prompt} onChange={event => setPrompt(event.target.value)} placeholder="Message Genie" /><button type="submit" aria-label="Send message" disabled={loading || !prompt.trim()}>{loading ? "…" : "↑"}</button></form>
        <small className="genie-disclaimer">Genie uses your saved diet, allergens, budget, and delivery preferences.</small>
      </section>
    </div>}
  </>;
}
