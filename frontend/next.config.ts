import type { NextConfig } from "next";

// SUTRA_STATIC_EXPORT=1 builds a static site into out/ for the single-origin Cloud Run
// image (the backend serves it). Local dev and `next start` are unchanged without it.
const staticExport = process.env.SUTRA_STATIC_EXPORT === "1";

const nextConfig: NextConfig = staticExport
  ? { output: "export", trailingSlash: true, images: { unoptimized: true } }
  : {};

export default nextConfig;
