import { Basket } from "../../cart-controls";
import StartGroup from "../../group-order/start-group";
import MenuList, { type Dish } from "./menu-list";

type Menu = { restaurant_name: string; is_open: boolean; dishes: Dish[] };

export default async function RestaurantPage({ params, searchParams }: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ q?: string | string[] }>;
}) {
  const { id } = await params;
  const { q } = await searchParams;
  const term = typeof q === "string" ? q.trim().toLowerCase() : "";
  const base = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
  const response = await fetch(`${base}/api/restaurants/${encodeURIComponent(id)}/menu`, {
    cache: "no-store", signal: AbortSignal.timeout(15000),
  }).catch(() => null);
  const menu: Menu | null = response?.ok ? await response.json().catch(() => null) : null;
  if (!menu || !Array.isArray(menu.dishes)) {
    return <>
      <h1>{response?.status === 404 ? "Restaurant not found" : "Menu unavailable"}</h1>
      <p>Check the restaurant link or refresh to try again.</p>
    </>;
  }

  return (
    <>
      <header className="restaurant-banner">
        <span className={menu.is_open ? "open" : "closed"}>{menu.is_open ? "Open now" : "Closed"}</span>
        <h1>{menu.restaurant_name}</h1>
        <div>{menu.dishes.length} dishes · {menu.is_open ? "Available for delivery" : "Orders paused"}</div>
        {menu.is_open && <StartGroup restaurant={id} />}
      </header>
      <div className="menu-layout">
        <div id="basket"><Basket restaurant={id} /></div>
        <MenuList key={id} dishes={menu.dishes} restaurant={id} open={menu.is_open} term={term} />
      </div>
    </>
  );
}
