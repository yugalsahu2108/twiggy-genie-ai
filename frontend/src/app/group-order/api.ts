import { useSyncExternalStore } from "react";

function subscribe(callback: () => void) {
  window.addEventListener("hashchange", callback);
  return () => window.removeEventListener("hashchange", callback);
}

export function useInviteHash() {
  return useSyncExternalStore(subscribe, () =>
    /^#group=[A-Za-z0-9_-]{43}$/.test(window.location.hash) ? window.location.hash : "", () => "");
}

export async function groupRequest<T>(action: string, body: object, signal?: AbortSignal): Promise<T> {
  const token = sessionStorage.getItem("twiggy_access_token");
  const login = () => window.location.replace("/login" + window.location.hash);
  if (!token) {
    login();
    throw new Error("Log in to join the group.");
  }
  const response = await fetch((process.env.NEXT_PUBLIC_API_URL ?? "") + "/api/group-orders/" + action, {
    method: "POST", signal, cache: "no-store",
    headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (response.status === 401) login();
  const data = await response.json().catch(() => null);
  if (response.status === 410) throw new ClosedInvite(data?.detail);
  if (!response.ok || !data) throw new Error(typeof data?.detail === "string" ? data.detail : "Group unavailable. Try again.");
  return data;
}

export class ClosedInvite extends Error {}
