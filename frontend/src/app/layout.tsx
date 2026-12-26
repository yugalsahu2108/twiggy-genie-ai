import type { Metadata } from "next";
import "./globals.css";
import "./motion.css";
import { CartProvider } from "./cart-controls";

export const metadata: Metadata = {
  title: "Twiggy Genie",
  description: "Food ordering with an AI assistant",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body><CartProvider>{children}</CartProvider></body>
    </html>
  );
}
