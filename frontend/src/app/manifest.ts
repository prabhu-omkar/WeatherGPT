import type { MetadataRoute } from "next";

export const dynamic = "force-static";

const base = process.env.NEXT_PUBLIC_BASE_PATH ?? "";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "WeatherGPT",
    short_name: "WeatherGPT",
    description: "Live weather, hourly and 7-day forecasts on a 3D globe.",
    start_url: `${base}/`,
    scope: `${base}/`,
    display: "standalone",
    background_color: "#070b1d",
    theme_color: "#070b1d",
    icons: [{ src: `${base}/icon.svg`, sizes: "any", type: "image/svg+xml" }],
  };
}
