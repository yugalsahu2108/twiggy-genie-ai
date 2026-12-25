"use client";

import { useState } from "react";
import { AddDish } from "../../cart-controls";

export type Dish = {
  id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
  spice_level: number;
};

export default function MenuList({ dishes, restaurant, open, term }: {
  dishes: Dish[]; restaurant: string; open: boolean; term: string;
}) {
  const [query, setQuery] = useState("");
  const [veg, setVeg] = useState(false);
  const [sort, setSort] = useState("");
  const visible = dishes.filter(d => (!veg || d.veg_type === "veg") &&
    d.name.toLowerCase().includes(query.trim().toLowerCase()));
  if (sort === "price") visible.sort((a,b) => a.price - b.price);
  if (sort === "rating") visible.sort((a,b) => b.rating - a.rating);
  if (sort === "time") visible.sort((a,b) => a.prep_minutes - b.prep_minutes);
  const matches = (d: Dish) => !!term && !query && !sort && d.name.toLowerCase().includes(term);
  const groups = [
    { title: "Matching dishes", items: visible.filter(matches) },
    { title: "Menu", items: visible.filter(d => !matches(d)) },
  ];
  return <div className="menu-list">
    <div className="menu-tools">
      <label>
        <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/>
        </svg>
        <input type="search" aria-label="Search this menu" placeholder="Search this menu" value={query} onChange={e => setQuery(e.target.value)} />
      </label>
      <button aria-pressed={veg} onClick={() => setVeg(!veg)}><i className="diet veg"/>Veg only</button>
      <select aria-label="Sort dishes" value={sort} onChange={e => setSort(e.target.value)}>
        <option value="">Sort by</option><option value="price">Lowest price</option>
        <option value="rating">Top rated</option><option value="time">Fastest prep</option>
      </select>
    </div>
    {!visible.length && <p role="status">{dishes.length ? "No matches. Try another search or turn off Veg only." : "No dishes available."}</p>}
    {groups.map(({title, items}) => items.length > 0 && <section key={title}>
      <h2>{title} <span>{items.length}</span></h2>
      {items.map(d => <article key={d.id}>
        <div>
          <div className="dish-meta">
            <i className={`diet ${d.veg_type}`} />
            {d.veg_type === "nonveg" ? "Non-veg" : d.veg_type === "veg" ? "Veg" : d.veg_type}
            {d.jain_friendly && " · Jain"}
            <b>★ {d.rating.toFixed(1)}</b>
          </div>
          <h3>{d.name}</h3>
          <div className="prep">{d.prep_minutes} min prep <span>·</span> Spice {d.spice_level}</div>
          <p className="allergen-note">{d.allergens.length ? "Contains " + d.allergens.join(", ") : "No allergens listed"}</p>
        </div>
        <div className="dish-action">
          <strong>₹{d.price}</strong>
          {open && <AddDish id={d.id} name={d.name} price={d.price} restaurant={restaurant} />}
        </div>
      </article>)}
    </section>)}
  </div>;
}
