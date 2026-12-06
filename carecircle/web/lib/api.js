// Thin wrapper around fetch for the /api backend. Auth is an HttpOnly cookie,
// so there is no token to manage here.

export class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === "string" ? detail : "Something went wrong.");
    this.status = status;
    this.detail = detail;
  }
}

async function request(method, path, body) {
  const res = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: body !== undefined ? { "Content-Type": "application/json" } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    let detail = data && data.detail;
    if (Array.isArray(detail)) {
      // FastAPI validation errors → first readable message
      detail = detail.map((d) => d.msg.replace(/^Value error, /, "")).join(" ");
    }
    throw new ApiError(res.status, detail || res.statusText);
  }
  return data;
}

export const api = {
  get: (p) => request("GET", p),
  post: (p, b = {}) => request("POST", p, b),
  put: (p, b) => request("PUT", p, b),
  del: (p) => request("DELETE", p),
};
