import { NextRequest, NextResponse } from "next/server";

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  return handleProxy(request, await context.params);
}

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  return handleProxy(request, await context.params);
}

export async function PUT(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  return handleProxy(request, await context.params);
}

export async function DELETE(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  return handleProxy(request, await context.params);
}

export async function PATCH(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  return handleProxy(request, await context.params);
}

async function handleProxy(
  request: NextRequest,
  params: { path: string[] }
) {
  const backendBase =
    process.env.BACKEND_INTERNAL_URL ||
    process.env.BACKEND_URL ||
    "http://localhost:8000";
  const subpath = (params.path || []).join("/");
  const targetUrl = new URL(`/${subpath}`, backendBase);
  targetUrl.search = request.nextUrl.search;

  const reqHeaders = new Headers(request.headers);
  reqHeaders.delete("host");

  const body =
    ["GET", "HEAD"].includes(request.method) ? undefined : await request.blob();

  try {
    const res = await fetch(targetUrl.toString(), {
      method: request.method,
      headers: reqHeaders,
      body,
      redirect: "manual",
    });

    const resHeaders = new Headers(res.headers);
    resHeaders.delete("content-encoding");
    resHeaders.delete("content-length");
    resHeaders.delete("set-cookie");

    // 204/205/304 responses must not carry a body stream in NextResponse
    const responseBody = [204, 205, 304].includes(res.status) ? null : res.body;
    const response = new NextResponse(responseBody, {
      status: res.status,
      statusText: res.statusText,
      headers: resHeaders,
    });

    // Forward Set-Cookie headers and normalize Path to / so the browser sends cookies back to first-party origin
    const rawSetCookies =
      typeof res.headers.getSetCookie === "function"
        ? res.headers.getSetCookie()
        : res.headers.get("set-cookie")
        ? [res.headers.get("set-cookie")!]
        : [];

    for (const cookie of rawSetCookies) {
      const adjustedCookie = cookie.replace(/Path=[^;]+/i, "Path=/");
      response.headers.append("set-cookie", adjustedCookie);
    }

    return response;
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : String(err);
    return NextResponse.json(
      { error: "Backend proxy connection error", detail: message },
      { status: 502 }
    );
  }
}
