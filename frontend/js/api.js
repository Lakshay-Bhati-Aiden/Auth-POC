// Every call to our API goes through this file.
let accessToken = null; // memory only: gone on reload, never in localStorage
let refreshing = null;  // the one refresh in progress, shared by all callers

export function setAccessToken(token) {
  accessToken = token;
}

export function refreshAccessToken() {
  if (!refreshing) {
    // Tabs of this site take turns, so two tabs never send the same cookie.
    refreshing = navigator.locks.request("auth-poc-refresh", () => fetch("/api/auth/refresh", { method: "POST" }))
      .then(async (res) => {
        accessToken = res.ok ? (await res.json()).access_token : null;
        return res.ok;
      })
      .catch(() => false) // server unreachable: treat as "not refreshed"
      .finally(() => { refreshing = null; });
  }
  return refreshing;
}

export async function api(path, options = {}) {
  const send = () => fetch(path, {
    ...options,
    headers: { ...options.headers, ...(accessToken && { Authorization: `Bearer ${accessToken}` }) },
  });
  let res = await send();
  if (res.status === 401 && (await refreshAccessToken())) {
    res = await send(); // retry ONCE with the new token
  }
  return res;
}

export async function logout() {
  accessToken = null; // forget it first, even if the request below fails
  await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
}
