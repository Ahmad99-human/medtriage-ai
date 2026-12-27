export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

/* ---------- Shared types ---------- */

export type LabResult = {
  test: string;
  value: string;
  range: string;
  status: string;
  /** What the vision model said, before our range check */
  aiStatus?: string;
  /** "range check" when our code decided the flag from the numbers, "ai" otherwise */
  statusSource?: string;
  /** true when the range check overruled the vision model */
  corrected?: boolean;
};

export type Decision = {
  diagnosis: string;
  action: string;
  notes: string;
  doctorName?: string;
  updatedAt?: string;
};

export type Patient = {
  token: string;
  name: string;
  age: number;
  waitEstimate: string;
  urgency: string;
  /** Why the urgency was chosen; null for patients triaged before this was recorded */
  urgencySource?: "danger_sign" | "reported_severity" | "ml_model" | null;
  /** What the ML model said on its own, before the safety rules */
  mlUrgency?: string | null;
  symptoms: { type: string; duration: string; severity: string };
  candidateConditions: string[];
  labResults: LabResult[];
  decision: Decision | null;
  unreadMessages?: number;
};

export type ChatMessage = {
  id: number;
  sender: "doctor" | "patient";
  senderName: string;
  text: string;
  createdAt: string | null;
  read: boolean;
};

export type StaffRole = "doctor" | "reception";
export type DoctorProfile = { username: string; name: string; specialty: string; role?: StaffRole };

/** Where a signed-in staff member should land. */
export function homeForRole(role?: string) {
  return role === "reception" ? "/reception" : "/doctor";
}
export type DoctorSession = { sessionToken: string; doctor: DoctorProfile };

/* ---------- Doctor session (stored in this browser) ---------- */

const SESSION_KEY = "medtriage.doctorSession";

export function getDoctorSession(): DoctorSession | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(SESSION_KEY);
    return raw ? (JSON.parse(raw) as DoctorSession) : null;
  } catch {
    return null;
  }
}

export function saveDoctorSession(session: DoctorSession) {
  try {
    window.localStorage.setItem(SESSION_KEY, JSON.stringify(session));
  } catch {}
}

export function clearDoctorSession() {
  try {
    window.localStorage.removeItem(SESSION_KEY);
  } catch {}
}

export class AuthError extends Error {}

/** fetch() for doctor-only endpoints. Throws AuthError when the session is missing or expired. */
export async function doctorFetch(path: string, init: RequestInit = {}) {
  const session = getDoctorSession();
  if (!session) throw new AuthError("Not signed in");
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${session.sessionToken}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  if (res.status === 401) {
    clearDoctorSession();
    throw new AuthError("Session expired");
  }
  return res;
}

/* ---------- Helpers ---------- */

/** Explains to the doctor why a patient has their priority. */
export function priorityReason(p: Patient): { title: string; detail: string } | null {
  if (!p.urgency || p.urgency === "Awaiting triage") return null;
  const model = p.mlUrgency ? `The triage model alone said ${p.mlUrgency}.` : "";
  switch (p.urgencySource) {
    case "danger_sign":
      return { title: "Danger sign reported", detail: `The safety rule sets these patients to High Priority. ${model}`.trim() };
    case "reported_severity":
      return { title: "Raised because of reported severity", detail: `Severity: ${p.symptoms?.severity || "not given"}. ${model}`.trim() };
    case "ml_model":
      return { title: "Set by the triage model", detail: "Based on the symptoms. No danger sign was found." };
    default:
      return { title: "Reason not recorded", detail: "This patient was triaged before reasons were saved." };
  }
}

/** "Hypertension (54.0%)" -> { name: "Hypertension", pct: 54 } */
export function parseCondition(label: string): { name: string; pct: number | null } {
  const m = label.match(/^(.*)\(([\d.]+)%\)\s*$/);
  if (!m) return { name: label, pct: null };
  return { name: m[1].trim(), pct: parseFloat(m[2]) };
}

export function formatClock(iso: string | null) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

export function normaliseToken(raw: string) {
  return raw.trim().toUpperCase().replace(/\s+/g, "");
}
