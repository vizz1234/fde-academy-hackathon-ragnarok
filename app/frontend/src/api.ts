export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

// 429 (platform busy or starting), 502, 503 and 504 are temporary: the same read-only call can be repeated.
export function isTransient(e: unknown): boolean {
  return (
    e instanceof ApiError && [429, 502, 503, 504].includes(e.status)
  );
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    ...init,
    signal: init.signal ?? AbortSignal.timeout(55000),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const busy = [429, 502, 503, 504].includes(response.status);
    throw new ApiError(
      typeof body.detail === "string"
        ? body.detail
        : busy
          ? "The service is busy or restarting. Please try again in a moment."
          : "Request failed. Please check your input and try again.",
      response.status,
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}
