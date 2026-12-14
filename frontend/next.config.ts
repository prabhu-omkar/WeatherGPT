import type { NextConfig } from "next";

// GitHub Pages serves a project site from /<repo-name>/. The deploy workflow sets
// NEXT_PUBLIC_BASE_PATH to that (empty for a <user>.github.io repo or local dev).
const basePath = process.env.NEXT_PUBLIC_BASE_PATH ?? "";

const nextConfig: NextConfig = {
  output: "export", // plain static HTML/JS/CSS in ./out, no server needed
  basePath,
  assetPrefix: basePath || undefined,
  trailingSlash: true,
  images: { unoptimized: true },
  devIndicators: false,
};

export default nextConfig;
