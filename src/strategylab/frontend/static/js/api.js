export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.status = status;
  }
}

export async function send_json(path, payload, token = null, keepalive = false, signal = undefined) {
  return request_json("POST", path, payload, token, keepalive, signal);
}

export async function patch_json(path, payload, token) {
  return request_json("PATCH", path, payload, token);
}

export async function delete_json(path, token) {
  return request_json("DELETE", path, null, token);
}

async function request_json(method, path, payload, token = null, keepalive = false, signal = undefined) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: payload === null ? undefined : JSON.stringify(payload),
      cache: "no-store",
      keepalive,
      signal,
    });
  } catch {
    throw new ApiError("StrategyLab could not reach the server. Check the connection and try again.");
  }
  return read_response(response);
}

export async function get_json(path, token, signal = undefined) {
  let response;
  try {
    response = await fetch(path, {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
      signal,
    });
  } catch {
    throw new ApiError("StrategyLab could not reach the server. Check the connection and try again.");
  }
  return read_response(response);
}

async function read_response(response) {
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new ApiError("The server returned an unreadable response.", response.status);
  }
  // 202 means the original request is still running; callers must keep its request ID
  // and must not interpret the error envelope as a calculated result.
  if (!response.ok || response.status === 202) throw new ApiError(payload.error || "The request could not be completed.", response.status);
  return payload;
}
