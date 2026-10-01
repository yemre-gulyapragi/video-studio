import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // FastAPI bu klasörü (out/) aynı adresten sunar; Electron yalnızca onu açar.
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
  turbopack: { root: __dirname },
};

export default nextConfig;
