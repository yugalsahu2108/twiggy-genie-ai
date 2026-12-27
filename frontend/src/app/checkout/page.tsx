"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useCart } from "../cart-controls";
import OrderSwoosh from "../order-swoosh";

type Profile = {
  full_name: string | null; city: string; address: string | null;
  diet: string; allergens: string[]; budget: number;
};
type Preview = {
  eta_minutes?: number; eta_basis?: string;
  confirmation_id: string; restaurant_id: string;
  items: { dish_name: string; quantity: number; unit_price: number; line_total: number }[];
  subtotal: number; tax_amount: number; delivery_fee: number;
  total_amount: number; requires_second_confirmation: boolean;
  max_total?: number | null; exceeds_default_budget?: boolean;
};
type SecondConfirmation = { second_confirmation_id: string };
type Order = { id: string; status: string; eta_minutes: number; total_amount: number };
const api = process.env.NEXT_PUBLIC_API_URL ?? "";

async function readResponse(response: Response) {
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "Something went wrong.");
  return data;
}

export default function CheckoutPage() {
  const { clear } = useCart();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [city, setCity] = useState("");
  const [address, setAddress] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [secondConfirmationId, setSecondConfirmationId] = useState("");
  const [loading, setLoading] = useState(true);
  const [placing, setPlacing] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState("");
  const [order, setOrder] = useState<Order | null>(null);

  useEffect(() => {
    const token = sessionStorage.getItem("twiggy_access_token");
    if (!token) { window.location.replace("/login"); return; }
    const headers = { Authorization: `Bearer ${token}` };
    Promise.all([
      fetch(`${api}/api/profile`, { headers, cache: "no-store" }).then(readResponse),
      fetch(`${api}/api/orders/preview`, { method: "POST", headers }).then(readResponse),
    ]).then(([savedProfile, savedPreview]) => {
      setProfile(savedProfile); setCity(savedProfile.city ?? "");
      setAddress(savedProfile.address ?? ""); setPreview(savedPreview);
    }).catch((reason: unknown) => {
      setError(reason instanceof Error ? reason.message : "Unable to load checkout.");
    }).finally(() => setLoading(false));
  }, []);

  const addressChanged = city.trim() !== profile?.city || address.trim() !== (profile?.address ?? "");

  async function reviewAddress() {
    if (!profile || !address.trim() || !city.trim()) return;
    setConfirming(true); setError(""); setConfirmed(false); setSecondConfirmationId("");
    try {
      const headers = { Authorization: "Bearer " + sessionStorage.getItem("twiggy_access_token"), "Content-Type": "application/json" };
      const saved = await readResponse(await fetch(api + "/api/profile", {
        method: "PATCH", headers, body: JSON.stringify({ city: city.trim(), address: address.trim() }),
      }));
      const updated = await readResponse(await fetch(api + "/api/orders/preview", { method: "POST", headers }));
      setProfile(saved); setPreview(updated);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to update delivery details.");
    } finally { setConfirming(false); }
  }

  async function placeOrder() {
    if (!profile || !preview || addressChanged || !city.trim() || !address.trim() || !confirmed ||
      (preview.requires_second_confirmation && !secondConfirmationId)) return;
    const token = sessionStorage.getItem("twiggy_access_token");
    if (!token) { window.location.replace("/login"); return; }
    setPlacing(true); setError("");
    try {
      const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
      const result = await readResponse(await fetch(`${api}/api/orders`, {
        method: "POST", headers,
        body: JSON.stringify({
          confirmation_id: preview.confirmation_id,
          second_confirmation_id: secondConfirmationId || null,
        }),
      }));
      clear();
      setOrder(result);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Unable to place your order.");
    } finally { setPlacing(false); }
  }

  async function confirmHighValueOrder() {
    if (!preview?.requires_second_confirmation || confirming) return;
    const token = sessionStorage.getItem("twiggy_access_token");
    if (!token) { window.location.replace("/login"); return; }
    setConfirming(true); setError("");
    try {
      const result = await readResponse(await fetch(`${api}/api/orders/preview/confirm`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ confirmation_id: preview.confirmation_id }),
      })) as SecondConfirmation;
      setSecondConfirmationId(result.second_confirmation_id);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Unable to confirm this order.");
    } finally { setConfirming(false); }
  }

  if (loading) return <main className="checkout-page"><div className="checkout-skeleton">Preparing your checkout…</div></main>;
  if (order) return (
    <main className="checkout-page"><section className="order-success">
      <OrderSwoosh />
      <p className="eyebrow">ORDER CONFIRMED</p>
      <h1>Your food is on its way.</h1>
      <p>Order #{order.id.slice(0, 8)} · Estimated delivery in {order.eta_minutes} minutes.</p>
      <Link className="auth-submit" href="/orders">Track your order</Link>
    </section></main>
  );

  return <main className="checkout-page">
    <nav className="checkout-nav"><Link className="menu-logo" href="/"><span className="brand-mark">T</span>Twiggy</Link><Link className="profile-back" href="/">← Back to restaurants</Link></nav>
    <div className="checkout-heading"><p className="eyebrow">ALMOST THERE</p><h1>Confirm your order</h1><p>Choose where you would like your food delivered.</p></div>
    {error && <p className="auth-error" role="alert">{error}</p>}
    {!preview ? <section className="checkout-card"><h2>Your cart needs attention</h2><p>{error || "Your cart is empty."}</p><Link className="text-button" href="/">Return to restaurants →</Link></section> :
      <div className="checkout-grid">
        <section className="checkout-card">
          <div className="checkout-card-heading"><span className="step">1</span><div><h2>Delivery address</h2><p>We’ll deliver to this address.</p></div></div>
          <label>City<input value={city} onChange={event => { setCity(event.target.value); setConfirmed(false); }} placeholder="Mumbai" /></label>
          <label>Address<textarea value={address} onChange={event => { setAddress(event.target.value); setConfirmed(false); }} placeholder="Flat, building, street and landmark" rows={4} /></label>
          {addressChanged && <button className="text-button" disabled={confirming || !city.trim() || !address.trim()} onClick={reviewAddress}>Save address and refresh preview</button>}
          <label className="address-confirm"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} disabled={addressChanged || !city.trim() || !address.trim()} /><span>I confirm this delivery address is correct</span></label>
        </section>
        <aside className="checkout-card order-summary">
          <div className="checkout-card-heading"><span className="step">2</span><div><h2>Order summary</h2><p>{preview.items.length} dish{preview.items.length === 1 ? "" : "es"}</p></div></div>
          {preview.items.map(item => <div className="summary-line" key={item.dish_name}><span>{item.quantity} × {item.dish_name}</span><strong>₹{item.line_total}</strong></div>)}
          <div className="summary-line"><span>Subtotal</span><strong>₹{preview.subtotal}</strong></div>
          <div className="summary-line"><span>Taxes (5%)</span><strong>₹{preview.tax_amount}</strong></div>
          <div className="summary-line"><span>Delivery fee</span><strong>{preview.delivery_fee ? `₹${preview.delivery_fee}` : "Free"}</strong></div>
          <div className="summary-total"><strong>Total</strong><strong>₹{preview.total_amount}</strong></div>
          {!addressChanged && preview.eta_minutes != null && <small>{preview.eta_minutes} min · {preview.eta_basis === "city_center" ? "city-centre delivery estimate" : preview.eta_basis === "prep_only" ? "preparation only" : "estimated delivery"}</small>}
          {preview.max_total != null && <small>Order limit including fees · ₹{preview.max_total}</small>}
          {preview.exceeds_default_budget && <p role="status">This total exceeds your saved budget.</p>}
          {preview.requires_second_confirmation && <>
            <p className="summary-note">Orders above ₹2,000 need one extra confirmation before placing.</p>
            <button className="text-button checkout-confirm" disabled={addressChanged || confirming || !!secondConfirmationId} onClick={confirmHighValueOrder}>
              {secondConfirmationId ? "High-value order confirmed" : confirming ? "Confirming…" : "Confirm high-value order"}
            </button>
          </>}
          <button className="auth-submit checkout-submit" disabled={placing || confirming || !confirmed || !city.trim() || !address.trim() || (preview.requires_second_confirmation && !secondConfirmationId)} onClick={placeOrder}>{placing ? "Placing order…" : "Place order"}</button>
          <p className="checkout-secure">You’ll only be charged after you confirm.</p>
        </aside>
      </div>}
  </main>;
}
