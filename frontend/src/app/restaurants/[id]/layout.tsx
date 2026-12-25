import Link from "next/link";
import { CartButton } from "../../cart-controls";
import ScrollReset from "./scroll-reset";
import "./menu.css";

export default function RestaurantLayout({ children }: { children: React.ReactNode }) {
  return (
    <main className="menu-page">
      <ScrollReset />
      <nav className="menu-bar">
        <Link href="/" className="menu-logo"><span className="brand-mark" aria-hidden="true">T</span>Twiggy</Link>
        <Link className="profile-back" href="/#restaurants">← Back to restaurants</Link>
        <CartButton />
      </nav>
      {children}
    </main>
  );
}
