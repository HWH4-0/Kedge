const API_BASE = (
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"
).replace(/\/+$/, "");
const SESSION_KEY = "kedge_session";

export interface KedgeSession {
  email: string;
  workspace: string;
  token: string;
  signedInAt: number;
  expiresAt?: number;
}

export function getStoredSession(): KedgeSession | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(SESSION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<KedgeSession>;
    if (
      !parsed ||
      typeof parsed.email !== "string" ||
      !parsed.email.trim() ||
      typeof parsed.workspace !== "string" ||
      !parsed.workspace.trim() ||
      typeof parsed.token !== "string" ||
      !parsed.token.trim()
    ) {
      window.localStorage.removeItem(SESSION_KEY);
      return null;
    }
    if (typeof parsed.expiresAt === "number" && Date.now() >= parsed.expiresAt * 1000) {
      window.localStorage.removeItem(SESSION_KEY);
      return null;
    }
    return parsed as KedgeSession;
  } catch {
    window.localStorage.removeItem(SESSION_KEY);
    return null;
  }
}

export function clearStoredSession(): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(SESSION_KEY);
    const keysToRemove: string[] = [];
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const k = window.localStorage.key(i);
      if (k && k.startsWith("kedge_")) keysToRemove.push(k);
    }
    for (const k of keysToRemove) {
      window.localStorage.removeItem(k);
    }
    const sessionKeysToRemove: string[] = [];
    for (let i = 0; i < window.sessionStorage.length; i += 1) {
      const k = window.sessionStorage.key(i);
      if (k && k.startsWith("kedge_")) sessionKeysToRemove.push(k);
    }
    for (const k of sessionKeysToRemove) {
      window.sessionStorage.removeItem(k);
    }
    document.cookie = "kedge_session=; Max-Age=0; path=/; SameSite=Lax";
  } catch {
    // Ignore storage errors during cleanup
  }
}

export async function signInSession(
  email: string,
  workspace: string
): Promise<KedgeSession> {
  const res = await fetch(`${API_BASE}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: email.trim(), workspace: workspace.trim() }),
    cache: "no-store",
  });
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({}));
    throw new Error(errBody.detail || `Sign in failed (${res.status})`);
  }
  const data = (await res.json()) as {
    token: string;
    email: string;
    workspace: string;
    expires_at?: number;
  };
  const session: KedgeSession = {
    email: data.email,
    workspace: data.workspace,
    token: data.token,
    signedInAt: Date.now(),
    expiresAt: data.expires_at,
  };
  if (typeof window !== "undefined") {
    window.localStorage.setItem(SESSION_KEY, JSON.stringify(session));
  }
  return session;
}

export async function verifyActiveSession(
  token: string
): Promise<{ valid: boolean; unauthorized: boolean }> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 8000);
  try {
    const res = await fetch(`${API_BASE}/api/auth/session`, {
      method: "GET",
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
      signal: controller.signal,
    });
    if (res.status === 401 || res.status === 403) {
      return { valid: false, unauthorized: true };
    }
    if (!res.ok) {
      return { valid: true, unauthorized: false };
    }
    return { valid: true, unauthorized: false };
  } catch {
    // Backend may be waking from cold start; rely on local token expiry check
    return { valid: true, unauthorized: false };
  } finally {
    clearTimeout(timeout);
  }
}

export async function signOutSession(): Promise<void> {
  const current = getStoredSession();
  const token = current?.token;
  clearStoredSession();
  if (!token) return;

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  try {
    await fetch(`${API_BASE}/api/auth/logout`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ token }),
      cache: "no-store",
      signal: controller.signal,
    });
  } catch {
    // Logout completes locally even if backend call times out or token already expired
  } finally {
    clearTimeout(timeout);
  }
}
