import Image from "next/image";

// The wide spread has several dishes. Frame the relevant one at each size.
const frames: Record<string, [string, number, string]> = {
  Biryani: ["spread", 2.45, "-52%, -61%"],
  Chinese: ["spread", 3, "-71%, -20%"],
  Desserts: ["spread", 3.5, "-83%, -79%"],
  Healthy: ["fresh-bowl", 1, "center"],
  "North Indian": ["north-indian", 1, "center"],
  "South Indian": ["south-indian", 1, "center"],
  "Street Food": ["spread", 1, "right center"],
};

export function FoodPhoto({ cuisine, small = false }: { cuisine: string; small?: boolean }) {
  const [asset, baseZoom, focus] = frames[cuisine] ?? ["spread", 1, "center"];
  // Square thumbnails need extra room above and below edge dishes.
  const zoom = small && baseZoom >= 3 ? 4.6 : baseZoom;
  return <span className="food-photo" aria-hidden="true">
    <span style={zoom === 1 ? { position: "absolute", inset: 0 } : {
      position: "absolute", width: zoom * 100 + "%", aspectRatio: "16/9",
      left: "50%", top: "50%", transform: `translate(${focus})`,
    }}>
      <Image alt="" src={`/images/food-${asset}.png`} fill
        sizes={small ? `${Math.ceil(108 * zoom)}px` : zoom > 1.5 ? "1080px" : "(max-width: 760px) 95vw, 400px"}
        style={{ objectFit: "cover", objectPosition: zoom === 1 ? focus : "center" }} />
    </span>
  </span>;
}

export function RestaurantLoading() {
  return <div className="restaurant-grid" role="status" aria-label="Finding open restaurants">
    {[1, 2, 3].map(id => <div key={id} className="restaurant-placeholder" aria-hidden="true"><i /><i /><i /></div>)}
  </div>;
}
