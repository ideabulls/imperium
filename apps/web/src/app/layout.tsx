import type { Metadata, Viewport } from "next";
import { Inter, Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";
import { EnvBanner } from "@/components/env-banner";
import { THEME_SCRIPT } from "@/components/theme";
import { INSTALL_SCRIPT } from "@/lib/phone";

// Fonts are downloaded at build time and served by this app: no runtime requests to Google.
const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });
const jakarta = Plus_Jakarta_Sans({ subsets: ["latin"], variable: "--font-jakarta", display: "swap", weight: ["500", "600", "700", "800"] });

export const metadata: Metadata = {
  title: "Imperium",
  description: "Afroshine's management rhythm, every working day.",
  applicationName: "Imperium",
  // On an iPhone: the name under the icon, and no browser bars.
  appleWebApp: { capable: true, title: "Imperium", statusBarStyle: "default" },
  formatDetection: { telephone: false },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  // Lets the phone tab bar keep clear of the home indicator.
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#101b35" },
    { media: "(prefers-color-scheme: dark)", color: "#0b1224" },
  ],
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en-NG" className={`${inter.variable} ${jakarta.variable}`} suppressHydrationWarning>
      <head>
        {/* Sets light or dark before the first paint, so the page never flashes. */}
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
        <script dangerouslySetInnerHTML={{ __html: INSTALL_SCRIPT }} />
      </head>
      <body className="min-h-dvh antialiased">
        <EnvBanner />
        {children}
      </body>
    </html>
  );
}
