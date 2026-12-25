"use client";

import { useMemo, useState } from "react";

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
        <button className="cart-button" type="button">Cart <span>0</span></button>
      </nav>

      <section className="hero" id="discover">
        <div className="hero-copy">
          <p className="eyebrow">YOUR FOOD, YOUR WAY</p><h1>What are you craving today?</h1>
          <p className="hero-description">Browse restaurants the usual way, or ask Genie to find the perfect order for you.</p>
          <div className="search-box"><span aria-hidden="true">⌕</span><input aria-label="Search restaurants and dishes" value={query} onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => event.key === "Enter" && runSearch()} placeholder="Search restaurants or dishes" /><button type="button" onClick={runSearch}>{searching ? "Searching" : "Search"}</button></div>
          <div className="filters" aria-label="Quick filters">{quickFilters.map((filter) => <button className={activeFilter === filter ? "selected" : ""} key={filter} type="button" onClick={() => setActiveFilter(activeFilter === filter ? "" : filter)}>{filter}</button>)}</div>
        </div>
        <div className="genie-card"><div className="genie-orb">✦</div><p className="eyebrow">MEET GENIE</p><h2>Order by simply asking.</h2><p>“Find something spicy under ₹300, no peanuts, ready in 30 minutes.”</p><button className="genie-button" type="button">Ask Genie <span>→</span></button></div>
      </section>

      <section className="category-strip" aria-label="Browse categories">{categories.map(([icon, label]) => <button className={`category-card ${activeCategory === label ? "selected" : ""}`} key={label} type="button" onClick={() => setActiveCategory(activeCategory === label ? "" : label)}><span className="category-icon">{icon}</span><span>{label}</span></button>)}</section>

      <section className="section-heading" id="restaurants"><div><p className="eyebrow">NEAR YOU</p><h2>{query || activeCategory || activeFilter ? "Matching restaurants" : "Popular restaurants"}</h2></div><button className="text-button" type="button">View all →</button></section>
      <section className="restaurant-grid" aria-label="Popular restaurants">
        {visibleRestaurants.map((restaurant, index) => <article className="restaurant-card" key={restaurant.name}><div className={`restaurant-image image-${index + 1}`}><span className="restaurant-rating">★ {restaurant.rating}</span><span className="delivery-badge">{restaurant.eta}</span></div><div className="restaurant-info"><h3>{restaurant.name}</h3><p>{restaurant.cuisine}</p><small>{restaurant.eta} · {restaurant.price} · Free delivery above ₹199</small></div></article>)}
      </section>
      {visibleRestaurants.length === 0 && <div className="empty-state">No restaurants match that search yet. Ask Genie to find something else.</div>}
      <button className="floating-genie" type="button"><span>✦</span> Ask Genie</button>
    </main>
  );
}
