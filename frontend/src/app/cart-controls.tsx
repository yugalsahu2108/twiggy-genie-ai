"use client";

import Link from "next/link";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";

type Line = {
  dish_id: string; dish_name: string; quantity: number; unit_price: number; line_total: number;
};
type Cart = {
  restaurant_id: string | null;
  items: Line[];
  subtotal: number;
  item_count: number;
};
type Edit = { line: Line; restaurant: string };
type State = {
  cart: Cart | null;
  pending: string;
  error: string;
  target: string;
  request: (edit?: Edit) => Promise<void>;
  clear: () => void;
};
const CartContext = createContext<State | null>(null);

export function useCart() {
  const context = useContext(CartContext);
  if (!context) throw new Error("useCart must be used inside CartProvider");
  return context;
}

function preview(cart: Cart, { line, restaurant }: Edit): Cart {
  const items = cart.items.slice();
  const index = items.findIndex(item => item.dish_id === line.dish_id);
  if (line.quantity > 0) {
    const item = { ...line, line_total: line.unit_price * line.quantity };
    if (index < 0) items.push(item);
    else items[index] = item;
  } else if (index >= 0) items.splice(index, 1);
  return {
    items, restaurant_id: items.length ? restaurant : null,
    subtotal: items.reduce((sum, item) => sum + item.line_total, 0),
    item_count: items.reduce((sum, item) => sum + item.quantity, 0),
  };
}

const endpoint = (process.env.NEXT_PUBLIC_API_URL ?? "") + "/api/cart";
class CartError extends Error {}

async function syncCart(token: string, signal: AbortSignal, base?: Cart | null, edit?: Edit): Promise<Cart> {
  const line = edit?.line;
  const current = base?.items.find(item => item.dish_id === line?.dish_id);
  if (base && line && (current?.quantity ?? 0) === line.quantity) return base;
  const method = !line ? "GET" : !line.quantity ? "DELETE" : current ? "PATCH" : "POST";
  const path = !line ? "" : current ? "/items/" + encodeURIComponent(line.dish_id) : "/items";
  const response = await fetch(endpoint + path, {
    method, signal, cache: "no-store",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: method === "POST" ? JSON.stringify({ dish_id: line!.dish_id, quantity: line!.quantity })
      : method === "PATCH" ? JSON.stringify({ quantity: line!.quantity }) : undefined,
  });
  if (response.status === 401) {
    sessionStorage.removeItem("twiggy_access_token");
    window.location.replace("/login");
    throw new CartError("Please log in again.");
  }
  const data = await response.json().catch(() => null);
  // A stale response or a concurrent removal requires a fresh snapshot.
  if (current && (response.status === 404 || (method === "DELETE" && response.ok &&
      (!Array.isArray(data?.items) || data.items.some((item: Line) => item.dish_id === current.dish_id))))) {
    const fresh = await syncCart(token, signal);
    if (method === "DELETE" && !fresh.items.some(item => item.dish_id === current.dish_id)) return fresh;
    throw new CartConflict(fresh);
  }
  if (!response.ok || !Array.isArray(data?.items)) {
    if (response.status >= 500 || response.ok) throw new Error("Unknown cart state");
    const detail = data?.detail;
    throw new CartError(typeof detail === "string" ? detail : Array.isArray(detail?.allergens)
      ? "Blocked by your allergy preferences — " + detail.allergens.join(", ")
      : "Couldn’t update your cart. Please try again.");
  }
  return data;
}

class CartConflict extends CartError {
  constructor(readonly snapshot: Cart) {
    super("Your cart changed. Check the updated quantities.");
  }
}

export function CartProvider({ children }: { children: ReactNode }) {
  const [cart, setCart] = useState<Cart | null>(null);
  const [pending, setPending] = useState("load");
  const [error, setError] = useState("");
  const [target, setTarget] = useState("");
  const confirmed = useRef<Cart | null>(null);
  const queue = useRef<Edit[]>([]);
  const active = useRef<AbortController | null>(null);

  function clear() {
    active.current?.abort();
    queue.current = [];
    confirmed.current = null;
    setCart({ restaurant_id: null, items: [], subtotal: 0, item_count: 0 });
    setPending("");
    setError("");
  }

  async function request(edit?: Edit) {
    const token = sessionStorage.getItem("twiggy_access_token");
    if (!token) {
      if (edit) window.location.assign("/login");
      setPending("");
      return;
    }
    if (edit) {
      if (!confirmed.current) return;
      // Keep the in-flight change intact. Merge consecutive unsent taps on one dish.
      const edits = queue.current;
      if (edits.length > 1 && edits[edits.length - 1].line.dish_id === edit.line.dish_id) edits.pop();
      edits.push(edit);
      setCart(edits.reduce(preview, confirmed.current));
    }
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setError("");
    try {
      do {
        const next = queue.current[0];
        setPending(next?.line.dish_id ?? "load");
        setTarget(next?.line.dish_id ?? "");
        const result = await syncCart(token, controller.signal, confirmed.current, next);
        if (controller.signal.aborted) return;
        confirmed.current = result;
        if (next) queue.current.shift();
        setCart(queue.current.reduce(preview, result));
      } while (queue.current.length);
    } catch (failure) {
      if (controller.signal.aborted) return;
      const skipped = queue.current.length > 1;
      queue.current = [];
      if (failure instanceof CartConflict) confirmed.current = failure.snapshot;
      setCart(confirmed.current);
      const message = failure instanceof CartError ? failure.message : "Connection lost. Refresh to check your cart.";
      setError(message + (skipped ? " Later changes were cancelled." : ""));
    } finally {
      if (active.current === controller) {
        active.current = null;
        setPending("");
      }
    }
  }

  useEffect(() => {
    void request();
    const refreshAfterExternalAdd = () => { void request(); };
    window.addEventListener("twiggy-cart-updated", refreshAfterExternalAdd);
    return () => {
      window.removeEventListener("twiggy-cart-updated", refreshAfterExternalAdd);
      active.current?.abort();
      active.current = null;
    };
  }, []);

  return <CartContext.Provider value={{ cart, pending, error, target, request, clear }}>
    {children}
  </CartContext.Provider>;
}

function Quantity({ item }: { item: Line }) {
  const { cart, pending, request } = useContext(CartContext)!;
  const { dish_id: id, dish_name: name, quantity } = item;
  return <div className="quantity" role="group" aria-label={`Quantity for ${name}`}
    aria-busy={pending === id}>
    <button type="button" disabled={pending === "load"}
      aria-label={quantity === 1 ? `Remove ${name}` : `Decrease ${name} quantity`}
      onClick={() => request({ line: { ...item, quantity: quantity - 1 }, restaurant: cart!.restaurant_id! })}>−</button>
    <span aria-live="polite"><b key={quantity}>{quantity}</b></span>
    <button type="button" disabled={pending === "load" || quantity >= 20}
      aria-label={`Increase ${name} quantity`}
      onClick={() => request({ line: { ...item, quantity: quantity + 1 }, restaurant: cart!.restaurant_id! })}>+</button>
  </div>;
}

function CartLine({ item, removable = false }: { item: Line; removable?: boolean }) {
  const { cart, pending, request } = useContext(CartContext)!;
  return <div className="cart-line cart-dish">
    <span>{item.dish_name}</span>
    <strong>₹{item.line_total}</strong>
    <Quantity item={item} />
    {removable && item.quantity > 1 &&
      <button className="remove-item" type="button" disabled={pending === "load"}
        aria-label={`Remove all ${item.dish_name}`}
        onClick={() => request({ line: { ...item, quantity: 0 }, restaurant: cart!.restaurant_id! })}>Remove</button>}
  </div>;
}

export function CartButton() {
  const { cart, pending, error, request } = useContext(CartContext)!;
  const dialog = useRef<HTMLDialogElement>(null);
  return <>
    <button type="button" className="cart-button" onClick={() => {
      if (!sessionStorage.getItem("twiggy_access_token")) return window.location.assign("/login");
      dialog.current?.showModal();
    }}>
      <svg width="18" height="18" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round">
        <path d="M5 8h14l1.5 13h-17L5 8Z"/><path d="M8 10V6a4 4 0 0 1 8 0v4"/>
      </svg>
      Cart <span aria-live="polite"><b key={cart?.item_count}>{cart?.item_count ?? (pending ? "…" : error ? "!" : 0)}</b></span>
    </button>
    <dialog ref={dialog} className="cart-panel" aria-label="Your cart">
      <div className="menu-bar"><h2>Your cart</h2>
        {pending && pending !== "load" && <small role="status">Saving…</small>}
        <button className="text-button" onClick={() => dialog.current?.close()}>Close</button>
      </div>
      {pending === "load" && <p role="status">Loading cart…</p>}
      {error && <p role="alert" className="auth-error">{error}</p>}
      {cart?.restaurant_id && <Link className="cart-restaurant-link" href={`/restaurants/${encodeURIComponent(cart.restaurant_id)}`}>View restaurant menu →</Link>}
      {cart?.items.map(item => <CartLine key={item.dish_id} item={item} removable />)}
      {cart && (cart.item_count ? <div className="cart-line"><b>Subtotal</b><b>₹{cart.subtotal}</b></div>
        : <p>Your cart is empty.</p>)}
      {cart?.item_count ? <Link className="cart-checkout" href="/checkout">Checkout →</Link> : null}
      {error && <button className="text-button" disabled={!!pending} onClick={() => request()}>Refresh cart</button>}
    </dialog>
  </>;
}

export function Basket({ restaurant }: { restaurant: string }) {
  const { cart, pending, error, request } = useContext(CartContext)!;
  const other = cart?.restaurant_id && cart.restaurant_id !== restaurant && cart.item_count > 0;
  return <aside className="basket" aria-label="Cart summary">
    <div className="menu-bar"><h2>Your cart</h2>
      {pending && pending !== "load" && <small role="status">Saving…</small>}
      <b>{cart?.item_count ?? 0}</b>
    </div>
    {other && <div className="different" role="status">
      Your cart has items from another restaurant. Each order can include one restaurant.
      <Link href={`/restaurants/${encodeURIComponent(cart.restaurant_id!)}`}>Return to that menu →</Link>
    </div>}
    {pending === "load" ? <p>Loading cart…</p> : cart?.item_count ?
      <>
        {cart.items.map(item => <CartLine key={item.dish_id} item={item} />)}
        <div className="cart-line" aria-live="polite"><strong>Subtotal</strong><strong>₹{cart.subtotal}</strong></div>
        <Link className="cart-checkout" href="/checkout">Checkout →</Link>
      </> : !error && <p>Choose a dish to start your order.</p>}
    {error && <><p role="alert">{error}</p>
      <button className="text-button" disabled={!!pending} onClick={() => request()}>Refresh cart</button></>}
  </aside>;
}

export function AddDish({ id, name, restaurant, price }: { id: string; name: string; restaurant: string; price: number }) {
  const { cart, pending, error, target, request } = useContext(CartContext)!;
  const item = cart?.items.find(line => line.dish_id === id);
  if (cart?.restaurant_id && cart.restaurant_id !== restaurant && cart.item_count > 0) {
    return <a href="#basket" className="review-cart">See cart ↑</a>;
  }
  return <>
    {item ? <Quantity item={item} /> :
      <button className="auth-submit" disabled={pending === "load" || (!cart && !!error)} aria-label={`Add ${name} to cart`}
        onClick={() => request({ restaurant, line: {
          dish_id: id, dish_name: name, unit_price: price, quantity: 1, line_total: price,
        } })}>+ Add</button>}
    {target === id && error && <p role="alert" aria-live="polite" className="dish-warning">
      <span>{/diet/i.test(error) ? "Not compatible with your saved diet." : error}</span>
      {/diet|allerg|budget/i.test(error) && <Link href="/profile">Update profile</Link>}
    </p>}
  </>;
}
