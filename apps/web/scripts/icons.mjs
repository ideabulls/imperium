// Draws the phone app icons from the Imperium mark (components/icons.tsx).
// Dev-only; run it again only if the mark changes: node scripts/icons.mjs
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");
const root = fileURLToPath(new URL("..", import.meta.url));
const GRADIENT = "linear-gradient(135deg, #3458e8 0%, #7956f3 100%)";

// size, share of the square the mark fills, corner radius, background
const ICONS = [
  ["public/icons/icon-192.png", 192, 0.6, 0.22, GRADIENT],
  ["public/icons/icon-512.png", 512, 0.6, 0.22, GRADIENT],
  // Android cuts its own shape out of this one, so it is full-bleed with a smaller mark.
  ["public/icons/maskable-512.png", 512, 0.48, 0, GRADIENT],
  // Android's status bar uses only the outline.
  ["public/icons/badge-96.png", 96, 0.92, 0, "transparent"],
  ["src/app/apple-icon.png", 180, 0.58, 0, GRADIENT],
  ["src/app/icon.png", 64, 0.66, 0.22, GRADIENT],
];

const browser = await chromium.launch();
for (const [file, size, mark, radius, background] of ICONS) {
  const page = await browser.newPage({ viewport: { width: size, height: size } });
  await page.setContent(`<style>*{margin:0}div{width:${size}px;height:${size}px;display:flex;align-items:center;justify-content:center;border-radius:${size * radius}px;background:${background}}</style>
    <div><svg width="${size * mark}" height="${size * mark}" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 8l3.5 3L12 5l3.5 6L19 8l-1.5 7h-11L5 8ZM8 19h8"/></svg></div>`);
  await page.screenshot({ path: root + file, omitBackground: true });
  await page.close();
}
await browser.close();
