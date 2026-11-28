export type DemoProfile = {
  id: number;
  name: string;
  phone?: string;
  role?: "passenger" | "dispatcher" | "admin";
};

const sessionKey = "po_puti_server_session_v1";
export function isDemoAdmin(profile: DemoProfile | null): boolean {
  return profile?.role === "admin" || profile?.role === "dispatcher";
}

export function readSession(): DemoProfile | null {
  try {
    const session = JSON.parse(sessionStorage.getItem(sessionKey) ?? "null");
    return typeof session?.token === "string" ? session.profile : null;
  } catch {
    return null;
  }
}

export function readToken(): string | undefined {
  try {
    return JSON.parse(sessionStorage.getItem(sessionKey) ?? "null")?.token;
  } catch {
    return undefined;
  }
}

export function saveLogin(token: string, profile: DemoProfile) {
  sessionStorage.setItem(sessionKey, JSON.stringify({ token, profile }));
}

export function writeSession(profile: DemoProfile | null) {
  if (!profile) sessionStorage.removeItem(sessionKey);
  else {
    const token = readToken();
    if (token) saveLogin(token, profile);
  }
}
type AuthIntent = {
  from: string;
  resumeBooking?: boolean;
};

export function readAuthIntent(state: unknown): AuthIntent {
  const fallback = { from: "/my-trips" };

  if (
    !state ||
    typeof state !== "object" ||
    !("from" in state) ||
    typeof state.from !== "string"
  ) {
    return fallback;
  }

  if (!/^\/(my-trips|search|booking|dispatcher)(\?|$)/.test(state.from)) {
    return fallback;
  }

  return {
    from: state.from,
    resumeBooking:
      "resumeBooking" in state &&
      state.resumeBooking === true &&
      /^\/search(\?|$)/.test(state.from),
  };
}