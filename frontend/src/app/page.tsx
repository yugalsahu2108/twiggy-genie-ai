"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import Image from "next/image";
import { FoodPhoto, RestaurantLoading } from "./food-photo";
import { CartButton } from "./cart-controls";
import GenieChat from "./genie-chat";

const cuisines = ["Biryani", "South Indian", "North Indian", "Chinese", "Healthy", "Desserts", "Seafood", "Street Food"];
const cities = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];
const filters = [["max_price", "299", "Under ₹300"], ["min_rating", "4.5", "4.5+ stars"], ["max_eta", "30", "Within 30 min"]];
const pageSize = 9;
type Restaurant = {
  id: string; name: string; cuisine: string; rating: number; city: string;
  min_dish_price: number | null; estimated_eta_minutes: number | null;
  eta_basis: "coordinates" | "city_center" | "prep_only";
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
    document.getElementById("restaurants")?.scrollIntoView();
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
    }, () => setLocationMessage("Location unavailable. Using city-centre estimates."), { timeout: 10000 });
  }

  return (
    <main className="shell">
      <nav className="navbar">
        <div className="brand-mark">T</div><span className="brand-name">Twiggy</span>
        <div className="nav-links"><a className="active" href="#discover">Discover</a><Link href="/orders">Orders</Link><Link href="/profile">Profile</Link></div>
        <label className="location-pill">
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.8"/></svg>
          <select aria-label="Choose delivery city" value={options.city || ""} onChange={e => update({ city: e.target.value })}>
            <option value="">All cities</option>
            {cities.map(city => <option key={city}>{city}</option>)}
          </select>
          <span aria-hidden="true" />
        </label>
        {loggedIn ? <button className="login-button" type="button" onClick={logout}>Log out</button> : <Link className="login-button" href="/login">Log in</Link>}
        <CartButton />
      </nav>

      <nav className="mode-tabs" aria-label="Twiggy modes">
        <a className="mode-tab active" aria-current="page" href="#discover">
          <span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="6" cy="17" r="3"/><circle cx="19" cy="17" r="3"/><path d="M3 13h8l2 4h2l3-5-2-7h-3M2 9h8V5H2zM17 8h3"/></svg></span>
          <b>Delivery</b><small>Order to your door</small>
        </a>
        <Link className="mode-tab" href="/dine-out">
          <span><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 3v5a3 3 0 0 0 6 0V3M7 3v18M19 21V3q-5 3-5 11h5"/></svg></span>
          <b>Dine out</b><small>Discover places nearby</small>
        </Link>
        <button className="mode-tab" type="button" onClick={openGenie}><span aria-hidden="true">✦</span><b>Genie</b><small>Order by asking</small></button>
      </nav>

      <section className="hero" id="discover">
        <div className="hero-copy">
          <p className="eyebrow">YOUR FOOD, YOUR WAY</p>
          <h1>What are you<br /><em>craving</em> today?</h1>
          <p className="hero-description">Find a favourite nearby or let Genie pick something for you.</p>
          <form className="search-box" onSubmit={event => {
            event.preventDefault();
            update({ q: query.trim() });
            showResults();
          }}>
            <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><circle cx="10" cy="10" r="7"/><path d="m15.5 15.5 5 5"/></svg>
            <input aria-label="Search restaurants and dishes" type="search" maxLength={150}
              value={query} onChange={event => setQuery(event.target.value)} placeholder="Search restaurants or dishes" />
            <button type="submit">Search</button>
          </form>
        </div>
        <div className="hero-art">
          <div className="hero-feast"><Image src="/images/food-spread.png" alt="" fill preload sizes="(max-width: 760px) 100vw, 560px" /></div>
          <svg className="hero-stars" viewBox="0 0 78 88" aria-hidden="true">
            <path fill="#ffc35d" d="M29 6Q32 32 57 36Q32 40 29 68Q26 40 1 36Q26 32 29 6"/>
            <path fill="#fff" d="M62 52Q64 64 76 67Q64 69 62 82Q60 69 48 67Q60 64 62 52"/>
          </svg>
          <button type="button" className="hero-genie" onClick={openGenie}>
            <span className="genie-orb" aria-hidden="true">✦</span>
            <span><b>Ask Genie</b><small>“What should I eat now?”</small></span>
            <span aria-hidden="true">↗</span>
          </button>
        </div>
      </section>

      <section className="category-section" aria-label="Browse by cuisine">
        <div className="section-heading compact"><h2>What sounds good?</h2></div>
        <div className="category-strip">
          {cuisines.slice(0, 6).map(name => (
            <button key={name} className={options.cuisine === name ? "category-card selected" : "category-card"}
              aria-pressed={options.cuisine === name}
              onClick={() => { update({ cuisine: options.cuisine === name ? "" : name }); showResults(); }}>
              <FoodPhoto cuisine={name} small />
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
          {locationMessage || (options.latitude ? "Delivery estimates and Genie use your location." : "Delivery estimates use each city’s centre.")}
          <button className="text-button" onClick={() => options.latitude
            ? update({ latitude: "", longitude: "" }) : useLocation()}>
            {options.latitude ? "Remove location" : "Use my location for delivery ETA"}
          </button>
        </p>
        {searching ? <RestaurantLoading /> : error ?
          <p role="alert">{error} <button className="text-button" onClick={() => setRetry(n => n + 1)}>Retry</button></p> :
          <>
            {!restaurants.length && <p role="status">No matches. Try a different dish or clear filters.</p>}
            <div className="restaurant-grid">
              {restaurants.slice(0, pageSize).map(r => (
                <Link className={`restaurant-card restaurant-info ${r.cuisine.toLowerCase().replace(/\s+/g, "-")}`} key={r.id} prefetch={false}
                  href={{ pathname: `/restaurants/${encodeURIComponent(r.id)}`, query: options.q ? { q: options.q } : {} }}>
                  <FoodPhoto cuisine={r.cuisine} />
                  <div className="restaurant-title-row"><h3>{r.name}</h3><strong>★ {r.rating.toFixed(1)}</strong></div>
                  <p>{r.cuisine} · {r.city}</p>
                  <small>{r.min_dish_price != null && `From ₹${r.min_dish_price} · `}
                    {r.eta_basis === "prep_only" ? "Prep" : "Delivery"} {r.estimated_eta_minutes} min</small>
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
      <GenieChat latitude={options.latitude} longitude={options.longitude} />
    </main>
  );
}
