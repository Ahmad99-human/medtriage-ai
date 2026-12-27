"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  LogOut,
  Search,
  Clock,
  FlaskConical,
  MessageSquare,
  CheckCircle2,
  Loader2,
  WifiOff,
  Inbox,
  ClipboardCheck,
} from "lucide-react";
import {
  AuthError,
  ChatMessage,
  Decision,
  DoctorProfile,
  Patient,
  clearDoctorSession,
  doctorFetch,
  getDoctorSession,
  parseCondition,
  priorityReason,
} from "../../lib/api";
import {
  Brand,
  LabTable,
  MessageComposer,
  MessageThread,
  UrgencyBadge,
  labTone,
  urgencyLevel,
  urgencyStyles,
  UrgencyLevel,
} from "../../components/ui";

type Tab = "overview" | "labs" | "messages" | "decision";
type Filter = "all" | UrgencyLevel | "pending";

const ACTIONS = [
  { value: "Continue Current Prescription", hint: "Lab results support the current treatment." },
  { value: "Modify Prescription", hint: "Change medicine or dose based on the lab report." },
  { value: "Order Additional Lab Tests", hint: "More investigation needed before deciding." },
];

const QUICK_REPLIES = [
  "Please come to Room 4 now.",
  "Your lab report has been reviewed.",
  "Please get a CBC test done at the lab counter.",
  "Is the pain the same as before?",
];

export default function DoctorDashboard() {
  const router = useRouter();
  const [doctor, setDoctor] = useState<DoctorProfile | null>(null);
  const [queue, setQueue] = useState<Patient[]>([]);
  const [queueLoaded, setQueueLoaded] = useState(false);
  const [offline, setOffline] = useState(false);
  const [selectedToken, setSelectedToken] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [tab, setTab] = useState<Tab>("overview");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [now, setNow] = useState<Date | null>(null);

  const selectedRef = useRef<string | null>(null);
  useEffect(() => {
    selectedRef.current = selectedToken;
    setMessages([]);
  }, [selectedToken]);

  const handleAuthFailure = useCallback(
    (err: unknown) => {
      if (err instanceof AuthError) {
        router.replace("/doctor/login");
        return true;
      }
      return false;
    },
    [router]
  );

  /* ---- session ---- */
  useEffect(() => {
    const session = getDoctorSession();
    if (!session) {
      router.replace("/doctor/login");
      return;
    }
    if (session.doctor?.role === "reception") {
      router.replace("/reception");
      return;
    }
    setDoctor(session.doctor);
    doctorFetch("/api/doctor/me")
      .then(async (res) => {
        if (!res.ok) return;
        const me = (await res.json()).doctor;
        if (me?.role === "reception") {
          router.replace("/reception");
          return;
        }
        setDoctor(me);
      })
      .catch(handleAuthFailure);
  }, [router, handleAuthFailure]);

  /* ---- clock ---- */
  useEffect(() => {
    setNow(new Date());
    const t = setInterval(() => setNow(new Date()), 30_000);
    return () => clearInterval(t);
  }, []);

  /* ---- queue polling ---- */
  const fetchQueue = useCallback(async () => {
    try {
      const res = await doctorFetch("/api/queue");
      if (!res.ok) throw new Error("queue");
      const data = await res.json();
      const patients: Patient[] = data.patients || [];
      setQueue(patients);
      setOffline(false);
      setQueueLoaded(true);
      if (patients.length && !patients.some((p) => p.token === selectedRef.current)) {
        setSelectedToken(patients[0].token);
      }
    } catch (err) {
      if (!handleAuthFailure(err)) setOffline(true);
      setQueueLoaded(true);
    }
  }, [handleAuthFailure]);

  useEffect(() => {
    if (!getDoctorSession()) return;
    fetchQueue();
    const t = setInterval(fetchQueue, 5000);
    return () => clearInterval(t);
  }, [fetchQueue]);

  /* ---- messages for selected patient ---- */
  const fetchMessages = useCallback(
    async (markRead: boolean) => {
      const token = selectedRef.current;
      if (!token) return;
      try {
        const res = await doctorFetch(`/api/doctor/messages/${encodeURIComponent(token)}?mark_read=${markRead}`);
        if (!res.ok) return;
        const data = await res.json();
        if (selectedRef.current === token) setMessages(data.messages || []);
      } catch (err) {
        handleAuthFailure(err);
      }
    },
    [handleAuthFailure]
  );

  useEffect(() => {
    if (!selectedToken) return;
    const markRead = tab === "messages";
    fetchMessages(markRead);
    const t = setInterval(() => fetchMessages(markRead), 4000);
    return () => clearInterval(t);
  }, [selectedToken, tab, fetchMessages]);

  const selected = queue.find((p) => p.token === selectedToken) || null;

  /* ---- filters ---- */
  const counts = useMemo(
    () => ({
      waiting: queue.filter((p) => !p.decision).length,
      high: queue.filter((p) => !p.decision && urgencyLevel(p.urgency) === "high").length,
      unread: queue.reduce((n, p) => n + (p.unreadMessages || 0), 0),
    }),
    [queue]
  );

  const visibleQueue = useMemo(() => {
    const q = search.trim().toLowerCase();
    return queue.filter((p) => {
      if (filter === "pending" && p.decision) return false;
      if (filter !== "all" && filter !== "pending" && urgencyLevel(p.urgency) !== filter) return false;
      if (q && !`${p.token} ${p.name} ${p.symptoms?.type}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [queue, filter, search]);

  const selectPatient = (token: string) => {
    setSelectedToken(token);
    setTab("overview");
  };

  const signOut = async () => {
    try {
      await doctorFetch("/api/doctor/logout", { method: "POST" });
    } catch {}
    clearDoctorSession();
    router.replace("/doctor/login");
  };

  const sendMessage = async (text: string) => {
    if (!selected) return false;
    try {
      const res = await doctorFetch(`/api/doctor/messages/${encodeURIComponent(selected.token)}`, {
        method: "POST",
        body: JSON.stringify({ text }),
      });
      if (!res.ok) return false;
      const data = await res.json();
      setMessages((prev) => [...prev, data.message]);
      return true;
    } catch (err) {
      handleAuthFailure(err);
      return false;
    }
  };

  if (!doctor) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-ink-soft">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Opening clinician console
      </div>
    );
  }

  const filterChips: { key: Filter; label: string }[] = [
    { key: "all", label: "All" },
    { key: "pending", label: "Awaiting decision" },
    { key: "high", label: "High" },
    { key: "moderate", label: "Moderate" },
    { key: "low", label: "Low" },
  ];

  return (
    <div className="flex h-screen flex-col">
      {/* ---------- Top bar ---------- */}
      <header className="flex h-14 shrink-0 items-center justify-between bg-brand-950 px-5 text-white">
        <div className="flex items-center gap-6">
          <Brand subtitle="Clinician console" inverted />
          {offline && (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-caution-soft px-2.5 py-1 text-xs font-medium text-caution">
              <WifiOff className="h-3.5 w-3.5" /> Server not reachable, showing last known queue
            </span>
          )}
        </div>
        <div className="flex items-center gap-5">
          {now && (
            <span className="tabular hidden text-sm text-brand-100 md:inline">
              {now.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })},{" "}
              {now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}
            </span>
          )}
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-white/15 text-xs font-semibold text-white">
              {initials(doctor.name)}
            </span>
            <div className="hidden leading-tight sm:block">
              <div className="text-sm font-medium">{doctor.name}</div>
              <div className="text-xs text-brand-200">{doctor.specialty}</div>
            </div>
          </div>
          <button
            onClick={signOut}
            className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm text-brand-100 hover:bg-white/10 hover:text-white"
          >
            <LogOut className="h-4 w-4" /> Sign out
          </button>
        </div>
      </header>

      <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
        {/* ---------- Queue ---------- */}
        <aside className="flex max-h-[45vh] shrink-0 flex-col border-b border-line bg-white lg:max-h-none lg:w-[340px] lg:border-b-0 lg:border-r">
          <div className="border-b border-line px-4 pb-3 pt-4">
            <div className="flex items-baseline justify-between">
              <h1 className="text-base font-semibold">Today&apos;s queue</h1>
              <span className="tabular text-xs text-ink-soft">
                {counts.waiting} waiting
                {counts.high > 0 && <span className="text-urgent">, {counts.high} high priority</span>}
                {counts.unread > 0 && <span className="text-brand-700">, {counts.unread} unread</span>}
              </span>
            </div>
            <div className="relative mt-3">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-faint" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search token, name or symptom"
                aria-label="Search queue"
                className="w-full rounded-lg border border-line bg-paper py-2 pl-9 pr-3 text-sm focus:border-brand-600 focus:bg-white focus:outline-none"
              />
            </div>
            <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label="Filter queue">
              {filterChips.map((c) => (
                <button
                  key={c.key}
                  onClick={() => setFilter(c.key)}
                  aria-pressed={filter === c.key}
                  className={`rounded-full px-2.5 py-1 text-xs font-medium ${
                    filter === c.key ? "bg-brand-700 text-white" : "bg-paper text-ink-soft hover:text-ink"
                  }`}
                >
                  {c.label}
                </button>
              ))}
            </div>
          </div>

          <ul className="min-h-0 flex-1 overflow-y-auto">
            {!queueLoaded && (
              <li className="flex items-center gap-2 px-4 py-6 text-sm text-ink-soft">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading queue
              </li>
            )}
            {queueLoaded && visibleQueue.length === 0 && (
              <li className="px-4 py-10 text-center text-sm text-ink-soft">
                {queue.length === 0
                  ? "No patients have checked in yet. New check-ins appear here automatically."
                  : "No patients match this filter."}
              </li>
            )}
            {visibleQueue.map((p) => {
              const level = urgencyLevel(p.urgency);
              const abnormal = (p.labResults || []).filter((l) => labTone(l.status) === "abnormal").length;
              const active = p.token === selectedToken;
              return (
                <li key={p.token}>
                  <button
                    onClick={() => selectPatient(p.token)}
                    aria-current={active ? "true" : undefined}
                    className={`relative block w-full border-b border-line py-3 pl-5 pr-4 text-left ${
                      active ? "bg-brand-50" : "hover:bg-paper"
                    } ${p.decision ? "opacity-70" : ""}`}
                  >
                    <span className={`absolute inset-y-0 left-0 w-1 ${urgencyStyles[level].band}`} aria-hidden="true" />
                    <div className="flex items-center justify-between gap-2">
                      <span className="tabular text-sm font-semibold">{p.token}</span>
                      <span className="tabular inline-flex items-center gap-1 text-xs text-ink-soft">
                        <Clock className="h-3 w-3" /> {p.waitEstimate}
                      </span>
                    </div>
                    <div className="mt-0.5 truncate text-sm">
                      {p.name}
                      <span className="text-ink-soft">, {p.age} y</span>
                    </div>
                    <div className="mt-0.5 truncate text-xs text-ink-soft">{p.symptoms?.type}</div>
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <UrgencyBadge urgency={p.urgency} />
                      {p.urgencySource === "danger_sign" && !p.decision && (
                        <span className="inline-flex items-center gap-1 text-xs font-semibold text-urgent">
                          <AlertTriangle className="h-3 w-3" /> Danger sign
                        </span>
                      )}
                      {abnormal > 0 && (
                        <span className="inline-flex items-center gap-1 text-xs text-urgent">
                          <FlaskConical className="h-3 w-3" /> {abnormal} abnormal
                        </span>
                      )}
                      {(p.unreadMessages || 0) > 0 && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-brand-700 px-1.5 py-0.5 text-[11px] font-semibold text-white">
                          <MessageSquare className="h-3 w-3" /> {p.unreadMessages}
                        </span>
                      )}
                      {p.decision && (
                        <span className="ml-auto inline-flex items-center gap-1 text-xs text-stable">
                          <CheckCircle2 className="h-3.5 w-3.5" /> Seen
                        </span>
                      )}
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>
        </aside>

        {/* ---------- Patient workspace ---------- */}
        <main className="min-h-0 flex-1 overflow-y-auto">
          {!selected ? (
            <div className="flex h-full flex-col items-center justify-center p-10 text-center text-ink-soft">
              <Inbox className="mb-3 h-8 w-8 text-ink-faint" />
              <p className="text-sm">Select a patient from the queue to see their intake, labs and messages.</p>
            </div>
          ) : (
            <PatientWorkspace
              key={selected.token}
              patient={selected}
              tab={tab}
              setTab={setTab}
              messages={messages}
              onSendMessage={sendMessage}
              onDecisionSaved={fetchQueue}
              onAuthFailure={handleAuthFailure}
            />
          )}
        </main>
      </div>
    </div>
  );
}

/* ====================================================================== */

function PatientWorkspace({
  patient,
  tab,
  setTab,
  messages,
  onSendMessage,
  onDecisionSaved,
  onAuthFailure,
}: {
  patient: Patient;
  tab: Tab;
  setTab: (t: Tab) => void;
  messages: ChatMessage[];
  onSendMessage: (text: string) => Promise<boolean>;
  onDecisionSaved: () => void;
  onAuthFailure: (err: unknown) => boolean;
}) {
  const labs = patient.labResults || [];
  const abnormalLabs = labs.filter((l) => labTone(l.status) === "abnormal");

  const tabs: { key: Tab; label: string; badge?: number; tone?: "alert" | "brand" }[] = [
    { key: "overview", label: "Overview" },
    { key: "labs", label: "Lab results", badge: abnormalLabs.length || undefined, tone: "alert" },
    { key: "messages", label: "Messages", badge: patient.unreadMessages || undefined, tone: "brand" },
    { key: "decision", label: patient.decision ? "Decision recorded" : "Write decision" },
  ];

  return (
    <div className="mx-auto max-w-5xl px-6 py-6">
      {/* Patient header */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-line bg-white p-5">
        <div className="flex items-center gap-4">
          <span
            className={`flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl text-lg font-semibold ${
              urgencyStyles[urgencyLevel(patient.urgency)].chip
            }`}
          >
            {initials(patient.name.replace(/\(.*\)/, "")) || "P"}
          </span>
          <div>
            <div className="flex items-center gap-3">
              <span className="text-xl font-semibold">{patient.name}</span>
              <UrgencyBadge urgency={patient.urgency} />
            </div>
            <div className="tabular mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-ink-soft">
              <span className="font-medium text-ink">{patient.token}</span>
              <span>{patient.age} years</span>
              <span className="inline-flex items-center gap-1">
                <Clock className="h-3.5 w-3.5" /> Waiting about {patient.waitEstimate}
              </span>
            </div>
          </div>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => setTab("messages")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-line px-3.5 py-2 text-sm font-medium hover:border-brand-200 hover:bg-brand-50"
          >
            <MessageSquare className="h-4 w-4" /> Message patient
          </button>
          <button
            onClick={() => setTab("decision")}
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-700 px-3.5 py-2 text-sm font-semibold text-white hover:bg-brand-600"
          >
            <ClipboardCheck className="h-4 w-4" /> {patient.decision ? "Edit decision" : "Write decision"}
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="mt-6 flex gap-1 overflow-x-auto border-b border-line" role="tablist">
        {tabs.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            onClick={() => setTab(t.key)}
            className={`-mb-px inline-flex items-center gap-2 whitespace-nowrap border-b-2 px-3.5 py-2.5 text-sm font-medium ${
              tab === t.key ? "border-brand-700 text-ink" : "border-transparent text-ink-soft hover:text-ink"
            }`}
          >
            {t.label}
            {t.badge !== undefined && (
              <span
                className={`tabular rounded-full px-1.5 text-[11px] font-semibold text-white ${
                  t.tone === "alert" ? "bg-urgent" : "bg-brand-700"
                }`}
              >
                {t.badge}
              </span>
            )}
          </button>
        ))}
      </div>

      <div className="py-6">
        {tab === "overview" && <OverviewTab patient={patient} abnormalLabs={abnormalLabs} setTab={setTab} />}

        {tab === "labs" &&
          (labs.length ? (
            <div className="space-y-3">
              <p className="text-sm text-ink-soft">
                Values read from the uploaded report image. Confirm against the original report before acting on them.
              </p>
              <LabTable results={labs} />
            </div>
          ) : (
            <EmptyPanel
              icon={FlaskConical}
              text="No lab report uploaded for this patient yet. It will appear here as soon as the patient or the lab desk uploads one."
            />
          ))}

        {tab === "messages" && (
          <section className="flex h-[min(560px,65vh)] flex-col overflow-hidden rounded-xl border border-line bg-paper">
            <div className="border-b border-line bg-white px-5 py-3 text-sm">
              <span className="font-medium">Conversation with {patient.name}</span>
              <span className="text-ink-soft"> ({patient.token})</span>
              <p className="text-xs text-ink-soft">The patient sees your messages on their portal under the Doctor tab.</p>
            </div>
            <MessageThread
              messages={messages}
              viewer="doctor"
              emptyText="No messages yet. Send an instruction, a room number, or a follow-up question."
              className="flex-1"
            />
            <MessageComposer
              onSend={onSendMessage}
              placeholder="Write a message to the patient"
              quickReplies={QUICK_REPLIES}
            />
          </section>
        )}

        {tab === "decision" && (
          <DecisionForm
            patient={patient}
            onSaved={onDecisionSaved}
            onAuthFailure={onAuthFailure}
            onNotify={onSendMessage}
          />
        )}
      </div>
    </div>
  );
}

function OverviewTab({
  patient,
  abnormalLabs,
  setTab,
}: {
  patient: Patient;
  abnormalLabs: Patient["labResults"];
  setTab: (t: Tab) => void;
}) {
  const conditions = (patient.candidateConditions || []).map(parseCondition);
  const reason = priorityReason(patient);
  const uncheckedLabs = (patient.labResults || []).filter((l) => labTone(l.status) === "manual");
  return (
    <div className="grid gap-6 lg:grid-cols-5">
      <section className="rounded-xl border border-line bg-white p-5 lg:col-span-3">
        <h2 className="text-sm font-semibold">Presenting complaint</h2>
        <p className="mt-0.5 text-xs text-ink-soft">Collected by the AI intake assistant from the patient&apos;s own words.</p>
        <dl className="mt-4 divide-y divide-line text-sm">
          <Row label="Symptoms" value={patient.symptoms?.type} strong />
          <Row label="Duration" value={patient.symptoms?.duration} />
          <Row label="Severity" value={patient.symptoms?.severity} />
        </dl>
      </section>

      <section className="rounded-xl border border-line bg-white p-5 lg:col-span-2">
        <div className="flex items-baseline justify-between">
          <h2 className="text-sm font-semibold">AI triage support</h2>
          <span className="text-xs text-ink-soft">Advisory only</span>
        </div>
        <div className="mt-4">
          <div className="text-xs text-ink-soft">Suggested urgency</div>
          <div className="mt-1">
            <UrgencyBadge urgency={patient.urgency} size="md" />
          </div>
          {reason && (
            <div
              className={`mt-3 rounded-lg px-3 py-2.5 text-sm ${
                patient.urgencySource === "danger_sign" ? "bg-urgent-soft text-urgent" : "bg-paper text-ink"
              }`}
            >
              <div className="text-xs opacity-80">Why this priority</div>
              <div className="mt-0.5 font-semibold">{reason.title}</div>
              <p className="mt-0.5 text-xs leading-relaxed">{reason.detail}</p>
            </div>
          )}
        </div>
        <div className="mt-5">
          <div className="text-xs text-ink-soft">Possible conditions</div>
          {conditions.length === 0 ? (
            <p className="mt-1 text-sm text-ink-soft">Not enough symptom detail yet.</p>
          ) : (
            <ul className="mt-2 space-y-2.5">
              {conditions.map((c) => (
                <li key={c.name}>
                  <div className="flex justify-between text-sm">
                    <span>{c.name}</span>
                    {c.pct !== null && <span className="tabular text-ink-soft">{c.pct.toFixed(0)}%</span>}
                  </div>
                  {c.pct !== null && (
                    <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-paper">
                      <div className="h-full rounded-full bg-brand-600" style={{ width: `${Math.min(c.pct, 100)}%` }} />
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <section className="rounded-xl border border-line bg-white p-5 lg:col-span-3">
        <div className="flex items-baseline justify-between">
          <h2 className="text-sm font-semibold">Lab findings</h2>
          {patient.labResults?.length > 0 && (
            <button onClick={() => setTab("labs")} className="text-xs font-medium text-brand-700 hover:underline">
              View all {patient.labResults.length} results
            </button>
          )}
        </div>
        {!patient.labResults?.length ? (
          <p className="mt-3 text-sm text-ink-soft">No lab report uploaded yet.</p>
        ) : abnormalLabs.length === 0 && uncheckedLabs.length === 0 ? (
          <p className="mt-3 inline-flex items-center gap-1.5 text-sm text-stable">
            <CheckCircle2 className="h-4 w-4" /> All {patient.labResults.length} values within reference range.
          </p>
        ) : (
          <ul className="mt-3 divide-y divide-line text-sm">
            {abnormalLabs.map((l, i) => (
              <li key={i} className="flex items-center justify-between py-2">
                <span>{l.test}</span>
                <span className="tabular">
                  <span className="font-semibold text-urgent">{l.value}</span>
                  <span className="ml-2 text-xs text-ink-soft">ref {l.range}</span>
                </span>
              </li>
            ))}
            {uncheckedLabs.map((l, i) => (
              <li key={`unchecked-${i}`} className="flex items-center justify-between gap-3 py-2">
                <span>{l.test}</span>
                <span className="text-xs font-semibold text-caution">Not confirmed, check the original report</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="rounded-xl border border-line bg-white p-5 lg:col-span-2">
        <h2 className="text-sm font-semibold">Clinical decision</h2>
        {patient.decision ? (
          <div className="mt-3 text-sm">
            <div className="font-medium">{patient.decision.diagnosis}</div>
            <div className="mt-0.5 text-ink-soft">{patient.decision.action}</div>
            <div className="mt-2 text-xs text-ink-soft">
              Sent {patient.decision.updatedAt}
              {patient.decision.doctorName ? ` by ${patient.decision.doctorName}` : ""}
            </div>
          </div>
        ) : (
          <>
            <p className="mt-3 text-sm text-ink-soft">No decision recorded yet.</p>
            <button
              onClick={() => setTab("decision")}
              className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-brand-700 px-3.5 py-2 text-sm font-semibold text-white hover:bg-brand-600"
            >
              <ClipboardCheck className="h-4 w-4" /> Write decision
            </button>
          </>
        )}
      </section>
    </div>
  );
}

function DecisionForm({
  patient,
  onSaved,
  onAuthFailure,
  onNotify,
}: {
  patient: Patient;
  onSaved: () => void;
  onAuthFailure: (err: unknown) => boolean;
  onNotify: (text: string) => Promise<boolean>;
}) {
  const existing: Decision | null = patient.decision;
  const [diagnosis, setDiagnosis] = useState(existing?.diagnosis || "");
  const [action, setAction] = useState(existing?.action || "Modify Prescription");
  const [notes, setNotes] = useState(existing?.notes || "");
  const [notify, setNotify] = useState(true);
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const suggestions = (patient.candidateConditions || []).map((c) => parseCondition(c).name);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setResult(null);
    try {
      const res = await doctorFetch("/api/decision", {
        method: "POST",
        body: JSON.stringify({ token: patient.token, diagnosis, action, notes }),
      });
      if (!res.ok) throw new Error("save");
      if (notify) {
        await onNotify("Your doctor has reviewed your case and sent your diagnosis and prescription. Please read it below.");
      }
      setResult({ ok: true, text: `Sent to ${patient.token}. The patient can see it on their portal now.` });
      onSaved();
    } catch (err) {
      if (!onAuthFailure(err)) setResult({ ok: false, text: "The decision was not saved. Check the server is running and try again." });
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-6 rounded-xl border border-line bg-white p-6">
      {existing && (
        <p className="rounded-lg bg-stable-soft px-4 py-2.5 text-sm text-stable">
          A decision was sent at {existing.updatedAt}. Saving again replaces it for the patient.
        </p>
      )}

      <div>
        <label htmlFor="diagnosis" className="mb-1.5 block text-sm font-medium">
          Final diagnosis
        </label>
        <input
          id="diagnosis"
          required
          list="diagnosis-suggestions"
          value={diagnosis}
          onChange={(e) => setDiagnosis(e.target.value)}
          placeholder="Type your diagnosis"
          className="w-full rounded-lg border border-line px-3.5 py-2.5 text-sm focus:border-brand-600 focus:outline-none"
        />
        <datalist id="diagnosis-suggestions">
          {suggestions.map((s) => (
            <option key={s} value={s} />
          ))}
        </datalist>
        {suggestions.length > 0 && (
          <p className="mt-1.5 text-xs text-ink-soft">AI suggestions are available in the field. Use them only if they match your assessment.</p>
        )}
      </div>

      <fieldset>
        <legend className="mb-2 text-sm font-medium">Treatment after lab review</legend>
        <div className="grid gap-2 md:grid-cols-3">
          {ACTIONS.map((a) => (
            <label
              key={a.value}
              className={`cursor-pointer rounded-lg border p-3.5 text-sm ${
                action === a.value ? "border-brand-600 bg-brand-50 ring-1 ring-brand-600" : "border-line hover:border-brand-200"
              }`}
            >
              <input
                type="radio"
                name="action"
                value={a.value}
                checked={action === a.value}
                onChange={() => setAction(a.value)}
                className="sr-only"
              />
              <span className="block font-medium">{a.value}</span>
              <span className="mt-0.5 block text-xs text-ink-soft">{a.hint}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <div>
        <label htmlFor="notes" className="mb-1.5 block text-sm font-medium">
          Prescription and instructions for the patient
        </label>
        <textarea
          id="notes"
          required
          rows={5}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          placeholder={"Medicine, dose and duration, e.g.\nTab. Paracetamol 500 mg, 1 tablet 3 times a day for 5 days\nFollow up after 1 week"}
          className="w-full rounded-lg border border-line px-3.5 py-2.5 text-sm leading-relaxed focus:border-brand-600 focus:outline-none"
        />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-4 border-t border-line pt-5">
        <label className="inline-flex items-center gap-2 text-sm text-ink-soft">
          <input
            type="checkbox"
            checked={notify}
            onChange={(e) => setNotify(e.target.checked)}
            className="h-4 w-4 accent-brand-700"
          />
          Also message the patient that their prescription is ready
        </label>
        <button
          type="submit"
          disabled={saving || !diagnosis.trim() || !notes.trim()}
          className="inline-flex items-center gap-2 rounded-lg bg-brand-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-600 disabled:opacity-50"
        >
          {saving && <Loader2 className="h-4 w-4 animate-spin" />}
          Approve and send to patient
        </button>
      </div>

      {result && (
        <p
          role="status"
          className={`rounded-lg px-4 py-2.5 text-sm ${result.ok ? "bg-stable-soft text-stable" : "bg-urgent-soft text-urgent"}`}
        >
          {result.text}
        </p>
      )}
    </form>
  );
}

/* ---------- small pieces ---------- */

function Row({ label, value, strong = false }: { label: string; value?: string; strong?: boolean }) {
  const pending = !value || value.startsWith("Awaiting");
  return (
    <div className="grid grid-cols-[110px_1fr] gap-4 py-2.5">
      <dt className="text-ink-soft">{label}</dt>
      <dd className={pending ? "text-ink-faint" : strong ? "font-medium" : ""}>{pending ? "Not reported yet" : value}</dd>
    </div>
  );
}

function EmptyPanel({ icon: Icon, text }: { icon: typeof Inbox; text: string }) {
  return (
    <div className="flex flex-col items-center rounded-xl border border-dashed border-line bg-white px-6 py-12 text-center">
      <Icon className="mb-3 h-7 w-7 text-ink-faint" />
      <p className="max-w-sm text-sm text-ink-soft">{text}</p>
    </div>
  );
}

function initials(name: string) {
  return name
    .replace(/^Dr\.?\s*/i, "")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join("");
}
