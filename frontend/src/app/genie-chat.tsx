"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";

type Result = { id: string; name: string; city: string; cuisine: string; rating: number; min_dish_price: number | null; estimated_eta_minutes: number | null; featured_dish?: { id: string; name: string; price: number } | null };
type Response = { reply: string; restaurants: Result[] };

export default function GenieChat() {
  const [open, setOpen] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [answer, setAnswer] = useState<Response | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState("");

  async function ask(event: FormEvent) {
    event.preventDefault();
    if (!prompt.trim()) return;
    setLoading(true); setError("");
    try {
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? ""}/api/genie/search`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: prompt.trim() }),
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
      setError(`${result.featured_dish.name} was added to your cart.`);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Unable to add this dish."); }
    finally { setAdding(""); }
  }

  return <>
    <button id="genie-chat-trigger" className="floating-genie" type="button" onClick={() => setOpen(true)}><span>✦</span> Ask Genie</button>
    {open && <div className="genie-overlay" role="presentation" onClick={event => { if (event.target === event.currentTarget) setOpen(false); }}>
      <section className="genie-chat" role="dialog" aria-modal="true" aria-labelledby="genie-title">
        <div className="genie-chat-head"><div><p className="eyebrow">YOUR FOOD ASSISTANT</p><h2 id="genie-title">What are you craving?</h2></div><button className="genie-close" type="button" aria-label="Close Genie" onClick={() => setOpen(false)}>×</button></div>
        <p className="genie-hint">Try “vegetarian biryani under ₹300 in Mumbai” or “spicy food ready in 30 minutes”.</p>
        <form className="genie-input" onSubmit={ask}><input aria-label="Ask Genie" value={prompt} onChange={event => setPrompt(event.target.value)} placeholder="Tell Genie what you want" /><button type="submit" disabled={loading}>{loading ? "Thinking…" : "Ask"}</button></form>
        {error && <p className="auth-error" role="alert">{error}</p>}
        {answer && <div className="genie-answer"><p role="status">{answer.reply}</p>{answer.restaurants.map(result => <div className="genie-result" key={result.id}><Link href={`/restaurants/${result.id}`} onClick={() => setOpen(false)}><span><b>{result.name}</b><small>{result.cuisine} · {result.city}</small></span><strong>★ {result.rating.toFixed(1)}</strong></Link>{result.featured_dish && <button type="button" onClick={() => addDish(result)} disabled={adding === result.featured_dish.id}>{adding === result.featured_dish.id ? "Adding…" : `Add ${result.featured_dish.name} · ₹${result.featured_dish.price}`}</button>}</div>)}</div>}
      </section>
    </div>}
  </>;
}
