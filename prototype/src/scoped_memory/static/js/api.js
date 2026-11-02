// Calls to the server.

const JSON_HEADERS = { "Content-Type": "application/json" };

/** fetch with JSON headers. Returns the Response. */
export const request = (path, options = {}) => fetch(path, { headers: JSON_HEADERS, ...options });

async function send(method, path, body) {
  const response = await request(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
  if (!response.ok) throw new ApiError(response.status, await errorText(response));
  return response.json();
}

export const getJSON = path => send("GET", path);
export const post = (path, body = {}) => send("POST", path, body);
export const put = (path, body) => send("PUT", path, body);
export const patch = (path, body) => send("PATCH", path, body);
export const del = path => send("DELETE", path);

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

/** A readable message from an error response: our own "detail" text, or the first validation error. */
export async function errorText(response) {
  try {
    const { detail } = await response.json();
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail[0]) return detail[0].msg.replace(/^Value error, /, "");
  } catch { /* not JSON */ }
  return `Request failed (${response.status})`;
}

/** Record a study event. Never blocks or breaks the interface. */
export const logEvent = event => request("/api/log", { method: "POST", body: JSON.stringify(event) }).catch(() => {});
