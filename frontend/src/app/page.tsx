"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";

const quickFilters = ["Vegetarian", "Under ₹300", "30 min delivery", "Top rated"];
const categories = [["🍛", "Indian"], ["🍕", "Pizza"], ["🥗", "Healthy"], ["🍜", "Asian"], ["🍰", "Desserts"], ["☕", "Beverages"]];
const restaurants = [
  { name: "Chaat Hub 1", cuisine: "South Indian", rating: "4.6", price: "₹₹", eta: "18 min", category: "Indian" },
  { name: "Mysore Kitchen", cuisine: "North Indian", rating: "4.5", price: "₹₹", eta: "24 min", category: "Indian" },
  { name: "The Curry House", cuisine: "Biryani · Indian", rating: "4.8", price: "₹₹₹", eta: "31 min", category: "Indian" },
];

export default function HomePage() {
  const [query, setQuery] = useState("");
  const [activeFilter, setActiveFilter] = useState("");
  const [activeCategory, setActiveCategory] = useState("");
  const [searching, setSearching] = useState(false);
  const [loggedIn, setLoggedIn] = useState(false);

  useEffect(() => {
    setLoggedIn(Boolean(sessionStorage.getItem("twiggy_access_token")));
  }, []);

  function logout() {
    sessionStorage.removeItem("twiggy_access_token");
    setLoggedIn(false);
  }

  const visibleRestaurants = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return restaurants.filter((restaurant) => {
      const matchesQuery = !normalizedQuery || `${restaurant.name} ${restaurant.cuisine}`.toLowerCase().includes(normalizedQuery);
      const matchesCategory = !activeCategory || restaurant.category === activeCategory;
      return matchesQuery && matchesCategory;
    });
  }, [activeCategory, query]);

  function runSearch() {
    setSearching(true);
    window.setTimeout(() => setSearching(false), 350);
    document.getElementById("restaurants")?.scrollIntoView({ behavior: "smooth" });
  }

  return (
    <main className="shell">
      <nav className="navbar">
        <div className="brand-mark">T</div><span className="brand-name">Twiggy</span>
        <div className="nav-links"><a className="active" href="#discover">Discover</a><a href="#orders">Orders</a><a href="#profile">Profile</a></div>
        <div className="location-pill"><span>●</span> Bengaluru <b>⌄</b></div>
        {loggedIn ? <button className="login-button" type="button" onClick={logout}>Log out</button> : <Link className="login-button" href="/login">Log in</Link>}
        <button className="cart-button" type="button">Cart <span>0</span></button>
      </nav>

      <div className="mode-tabs" role="tablist" aria-label="Twiggy modes">
        <button className="mode-tab active" type="button"><span>🛵</span><b>Delivery</b><small>Fast food at home</small></button>
        <button className="mode-tab" type="button"><span>🍽️</span><b>Dine out</b><small>Discover places nearby</small></button>
        <button className="mode-tab" type="button"><span>✦</span><b>Genie</b><small>Order by asking</small></button>
      </div>

      <section className="hero" id="discover">
        <div className="hero-copy">
          <p className="eyebrow">YOUR FOOD, YOUR WAY</p><h1>What are you craving today?</h1>
          <p className="hero-description">Browse restaurants the usual way, or ask Genie to find the perfect order for you.</p>
          <div className="search-box"><span aria-hidden="true">⌕</span><input aria-label="Search restaurants and dishes" value={query} onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => event.key === "Enter" && runSearch()} placeholder="Search restaurants or dishes" /><button type="button" onClick={runSearch}>{searching ? "Searching" : "Search"}</button></div>
          <div className="filters" aria-label="Quick filters">{quickFilters.map((filter) => <button className={activeFilter === filter ? "selected" : ""} key={filter} type="button" onClick={() => setActiveFilter(activeFilter === filter ? "" : filter)}>{filter}</button>)}</div>
        </div>
        <div className="genie-card"><div className="genie-orb">✦</div><p className="eyebrow">MEET GENIE</p><h2>Order by simply asking.</h2><p>“Find something spicy under ₹300, no peanuts, ready in 30 minutes.”</p><button className="genie-button" type="button">Ask Genie <span>→</span></button></div>
      </section>

      <section className="category-section" aria-label="Browse categories"><div className="section-heading compact"><div><p className="eyebrow">BROWSE BY MOOD</p><h2>What sounds good?</h2></div><button className="text-button" type="button">See all →</button></div><div className="category-strip">{categories.map(([icon, label]) => <button className={`category-card ${activeCategory === label ? "selected" : ""}`} key={label} type="button" onClick={() => setActiveCategory(activeCategory === label ? "" : label)}><span className="category-icon">{icon}</span><span>{label}</span></button>)}</div></section>

      <section className="section-heading" id="restaurants"><div><p className="eyebrow">NEAR YOU</p><h2>{query || activeCategory || activeFilter ? "Matching restaurants" : "Popular restaurants"}</h2></div><button className="text-button" type="button">View all →</button></section>
      <section className="restaurant-grid" aria-label="Popular restaurants">
        {visibleRestaurants.map((restaurant, index) => <article className="restaurant-card" key={restaurant.name}><div className={`restaurant-image image-${index + 1}`}><span className="restaurant-rating">★ {restaurant.rating}</span><span className="delivery-badge">{restaurant.eta}</span></div><div className="restaurant-info"><div className="restaurant-title-row"><h3>{restaurant.name}</h3><span className="price-label">{restaurant.price}</span></div><p>{restaurant.cuisine}</p><small>{restaurant.eta} · Free delivery above ₹199</small><div className="offer-strip">✦ 20% off up to ₹100 <b>›</b></div></div></article>)}
      </section>
      {visibleRestaurants.length === 0 && <div className="empty-state">No restaurants match that search yet. Ask Genie to find something else.</div>}

      <section className="collections-section"><div className="section-heading compact"><div><p className="eyebrow">CURATED FOR YOU</p><h2>Explore collections</h2></div><button className="text-button" type="button">View all →</button></div><div className="collection-grid"><article className="collection-card collection-one"><span>Late-night cravings</span><small>Comfort food after dark</small></article><article className="collection-card collection-two"><span>Fresh & feel good</span><small>Light meals, big flavour</small></article><article className="collection-card collection-three"><span>Weekend favourites</span><small>Make the table happy</small></article></div></section>
      <button className="floating-genie" type="button"><span>✦</span> Ask Genie</button>
    </main>
  );
}
