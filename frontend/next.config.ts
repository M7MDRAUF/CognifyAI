import path from "node:path";
import { fileURLToPath } from "node:url";

import type { NextConfig } from "next";

// FE-032: the response headers every route carries. The policy is Next's no-nonce CSP (bundled
// docs, "Content Security Policy", "Without Nonces"): the inline bootstrap scripts need
// `'unsafe-inline'`, and `next dev` also needs `'unsafe-eval'` for React's development build.
// `connect-src` names the backend origin, taken from the same build-time
// `NEXT_PUBLIC_API_BASE_URL` the client calls for fetches, uploads and the event stream.
// `img-src` keeps rendered Markdown from loading remote images whatever the renderer does
// (FE-020). `upgrade-insecure-requests` is left out: the stack runs on plain-HTTP loopback, and
// the directive would rewrite the backend calls to HTTPS.
const API_ORIGIN = new URL(process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1")
  .origin;
const isDev = process.env.NODE_ENV === "development";

const CONTENT_SECURITY_POLICY = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "font-src 'self'",
  `connect-src 'self' ${API_ORIGIN}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const nextConfig: NextConfig = {
  // Without this, Next.js infers the workspace root by walking up for a lockfile and picks the
  // first one it finds -- which on a machine with a stray `package-lock.json` in the home
  // directory is that directory, not this app. Turbopack then resolves against a `node_modules`
  // tree that has nothing to do with this project. Pinning the root to the directory this config
  // lives in makes resolution independent of whatever sits above the checkout, which also keeps
  // the build reproducible across machines.
  //
  // `fileURLToPath` rather than `new URL(...).pathname`: on Windows the latter yields
  // `/C:/Users/...`, a leading slash that makes the path invalid.
  turbopack: { root: path.dirname(fileURLToPath(import.meta.url)) },
  poweredByHeader: false,
  headers: () => [
    {
      source: "/:path*",
      headers: [
        { key: "Content-Security-Policy", value: CONTENT_SECURITY_POLICY },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "no-referrer" },
      ],
    },
  ],
};

export default nextConfig;
