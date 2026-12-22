// API client. Backend URL is configurable; when unreachable the app falls
// back to clearly-labeled demo mode with synthetic data.
export const API_BASE =
  (globalThis as any).process?.env?.EXPO_PUBLIC_API_URL ?? "https://carebridge-ai-backend.onrender.com";

export type Citation = { id: string; title: string; source: string; verified_at?: string };
export type Resource = { id: string; name: string; category: string; location: string;
  eligibility: string; source: string; verified_at: string; needs_confirmation: boolean; phone?: string };
export type Task = { id: string; title: string; status: string; due_at?: string; source?: string };
export type Appointment = { id: string; title: string; scheduled_at: string; provider?: string;
  location?: string; concerns?: string; status: string };

let token: string | null = null;
export const setToken = (t: string | null) => { token = t; };

export async function api<T>(path: string, opts: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...opts,
    headers: { "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(opts.headers ?? {}) },
  });
  if (!res.ok) throw new Error(`${res.status}: ${(await res.text()).slice(0, 200)}`);
  return res.json() as Promise<T>;
}

export const DEMO_RESOURCES: Resource[] = [
  { id: "res-clinic", name: "Demo Community Health Center (synthetic)", category: "clinic",
    location: "Atlanta, GA (synthetic)", eligibility: "Sliding-fee scale", source: "CareBridge synthetic directory",
    verified_at: "2026-11-15", needs_confirmation: false, phone: "555-0100" },
  { id: "res-food", name: "Demo Food Pantry Network (synthetic)", category: "food",
    location: "Atlanta, GA (synthetic)", eligibility: "Open to local residents", source: "CareBridge synthetic directory",
    verified_at: "2026-11-15", needs_confirmation: false, phone: "555-0101" },
];
