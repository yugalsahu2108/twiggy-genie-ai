"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ClosedInvite, groupRequest } from "./api";
import s from "./group.module.css";

type Dish = {
  id: string; name: string; price: number; veg_type: string; allergens: string[];
  mine: number; quantity: number; available: boolean;
};
type Group = {
  host: boolean; restaurant: string; version: number; expires_at: string;
  contributors: number; items: Dish[];
};

export default function GroupPage() {
  const [group, setGroup] = useState<Group>();
  const [error, setError] = useState("");
  const [closed, setClosed] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const link = useRef<HTMLInputElement>(null);
  const invite = useRef("");

  function update(next: Group) {
    setGroup(current => current && current.version > next.version ? current : next);
  }

  useEffect(() => {
    const token = /^#group=([A-Za-z0-9_-]{43})$/.exec(location.hash)?.[1];
    if (!token) { setClosed("Open an invitation or start a group from a restaurant menu."); return; }
    invite.current = token;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const next = await groupRequest<Group>("view", { token }, controller.signal);
        if (controller.signal.aborted) return;
        update(next);
        setError(previous => previous === "Reconnecting…" ? "" : previous);
      } catch (reason) {
        if (controller.signal.aborted) return;
        if (reason instanceof ClosedInvite) { setClosed(reason.message); return; }
        setError("Reconnecting…");
      }
      timer = setTimeout(refresh, 5000);
    }
    void refresh();
    const reload = () => location.reload();
    window.addEventListener("hashchange", reload);
    return () => {
      controller.abort();
      clearTimeout(timer);
      window.removeEventListener("hashchange", reload);
    };
  }, []);

  async function change(action: "edit" | "close" | "finish", values: object = {}) {
    if (busy || !group) return;
    if (action === "close" && !window.confirm("Discard all group picks and close the invite?")) return;
    setBusy(true);
    setError("");
    try {
      const payload = { token: invite.current, ...values };
      if (action === "edit") update(await groupRequest<Group>(action, payload));
      else {
        await groupRequest(action, payload);
        if (action === "finish") window.location.replace("/checkout");
        else window.location.replace("/");
      }
    } catch (reason) {
      if (reason instanceof ClosedInvite) setClosed(reason.message);
      else setError(reason instanceof Error ? reason.message : "Please retry.");
    } finally { setBusy(false); }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(location.href);
      setCopied(true);
    } catch {
      link.current?.select();
      setError("Copy the selected link to invite friends.");
    }
  }

  const picks = group?.items.filter(item => item.quantity > 0) ?? [];
  const subtotal = picks.reduce((sum, item) => sum + item.quantity * item.price, 0);
  return <main className={s.page}>
    <nav><Link href="/">← Discover food</Link><b>Twiggy</b></nav>
    {error && !closed && <p role="alert" className={s.alert}>{error}</p>}
    {closed || !group ? <p role="status">{closed || "Opening group…"}</p> : <>
      <header>
        <p className="eyebrow">GROUP ORDER · {group.host ? "HOST" : "GUEST"}</p>
        <h1>{group.restaurant}</h1>
        <p>Pick your dishes. Everyone with this link can see the combined quantities. Only the host can check out.</p>
        <div className={s.invite}>
          <input readOnly ref={link} value={location.href} onFocus={e => e.target.select()} aria-label="Invite link" />
          <button onClick={copy}>{copied ? "Copied ✓" : "Copy invite"}</button>
        </div>
        <small>Sign-in required · Link expires at {new Date(group.expires_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</small>
      </header>
      <div className={s.columns}>
        <aside>
          <h2>Group picks · {group.contributors} {group.contributors === 1 ? "person" : "people"}</h2>
          {!picks.length && <p>Your shared order is empty.</p>}
          {picks.map(d => <div key={d.id}><span>{d.quantity} × {d.name}</span><b>₹{d.quantity * d.price}</b></div>)}
          <div aria-live="polite"><b>Subtotal</b><b>₹{subtotal}</b></div>
          {group.host && <>
            <small>This closes the invite and adds the picks to your cart. Review fees and confirm on the next page.</small>
            <button disabled={busy || !subtotal} onClick={() => change("finish", {version: group.version})}>Review at checkout →</button>
            <button className={s.close} disabled={busy} onClick={() => change("close")}>Discard group</button>
          </>}
        </aside>
        <section>
          <h2>Choose your share</h2>
          <p>Unavailable items may conflict with your or the host’s preferences.</p>
          {group.items.map(d => <article key={d.id}>
            <div><strong>{d.name}</strong>
              <small>₹{d.price} · {d.veg_type}{d.allergens.length ? " · Contains " + d.allergens.join(", ").replaceAll("_", " ") : ""}</small>
            </div>
            <div className={s.stepper}>
              {d.mine > 0 && <>
                <button disabled={busy} aria-label={"Remove one " + d.name} onClick={() => change("edit", {dish_id: d.id, quantity: d.mine - 1})}>−</button>
                <b key={d.mine}>{d.mine}</b>
              </>}
              <button disabled={busy || !d.available || d.quantity >= 20} aria-label={"Add one " + d.name}
                onClick={() => change("edit", {dish_id: d.id, quantity: d.mine + 1})}>{d.mine ? "+" : !d.available ? "Unavailable" : d.quantity >= 20 ? "Full" : "+ Add"}</button>
            </div>
          </article>)}
        </section>
      </div>
    </>}
  </main>;
}
