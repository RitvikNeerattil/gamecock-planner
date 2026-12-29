import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  devIndicators: false,
  async rewrites() {
    return {
      beforeFiles: [{ source: "/api/:path*", destination: "/api/forward/:path*" }],
    };
  },
};

export default config;
