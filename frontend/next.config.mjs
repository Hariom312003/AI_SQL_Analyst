/** The browser only talks to this origin; /api is forwarded to the backend. */
const api = process.env.API_URL || "http://localhost:8000";

export default {
  output: "standalone",
  compress: false, // compression would buffer the server-sent answer stream
  poweredByHeader: false,
  experimental: { proxyTimeout: 180_000 },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${api}/api/:path*` }];
  },
  async headers() {
    return [{
      source: "/:path*",
      headers: [
        { key: "X-Frame-Options", value: "DENY" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "same-origin" },
      ],
    }];
  },
};
