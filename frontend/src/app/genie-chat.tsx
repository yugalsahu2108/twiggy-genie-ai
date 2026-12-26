"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";

type Result = { id: string; name: string; city: string; cuisine: string; rating: number; min_dish_price: number | null; estimated_eta_minutes: number | null; featured_dish?: { id: string; name: string; price: number } | null };
type Response = { reply: string; trace?: string[]; restaurants?: Result[] };
type ChatMessage = { id: number; role: "user"; content: string };

export default function GenieChat() {
  const [open, setOpen] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [answer, setAnswer] = useState<Response | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);

  async function ask(event: FormEvent) {
    event.preventDefault();
    if (!prompt.trim()) return;
    const requestedPrompt = prompt.trim();
    setLoading(true); setError("");
    setAnswer(null);
    setPrompt("");
    setMessages(previous => [...previous, { id: Date.now(), role: "user", content: requestedPrompt }]);
    try {
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? ""}/api/genie/search`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: requestedPrompt }),
      });
      const raw = await response.text();
      let data: Response | { detail?: string };
      try { data = JSON.parse(raw); } catch { throw new Error("Genie is unavailable. Please make sure the backend server is running."); }
      if (!response.ok) throw new Error((data as { detail?: string }).detail || "Genie is unavailable right now.");
      setAnswer(data as Response);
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
      setError(`${result.featured_dish.name} was added to your cart.`);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Unable to add this dish."); }
    finally { setAdding(""); }
  }

  return <>
    <button id="genie-chat-trigger" className="floating-genie" type="button" onClick={() => setOpen(true)}><span>✦</span> Ask Genie</button>
    {open && <div className="genie-overlay" role="presentation" onClick={event => { if (event.target === event.currentTarget) setOpen(false); }}>
      <section className="genie-chat" role="dialog" aria-modal="true" aria-labelledby="genie-title">
        <header className="genie-chat-head"><div className="genie-agent"><span className="genie-agent-orb">✦</span><div><p className="eyebrow">TWIGGY GENIE</p><strong id="genie-title">Food assistant</strong><small>Usually replies in seconds</small></div></div><button className="genie-close" type="button" aria-label="Close Genie" onClick={() => setOpen(false)}>×</button></header>
        <div className="genie-conversation" aria-live="polite">
          {messages.length === 0 && <div className="genie-welcome"><span className="genie-welcome-icon">✦</span><h2>Hi, I’m Genie.</h2><p>Tell me what you’re craving and I’ll find dishes that fit your preferences.</p><div className="genie-suggestion">Try “vegetarian biryani under ₹300 in Mumbai”</div></div>}
          {messages.map(message => <div className="genie-message user" key={message.id}><div className="genie-bubble">{message.content}</div></div>)}
          {loading && <div className="genie-message assistant" role="status"><div className="genie-bubble genie-typing"><span /><span /><span /> <em>Genie is thinking</em></div></div>}
          {error && <div className="genie-message assistant"><div className={`genie-bubble ${error.includes("was added") ? "genie-success" : "genie-error"}`} role="alert">{error}</div></div>}
          {answer && <div className="genie-message assistant"><div className="genie-bubble genie-answer"><p role="status">{answer.reply}</p>{(answer.trace ?? []).length > 0 && <details className="genie-trace-details"><summary>Show Genie’s actions</summary><div className="genie-trace-list" aria-label="Genie actions">{(answer.trace ?? []).map((step, index) => <span key={step}><i>{index + 1}</i>{step}</span>)}</div></details>}{(answer.restaurants ?? []).length > 0 && <div className="genie-results">{(answer.restaurants ?? []).map(result => <div className="genie-result" key={result.id}><Link href={`/restaurants/${result.id}`} onClick={() => setOpen(false)}><span><b>{result.name}</b><small>{result.cuisine} · {result.city}</small></span><strong>★ {result.rating.toFixed(1)}</strong></Link>{result.featured_dish && <button type="button" onClick={() => addDish(result)} disabled={adding === result.featured_dish.id}>{adding === result.featured_dish.id ? "Adding…" : `Add ${result.featured_dish.name} · ₹${result.featured_dish.price}`}</button>}</div>)}</div>}</div></div>}
        </div>
        <form className="genie-input" onSubmit={ask}><input aria-label="Ask Genie" value={prompt} onChange={event => setPrompt(event.target.value)} placeholder="Message Genie" /><button type="submit" aria-label="Send message" disabled={loading || !prompt.trim()}>{loading ? "…" : "↑"}</button></form>
        <small className="genie-disclaimer">Genie uses your saved diet, allergens, budget, and delivery preferences.</small>
      </section>
    </div>}
  </>;
}
