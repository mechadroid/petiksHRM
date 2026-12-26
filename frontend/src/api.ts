export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly code?: string) {
    super(message);
  }
}

const csrfToken = () => document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)?.[1] ?? "";

/** Turns Django REST Framework error shapes into one readable line. */
function message(body: unknown, status: number): string {
  if (status === 429) return "Too many tries. Wait a minute, then try again.";
  if (body && typeof body === "object") {
    const record = body as Record<string, unknown>;
    if (typeof record.detail === "string") return record.detail;
    const lines = Object.entries(record).map(([field, value]) =>
      `${field.replace(/_/g, " ")}: ${Array.isArray(value) ? value.join(" ") : JSON.stringify(value)}`);
    if (lines.length) return lines.join(" ");
  }
  return status >= 500 ? "The server had a problem. Check the web container's log." : `Request failed (${status}).`;
}

export async function api<T = void>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, body === undefined ? undefined : {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Cannot reach the server.", 0);
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(message(data, response.status), response.status, data?.code);
  if (data === null) throw new ApiError("Cannot reach the server.", response.status);
  return data as T;
}
