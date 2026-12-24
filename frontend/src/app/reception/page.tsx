"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { LogOut, Printer, UserPlus, Search, Loader2, CheckCircle2, Stethoscope, FlaskConical } from "lucide-react";
import {
  AuthError,
  DoctorProfile,
  clearDoctorSession,
  doctorFetch,
  getDoctorSession,
  homeForRole,
} from "../../lib/api";
import { Brand, BrandMark, UrgencyBadge } from "../../components/ui";

type Slip = {
  token: string;
  accessCode: string | null;
  name: string;
  age: number | null;
  gender?: string | null;
  phone?: string | null;
  registeredAt: string | null;
};

type Row = Slip & { urgency: string; seen: boolean };

const PRINT_CSS = `
@media print {
  body * { visibility: hidden !important; }
  .print-slip, .print-slip * { visibility: visible !important; }
  .print-slip { position: fixed; left: 0; top: 0; width: 80mm; margin: 0; border: 1px solid #000 !important; box-shadow: none !important; }
  .no-print { display: none !important; }
}
`;

function formatTime(iso: string | null) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

function isToday(iso: string | null) {
  if (!iso) return false;
  const d = new Date(iso);
  const now = new Date();
  return d.toDateString() === now.toDateString();
}

export default function ReceptionPage() {
  const router = useRouter();
  const [staff, setStaff] = useState<DoctorProfile | null>(null);
  const [needsSignIn, setNeedsSignIn] = useState(false);

  // form
  const [name, setName] = useState("");
  const [age, setAge] = useState("");
  const [gender, setGender] = useState("");
  const [phone, setPhone] = useState("");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");

  const [slip, setSlip] = useState<Slip | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [search, setSearch] = useState("");
  const [portalUrl, setPortalUrl] = useState("");

  const onAuthError = useCallback((err: unknown) => {
    if (err instanceof AuthError) {
      setNeedsSignIn(true);
      return true;
    }
    return false;
  }, []);

  /* ---- who is signed in ---- */
  useEffect(() => {
    setPortalUrl(window.location.origin);
    const session = getDoctorSession();
    if (!session) {
      setNeedsSignIn(true);
      return;
    }
    setStaff(session.doctor);
    doctorFetch("/api/doctor/me")
      .then(async (res) => {
        if (res.ok) setStaff((await res.json()).doctor);
      })
      .catch(onAuthError);
  }, [onAuthError]);

  /* ---- patient list ---- */
  const loadRows = useCallback(async () => {
    try {
      const res = await doctorFetch("/api/reception/patients");
      if (!res.ok) return;
      setRows((await res.json()).patients || []);
    } catch (err) {
      onAuthError(err);
    }
  }, [onAuthError]);

  useEffect(() => {
    if (!staff) return;
    loadRows();
    const t = setInterval(loadRows, 10000);
    return () => clearInterval(t);
  }, [staff, loadRows]);

  const visibleRows = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter((r) => `${r.token} ${r.name} ${r.phone || ""}`.toLowerCase().includes(q));
  }, [rows, search]);

  const todayCount = rows.filter((r) => isToday(r.registeredAt)).length;

  /* ---- register ---- */
  const register = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError("");
    const ageNum = Number(age);
    if (!name.trim()) return setFormError("Enter the patient's full name.");
    if (!age || !Number.isInteger(ageNum) || ageNum < 0 || ageNum > 120)
      return setFormError("Enter an age between 0 and 120.");
    setSaving(true);
    try {
      const res = await doctorFetch("/api/reception/register", {
        method: "POST",
        body: JSON.stringify({ name: name.trim(), age: ageNum, gender: gender || null, phone: phone.trim() || null }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setFormError(data.detail || "The patient could not be registered. Try again.");
        return;
      }
      setSlip(data);
      setName("");
      setAge("");
      setGender("");
      setPhone("");
      loadRows();
    } catch (err) {
      if (!onAuthError(err)) setFormError("Can't reach the hospital server. Check that the backend is running.");
    } finally {
      setSaving(false);
    }
  };

  const signOut = async () => {
    try {
      await doctorFetch("/api/doctor/logout", { method: "POST" });
    } catch {}
    clearDoctorSession();
    router.replace("/doctor/login?next=/reception");
  };

  /* ---- not signed in ---- */
  if (needsSignIn) {
    return (
      <div className="flex min-h-screen items-center justify-center px-6">
        <div className="w-full max-w-sm rounded-2xl border border-line bg-white p-7 text-center">
          <Brand subtitle="Reception desk" />
          <h1 className="mt-6 text-lg font-semibold">Sign in to register patients</h1>
          <p className="mt-2 text-sm text-ink-soft">The reception desk is for hospital staff only.</p>
          <Link
            href="/doctor/login?next=/reception"
            className="mt-6 inline-flex rounded-lg bg-brand-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-600"
          >
            Staff sign-in
          </Link>
        </div>
      </div>
    );
  }

  if (!staff) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-ink-soft">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Opening reception desk
      </div>
    );
  }

  return (
    <div className="min-h-screen">
      <style>{PRINT_CSS}</style>

      <header className="no-print bg-brand-950 text-white">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-6">
          <Brand subtitle="Reception desk" inverted />
          <div className="flex items-center gap-2 text-sm">
            {staff.role === "doctor" && (
              <Link
                href={homeForRole("doctor")}
                className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-brand-100 hover:bg-white/10 hover:text-white"
              >
                <Stethoscope className="h-4 w-4" /> Doctor console
              </Link>
            )}
            <Link
              href="/lab"
              className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-brand-100 hover:bg-white/10 hover:text-white"
            >
              <FlaskConical className="h-4 w-4" /> Lab desk
            </Link>
            <span className="hidden px-2 text-brand-200 sm:inline">{staff.name}</span>
            <button
              onClick={signOut}
              className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-brand-100 hover:bg-white/10 hover:text-white"
            >
              <LogOut className="h-4 w-4" /> Sign out
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto grid max-w-7xl gap-6 px-6 py-8 lg:grid-cols-[420px_minmax(0,1fr)]">
        {/* ---------- Register / slip ---------- */}
        <section>
          {!slip ? (
            <form onSubmit={register} className="no-print rounded-2xl border border-line bg-white p-6" noValidate>
              <div className="flex items-center gap-3">
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-50 text-brand-700">
                  <UserPlus className="h-5 w-5" />
                </span>
                <div>
                  <h1 className="text-lg font-semibold">Register a patient</h1>
                  <p className="text-sm text-ink-soft">Issues a token and an access code.</p>
                </div>
              </div>

              <div className="mt-6 space-y-4">
                <div>
                  <label htmlFor="r-name" className="mb-1.5 block text-sm font-medium">
                    Full name
                  </label>
                  <input
                    id="r-name"
                    autoFocus
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    className="w-full rounded-lg border border-line px-3.5 py-2.5 text-[15px] focus:border-brand-600 focus:outline-none"
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="r-age" className="mb-1.5 block text-sm font-medium">
                      Age
                    </label>
                    <input
                      id="r-age"
                      inputMode="numeric"
                      value={age}
                      onChange={(e) => setAge(e.target.value.replace(/[^0-9]/g, "").slice(0, 3))}
                      className="tabular w-full rounded-lg border border-line px-3.5 py-2.5 text-[15px] focus:border-brand-600 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label htmlFor="r-gender" className="mb-1.5 block text-sm font-medium">
                      Gender <span className="font-normal text-ink-faint">(optional)</span>
                    </label>
                    <select
                      id="r-gender"
                      value={gender}
                      onChange={(e) => setGender(e.target.value)}
                      className="w-full rounded-lg border border-line bg-white px-3 py-2.5 text-[15px] focus:border-brand-600 focus:outline-none"
                    >
                      <option value="">Not given</option>
                      <option value="Male">Male</option>
                      <option value="Female">Female</option>
                      <option value="Other">Other</option>
                    </select>
                  </div>
                </div>
                <div>
                  <label htmlFor="r-phone" className="mb-1.5 block text-sm font-medium">
                    Phone <span className="font-normal text-ink-faint">(optional)</span>
                  </label>
                  <input
                    id="r-phone"
                    inputMode="tel"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    placeholder="03XX-XXXXXXX"
                    className="tabular w-full rounded-lg border border-line px-3.5 py-2.5 text-[15px] focus:border-brand-600 focus:outline-none"
                  />
                </div>
              </div>

              {formError && (
                <p role="alert" className="mt-4 rounded-lg bg-urgent-soft px-3.5 py-2.5 text-sm text-urgent">
                  {formError}
                </p>
              )}

              <button
                type="submit"
                disabled={saving}
                className="mt-6 flex w-full items-center justify-center gap-2 rounded-lg bg-brand-700 py-3 text-[15px] font-semibold text-white hover:bg-brand-600 disabled:opacity-60"
              >
                {saving && <Loader2 className="h-4 w-4 animate-spin" />}
                {saving ? "Registering" : "Register and issue token"}
              </button>
            </form>
          ) : (
            <div className="space-y-4">
              <p className="no-print flex items-center gap-2 rounded-lg bg-stable-soft px-4 py-3 text-sm text-stable">
                <CheckCircle2 className="h-4 w-4 shrink-0" /> {slip.name} is registered. Give them this slip.
              </p>

              {/* The printable slip */}
              <div className="print-slip rounded-2xl border border-line bg-white p-6 shadow-sm">
                <div className="flex items-center gap-2">
                  <BrandMark className="h-7 w-7" />
                  <div className="leading-tight">
                    <div className="text-sm font-semibold">MedTriage OPD</div>
                    <div className="text-xs text-ink-soft">Patient token slip</div>
                  </div>
                </div>

                <div className="mt-5 text-xs text-ink-soft">Token</div>
                <div className="tabular text-6xl font-bold tracking-tight">{slip.token}</div>

                <div className="my-5 border-t-2 border-dashed border-line" />

                <div className="text-xs text-ink-soft">Access code</div>
                <div className="tabular text-4xl font-bold tracking-[0.35em] text-brand-700">
                  {slip.accessCode || "—"}
                </div>

                <dl className="mt-5 grid grid-cols-[70px_1fr] gap-y-1 text-sm">
                  <dt className="text-ink-soft">Name</dt>
                  <dd className="font-medium">{slip.name}</dd>
                  <dt className="text-ink-soft">Age</dt>
                  <dd>
                    {slip.age ?? "—"}
                    {slip.gender ? `, ${slip.gender}` : ""}
                  </dd>
                  <dt className="text-ink-soft">Time</dt>
                  <dd>{formatTime(slip.registeredAt) || "—"}</dd>
                </dl>

                <ol className="mt-5 list-decimal space-y-1 pl-5 text-sm">
                  <li>
                    Open <span className="font-semibold">{portalUrl.replace(/^https?:\/\//, "")}</span> on your phone.
                  </li>
                  <li>Enter your token and access code.</li>
                  <li>Tell the assistant how you feel, in Urdu or English.</li>
                </ol>
                <p className="mt-4 text-xs text-ink-soft">
                  Keep this slip private. Anyone with the code can see your visit.
                </p>
              </div>

              <div className="no-print flex gap-2">
                <button
                  onClick={() => window.print()}
                  className="flex flex-1 items-center justify-center gap-2 rounded-lg bg-brand-700 py-2.5 text-sm font-semibold text-white hover:bg-brand-600"
                >
                  <Printer className="h-4 w-4" /> Print slip
                </button>
                <button
                  onClick={() => setSlip(null)}
                  className="flex flex-1 items-center justify-center gap-2 rounded-lg border border-line bg-white py-2.5 text-sm font-semibold hover:border-brand-200 hover:bg-brand-50"
                >
                  <UserPlus className="h-4 w-4" /> Register next patient
                </button>
              </div>
            </div>
          )}
        </section>

        {/* ---------- Patient list ---------- */}
        <section className="no-print rounded-2xl border border-line bg-white">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
            <div>
              <h2 className="text-base font-semibold">Patients</h2>
              <p className="tabular text-xs text-ink-soft">
                {todayCount} registered today, {rows.length} in total
              </p>
            </div>
            <div className="relative w-full sm:w-64">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-faint" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search token, name or phone"
                aria-label="Search patients"
                className="w-full rounded-lg border border-line bg-paper py-2 pl-9 pr-3 text-sm focus:border-brand-600 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-line bg-paper text-xs text-ink-soft">
                <tr>
                  <th className="px-5 py-2.5 font-medium">Token</th>
                  <th className="px-5 py-2.5 font-medium">Patient</th>
                  <th className="px-5 py-2.5 font-medium">Status</th>
                  <th className="px-5 py-2.5 font-medium">Code</th>
                  <th className="px-5 py-2.5 font-medium">Time</th>
                  <th className="px-5 py-2.5 font-medium">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {visibleRows.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-5 py-10 text-center text-ink-soft">
                      {rows.length === 0 ? "No patients registered yet." : "No patients match this search."}
                    </td>
                  </tr>
                )}
                {visibleRows.map((r) => (
                  <tr key={r.token}>
                    <td className="tabular px-5 py-3 font-semibold">{r.token}</td>
                    <td className="px-5 py-3">
                      <div className="font-medium">{r.name}</div>
                      <div className="tabular text-xs text-ink-soft">
                        {r.age ?? "—"} y{r.phone ? `, ${r.phone}` : ""}
                      </div>
                    </td>
                    <td className="px-5 py-3">
                      {r.seen ? (
                        <span className="inline-flex items-center gap-1 text-xs font-medium text-stable">
                          <CheckCircle2 className="h-3.5 w-3.5" /> Seen by doctor
                        </span>
                      ) : (
                        <UrgencyBadge urgency={r.urgency} />
                      )}
                    </td>
                    <td className="tabular px-5 py-3 font-semibold tracking-widest text-brand-700">
                      {r.accessCode || <span className="font-normal tracking-normal text-ink-faint">none</span>}
                    </td>
                    <td className="tabular px-5 py-3 text-ink-soft">{formatTime(r.registeredAt) || "—"}</td>
                    <td className="px-5 py-3 text-right">
                      {r.accessCode && (
                        <button
                          onClick={() => setSlip(r)}
                          className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-brand-700 hover:bg-brand-50"
                        >
                          <Printer className="h-3.5 w-3.5" /> Slip
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
