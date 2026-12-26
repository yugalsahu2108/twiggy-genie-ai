"use client";

import Link from "next/link";
import { FoodPhoto, RestaurantLoading } from "../food-photo";
import { useEffect, useState } from "react";

type Restaurant = { id: string; name: string; city: string; cuisine: string; rating: number; min_dish_price: number | null };
const cities = ["All cities", "Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];

export default function DineOutPage() {
  const [city, setCity] = useState("All cities");
  const [restaurants, setRestaurants] = useState<Restaurant[]>([]);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    setLoading(true);
    const query = city === "All cities" ? "" : `&city=${encodeURIComponent(city)}`;
    fetch(`${process.env.NEXT_PUBLIC_API_URL ?? ""}/api/restaurants/search?limit=12${query}`)
      .then(response => response.json()).then(data => setRestaurants(data.restaurants ?? [])).finally(() => setLoading(false));
  }, [city]);
  return <main className="dine-page shell">
    <nav className="navbar"><Link className="brand-link" href="/"><span className="brand-mark">T</span><span className="brand-name">Twiggy</span></Link><div className="nav-links"><Link href="/">Delivery</Link><a className="active" href="#places">Dine out</a><Link href="/#discover">Genie</Link></div><Link className="login-button" href="/">Back to delivery</Link></nav>
    <section className="dine-hero"><p className="eyebrow">DINE OUT</p><h1>Good places, close by.</h1><p>Discover open restaurants for your next meal out.</p></section>
    <div className="dine-filters" id="places"><label htmlFor="dine-city">City</label><select id="dine-city" value={city} onChange={event => setCity(event.target.value)}>{cities.map(option => <option key={option}>{option}</option>)}</select></div>
    {loading ? <RestaurantLoading /> : <div className="restaurant-grid dine-grid">
      {restaurants.map(restaurant => <Link className="restaurant-card restaurant-info" key={restaurant.id} href={`/restaurants/${restaurant.id}`}>
        <FoodPhoto cuisine={restaurant.cuisine} />
        <div className="restaurant-title-row"><h3>{restaurant.name}</h3><strong>★ {restaurant.rating.toFixed(1)}</strong></div>
        <p>{restaurant.cuisine} · {restaurant.city}</p>
        {restaurant.min_dish_price != null && <small>From ₹{restaurant.min_dish_price}</small>}
        <span className="menu-link">View menu →</span>
      </Link>)}
    </div>}
  </main>;
}
