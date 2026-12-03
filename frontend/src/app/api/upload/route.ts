import { isIP } from "node:net";
import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024; // 10 MB

export async function POST(request: NextRequest) {
  const apiKey = process.env.API_KEY?.trim();
  if (!apiKey) {
    return NextResponse.json(
      { detail: "Server misconfiguration: API_KEY environment variable is not set." },
      { status: 500 }
    );
  }

  const contentLengthHeader = request.headers.get("content-length");
  if (contentLengthHeader) {
    const contentLength = Number(contentLengthHeader);
    if (!Number.isNaN(contentLength) && contentLength > MAX_FILE_SIZE_BYTES + 65536) {
      return NextResponse.json(
        { detail: "File exceeds the maximum allowed size of 10 MB." },
        { status: 413 }
      );
    }
  }

  let incomingFormData: FormData;
  let oversized = false;
  try {
    let bytesRead = 0;
    const stream = request.body?.pipeThrough(new TransformStream({
      transform(chunk, controller) {
        bytesRead += chunk.byteLength;
        if (bytesRead > MAX_FILE_SIZE_BYTES + 65536) {
          oversized = true;
          throw new Error("Upload exceeds multipart limit");
        }
        controller.enqueue(chunk);
      },
    }));
    incomingFormData = await new Response(stream, { headers: request.headers }).formData();
  } catch {
    if (oversized) return NextResponse.json({ detail: "File exceeds the 10 MiB upload limit." }, { status: 413 });
    return NextResponse.json(
      { detail: "Invalid multipart form data payload." },
      { status: 400 }
    );
  }

  const file = incomingFormData.get("file");
  const email = incomingFormData.get("email");

  if (!(file instanceof File)) {
    return NextResponse.json({ detail: "Please attach a .csv or .xlsx file." }, { status: 400 });
  }

  if (file.size === 0) {
    return NextResponse.json({ detail: "The uploaded file is empty." }, { status: 400 });
  }

  if (file.size > MAX_FILE_SIZE_BYTES) {
    return NextResponse.json(
      { detail: "File exceeds the maximum allowed size of 10 MB." },
      { status: 413 }
    );
  }

  if (typeof email !== "string" || !email.trim()) {
    return NextResponse.json({ detail: "Recipient email is required." }, { status: 422 });
  }

  const backendBaseUrl = (
    process.env.BACKEND_URL ||
    process.env.NEXT_PUBLIC_API_URL ||
    "http://localhost:8000"
  ).replace(/\/+$/, "");

  const forwardFormData = new FormData();
  forwardFormData.append("file", file, file.name);
  forwardFormData.append("email", email.trim());

  const headers: Record<string, string> = { "X-API-Key": apiKey };
  const visitor = request.headers.get("x-vercel-forwarded-for")?.trim();
  if (process.env.VERCEL === "1" && visitor && isIP(visitor)) {
    headers["X-Sales-Client-IP"] = visitor;
  }

  try {
    const backendResponse = await fetch(`${backendBaseUrl}/api/upload`, {
      method: "POST",
      headers,
      redirect: "error",
      body: forwardFormData,
    });

    const contentType = backendResponse.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      const payload = await backendResponse.json();
      return NextResponse.json(payload, { status: backendResponse.status });
    }

    return NextResponse.json(
      { detail: `The backend returned HTTP ${backendResponse.status}.` },
      { status: backendResponse.ok ? 502 : backendResponse.status }
    );
  } catch {
    return NextResponse.json({ detail: "The backend could not confirm the upload." }, { status: 502 });
  }
}
