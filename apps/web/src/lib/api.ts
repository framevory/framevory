export const API_PREFIX = "/api/v1";

/** Error raised when the API answers with a non-success status. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** Fetch a JSON resource from the Framevory API. */
export async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${API_PREFIX}${path}`, {
    headers: { Accept: "application/json" },
    credentials: "same-origin",
    signal,
  });
  if (!response.ok) {
    throw new ApiError(
      response.status,
      `GET ${path} failed with status ${String(response.status)}`,
    );
  }
  return (await response.json()) as T;
}
