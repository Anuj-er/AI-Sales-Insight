import { NextResponse } from "next/server";

export const runtime = "nodejs";

/**
 * Server-only wake proxy.
 *
 * The browser calls POST /api/wake. This route then calls the Lambda
 * Function URL with the shared secret. WAKE_URL and WAKE_SECRET are
 * server environment variables only — they are never sent to the browser,
 * never put in NEXT_PUBLIC_* variables, and never committed to git.
 *
 * If WAKE_URL is not configured, wake-on-demand is off and the frontend
 * falls back to retrying /health on its own (the old behaviour).
 */
export async function POST() {
  const wakeUrl = process.env.WAKE_URL?.trim();
  const wakeSecret = process.env.WAKE_SECRET?.trim();

  if (!wakeUrl || !wakeSecret) {
    return NextResponse.json(
      {
        status: "not_configured",
        detail:
          "Wake-on-demand is not configured on this deployment (WAKE_URL / WAKE_SECRET missing).",
      },
      { status: 503 }
    );
  }

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 10000);

  try {
    const response = await fetch(wakeUrl, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "x-wake-secret": wakeSecret,
      },
      body: JSON.stringify({}),
      signal: controller.signal,
      redirect: "error",
      cache: "no-store",
    });

    if (response.ok) {
      const { status } = await response.json();
      if (["starting", "pending", "running", "stopping"].includes(status)) {
        return NextResponse.json({ status });
      }
    }
    return NextResponse.json({ status: "error", detail: "Wake service could not start the backend." }, { status: 502 });
  } catch {
    return NextResponse.json({ status: "error", detail: "Wake service is unavailable." }, { status: 502 });
  } finally {
    clearTimeout(timeoutId);
  }
}
