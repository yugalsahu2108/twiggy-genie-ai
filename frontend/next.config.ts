import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  allowedDevOrigins: ["192.168.1.103"],
  async rewrites() {
    return ["/api/auth/:path*", "/api/profile", "/api/restaurants/search", "/api/cart", "/api/cart/items", "/api/cart/items/:path*", "/api/orders", "/api/orders/:path*", "/api/genie/:path*", "/api/group-orders/:path*"].map(source => ({
      source,
      destination: `http://127.0.0.1:8000${source}`,
    }));
  },
};

export default nextConfig;
