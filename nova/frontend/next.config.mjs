import { withSentryConfig } from "@sentry/nextjs/config";

/** @type {import('next').NextConfig} */
// /api/backend/* is handled dynamically at runtime by app/api/backend/[...path]/route.ts
// so BACKEND_INTERNAL_URL and Set-Cookie Path=/ rewriting are not frozen at build time.
const nextConfig = {
  reactStrictMode: true,
  output: "standalone",
};

export default withSentryConfig(nextConfig, {
  silent: true,
  org: process.env.SENTRY_ORG,
  project: process.env.SENTRY_PROJECT,
});

