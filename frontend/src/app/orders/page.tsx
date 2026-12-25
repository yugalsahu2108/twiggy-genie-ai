"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

type Order = {
  id: string; status: string; total_amount: number; eta_minutes: number;
  delivery_city: string; delivery_address: string | null; placed_at: string;
  updated_at: string; delivered_at: string | null; cancellation_reason: string | null;
  restaurant_id: string | null; items: { dish_name: string; quantity: number; unit_price: number; line_total: number }[];
};
const api = process.env.NEXT_PUBLIC_API_URL ?? "";
const activeStatuses = new Set(["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY"]);
const steps = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

async function read(response: Response) {
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "Unable to load orders.");
  return data;
}
function label(status: string) { return status.toLowerCase().replaceAll("_", " ").replace(/\b\w/g, character => character.toUpperCase()); }

function OrderCard({ order, refresh }: { order: Order; refresh: () => void }) {
  const [cancelling, setCancelling] = useState(false);
  const current = steps.indexOf(order.status);
  const canCancel = ["PLACED", "ACCEPTED", "PREPARING"].includes(order.status);
  async function cancel() {
    const token = sessionStorage.getItem("twiggy_access_token");
    if (!token || !window.confirm("Cancel this order?")) return;
    setCancelling(true);
    try { await read(await fetch(api + "/api/orders/" + order.id + "/cancel", { method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" }, body: JSON.stringify({ reason: "Cancelled by user." }) })); refresh(); }
    finally { setCancelling(false); }
  }
  return <article className="order-card">
    <div className="order-card-top"><div><p className="eyebrow">ORDER #{order.id.slice(0, 8)}</p><h2>{label(order.status)}</h2></div><strong>₹{order.total_amount}</strong></div>
    {activeStatuses.has(order.status) && <div className="tracking"><div className="tracking-head"><span>Live tracking</span><b>{order.eta_minutes} min estimated</b></div><div className="tracking-steps">{steps.map((step, index) => <div className={index <= current ? "tracking-step active" : "tracking-step"} key={step}><i /><span>{label(step)}</span></div>)}</div><p className="tracking-address">Delivering to {order.delivery_address || order.delivery_city}</p></div>}
    {order.status === "DELIVERED" && <p className="order-muted">Delivered to {order.delivery_address || order.delivery_city}</p>}
    {order.status === "CANCELLED" && <p className="order-error">{order.cancellation_reason || "Order cancelled."}</p>}
    <div className="order-items"><b>Order details</b>{order.items?.map(item => <div className="order-item" key={item.dish_name}><span>{item.quantity} × {item.dish_name}</span><span>₹{item.line_total}</span></div>)}<div className="order-delivery"><span>Delivery address</span><strong>{order.delivery_address || order.delivery_city}</strong></div></div>
    <div className="order-card-footer"><time dateTime={order.placed_at}>{new Date(order.placed_at).toLocaleString()}</time>{canCancel && <button className="text-button" disabled={cancelling} onClick={cancel}>{cancelling ? "Cancelling…" : "Cancel order"}</button>}</div>
  </article>;
}

export default function OrdersPage() {
  const [orders, setOrders] = useState<Order[]>([]); const [loading, setLoading] = useState(true); const [error, setError] = useState("");
  const load = useCallback(async () => {
    const token = sessionStorage.getItem("twiggy_access_token"); if (!token) { window.location.replace("/login"); return; }
    try { setOrders(await read(await fetch(api + "/api/orders", { headers: { Authorization: "Bearer " + token }, cache: "no-store" }))); setError(""); }
    catch (reason: unknown) { setError(reason instanceof Error ? reason.message : "Unable to load orders."); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); const timer = window.setInterval(() => { void load(); }, 8000); return () => window.clearInterval(timer); }, [load]);
  return <main className="orders-page"><nav className="checkout-nav orders-nav"><Link className="menu-logo" href="/"><span className="brand-mark">T</span><span>Twiggy</span></Link><Link className="profile-back" href="/">← Discover food</Link></nav><div className="orders-heading"><div><p className="eyebrow">YOUR ORDERS</p><h1>Good food, coming right up.</h1><p>Track your current delivery and revisit your past orders.</p></div><div className="orders-heading-art" aria-hidden="true">✦</div></div>{loading ? <div className="checkout-skeleton">Loading your orders…</div> : error ? <section className="checkout-card"><p className="auth-error">{error}</p><button className="text-button" onClick={load}>Try again</button></section> : orders.length === 0 ? <section className="checkout-card empty-orders"><h2>No orders yet</h2><p>Find something delicious and your orders will appear here.</p><Link className="auth-submit" href="/">Browse restaurants</Link></section> : <section className="orders-list">{orders.map(order => <OrderCard key={order.id} order={order} refresh={load} />)}</section>}</main>;
}
