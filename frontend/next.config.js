/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Standalone output builds a self-contained .next/standalone folder
  // with only the files Next.js needs at runtime. Required for the
  // Dockerfile.frontend build (smaller image, faster cold start).
  // See: https://nextjs.org/docs/app/api-reference/next-config-js/output
  output: "standalone",
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/api/:path*`,
      },
    ];
  },
};

module.exports = nextConfig;
