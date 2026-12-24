"use client";
import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Stethoscope, Languages, Mic, ShieldCheck, FlaskConical } from "lucide-react";
import { Brand } from "../components/ui";
import { API_BASE_URL, normaliseToken } from "../lib/api";

const STEPS = [
  {
    title: "Check in with your token",
    text: "Use the number printed on the slip you got at reception.",
  },
  {
    title: "Tell us how you feel",
    text: "Type or speak to the intake assistant, in English or Urdu.",
  },
  {
    title: "See your wait and upload labs",
    text: "Your place in the queue updates live. Add a photo of any lab report.",
  },
  {
    title: "Hear from your doctor",
    text: "Your diagnosis, prescription and messages arrive in your portal.",
  },
];

export default function PatientCheckInPage() {
  const router = useRouter();
  const [token, setToken] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [checking, setChecking] = useState(false);

  const handleStart = async (e: React.FormEvent) => {
    e.preventDefault();
    const t = normaliseToken(token);
    const c = code.trim().toUpperCase();
    if (!/^[A-Z0-9-]{2,12}$/.test(t)) {
      setError("Enter the token number from your slip, for example T-104.");
      return;
    }
    setChecking(true);
    setError("");
    try {
      const res = await fetch(`${API_BASE_URL}/api/patient/verify`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: t, code: c }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setError(data.detail || "This token could not be checked in. Ask at the reception desk.");
        return;
      }
      router.push(`/patient?token=${encodeURIComponent(t)}&code=${encodeURIComponent(c)}`);
    } catch {
      setError("Can't reach the hospital server right now. Try again in a moment.");
    } finally {
      setChecking(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col">
      {/* ---------- Hero band ---------- */}
      <div className="relative overflow-hidden bg-brand-950 text-white">
        {/* soft light from the top right, plus a faint ECG trace */}
        <div
          className="pointer-events-none absolute -right-40 -top-40 h-[520px] w-[520px] rounded-full opacity-40 blur-3xl"
          style={{ background: "radial-gradient(circle, #2f5ce0 0%, transparent 70%)" }}
          aria-hidden="true"
        />
        <svg
          className="pointer-events-none absolute bottom-10 left-0 w-full text-accent opacity-25"
          viewBox="0 0 1200 120"
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          <path
            d="M0 70h360l18-30 20 64 24-104 22 108 18-38h150l14-18 14 18h560"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
          />
        </svg>

        <header className="relative mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
          <Brand subtitle="Outpatient department" inverted />
          <Link
            href="/doctor/login"
            className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm text-brand-100 hover:bg-white/10 hover:text-white"
          >
            <Stethoscope className="h-4 w-4" /> Staff sign-in
          </Link>
        </header>

        <div className="relative mx-auto grid max-w-6xl items-center gap-12 px-6 pb-24 pt-12 lg:grid-cols-[1.15fr_1fr] lg:pb-32 lg:pt-16">
          <section>
            <p className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/5 px-3 py-1 text-sm text-brand-100">
              <span className="relative flex h-2 w-2">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-accent opacity-60" />
                <span className="relative inline-flex h-2 w-2 rounded-full bg-accent" />
              </span>
              OPD is open, check-in is live
            </p>
            <h1 className="mt-6 text-4xl font-semibold leading-[1.1] tracking-tight md:text-[56px]">
              Your OPD visit, without the guesswork.
            </h1>
            <p className="mt-6 max-w-lg text-lg leading-relaxed text-brand-100">
              Check in with your token number to describe your symptoms, see how long you&apos;ll wait, and get your
              doctor&apos;s instructions on your phone.
            </p>
            <ul className="mt-8 flex flex-wrap gap-x-6 gap-y-3 text-sm text-brand-100">
              <li className="inline-flex items-center gap-2">
                <Languages className="h-4 w-4 text-accent" /> English and Urdu
              </li>
              <li className="inline-flex items-center gap-2">
                <Mic className="h-4 w-4 text-accent" /> Speak instead of typing
              </li>
              <li className="inline-flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-accent" /> Every case reviewed by a doctor
              </li>
            </ul>
          </section>

          {/* Token ticket */}
          <section aria-labelledby="checkin-title" className="lg:justify-self-end lg:w-[420px]">
            <form
              onSubmit={handleStart}
              className="overflow-hidden rounded-2xl bg-white text-ink shadow-[0_30px_60px_-20px_rgba(8,18,58,0.6)]"
            >
              <div className="flex items-start justify-between px-7 pb-5 pt-6">
                <div>
                  <h2 id="checkin-title" className="text-lg font-semibold">
                    Patient check-in
                  </h2>
                  <p className="text-sm text-ink-soft">Enter the token and code from your slip</p>
                </div>
                <span className="rounded-md bg-brand-50 px-2 py-1 text-xs font-semibold text-brand-700">OPD</span>
              </div>
              {/* perforation */}
              <div className="relative h-0 border-t-2 border-dashed border-line">
                <span className="absolute -left-3 -top-3 h-6 w-6 rounded-full bg-brand-950" />
                <span className="absolute -right-3 -top-3 h-6 w-6 rounded-full bg-brand-950" />
              </div>
              <div className="px-7 pb-7 pt-6">
                <label htmlFor="token" className="block text-sm font-medium text-ink-soft">
                  Token number
                </label>
                <input
                  id="token"
                  autoFocus
                  autoComplete="off"
                  value={token}
                  onChange={(e) => {
                    setToken(e.target.value.toUpperCase());
                    setError("");
                  }}
                  placeholder="T-104"
                  aria-invalid={!!error}
                  aria-describedby={error ? "token-error" : undefined}
                  className="tabular mt-2 w-full border-0 border-b-2 border-line bg-transparent px-0 py-2 text-5xl font-semibold tracking-wide placeholder:text-line focus:border-brand-600 focus:outline-none"
                />
                <label htmlFor="code" className="mt-5 block text-sm font-medium text-ink-soft">
                  Access code
                </label>
                <input
                  id="code"
                  autoComplete="off"
                  maxLength={4}
                  value={code}
                  onChange={(e) => {
                    setCode(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ""));
                    setError("");
                  }}
                  placeholder="A7K2"
                  aria-invalid={!!error}
                  aria-describedby={error ? "token-error" : undefined}
                  className="tabular mt-2 w-full rounded-lg border border-line bg-paper px-4 py-3 text-2xl font-semibold tracking-[0.4em] placeholder:tracking-[0.4em] placeholder:text-line focus:border-brand-600 focus:bg-white focus:outline-none"
                />
                {error && (
                  <p id="token-error" role="alert" className="mt-3 text-sm text-urgent">
                    {error}
                  </p>
                )}
                <button
                  type="submit"
                  disabled={checking}
                  className="mt-7 w-full rounded-xl bg-brand-700 py-3.5 text-base font-semibold text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.15)] hover:bg-brand-600 disabled:opacity-60"
                >
                  {checking ? "Checking in" : "Check in"}
                </button>
                <p className="mt-4 text-center text-xs text-ink-faint">Lost your slip? Ask at the reception desk.</p>
              </div>
            </form>
          </section>
        </div>
      </div>

      {/* ---------- How it works (a real sequence, so it is numbered) ---------- */}
      <main className="mx-auto w-full max-w-6xl flex-1 px-6 py-16">
        <h2 className="text-2xl font-semibold tracking-tight">How your visit works</h2>
        <ol className="mt-8 grid gap-6 md:grid-cols-2 lg:grid-cols-4">
          {STEPS.map((s, i) => (
            <li key={s.title} className="relative border-t-2 border-line pt-5">
              <span className="absolute -top-[2px] left-0 h-[2px] w-10 bg-brand-600" aria-hidden="true" />
              <span className="tabular text-sm font-semibold text-brand-700">Step {i + 1}</span>
              <h3 className="mt-2 font-semibold">{s.title}</h3>
              <p className="mt-1 text-sm leading-relaxed text-ink-soft">{s.text}</p>
            </li>
          ))}
        </ol>

        <div className="mt-14 flex flex-col items-start justify-between gap-4 rounded-2xl border border-line bg-white p-6 sm:flex-row sm:items-center">
          <div className="flex items-center gap-4">
            <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand-50 text-brand-700">
              <FlaskConical className="h-5 w-5" />
            </span>
            <div>
              <div className="font-semibold">Lab staff</div>
              <div className="text-sm text-ink-soft">Upload a patient&apos;s report straight to the doctor&apos;s queue.</div>
            </div>
          </div>
          <Link
            href="/lab"
            className="rounded-lg border border-line px-4 py-2 text-sm font-semibold text-ink hover:border-brand-200 hover:bg-brand-50"
          >
            Open lab desk
          </Link>
        </div>
      </main>

      <footer className="border-t border-line bg-white py-5 text-center text-xs text-ink-soft">
        The AI assistant helps collect information. Diagnosis and prescriptions are always decided by your doctor.
      </footer>
    </div>
  );
}
