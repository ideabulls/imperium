import type { Metadata, Viewport } from "next";
import "./globals.css";
import { EnvBanner } from "@/components/env-banner";

export const metadata: Metadata = {
  title: "Imperium",
  description: "Afroshine's management rhythm, every working day.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#1d4ed8",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en-NG">
      <body className="min-h-dvh antialiased">
        <EnvBanner />
        {children}
      </body>
    </html>
  );
}
