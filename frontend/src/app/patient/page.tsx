"use client";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  Clock,
  Send,
  MessageSquare,
  LogOut,
  Mic,
  MicOff,
  Volume2,
  Keyboard,
  Loader2,
  Stethoscope,
  FlaskConical,
  AlertTriangle,
} from "lucide-react";
import { API_BASE_URL, ChatMessage, Decision, LabResult, normaliseToken } from "../../lib/api";
import { Brand, LabTable, MessageComposer, MessageThread, UrgencyBadge } from "../../components/ui";
import { LabImageInput } from "../../components/lab-image-input";

type Tab = "intake" | "lab" | "doctor";
type Visit = { wait: number | null; position: number | null; urgency: string; emergency: boolean };
type IntakeMessage = { sender: "ai" | "patient"; text: string };

const IDLE_SECONDS = 12;

/** Edge fails with a "network" error on ur-PK but accepts ur-IN; Chrome accepts both. Tried in order. */
function speechLanguages() {
  return /\bEdg\//.test(navigator.userAgent) ? ["ur-IN", "ur-PK"] : ["ur-PK", "ur-IN"];
}

function speechErrorText(error: string) {
  switch (error) {
    case "not-allowed":
      return "The microphone is blocked. Click the lock icon next to the web address, allow the microphone, then tap the mic again.";
    case "audio-capture":
      return "No microphone was found. Connect one, or type instead.";
    case "no-speech":
      return "I didn't hear anything. Tap the mic and speak close to it.";
    default:
      return "Voice input isn't available right now. It needs an internet connection. Try again, or type instead.";
  }
}

export default function PatientPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center text-sm text-ink-soft">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Opening your portal
        </div>
      }
    >
      <PatientPortal />
    </Suspense>
  );
}

function PatientPortal() {
  const router = useRouter();
  const params = useSearchParams();
  const token = normaliseToken(params.get("token") || "");
  const code = (params.get("code") || "").trim().toUpperCase();

  useEffect(() => {
    if (!token) router.replace("/");
  }, [token, router]);

  const [tab, setTab] = useState<Tab>("intake");

  /* ---------- shared status (polled for every tab, drives badges) ---------- */
  const [labResults, setLabResults] = useState<LabResult[]>([]);
  const [decision, setDecision] = useState<Decision | null>(null);
  const [unread, setUnread] = useState(0);
  const [patientName, setPatientName] = useState("");
  const [accessError, setAccessError] = useState("");
  const [visit, setVisit] = useState<Visit>({ wait: null, position: null, urgency: "", emergency: false });

  useEffect(() => {
    if (!token) return;
    let opened = false;
    const fetchStatus = async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/api/patient/${encodeURIComponent(token)}?code=${encodeURIComponent(code)}`);
        const data = await res.json();
        if (res.status === 403 || res.status === 404) {
          setAccessError(data.detail || "This visit could not be opened.");
          clearInterval(t); // retrying a wrong code would only use up the allowed attempts
          return;
        }
        if (res.status === 429 && !opened) setAccessError(data.detail || "Too many wrong attempts. Try again later.");
        if (!res.ok) return;
        opened = true;
        setAccessError("");
        setVisit({
          wait: data.waitMins ?? null,
          position: data.queuePosition ?? null,
          urgency: data.urgency === "Awaiting triage" ? "" : data.urgency || "",
          emergency: data.urgencySource === "danger_sign",
        });
        if (data.name) setPatientName(data.name);
        setDecision(data.decision || null);
        setUnread(data.unreadMessages || 0);
        if (data.labResults?.length) setLabResults(data.labResults);
      } catch {}
    };
    const t = setInterval(fetchStatus, 4000);
    fetchStatus();
    return () => clearInterval(t);
  }, [token, code]);

  if (!token) return null;

  if (accessError) {
    return (
      <div className="flex min-h-screen items-center justify-center px-6">
        <div className="w-full max-w-sm rounded-2xl border border-line bg-white p-7 text-center">
          <Brand subtitle="Patient portal" />
          <h1 className="mt-6 text-lg font-semibold">We couldn&apos;t open this visit</h1>
          <p className="mt-2 text-sm text-ink-soft">{accessError}</p>
          <Link
            href="/"
            className="mt-6 inline-flex rounded-lg bg-brand-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-600"
          >
            Back to check-in
          </Link>
        </div>
      </div>
    );
  }

  const tabs: { key: Tab; label: string; icon: typeof Clock; badge?: number }[] = [
    { key: "intake", label: "Symptoms", icon: MessageSquare },
    { key: "lab", label: "Lab report", icon: FlaskConical },
    { key: "doctor", label: "Your doctor", icon: Stethoscope, badge: unread || undefined },
  ];

  return (
    <div className="min-h-screen">
      <header className="bg-brand-950 text-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-6 py-3">
          <Brand subtitle="Patient portal" inverted />
          <Link href="/" className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm text-brand-100 hover:bg-white/10 hover:text-white">
            <LogOut className="h-4 w-4" /> Check out
          </Link>
        </div>
        <div className="mx-auto flex max-w-6xl flex-wrap items-end justify-between gap-4 px-6 pb-0 pt-4">
          <div className="pb-5">
            <p className="text-sm text-brand-100">{patientName ? `${patientName}, your visit today` : "Your visit today"}</p>
            <p className="tabular mt-0.5 text-3xl font-semibold tracking-tight">Token {token}</p>
          </div>
          <nav className="flex gap-1 overflow-x-auto" role="tablist">
            {tabs.map(({ key, label, icon: Icon, badge }) => (
              <button
                key={key}
                role="tab"
                aria-selected={tab === key}
                onClick={() => setTab(key)}
                className={`inline-flex items-center gap-2 whitespace-nowrap rounded-t-xl px-4 py-3 text-sm font-medium ${
                  tab === key ? "bg-paper text-ink" : "text-brand-100 hover:bg-white/10 hover:text-white"
                }`}
              >
                <Icon className="h-4 w-4" />
                {label}
                {!!badge && (
                  <span className="tabular rounded-full bg-urgent px-1.5 text-[11px] font-semibold text-white">{badge}</span>
                )}
                {key === "doctor" && decision && !badge && (
                  <span className="h-2 w-2 rounded-full bg-accent" aria-label="Prescription ready" />
                )}
              </button>
            ))}
          </nav>
        </div>
      </header>

      {/* Stays on screen while scrolling, on every tab, until the doctor has reviewed the case */}
      {visit.emergency && !decision && (
        <div role="alert" className="sticky top-0 z-20 bg-urgent text-white shadow-md">
          <div className="mx-auto flex max-w-6xl items-start gap-3 px-6 py-4">
            <AlertTriangle className="mt-0.5 h-6 w-6 shrink-0" aria-hidden="true" />
            <div>
              <p className="text-lg font-semibold">Your case is marked URGENT. Tell a nurse or the reception desk now.</p>
              <p className="mt-0.5">Aapka case urgent mark ho gaya hai. Foran nurse ya reception ko batayein.</p>
            </div>
          </div>
        </div>
      )}

      <main className="mx-auto max-w-6xl px-6 py-6">
        {/* Intake stays mounted so the conversation survives tab switches */}
        <div hidden={tab !== "intake"}>
          <IntakeTab token={token} code={code} active={tab === "intake"} visit={visit} setVisit={setVisit} seen={!!decision} />
        </div>
        {tab === "lab" && <LabTab token={token} code={code} labResults={labResults} setLabResults={setLabResults} />}
        {tab === "doctor" && <DoctorTab token={token} code={code} decision={decision} onRead={() => setUnread(0)} />}
      </main>
    </div>
  );
}

/* ====================================================================== */
/*  Symptom intake with voice mode                                         */
/* ====================================================================== */

function IntakeTab({
  token,
  code,
  active,
  visit,
  setVisit,
  seen,
}: {
  token: string;
  code: string;
  active: boolean;
  visit: Visit;
  setVisit: (v: Visit) => void;
  seen: boolean;
}) {
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [messages, setMessages] = useState<IntakeMessage[]>([
    {
      sender: "ai",
      text: "Hello! Tell me what's bothering you today, how long it has been going on, and how bad it is. You can type or speak, in English or Urdu.",
    },
  ]);
  const [suggestions, setSuggestions] = useState<string[]>([
    "I have a high fever and chest pain",
    "It started last night",
    "The pain is severe, about 8 out of 10",
  ]);
  const [summary, setSummary] = useState({ type: "", duration: "", severity: "" });

  const [voiceMode, setVoiceMode] = useState(false);
  const [isListening, setIsListening] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [idleLeft, setIdleLeft] = useState(IDLE_SECONDS);
  const [autoVoice, setAutoVoice] = useState(true);
  const [voiceError, setVoiceError] = useState("");

  // Refs hold the live values for speech callbacks, which outlive the render that created them.
  const messagesRef = useRef(messages);
  const voiceModeRef = useRef(false);
  const loadingRef = useRef(false);
  const recognitionRef = useRef<any>(null);
  const sendRef = useRef<(text: string) => void>(() => {});
  const chatEndRef = useRef<HTMLDivElement>(null);

  const pushMessage = (m: IntakeMessage) => {
    messagesRef.current = [...messagesRef.current, m];
    setMessages(messagesRef.current);
  };

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ block: "end" });
  }, [messages.length]);

  const stopListening = useCallback(() => {
    recognitionRef.current?.stop();
    setIsListening(false);
  }, []);

  /** Stop at once and ignore anything still being recognised (leaving voice mode, the tab or the page). */
  const cancelListening = useCallback(() => {
    const recognition = recognitionRef.current;
    recognitionRef.current = null;
    recognition?.abort?.();
    setIsListening(false);
  }, []);

  const startListening = useCallback(() => {
    if (typeof window === "undefined") return;
    const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SR) {
      setVoiceError("Voice input isn't supported in this browser. Use Chrome or Edge, or type instead.");
      return;
    }
    const languages = speechLanguages();
    const listen = (attempt: number) => {
      const previous = recognitionRef.current;
      const recognition = new SR();
      recognitionRef.current = recognition;
      previous?.abort?.();
      const isCurrent = () => recognitionRef.current === recognition; // ignore events from an older attempt
      let settled = false; // a transcript arrived, or the reason for failing is already shown
      recognition.lang = languages[attempt];
      recognition.onstart = () => isCurrent() && setIsListening(true);
      recognition.onend = () => {
        if (!isCurrent()) return;
        setIsListening(false);
        if (!settled) setVoiceError(speechErrorText("no-speech")); // some browsers end silently
      };
      recognition.onerror = (event: { error: string }) => {
        if (!isCurrent() || event.error === "aborted") return;
        const languageProblem = event.error === "network" || event.error === "language-not-supported";
        if (languageProblem && attempt + 1 < languages.length) {
          listen(attempt + 1);
          return;
        }
        settled = true;
        setIsListening(false);
        setAutoVoice(false); // don't push the patient into voice mode when the mic isn't working
        setVoiceError(speechErrorText(event.error));
      };
      recognition.onresult = (event: any) => {
        if (!isCurrent()) return;
        const transcript = event.results[0][0].transcript;
        if (!transcript.trim()) return;
        settled = true;
        sendRef.current(transcript);
      };
      try {
        recognition.start();
      } catch {
        setIsListening(false);
        setVoiceError(speechErrorText(""));
      }
    };
    setVoiceError("");
    listen(0);
  }, []);

  const speak = useCallback(
    (text: string) => {
      if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = "hi-IN";
      u.rate = 0.95;
      u.onstart = () => setIsSpeaking(true);
      u.onend = () => {
        setIsSpeaking(false);
        if (voiceModeRef.current) startListening();
      };
      window.speechSynthesis.speak(u);
    },
    [startListening]
  );

  const send = async (raw: string) => {
    const text = raw.trim();
    if (!text || loadingRef.current) return;
    pushMessage({ sender: "patient", text });
    setInput("");
    setIdleLeft(IDLE_SECONDS);
    setAutoVoice(false); // the patient can communicate; don't force voice mode on them
    loadingRef.current = true;
    setIsLoading(true);

    try {
      const res = await fetch(`${API_BASE_URL}/api/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        // backend appends `message` itself, so send the history without it
        body: JSON.stringify({ token, code, message: text, history: messagesRef.current.slice(0, -1) }),
      });
      const data = await res.json();
      if (!res.ok) {
        pushMessage({ sender: "ai", text: `${data.detail || "Something went wrong."} You can also tell the reception desk.` });
        return;
      }
      const reply = data.reply || "Shukriya, mazeed batayein?";
      pushMessage({ sender: "ai", text: reply });
      if (data.suggestions?.length) setSuggestions(data.suggestions);
      if (data.summary) {
        setSummary((prev) => ({
          type: data.summary.type || prev.type,
          duration: data.summary.duration || prev.duration,
          severity: data.summary.severity || prev.severity,
        }));
      }
      if (data.triage) {
        setVisit({
          wait: data.triage.wait_mins,
          position: data.triage.queue_position,
          urgency: data.triage.urgency,
          emergency: !!data.triage.emergency,
        });
      }
      if (voiceModeRef.current) speak(reply);
    } catch {
      pushMessage({ sender: "ai", text: "I couldn't reach the server. Please send that again in a moment, or tell the reception desk." });
    } finally {
      loadingRef.current = false;
      setIsLoading(false);
    }
  };
  useEffect(() => {
    sendRef.current = send;
  });

  const enterVoiceMode = useCallback(
    (automatic: boolean) => {
      voiceModeRef.current = true;
      setVoiceMode(true);
      const intro = automatic
        ? "It looks like typing is hard right now. That's fine, just speak. Aap Urdu mein bhi bol sakte hain. What's bothering you today?"
        : "Okay, go ahead and speak. What's bothering you today?";
      pushMessage({ sender: "ai", text: intro });
      speak(intro);
    },
    [speak]
  );

  const leaveVoiceMode = () => {
    voiceModeRef.current = false;
    window.speechSynthesis?.cancel();
    cancelListening();
    setIsSpeaking(false);
    setVoiceMode(false);
    setAutoVoice(false);
  };

  // Idle countdown before offering voice mode
  useEffect(() => {
    if (!active || !autoVoice || voiceMode || isListening || input.trim() || isLoading) return;
    const t = setInterval(() => setIdleLeft((s) => Math.max(s - 1, 0)), 1000);
    return () => clearInterval(t);
  }, [active, autoVoice, voiceMode, isListening, input, isLoading]);

  useEffect(() => {
    if (idleLeft === 0 && autoVoice && !voiceModeRef.current && active) enterVoiceMode(true);
  }, [idleLeft, autoVoice, active, enterVoiceMode]);

  // Stop speech when leaving the tab or the page
  useEffect(() => {
    if (active) return;
    window.speechSynthesis?.cancel();
    recognitionRef.current?.abort?.();
  }, [active]);
  useEffect(
    () => () => {
      window.speechSynthesis?.cancel();
      recognitionRef.current?.abort?.();
    },
    []
  );

  const lastAi = [...messages].reverse().find((m) => m.sender === "ai")?.text || "";

  return (
    <div className="grid gap-6 lg:grid-cols-3">
      {/* -------- status column -------- */}
      <div className="space-y-6">
        <section className="relative overflow-hidden rounded-2xl bg-brand-900 p-6 text-white">
          <div className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full opacity-50 blur-2xl" style={{ background: "radial-gradient(circle, #2f5ce0 0%, transparent 70%)" }} aria-hidden="true" />
          <h2 className="relative text-sm text-brand-100">Estimated wait</h2>
          <div className="tabular mt-1 text-5xl font-semibold">
            {visit.wait !== null ? (
              <>
                {visit.wait}
                <span className="ml-1.5 text-xl font-medium text-brand-100">min</span>
              </>
            ) : (
              <span className="block pt-2 text-lg font-medium text-brand-100">{seen ? "Your doctor has reviewed your case" : "Shown after you describe your symptoms"}</span>
            )}
          </div>
          <dl className="mt-5 space-y-2 border-t border-white/15 pt-4 text-sm">
            <div className="flex justify-between">
              <dt className="text-brand-100">Position in queue</dt>
              <dd className="tabular font-semibold">{visit.position !== null ? visit.position : seen ? "Seen by doctor" : "Not yet"}</dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-brand-100">Priority</dt>
              <dd>{visit.urgency ? <UrgencyBadge urgency={visit.urgency} /> : <span className="text-brand-100">Being assessed</span>}</dd>
            </div>
          </dl>
          <p className="mt-4 text-xs leading-relaxed text-brand-100">
            If you feel worse while waiting, tell the reception desk or a nurse straight away.
          </p>
        </section>

        <section className="rounded-2xl border border-line bg-white p-5">
          <h2 className="text-sm font-semibold">What your doctor will see</h2>
          <dl className="mt-3 divide-y divide-line text-sm">
            {[
              ["Symptoms", summary.type],
              ["Duration", summary.duration],
              ["Severity", summary.severity],
            ].map(([label, value]) => {
              const empty = !value || value.startsWith("Awaiting");
              return (
                <div key={label} className="grid grid-cols-[90px_1fr] gap-3 py-2.5">
                  <dt className="text-ink-soft">{label}</dt>
                  <dd className={empty ? "text-ink-faint" : "font-medium"}>{empty ? "Not given yet" : value}</dd>
                </div>
              );
            })}
          </dl>
        </section>
      </div>

      {/* -------- conversation column -------- */}
      <section className="flex h-[620px] flex-col overflow-hidden rounded-2xl border border-line bg-white lg:col-span-2">
        <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-3">
          <div>
            <h2 className="font-semibold">Intake assistant</h2>
            <p className="text-xs text-ink-soft">
              {voiceMode
                ? "Voice conversation is on"
                : autoVoice
                ? `Switching to voice in ${idleLeft}s if you don't start typing`
                : "Type below, or tap the mic to speak"}
            </p>
          </div>
          {voiceMode ? (
            <button
              onClick={leaveVoiceMode}
              className="inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-2 text-sm font-medium hover:bg-paper"
            >
              <Keyboard className="h-4 w-4" /> Switch to typing
            </button>
          ) : (
            <button
              onClick={() => enterVoiceMode(false)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-700 px-3 py-2 text-sm font-semibold text-white hover:bg-brand-800"
            >
              <Mic className="h-4 w-4" /> Speak instead
            </button>
          )}
        </div>

        {voiceMode ? (
          <div className="flex flex-1 flex-col items-center justify-between bg-brand-900 p-8 text-center text-white">
            <p className="max-w-lg text-xl font-medium leading-relaxed">{lastAi}</p>

            <div className="flex flex-col items-center">
              <button
                onClick={isListening ? stopListening : startListening}
                disabled={isSpeaking || isLoading}
                aria-label={isListening ? "Stop listening" : "Start listening"}
                className={`flex h-28 w-28 items-center justify-center rounded-full transition-colors ${
                  isListening ? "bg-urgent ring-8 ring-urgent/30" : isSpeaking ? "bg-brand-600 ring-8 ring-white/10" : "bg-white text-brand-800 hover:bg-brand-50"
                }`}
              >
                {isSpeaking ? (
                  <Volume2 className="h-11 w-11 text-white" />
                ) : isListening ? (
                  <MicOff className="h-11 w-11 text-white" />
                ) : (
                  <Mic className="h-11 w-11" />
                )}
              </button>
              <p className="mt-4 text-sm text-brand-100" aria-live="polite">
                {isLoading
                  ? "Understanding what you said. This can take about a minute"
                  : isSpeaking
                  ? "The assistant is speaking"
                  : isListening
                  ? "Listening. Go ahead"
                  : "Tap the mic to speak"}
              </p>
              {voiceError && <p className="mt-2 max-w-sm text-sm text-caution-soft">{voiceError}</p>}
            </div>

            <div className="w-full border-t border-white/10 pt-4">
              <p className="mb-2 text-xs text-brand-200">Or tap a reply</p>
              <div className="flex flex-wrap justify-center gap-2">
                {suggestions.map((s) => (
                  <button
                    key={s}
                    onClick={() => send(s)}
                    className="rounded-full border border-white/20 px-3 py-1.5 text-sm text-white hover:bg-white/10"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          </div>
        ) : (
          <>
            <div className="flex-1 space-y-3 overflow-y-auto bg-paper px-5 py-4" aria-live="polite">
              {messages.map((m, i) => (
                <div key={i} className={`flex ${m.sender === "patient" ? "justify-end" : "justify-start"}`}>
                  <div
                    className={`max-w-[78%] rounded-2xl px-4 py-2.5 text-[15px] leading-relaxed ${
                      m.sender === "patient" ? "rounded-br-md bg-brand-700 text-white" : "rounded-bl-md border border-line bg-white"
                    }`}
                  >
                    {m.text}
                  </div>
                </div>
              ))}
              {isLoading && (
                <div className="inline-flex items-center gap-2 text-sm text-ink-soft">
                  <Loader2 className="h-4 w-4 animate-spin" /> The assistant is typing. This can take about a minute
                </div>
              )}
              <div ref={chatEndRef} />
            </div>

            {suggestions.length > 0 && (
              <div className="flex gap-2 overflow-x-auto border-t border-line px-4 pt-3">
                {suggestions.map((s) => (
                  <button
                    key={s}
                    onClick={() => send(s)}
                    disabled={isLoading}
                    className="whitespace-nowrap rounded-full border border-line px-3 py-1 text-sm text-ink-soft hover:border-brand-200 hover:bg-brand-50 hover:text-brand-800 disabled:opacity-50"
                  >
                    {s}
                  </button>
                ))}
              </div>
            )}

            <form
              className="flex items-center gap-2 p-3"
              onSubmit={(e) => {
                e.preventDefault();
                send(input);
              }}
            >
              <button
                type="button"
                onClick={isListening ? stopListening : startListening}
                aria-label={isListening ? "Stop listening" : "Dictate"}
                className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-lg ${
                  isListening ? "bg-urgent text-white" : "bg-paper text-ink hover:bg-brand-50"
                }`}
              >
                {isListening ? <MicOff className="h-5 w-5" /> : <Mic className="h-5 w-5" />}
              </button>
              <label htmlFor="intake-input" className="sr-only">
                Describe your symptoms
              </label>
              <input
                id="intake-input"
                value={input}
                onChange={(e) => {
                  setInput(e.target.value);
                  setIdleLeft(IDLE_SECONDS);
                }}
                placeholder="Describe your symptoms in English or Urdu"
                className="h-11 flex-1 rounded-lg border border-line px-3.5 text-[15px] focus:border-brand-600 focus:outline-none"
              />
              <button
                type="submit"
                disabled={isLoading || !input.trim()}
                className="inline-flex h-11 items-center gap-1.5 rounded-lg bg-brand-700 px-4 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-40"
              >
                <Send className="h-4 w-4" /> Send
              </button>
            </form>
            {voiceError && <p className="px-4 pb-3 text-sm text-caution">{voiceError}</p>}
          </>
        )}
      </section>
    </div>
  );
}

/* ====================================================================== */
/*  Lab report upload                                                       */
/* ====================================================================== */

function LabTab({
  token,
  code,
  labResults,
  setLabResults,
}: {
  token: string;
  code: string;
  labResults: LabResult[];
  setLabResults: (r: LabResult[]) => void;
}) {
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const [justUploaded, setJustUploaded] = useState(false);

  const uploadFile = async (file: File) => {
    setUploading(true);
    setError("");
    setJustUploaded(false);
    const form = new FormData();
    form.append("token", token);
    form.append("code", code);
    form.append("file", file);
    try {
      const res = await fetch(`${API_BASE_URL}/api/ocr-lab`, { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) {
        setError(data.detail || "The report couldn't be read. Try again with a clearer photo.");
        return;
      }
      setLabResults(data.labResults || []);
      setJustUploaded(true);
    } catch {
      setError("Couldn't reach the server. Try again in a moment.");
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="grid gap-6 lg:grid-cols-[360px_1fr]">
      <section className="h-fit rounded-2xl border border-line bg-white p-6">
        <h2 className="font-semibold">Upload your lab report</h2>
        <p className="mt-1 text-sm text-ink-soft">
          Take a clear photo with the whole page in frame. The values are read automatically and sent to your doctor.
        </p>
        <div className="mt-5">
          <LabImageInput onFile={uploadFile} busy={uploading} busyText="Reading your report. This can take 2 to 3 minutes" />
        </div>
        {error && (
          <p role="alert" className="mt-4 flex gap-2 rounded-lg bg-urgent-soft px-3.5 py-2.5 text-sm text-urgent">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /> {error}
          </p>
        )}
        {justUploaded && !error && (
          <p role="status" className="mt-4 rounded-lg bg-stable-soft px-3.5 py-2.5 text-sm text-stable">
            Your report has been sent to your doctor.
          </p>
        )}
      </section>

      <section>
        {labResults.length ? (
          <>
            <h2 className="mb-3 font-semibold">Your results</h2>
            <LabTable results={labResults} />
            <p className="mt-3 text-xs text-ink-soft">
              Values marked in red are outside the normal range. Your doctor will explain what they mean.
            </p>
          </>
        ) : (
          <div className="flex h-full min-h-48 items-center justify-center rounded-2xl border border-dashed border-line bg-white p-8 text-center text-sm text-ink-soft">
            Your results will appear here after you upload a report.
          </div>
        )}
      </section>
    </div>
  );
}

/* ====================================================================== */
/*  Doctor: prescription + direct messages                                  */
/* ====================================================================== */

function DoctorTab({
  token,
  code,
  decision,
  onRead,
}: {
  token: string;
  code: string;
  decision: Decision | null;
  onRead: () => void;
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);

  useEffect(() => {
    const load = async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/api/patient/${encodeURIComponent(token)}/messages?mark_read=true&code=${encodeURIComponent(code)}`);
        const data = await res.json();
        setMessages(data.messages || []);
        onRead();
      } catch {}
    };
    load();
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, code]);

  const reply = async (text: string) => {
    try {
      const res = await fetch(`${API_BASE_URL}/api/patient/${encodeURIComponent(token)}/messages?code=${encodeURIComponent(code)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      if (!res.ok) return false;
      const data = await res.json();
      setMessages((prev) => [...prev, data.message]);
      return true;
    } catch {
      return false;
    }
  };

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
      <section className="h-fit rounded-2xl border border-line bg-white p-6">
        <h2 className="font-semibold">Your prescription</h2>
        {decision ? (
          <div className="mt-4 space-y-4 text-sm">
            <div>
              <div className="text-ink-soft">Diagnosis</div>
              <div className="mt-0.5 text-base font-semibold">{decision.diagnosis}</div>
            </div>
            <div>
              <div className="text-ink-soft">Treatment plan</div>
              <div className="mt-0.5 font-medium">{decision.action}</div>
            </div>
            <div>
              <div className="text-ink-soft">Medicine and instructions</div>
              <p className="mt-1.5 whitespace-pre-wrap rounded-lg border border-brand-100 bg-brand-50 p-4 leading-relaxed">
                {decision.notes}
              </p>
            </div>
            <p className="text-xs text-ink-soft">
              {decision.doctorName ? `${decision.doctorName}, ` : ""}
              {decision.updatedAt}
            </p>
          </div>
        ) : (
          <p className="mt-3 text-sm leading-relaxed text-ink-soft">
            Your doctor hasn't reviewed your case yet. Your diagnosis and prescription will appear here as soon as they do.
          </p>
        )}
        <p className="mt-6 border-t border-line pt-4 text-xs text-ink-soft">
          Only your doctor decides your diagnosis and medicine. The AI assistant only helps collect information.
        </p>
      </section>

      <section className="flex h-[560px] flex-col overflow-hidden rounded-2xl border border-line bg-paper">
        <div className="border-b border-line bg-white px-5 py-3">
          <h2 className="font-semibold">Messages with your doctor</h2>
          <p className="text-xs text-ink-soft">Your doctor can send you instructions here, and you can reply.</p>
        </div>
        <MessageThread
          messages={messages}
          viewer="patient"
          emptyText="No messages yet. Messages from your doctor will appear here."
          className="flex-1"
        />
        <MessageComposer onSend={reply} placeholder="Write a reply to your doctor" />
      </section>
    </div>
  );
}
