import type { Row, Action, Section, Identity } from "./catalog";
export type List = { items: Row[]; total: number; pending?: boolean };
type Returns = {
  reviewFile: Row;
  me: Identity;
  login: Identity;
  logout: { revoked: boolean };
} & Record<Section, List> &
  Record<Action, { saved: boolean; user_id?: string; membership_id?: string }>;
export class ApiError extends Error {
  constructor(
    public status: number,
    msg: string,
  ) {
    super(msg);
  }
}
export async function api<K extends keyof Returns>(
  key: K,
  body: Row = {},
): Promise<Returns[K]> {
  const res = await fetch("/api/backend/" + key, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Portal": "1" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  const data = await res.json().catch(() => null);
  if (!res.ok || !data) {
    if (res.status === 401 && key !== "login" && key !== "me")
      window.dispatchEvent(new Event("session-ended"));
    throw new ApiError(res.status, data?.detail || "Server unavailable.");
  }
  return data;
}
