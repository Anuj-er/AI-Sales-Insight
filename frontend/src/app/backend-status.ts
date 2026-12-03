export type BackendStatus = "checking" | "ready" | "waking" | "waiting";

// One poller per page visit or explicit retry. Successful wakes need only health checks.
export function createBackendPoll(baseUrl: string, signal: AbortSignal) {
  const started = Date.now();
  let nextWake = started;
  let wakeConfirmed = false;

  return async function poll(): Promise<{ status: BackendStatus; delay: number }> {
    try {
      const health = await fetch(`${baseUrl}/health`, {
        cache: "no-store", signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]),
      });
      if (health.ok && (await health.json()).status === "healthy") return { status: "ready", delay: 0 };
    } catch {
      // A stopped instance and a network error both need a bounded readiness check.
    }
    signal.throwIfAborted();

    if (Date.now() >= nextWake && Date.now() - started < 120000) {
      nextWake = Date.now() + 30000;
      try {
        const wake = await fetch("/api/wake", {
          method: "POST", cache: "no-store", signal: AbortSignal.any([signal, AbortSignal.timeout(12000)]),
        });
        const { status } = await wake.json();
        wakeConfirmed = wake.ok && ["starting", "pending", "running"].includes(status);
        if (wakeConfirmed || status === "not_configured") nextWake = Infinity;
      } catch {
        // Retry a failed wake after the cooldown while the boot window is open.
      }
    }
    signal.throwIfAborted();
    return wakeConfirmed && Date.now() - started < 120000
      ? { status: "waking", delay: 5000 }
      : { status: "waiting", delay: 30000 };
  };
}

export async function readUploadResponse(response: Response) {
  const payload = await response.json().catch(() => null);
  if (payload && typeof payload === "object") {
    if (!response.ok || (typeof payload.email_sent === "boolean" && payload.analytics)) return payload;
    throw new Error("The service returned an incomplete report. Check your inbox before resubmitting.");
  }
  if (response.status === 413) throw new Error("This file exceeds the upload limit for this deployment.");
  if (response.status === 429) throw new Error("The upload rate limit was reached. Please try again later.");
  throw new Error(`The service could not confirm the upload (HTTP ${response.status}).`);
}
