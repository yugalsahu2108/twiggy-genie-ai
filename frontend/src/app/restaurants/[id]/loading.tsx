"use client";

import { useParams } from "next/navigation";
import { Basket } from "../../cart-controls";

export default function Loading() {
  const { id } = useParams<{ id: string }>();
  return (
    <>
      <header className="restaurant-banner menu-wait" role="status">
        <span>Food delivery</span>
        <h1>Loading menu…</h1>
        <div className="menu-progress" aria-hidden="true" />
      </header>
      <div className="menu-layout">
        <div id="basket"><Basket restaurant={id} /></div>
        <div className="menu-list menu-skeleton" aria-hidden="true">
          <div className="tool-shapes"><i /><i /><i /></div>
          <h2>Menu</h2>
          {[58, 76, 47, 66].map(width => (
            <article key={width}>
              <div className="dish-shapes">
                <i /><i style={{ width: width + "%" }} /><i /><i />
              </div>
              <div className="price-shapes"><i /><i /></div>
            </article>
          ))}
        </div>
      </div>
    </>
  );
}
