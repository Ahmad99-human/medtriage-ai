"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Eye, EyeOff, Loader2, ClipboardCheck, FlaskConical, MessageSquare, ListOrdered } from "lucide-react";
import { API_BASE_URL, getDoctorSession, saveDoctorSession, doctorFetch, homeForRole } from "../../../lib/api";
import { Brand } from "../../../components/ui";

export default function DoctorLoginPage() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  // ?next=/lab etc. Only same-site paths are accepted.
  const nextPath = () => {
    if (typeof window === "undefined") return null;
    const n = new URLSearchParams(window.location.search).get("next");
    return n && n.startsWith("/") && !n.startsWith("//") ? n : null;
  };

  // Already signed in on this browser? Go straight to the right desk.
  useEffect(() => {
    if (!getDoctorSession()) return;
    doctorFetch("/api/doctor/me")
      .then(async (res) => {
        if (res.ok) router.replace(nextPath() || homeForRole((await res.json()).doctor?.role));
      })
      .catch(() => {});
  }, [router]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const res = await fetch(`${API_BASE_URL}/api/doctor/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      if (res.status === 401) {
        setError("That username and password don't match. Check both and try again.");
        return;
      }
      if (res.status === 429) {
        const data = await res.json().catch(() => ({}));
        setError(data.detail || "Too many wrong attempts. Try again in 15 minutes.");
        return;
      }
      if (!res.ok) {
        setError("Sign-in failed on the server. Try again in a moment.");
        return;
      }
      const session = await res.json();
      saveDoctorSession(session);
      router.replace(nextPath() || homeForRole(session.doctor?.role));
    } catch {
      setError(`Can't reach the MedTriage server at ${API_BASE_URL}. Make sure the backend is running.`);
    } finally {
      setSubmitting(false);
    }
  };

  const features = [
    { icon: ListOrdered, text: "Patient queue ordered by triage urgency" },
    { icon: FlaskConical, text: "Lab reports read automatically, abnormal values flagged" },
    { icon: MessageSquare, text: "Message patients directly while they wait" },
    { icon: ClipboardCheck, text: "Record the diagnosis and send the prescription" },
  ];

  return (
    <div className="grid min-h-screen lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <aside className="relative hidden flex-col justify-between overflow-hidden bg-brand-950 p-12 text-white lg:flex">
        <div className="pointer-events-none absolute -right-40 -top-40 h-[520px] w-[520px] rounded-full opacity-40 blur-3xl" style={{ background: "radial-gradient(circle, #2f5ce0 0%, transparent 70%)" }} aria-hidden="true" />
        {/* faint ECG trace as the one decorative element */}
        <svg
          className="pointer-events-none absolute inset-x-0 top-1/2 w-full -translate-y-1/2 text-accent opacity-25"
          viewBox="0 0 600 120"
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          <path
            d="M0 60h170l14-22 16 50 20-90 18 92 14-30h120l12-16 12 16h204"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
          />
        </svg>

        <div className="relative"><Brand subtitle="Outpatient department" inverted /></div>

        <div className="relative max-w-md">
          <h1 className="text-4xl font-semibold leading-tight">Clinician console</h1>
          <p className="mt-4 text-base leading-relaxed text-brand-100">
            Everything the AI intake collected before the patient reaches your room, in one place.
          </p>
          <ul className="mt-10 space-y-4">
            {features.map(({ icon: Icon, text }) => (
              <li key={text} className="flex items-start gap-3 text-sm text-brand-50">
                <Icon className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
                {text}
              </li>
            ))}
          </ul>
        </div>

        <p className="relative text-xs text-brand-200">
          AI outputs are advisory. Diagnosis and prescription decisions stay with the treating doctor.
        </p>
      </aside>

      <main className="flex items-center justify-center px-6 py-12">
        <div className="w-full max-w-sm">
          <div className="mb-10 lg:hidden">
            <Brand subtitle="Clinician console" />
          </div>

          <h2 className="text-2xl font-semibold">Sign in</h2>
          <p className="mt-1.5 text-sm text-ink-soft">For hospital staff: doctors and the reception desk.</p>

          <form onSubmit={handleSubmit} className="mt-8 space-y-5" noValidate>
            <div>
              <label htmlFor="username" className="mb-1.5 block text-sm font-medium">
                Username
              </label>
              <input
                id="username"
                autoComplete="username"
                autoFocus
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="w-full rounded-lg border border-line bg-white px-3.5 py-2.5 text-[15px] focus:border-brand-600 focus:outline-none"
              />
            </div>

            <div>
              <label htmlFor="password" className="mb-1.5 block text-sm font-medium">
                Password
              </label>
              <div className="relative">
                <input
                  id="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-lg border border-line bg-white px-3.5 py-2.5 pr-11 text-[15px] focus:border-brand-600 focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  className="absolute inset-y-0 right-0 flex w-11 items-center justify-center text-ink-faint hover:text-ink"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            {error && (
              <p role="alert" className="rounded-lg border border-urgent/20 bg-urgent-soft px-3.5 py-2.5 text-sm text-urgent">
                {error}
              </p>
            )}

            <button
              type="submit"
              disabled={submitting || !username || !password}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-brand-700 py-2.5 text-[15px] font-semibold text-white hover:bg-brand-600 disabled:opacity-50"
            >
              {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
              {submitting ? "Signing in" : "Sign in"}
            </button>
          </form>

          <p className="mt-10 border-t border-line pt-6 text-sm text-ink-soft">
            Patient checking in?{" "}
            <Link href="/" className="font-medium text-brand-700 underline-offset-4 hover:underline">
              Go to patient check-in
            </Link>
          </p>
        </div>
      </main>
    </div>
  );
}
