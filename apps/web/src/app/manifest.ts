import type { MetadataRoute } from "next";

// Makes Imperium installable. The app opens on /open, which leads to the
// person's own first screen, or to sign-in.
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "Imperium",
    short_name: "Imperium",
    description: "Afroshine's management rhythm, every working day.",
    lang: "en-NG",
    start_url: "/open",
    scope: "/",
    display: "standalone",
    background_color: "#101b35",
    theme_color: "#101b35",
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icons/maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
