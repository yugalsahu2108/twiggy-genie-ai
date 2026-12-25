import Link from "next/link";

const collections = [
  ["Late-night cravings", "Comfort food after dark", "Midnight meals, biryani, and rich desserts."],
  ["Fresh & feel good", "Light meals, big flavour", "Salads, bowls, and balanced plates."],
  ["Weekend favourites", "Make the table happy", "Crowd-pleasing dishes for sharing."],
];

export default function CollectionsPage() {
  return <main className="collections-page shell"><nav className="navbar"><Link className="brand-link" href="/"><span className="brand-mark">T</span><span className="brand-name">Twiggy</span></Link><div className="nav-links"><Link href="/">Discover</Link><Link href="/dine-out">Dine out</Link><Link href="/orders">Orders</Link></div><Link className="login-button" href="/">Browse food</Link></nav><section className="collections-hero"><p className="eyebrow">CURATED FOR YOU</p><h1>Find your next favourite.</h1><p>Thoughtful collections for every kind of craving.</p></section><div className="collection-grid collection-grid-large">{collections.map(([title, subtitle, description], index) => <article className={`collection-card collection-${index + 1}`} key={title}><span>{title}</span><small>{subtitle}</small><p>{description}</p><Link href="/#restaurants">Explore restaurants →</Link></article>)}</div></main>;
}
