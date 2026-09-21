import path from "node:path";
import { fileURLToPath } from "node:url";

import type { NextConfig } from "next";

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
};

export default nextConfig;
