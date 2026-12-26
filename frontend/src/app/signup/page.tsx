"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { useInviteHash } from "../group-order/api";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "";

export default function SignupPage() {
  const invite = useInviteHash();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSuccess("");
    setLoading(true);
    try {
      const response = await fetch(`${API_URL}/api/auth/signup`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ full_name: fullName, email, password }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail ?? "Unable to create your account.");
      setSuccess(data.message ?? "Account created. You can now log in.");
      setFullName(""); setEmail(""); setPassword("");
    } catch (signupError) {
      setError(signupError instanceof Error ? signupError.message : "Unable to create your account.");
    } finally { setLoading(false); }
  }

  return (
    <main className="auth-page">
      <section className="auth-card">
        <Link className="auth-brand" href="/"><span>T</span> Twiggy</Link>
        <p className="eyebrow">JOIN TWIGGY</p>
        <h1>Make every craving count.</h1>
        <p className="auth-subtitle">Create your account to save preferences and order with Genie.</p>
        <form className="auth-form" onSubmit={handleSubmit}>
          <label htmlFor="full-name">Full name</label>
          <input id="full-name" type="text" autoComplete="name" required value={fullName} onChange={(event) => setFullName(event.target.value)} placeholder="Your name" />
          <label htmlFor="signup-email">Email address</label>
          <input id="signup-email" type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com" />
          <label htmlFor="signup-password">Password</label>
          <input id="signup-password" type="password" autoComplete="new-password" minLength={8} required value={password} onChange={(event) => setPassword(event.target.value)} placeholder="At least 8 characters" />
          {error && <p className="auth-error">{error}</p>}
          {success && <p className="auth-success">{success}</p>}
          <button className="auth-submit" type="submit" disabled={loading}>{loading ? "Creating account..." : "Create account"}</button>
        </form>
        <p className="auth-footer">Already have an account? <Link href={"/login" + invite}>Log in</Link></p>
      </section>
      <aside className="auth-aside"><div className="genie-orb">✦</div><p className="eyebrow">A BETTER WAY TO ORDER</p><h2>Your food preferences, remembered.</h2><p>Tell Twiggy your diet, allergens, and budget once. Genie keeps them in mind every time you order.</p></aside>
    </main>
  );
}
