"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { useInviteHash } from "../group-order/api";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "";

export default function LoginPage() {
  const invite = useInviteHash();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setLoading(true);

    try {
      const response = await fetch(`${API_URL}/api/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });

      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail ?? "Unable to log in.");
      }

      sessionStorage.setItem("twiggy_access_token", data.access_token);
      window.location.replace(invite ? "/group-order" + invite : "/");
    } catch (loginError) {
      setError(loginError instanceof Error ? loginError.message : "Unable to log in.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card">
        <Link className="auth-brand" href="/">
          <span>T</span> Twiggy
        </Link>
        <p className="eyebrow">WELCOME BACK</p>
        <h1>Good food is waiting.</h1>
        <p className="auth-subtitle">Log in to continue ordering with Twiggy and Genie.</p>

        <form className="auth-form" onSubmit={handleSubmit}>
          <label htmlFor="email">Email address</label>
          <input id="email" type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com" />
          <label htmlFor="password">Password</label>
          <input id="password" type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} placeholder="Your password" />
          {error && <p className="auth-error">{error}</p>}
          <button className="auth-submit" type="submit" disabled={loading}>{loading ? "Logging in..." : "Log in"}</button>
        </form>

        <p className="auth-footer">New to Twiggy? <Link href={"/signup" + invite}>Create an account</Link></p>
      </section>
      <aside className="auth-aside"><div className="genie-orb">✦</div><p className="eyebrow">YOUR PERSONAL FOOD ASSISTANT</p><h2>Tell Genie what you feel like eating.</h2><p>Diet preferences, allergies, budget, and your cart stay in sync while you order.</p></aside>
    </main>
  );
}
