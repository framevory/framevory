const TOKEN_KEY = "framevory-setup-token";

export class SetupError extends Error {}

export const MESSAGES = {
  invalid_token: ["This address is not valid", "Copy it again from the terminal."],
  token_expired: ["This address expired", "Run the installer again to get a new one."],
  setup_finished: ["The setup is finished", "Go back to the terminal."],
  invalid_request: ["The request was not valid", "Reload the page."],
  unavailable: ["The setup server does not answer", "Look at the terminal for the reason."],
};

const REASONS = {
  ai_auth_failed: "The provider refused the key.",
  ai_rate_limited: "The provider has a limit on requests. Wait a minute, then try again.",
  ai_timeout: "The provider did not answer in time.",
  ai_unavailable: "The provider does not answer. Check the address.",
  ai_invalid_output: "The provider gave an answer that Framevory cannot use.",
  storage_unavailable: "The bucket does not answer. Check the address, the name and the keys.",
};

let token = null;

/** Return why a connection failed, with the code for a search in the documentation. */
export function reason(code) {
  return REASONS[code] ?? `The connection failed (${code}).`;
}

/** Take the one-time token from the address and remove it there. */
export function readToken() {
  const match = /(?:^#|&)token=([A-Za-z0-9_-]+)/.exec(location.hash);
  if (match) {
    sessionStorage.setItem(TOKEN_KEY, match[1]);
    history.replaceState(null, "", location.pathname);
  }
  token = sessionStorage.getItem(TOKEN_KEY);
  return token !== null;
}

export function forgetToken() {
  sessionStorage.removeItem(TOKEN_KEY);
}

/** Call the setup server; a refused call throws a SetupError with its code. */
export async function call(path, body) {
  const headers = { Authorization: `Bearer ${token}` };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
      credentials: "omit",
    });
  } catch {
    throw new SetupError("unavailable");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new SetupError(data.error || "unavailable");
  return data;
}
