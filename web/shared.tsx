import { useState as state, useEffect as effect, FormEvent } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
export type User = {
  id: string;
  name: string;
  email: string;
  admin: boolean;
  active: boolean;
};
export type Product = {
  id: string;
  title: string;
  category: string;
  price_cents: number;
  active?: boolean;
  saved?: boolean;
  reason?: string;
};
export const money = (v: number) => "$" + v.toFixed(2);
export const date = (s: string) => new Date(s).toLocaleString();
export function fields(e: FormEvent<HTMLFormElement>) {
  e.preventDefault();
  return Object.fromEntries(new FormData(e.currentTarget));
}
export function go(route: string) {
  location.hash = route;
  window.scrollTo(0, 0);
}
let refreshing: Promise<Response> | null = null;
export async function api<T=unknown>(
  path: string,
  data?: unknown,
  method = data ? "POST" : "GET",
  retry = true,
): Promise<T> {
  const opts = {
    method,
    headers: { "Content-Type": "application/json", "X-Meridian": "1" },
    body: data ? JSON.stringify(data) : undefined,
  };
  const res = await fetch("/api/v1/" + path, opts);
  if (res.status === 401 && retry && !path.startsWith("auth/")) {
    refreshing ??= fetch("/api/v1/auth/refresh", {
      method: "POST",
      headers: { "X-Meridian": "1" },
    }).finally(() => {
      refreshing = null;
    });
    if ((await refreshing).ok) return api<T>(path, data, method, false);
    if (path !== "me") window.dispatchEvent(new Event("expired"));
  }
  const v = await res.json().catch(() => ({ detail: "Service unavailable" }));
  if (!res.ok) throw Error(v.detail || "Request failed");
  return v;
}
export function useLoad<T>(path: string, post = false) {
  const [data, set] = state<T | null>(null),
    [err, error] = state(""),
    [seq, bump] = state(0),
    [busy, loading] = state(false);
  effect(() => {
    let active = true;
    error("");
    loading(true);
    api<T>(path, post ? {} : undefined)
      .then((x) => {
        if (active) set(x);
      })
      .catch((e) => {
        if (active) error(e.message);
      })
      .finally(() => {
        if (active) loading(false);
      });
    return () => {
      active = false;
    };
  }, [path, seq]);
  return { data, err, busy, reload: () => bump((n) => n + 1) };
}
export function Input({
  label,
  name,
  type = "text",
  value,
  min,
  max,
}: {
  label: string;
  name: string;
  type?: string;
  value?: string | number;
  min?: number;
  max?: number;
}) {
  return (
    <label>
      {label}
      <input
        name={name}
        type={type}
        required
        defaultValue={value}
        min={min}
        max={max}
        minLength={type === "password" ? 12 : 1}
        maxLength={type === "password" ? 128 : 254}
        autoComplete={
          type === "password"
            ? name === "current"
              ? "current-password"
              : "new-password"
            : name
        }
      />
    </label>
  );
}
export function Pager({
  page,
  set,
  count,
  size,
}: {
  page: number;
  set: (n: number) => void;
  count: number;
  size: number;
}) {
  return (
    <div className="flex gap-4 justify-center items-center mt-6">
      <button
        className="secondary"
        aria-label="Previous"
        disabled={!page}
        onClick={() => set(page - 1)}
      >
        <ChevronLeft />
      </button>
      Page {page + 1}
      <button
        aria-label="Next"
        className="secondary"
        disabled={count < size}
        onClick={() => set(page + 1)}
      >
        <ChevronRight />
      </button>
    </div>
  );
}
