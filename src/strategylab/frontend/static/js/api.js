export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.status = status;
  }
}

export async function send_json(path, payload, token = null, keepalive = false, signal = undefined) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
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
  if (!response.ok) throw new ApiError(payload.error || "The request could not be completed.", response.status);
  return payload;
}
