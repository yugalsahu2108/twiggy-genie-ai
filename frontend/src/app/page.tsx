"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { CartButton } from "./cart-controls";
import GenieChat from "./genie-chat";

const cuisines = ["Biryani", "South Indian", "North Indian", "Chinese", "Healthy", "Desserts", "Seafood", "Street Food"];
const cities = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];
const filters = [["max_price", "299", "Under ₹300"], ["min_rating", "4.5", "4.5+ stars"], ["max_eta", "30", "Within 30 min"]];
const pageSize = 9;
type Restaurant = {
  id: string; name: string; cuisine: string; rating: number; city: string;
  min_dish_price: number | null; estimated_eta_minutes: number | null;
};

export default function HomePage() {
  const [query, setQuery] = useState("");
  const [options, setOptions] = useState<Record<string, string>>({});
  const [offset, setOffset] = useState(0);
  const [restaurants, setRestaurants] = useState<Restaurant[]>([]);
  const [searching, setSearching] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [locationMessage, setLocationMessage] = useState("");
  const [loggedIn, setLoggedIn] = useState(false);

  useEffect(() => {
    setLoggedIn(Boolean(sessionStorage.getItem("twiggy_access_token")));
  }, []);

  function logout() {
    sessionStorage.removeItem("twiggy_access_token");
    window.location.replace("/login");
  }

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ ...options, limit: String(pageSize + 1), offset: String(offset) });
    setSearching(true);
    setError("");
    fetch(`${process.env.NEXT_PUBLIC_API_URL ?? ""}/api/restaurants/search?${params}`, { signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error();
        const data = await response.json();
        if (!Array.isArray(data.restaurants)) throw new Error();
        if (!controller.signal.aborted) setRestaurants(data.restaurants);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("Couldn’t load restaurants. Check your connection and try again.");
      })
      .finally(() => { if (!controller.signal.aborted) setSearching(false); });
    return () => controller.abort();
  }, [options, offset, retry]);

  function update(values: Record<string, string>) {
    setOffset(0);
    setOptions(previous => Object.fromEntries(
      Object.entries({ ...previous, ...values }).filter(([, value]) => value)
    ));
  }

  function showResults() {
    document.getElementById("restaurants")?.scrollIntoView({ behavior: "smooth" });
  }

  function openGenie() {
    (document.getElementById("genie-chat-trigger") as HTMLButtonElement | null)?.click();
  }

  function useLocation() {
    if (!window.isSecureContext || !navigator.geolocation) {
      setLocationMessage("Open Twiggy on localhost or HTTPS to include travel time.");
      return;
    }
    setLocationMessage("Finding your location…");
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      update({ latitude: String(coords.latitude), longitude: String(coords.longitude) });
      setLocationMessage("");
    }, () => setLocationMessage("Location unavailable. Showing preparation times."), { timeout: 10000 });
  }

  return (
    <main className="shell">
      <nav className="navbar">
        <div className="brand-mark">T</div><span className="brand-name">Twiggy</span>
        <div className="nav-links"><a className="active" href="#discover">Discover</a><Link href="/orders">Orders</Link><Link href="/profile">Profile</Link></div>
        <a className="location-pill" href="#restaurants">{options.city || "All cities"}<span aria-hidden="true">⌄</span></a>
        {loggedIn ? <button className="login-button" type="button" onClick={logout}>Log out</button> : <Link className="login-button" href="/login">Log in</Link>}
        <CartButton />
      </nav>

      <div className="mode-tabs" role="tablist" aria-label="Twiggy modes">
        <button className="mode-tab active" type="button"><span>🛵</span><b>Delivery</b><small>Fast food at home</small></button>
        <Link className="mode-tab" href="/dine-out"><span>🍽️</span><b>Dine out</b><small>Discover places nearby</small></Link>
        <button className="mode-tab" type="button" onClick={openGenie}><span>✦</span><b>Genie</b><small>Order by asking</small></button>
      </div>

      <section className="hero" id="discover">
        <div className="hero-copy">
          <p className="eyebrow">YOUR FOOD, YOUR WAY</p><h1>What are you craving today?</h1>
          <p className="hero-description">Browse restaurants the usual way, or ask Genie to find the perfect order for you.</p>
          <form className="search-box" onSubmit={event => {
            event.preventDefault();
            update({ q: query.trim() });
            showResults();
          }}>
            <span aria-hidden="true">⌕</span>
            <input aria-label="Search restaurants and dishes" type="search" maxLength={150}
              value={query} onChange={event => setQuery(event.target.value)} placeholder="Search restaurants or dishes" />
            <button type="submit">Search</button>
          </form>
        </div>
        <div className="genie-card"><div className="genie-orb">✦</div><p className="eyebrow">MEET GENIE</p><h2>Order by simply asking.</h2><p>“Find something spicy under ₹300, no peanuts, ready in 30 minutes.”</p><button className="genie-button" type="button" onClick={openGenie}>Ask Genie <span>→</span></button></div>
      </section>

      <section className="category-section" aria-label="Browse by cuisine">
        <div className="section-heading compact"><h2>What sounds good?</h2></div>
        <div className="category-strip">
          {cuisines.slice(0, 6).map((name, i) => (
            <button key={name} className={options.cuisine === name ? "category-card selected" : "category-card"}
              aria-pressed={options.cuisine === name}
              onClick={() => { update({ cuisine: options.cuisine === name ? "" : name }); showResults(); }}>
              <span aria-hidden="true" className="category-icon">{["🍛","🥞","🫓","🍜","🥗","🍰"][i]}</span>
              {name}
            </button>
          ))}
        </div>
      </section>

      <section id="restaurants" aria-label="Restaurant search">
        <div className="section-heading compact">
          <h2>{options.q ? `Results for “${options.q}”` : "Open restaurants"}</h2>
          <button className="text-button" onClick={() => {
            setOptions({}); setQuery(""); setOffset(0); setLocationMessage("");
          }}>Clear filters</button>
        </div>
        <div className="filters">
          <select aria-label="City" value={options.city || ""} onChange={e => update({ city: e.target.value })}>
            <option value="">All cities</option>
            {cities.map(city => <option key={city}>{city}</option>)}
          </select>
          <select aria-label="Cuisine" value={options.cuisine || ""} onChange={e => update({ cuisine: e.target.value })}>
            <option value="">All cuisines</option>
            {cuisines.map(name => <option key={name}>{name}</option>)}
          </select>
          <select aria-label="Diet" value={options.diet || ""} onChange={e => update({ diet: e.target.value })}>
            <option value="">Any diet</option><option value="veg">Vegetarian</option>
            <option value="jain">Jain</option><option value="eggetarian">Eggetarian</option>
            <option value="nonveg">Non-vegetarian</option>
          </select>
          {filters.map(([key, value, label]) => (
            <button key={key} className={options[key] ? "selected" : ""} aria-pressed={!!options[key]}
              onClick={() => update({ [key]: options[key] ? "" : value })}>{label}</button>
          ))}
        </div>
        <p className="timing" role="status">
          {locationMessage || (options.latitude ? "Times include estimated travel." : "Times show preparation only.")}
          <button className="text-button" onClick={() => options.latitude
            ? update({ latitude: "", longitude: "" }) : useLocation()}>
            {options.latitude ? "Remove location" : "Use my location for delivery ETA"}
          </button>
        </p>
        {searching ? <p role="status">Finding open restaurants…</p> : error ?
          <p role="alert">{error} <button className="text-button" onClick={() => setRetry(n => n + 1)}>Retry</button></p> :
          <>
            {!restaurants.length && <p role="status">No matches. Try a different dish or clear filters.</p>}
            <div className="restaurant-grid">
              {restaurants.slice(0, pageSize).map(r => (
                <Link className={`restaurant-card restaurant-info ${r.cuisine.toLowerCase().replace(/\s+/g, "-")}`} key={r.id} prefetch={false}
                  href={{ pathname: `/restaurants/${encodeURIComponent(r.id)}`, query: options.q ? { q: options.q } : {} }}>
                  <div className="restaurant-title-row"><h3>{r.name}</h3><strong>★ {r.rating.toFixed(1)}</strong></div>
                  <p>{r.cuisine} · {r.city}</p>
                  <small>{r.min_dish_price != null && `From ₹${r.min_dish_price} · `}
                    {options.latitude ? "Delivery" : "Prep"} {r.estimated_eta_minutes} min</small>
                  <span className="menu-link">View menu →</span>
                </Link>
              ))}
            </div>
            <div className="filters">
              {offset > 0 && <button onClick={() => { setOffset(offset - pageSize); showResults(); }}>← Previous</button>}
              {restaurants.length > pageSize && <button onClick={() => { setOffset(offset + pageSize); showResults(); }}>Next restaurants →</button>}
            </div>
          </>}
      </section>

      <section className="collections-section"><div className="section-heading compact"><div><p className="eyebrow">CURATED FOR YOU</p><h2>Explore collections</h2></div><Link className="text-button" href="/collections">View all →</Link></div><div className="collection-grid"><Link href="/collections" className="collection-card collection-one"><span>Late-night cravings</span><small>Comfort food after dark</small></Link><Link href="/collections" className="collection-card collection-two"><span>Fresh & feel good</span><small>Light meals, big flavour</small></Link><Link href="/collections" className="collection-card collection-three"><span>Weekend favourites</span><small>Make the table happy</small></Link></div></section>
      <GenieChat />
    </main>
  );
}
