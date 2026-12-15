import type { Metadata, Viewport } from "next";
import { Bricolage_Grotesque, Figtree } from "next/font/google";
import "./globals.css";

const display = Bricolage_Grotesque({ variable: "--font-display", subsets: ["latin"], axes: ["wdth", "opsz"] });
const text = Figtree({ variable: "--font-text", subsets: ["latin"] });

const site = process.env.NEXT_PUBLIC_SITE_URL;
const title = "WeatherGPT: live weather on a 3D globe";
const description = "Search any place for live weather, hourly and 7-day forecasts on a 3D globe.";

export const metadata: Metadata = {
  metadataBase: site ? new URL(site) : undefined,
  title,
  description,
  applicationName: "WeatherGPT",
  openGraph: { type: "website", siteName: "WeatherGPT", title, description, ...(site ? { url: site } : {}) },
  twitter: { card: "summary", title, description },
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#070b1d" };

// open connections early: the forecast hosts for everyone, the globe hosts only where the globe is shown
const PRECONNECT = ["https://api.open-meteo.com", "https://air-quality-api.open-meteo.com"];
const PRECONNECT_MAP = ["https://tiles.maps.eox.at", "https://gibs.earthdata.nasa.gov"];

/**
 * Development only. Some antivirus extensions (Bitdefender and others) stamp attributes such as
 * bis_skin_checked on every element before React starts, and React then reports a hydration mismatch.
 * This removes them first. Production builds don't show that warning, so they don't get the script.
 */
const STRIP_EXTENSION_ATTRS = `(()=>{const A=["bis_skin_checked","bis_register","bis_size","bis_id"];
const clean=(n)=>A.forEach((a)=>n.removeAttribute&&n.removeAttribute(a));
const all=()=>document.querySelectorAll(A.map((a)=>"["+a+"]").join()).forEach(clean);
const o=new MutationObserver((l)=>l.forEach((m)=>clean(m.target)));
o.observe(document.documentElement,{attributes:true,subtree:true,attributeFilter:A});
all();document.addEventListener("DOMContentLoaded",all);setTimeout(()=>o.disconnect(),15000)})()`;

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        {process.env.NODE_ENV === "development" && <script dangerouslySetInnerHTML={{ __html: STRIP_EXTENSION_ATTRS }} />}
        {PRECONNECT.map((h) => (
          <link key={h} rel="preconnect" href={h} crossOrigin="anonymous" />
        ))}
        {PRECONNECT_MAP.map((h) => (
          <link key={h} rel="preconnect" href={h} crossOrigin="anonymous" media="(min-width: 768px)" />
        ))}
      </head>
      <body className={`${display.variable} ${text.variable}`} suppressHydrationWarning>
        {children}
      </body>
    </html>
  );
}
