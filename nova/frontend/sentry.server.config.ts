// Sentry server-side configuration for NOVA Frontend
import * as Sentry from "@sentry/nextjs";

const SENTRY_DSN = process.env.SENTRY_DSN || process.env.NEXT_PUBLIC_SENTRY_DSN;

const SENSITIVE_KEYS = new Set([
  "authorization",
  "cookie",
  "set-cookie",
  "password",
  "token",
  "refresh_token",
  "access_token",
  "csrf_token",
  "secret",
  "api_key",
  "transcript",
  "audio",
  "pcm",
  "wav",
]);

function scrubData(data: unknown): unknown {
  if (!data || typeof data !== "object") return data;
  if (Array.isArray(data)) return data.map(scrubData);

  const cleaned: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(data as Record<string, unknown>)) {
    if (SENSITIVE_KEYS.has(key.toLowerCase())) {
      cleaned[key] = "[SCRUBBED]";
    } else if (typeof value === "object" && value !== null) {
      cleaned[key] = scrubData(value);
    } else {
      cleaned[key] = value;
    }
  }
  return cleaned;
}

if (SENTRY_DSN) {
  Sentry.init({
    dsn: SENTRY_DSN,
    tracesSampleRate: 0.1,
    environment: process.env.ENVIRONMENT || process.env.NODE_ENV || "development",
    beforeSend(event) {
      if (event.request?.headers) {
        event.request.headers = scrubData(event.request.headers) as Record<string, string>;
      }
      if (event.request?.data) {
        event.request.data = scrubData(event.request.data);
      }
      if (event.extra) {
        event.extra = scrubData(event.extra) as Record<string, unknown>;
      }
      return event;
    },
  });
}
