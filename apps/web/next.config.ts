import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  // The app shows no optimized images, so the build can leave out the image library (LGPL).
  images: { unoptimized: true },
  outputFileTracingExcludes: { "*": ["node_modules/sharp/**", "node_modules/@img/**"] },
  poweredByHeader: false,
  devIndicators: false,
  // `next dev` would otherwise write an AGENTS.md into the repository.
  agentRules: false,
  experimental: { agentUpgrade: false },
  async rewrites() {
    return {
      beforeFiles: [{ source: "/api/:path*", destination: "/api/forward/:path*" }],
    };
  },
};

export default config;
