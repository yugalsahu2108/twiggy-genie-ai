"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "";

async function readProfile(response: Response): Promise<Profile> {
  if (response.status === 401) {
    sessionStorage.removeItem("twiggy_access_token");
    window.location.replace("/login");
    throw new Error("Please log in again.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    if (typeof data?.detail === "string") throw new Error(data.detail);
    if (response.status === 422) throw new Error("Check your city, diet, allergens and budget.");
    throw new Error(`Profile service unavailable (HTTP ${response.status}). Check the backend and retry.`);
  }
  return data;
}

type Profile = {
  full_name: string | null; city: string; address: string | null;
  latitude?: number | null; longitude?: number | null;
  diet: string; allergens: string[]; budget: number;
};

export default function ProfilePage() {
  const [profile, setProfile] = useState<Profile>({ full_name: "", city: "", address: "", diet: "any", allergens: [], budget: 500 });
  const [allergensText, setAllergensText] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [locating, setLocating] = useState(false);

  function locate() {
    if (!navigator.geolocation || !window.isSecureContext) {
      setError("Location access requires a supported browser on HTTPS or localhost.");
      return;
    }
    setLocating(true); setStatus(""); setError("");
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      setLocating(false);
      setProfile(current => current.address === profile.address && current.city === profile.city
        ? { ...current, latitude: coords.latitude, longitude: coords.longitude } : current);
    }, () => {
      setLocating(false);
      setError("Couldn’t locate you. Check your browser permission or leave the pin empty.");
    }, { timeout: 10000 });
  }

  useEffect(() => {
    const token = sessionStorage.getItem("twiggy_access_token");
    if (!token) { window.location.href = "/login"; return; }
    const controller = new AbortController();
    fetch(`${API_URL}/api/profile`, {
      headers: { Authorization: `Bearer ${token}` },
      signal: controller.signal,
      cache: "no-store",
    })
      .then(readProfile)
      .then(data => {
        setProfile(data);
        setAllergensText(data.allergens.join(", "));
        setLoaded(true);
      })
      .catch(err => {
        if (!controller.signal.aborted) setError(err.message || "Unable to load profile.");
      });
    return () => controller.abort();
  }, []);

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setSaving(true); setStatus(""); setError("");
    const token = sessionStorage.getItem("twiggy_access_token");
    try {
      const response = await fetch(`${API_URL}/api/profile`, { method: "PATCH", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` }, body: JSON.stringify({ ...profile, allergens: allergensText.split(",").map((item) => item.trim().toLowerCase()).filter(Boolean) }) });
      const data = await readProfile(response);
      setProfile(data); setAllergensText(data.allergens.join(", ")); setStatus("Profile saved successfully.");
    } catch (saveError) { setError(saveError instanceof Error ? saveError.message : "Unable to save profile."); }
    finally { setSaving(false); }
  }

  if (!loaded) return (
    <main className="profile-page">
      <section className="profile-card">
        <Link className="profile-back" href="/">← Back to discover</Link>
        <h1>Your profile</h1>
        {error ? <>
          <p role="alert" className="auth-error">{error}</p>
          <button className="auth-submit" onClick={() => window.location.reload()}>Retry</button>
        </> : <p role="status">Loading your preferences…</p>}
      </section>
    </main>
  );

  return (
    <main className="profile-page">
      <div className="profile-top">
        <Link className="auth-brand" href="/"><span>T</span> Twiggy</Link>
        <Link className="profile-back" href="/">← Back to discover</Link>
      </div>
      <section className="profile-card">
        <p className="eyebrow">YOUR PREFERENCES</p>
        <h1>Make Twiggy yours.</h1>
        <p className="auth-subtitle">Genie uses these details to keep recommendations safe and within budget.</p>
        <form className="profile-form" onSubmit={saveProfile}>
          <label htmlFor="profile-name">Full name</label>
          <input id="profile-name" value={profile.full_name ?? ""} onChange={(event) => setProfile({ ...profile, full_name: event.target.value })} placeholder="Your name" />
          <label htmlFor="profile-city">City</label>
          <input id="profile-city" required value={profile.city} onChange={(event) => setProfile({ ...profile, city: event.target.value, latitude: null, longitude: null })} placeholder="Bengaluru" />
          <label htmlFor="profile-address">Delivery address</label>
          <textarea id="profile-address" value={profile.address ?? ""} onChange={(event) => setProfile({ ...profile, address: event.target.value, latitude: null, longitude: null })} placeholder="Flat, street, locality" rows={3} />
          <div>
            {profile.latitude != null && <p>Delivery pin selected for this address.</p>}
            <button className="text-button" type="button" disabled={locating} onClick={locate}>
              {locating ? "Finding your location…" : "Use current location for delivery estimates"}
            </button>
            {profile.latitude != null && <button className="text-button" type="button" onClick={() => setProfile({ ...profile, latitude: null, longitude: null })}>Remove pin</button>}
            <small>Optional. Save preferences to keep this pin for your delivery address.</small>
          </div>
          <label htmlFor="profile-diet">Diet</label>
          <select id="profile-diet" value={profile.diet} onChange={(event) => setProfile({ ...profile, diet: event.target.value })}>
            <option value="any">No preference</option>
            <option value="veg">Vegetarian</option>
            <option value="jain">Jain</option>
            <option value="eggetarian">Eggetarian</option>
            <option value="nonveg">Non-vegetarian</option>
          </select>
          <label htmlFor="profile-allergens">Allergens <small>comma separated</small></label>
          <input id="profile-allergens" value={allergensText} onChange={(event) => setAllergensText(event.target.value)} placeholder="peanuts, dairy" />
          <label htmlFor="profile-budget">Default budget (₹)</label>
          <input id="profile-budget" type="number" min={1} required value={profile.budget} onChange={(event) => setProfile({ ...profile, budget: Number(event.target.value) })} />
          {error && <p className="auth-error">{error}</p>}
          {status && <p className="auth-success">{status}</p>}
          <button className="auth-submit" type="submit" disabled={saving || locating}>{saving ? "Saving..." : "Save preferences"}</button>
        </form>
      </section>
    </main>
  );
}
