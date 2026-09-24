/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Standalone output builds a self-contained .next/standalone folder
  // with only the files Next.js needs at runtime. Required for the
  // Dockerfile.frontend build (smaller image, faster cold start).
  // See: https://nextjs.org/docs/app/api-reference/next-config-js/output
  output: "standalone",
  async rewrites() {
    // Use NEXT_INTERNAL_API_URL for the rewrite proxy destination.
    // This is the URL the FRONTEND SERVER uses to reach the backend,
    // which from inside the frontend container is http://backend:8000
    // (Docker compose DNS) — NOT localhost:8000 (which is the
    // frontend container itself).
    return [
      {
        source: "/api/:path*",
        destination: `${process.env.NEXT_INTERNAL_API_URL || "http://backend:8000"}/api/:path*`,
      },
    ];
  },
};

module.exports = nextConfig;
