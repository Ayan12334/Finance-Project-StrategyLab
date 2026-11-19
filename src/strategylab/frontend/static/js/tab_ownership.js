export const TOKEN_KEY = "strategylab.tab_token";
export const WORKSPACE_KEY = "strategylab.workspace";

let active_owner = null;

function storage() {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export function read_stored_token() {
  return storage()?.getItem(TOKEN_KEY) || null;
}

export function clear_tab_state() {
  const tab_storage = storage();
  if (!tab_storage) return;
  for (const key of Object.keys(tab_storage)) {
    if (key.startsWith("strategylab.")) tab_storage.removeItem(key);
  }
}

async function lock_name_for(token) {
  if (!crypto.subtle || !navigator.locks) throw new Error("This browser does not support secure tab ownership.");
  const bytes = new TextEncoder().encode(token);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  const encoded = Array.from(new Uint8Array(digest), (value) => value.toString(16).padStart(2, "0")).join("");
  return `strategylab-tab-${encoded}`;
}

function start_lock(lock_name, options) {
  let resolve_acquired;
  let resolve_release;
  let reject_acquired;
  const acquired = new Promise((resolve, reject) => {
    resolve_acquired = resolve;
    reject_acquired = reject;
  });
  const hold_until_released = new Promise((resolve) => {
    resolve_release = resolve;
  });

  const lifetime = navigator.locks.request(lock_name, options, async (lock) => {
    resolve_acquired(Boolean(lock));
    if (lock) await hold_until_released;
  });
  lifetime.catch((error) => reject_acquired(error));
  return { acquired, lifetime, release: resolve_release };
}

function wait_for_peer(channel, challenge, timeout_ms) {
  return new Promise((resolve) => {
    const timer = window.setTimeout(() => resolve(false), timeout_ms);
    const on_message = (event) => {
      if (event.data?.type === "owner-response" && event.data.challenge === challenge) {
        window.clearTimeout(timer);
        channel.removeEventListener("message", on_message);
        resolve(true);
      }
    };
    channel.addEventListener("message", on_message);
    channel.postMessage({ type: "owner-probe", challenge });
  });
}

export async function acquire_tab(token, timeout_ms = 2000) {
  if (active_owner) return { status: "owned", owner: active_owner };
  if (!window.isSecureContext || !navigator.locks || !window.BroadcastChannel) {
    return { status: "unsupported", message: "This browser cannot safely coordinate authenticated tabs." };
  }

  let lock_name;
  try {
    lock_name = await lock_name_for(token);
  } catch {
    return { status: "unsupported", message: "Secure tab ownership is unavailable in this browser." };
  }

  const channel = new BroadcastChannel(lock_name);
  channel.addEventListener("message", (event) => {
    if (active_owner && event.data?.type === "owner-probe" && typeof event.data.challenge === "string") {
      channel.postMessage({ type: "owner-response", challenge: event.data.challenge });
    }
  });

  let immediate;
  try {
    immediate = start_lock(lock_name, { ifAvailable: true });
    const got_immediate = await immediate.acquired;
    if (got_immediate) {
      const owner = { token, channel, release: immediate.release, lifetime: immediate.lifetime };
      active_owner = owner;
      return { status: "owned", owner };
    }
  } catch {
    channel.close();
    return { status: "unsupported", message: "The browser reported an error while checking tab ownership." };
  }

  const began_at = performance.now();
  const challenge = crypto.randomUUID();
  try {
    await wait_for_peer(channel, challenge, Math.min(100, timeout_ms));
    const remaining_ms = Math.max(0, timeout_ms - (performance.now() - began_at));
    if (remaining_ms <= 0) {
      channel.close();
      return { status: "ambiguous" };
    }

    const controller = new AbortController();
    const abort_timer = window.setTimeout(() => controller.abort(), remaining_ms);
    const queued = start_lock(lock_name, { signal: controller.signal });
    try {
      const got_queued = await queued.acquired;
      window.clearTimeout(abort_timer);
      if (!got_queued) {
        channel.close();
        return { status: "ambiguous" };
      }
      const owner = { token, channel, release: queued.release, lifetime: queued.lifetime };
      active_owner = owner;
      return { status: "owned", owner };
    } catch (error) {
      window.clearTimeout(abort_timer);
      channel.close();
      if (error?.name === "AbortError") return { status: "ambiguous" };
      return { status: "unsupported", message: "The browser reported an error while waiting for tab ownership." };
    }
  } catch {
    channel.close();
    return { status: "unsupported", message: "The browser could not check tab ownership." };
  }
}

export function is_tab_owner() {
  return Boolean(active_owner);
}

export function release_tab() {
  if (!active_owner) return;
  const owner = active_owner;
  active_owner = null;
  owner.release();
  owner.channel.close();
}

export function stored_workspace() {
  const value = storage()?.getItem(WORKSPACE_KEY);
  if (!value) return {};
  try {
    return JSON.parse(value);
  } catch {
    return {};
  }
}

export function save_workspace(value) {
  storage()?.setItem(WORKSPACE_KEY, JSON.stringify(value));
}
