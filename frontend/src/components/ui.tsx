"use client";
import { useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, FileWarning, Send, Loader2 } from "lucide-react";
import type { ChatMessage, LabResult } from "../lib/api";
import { formatClock } from "../lib/api";

/* ---------- Brand ---------- */

export function BrandMark({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden="true">
      <rect width="32" height="32" rx="9" fill="#2449c2" />
      <path d="M13 7h6v6h6v6h-6v6h-6v-6H7v-6h6z" fill="#ffffff" />
      <path d="M7 16h5l2-3 3 6 2-3h6" fill="none" stroke="#14b8a6" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

export function Brand({ subtitle, inverted = false }: { subtitle?: string; inverted?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <BrandMark />
      <div className="leading-tight">
        <div className={`text-[15px] font-semibold ${inverted ? "text-white" : "text-ink"}`}>MedTriage</div>
        {subtitle && <div className={`text-xs ${inverted ? "text-brand-100" : "text-ink-soft"}`}>{subtitle}</div>}
      </div>
    </div>
  );
}

/* ---------- Triage urgency ---------- */

export type UrgencyLevel = "high" | "moderate" | "low" | "unknown";

export function urgencyLevel(urgency: string | undefined | null): UrgencyLevel {
  const u = (urgency || "").toLowerCase();
  if (u.includes("high") || u.includes("emergency") || u.includes("critical")) return "high";
  if (u.includes("moderate") || u.includes("medium")) return "moderate";
  if (u.includes("low") || u.includes("routine")) return "low";
  return "unknown";
}

export const urgencyStyles: Record<UrgencyLevel, { band: string; chip: string; dot: string; label: string }> = {
  high: { band: "bg-urgent", chip: "bg-urgent-soft text-urgent", dot: "bg-urgent", label: "High priority" },
  moderate: { band: "bg-caution", chip: "bg-caution-soft text-caution", dot: "bg-caution", label: "Moderate" },
  low: { band: "bg-stable", chip: "bg-stable-soft text-stable", dot: "bg-stable", label: "Low" },
  unknown: { band: "bg-line", chip: "bg-paper text-ink-soft", dot: "bg-ink-faint", label: "Not assessed" },
};

export function UrgencyBadge({ urgency, size = "sm" }: { urgency: string; size?: "sm" | "md" }) {
  const level = urgencyLevel(urgency);
  const s = urgencyStyles[level];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full font-semibold ${s.chip} ${
        size === "md" ? "px-3 py-1 text-sm" : "px-2 py-0.5 text-xs"
      }`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${s.dot}`} />
      {level === "unknown" && urgency ? urgency : s.label}
    </span>
  );
}

/* ---------- Lab results ---------- */

export function labTone(status: string | undefined) {
  const s = status || "";
  if (s.includes("Abnormal")) return "abnormal" as const;
  if (s.includes("Manual")) return "manual" as const;
  if (s === "Normal") return "normal" as const;
  return "manual" as const;
}

export function LabStatusBadge({ status }: { status: string }) {
  const tone = labTone(status);
  if (tone === "abnormal")
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-urgent-soft px-2.5 py-0.5 text-xs font-semibold text-urgent">
        <AlertTriangle className="h-3.5 w-3.5" /> {status}
      </span>
    );
  if (tone === "normal")
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-stable-soft px-2.5 py-0.5 text-xs font-medium text-stable">
        <CheckCircle2 className="h-3.5 w-3.5" /> Normal
      </span>
    );
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-caution-soft px-2.5 py-0.5 text-xs font-semibold text-caution">
      <FileWarning className="h-3.5 w-3.5" /> {status || "Check manually"}
    </span>
  );
}

export function LabTable({ results, showRange = true }: { results: LabResult[]; showRange?: boolean }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-line bg-white">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-line bg-paper text-xs text-ink-soft">
          <tr>
            <th className="px-4 py-2.5 font-medium">Test</th>
            <th className="px-4 py-2.5 font-medium">Result</th>
            {showRange && <th className="px-4 py-2.5 font-medium">Reference range</th>}
            <th className="px-4 py-2.5 font-medium">Status</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {results.map((lab, i) => {
            const tone = labTone(lab.status);
            return (
              <tr key={i} className={tone === "abnormal" ? "bg-urgent-soft/40" : undefined}>
                <td className="px-4 py-3 font-medium">{lab.test}</td>
                <td className={`tabular px-4 py-3 font-semibold ${tone === "abnormal" ? "text-urgent" : ""}`}>{lab.value}</td>
                {showRange && <td className="tabular px-4 py-3 text-ink-soft">{lab.range}</td>}
                <td className="px-4 py-3">
                  <LabStatusBadge status={lab.status} />
                  {lab.corrected && (
                    <div className="mt-1 text-[11px] text-ink-soft">Checked against range (AI read: {lab.aiStatus})</div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/* ---------- Doctor <-> patient messages ---------- */

export function MessageThread({
  messages,
  viewer,
  emptyText,
  className = "",
}: {
  messages: ChatMessage[];
  viewer: "doctor" | "patient";
  emptyText: string;
  className?: string;
}) {
  const endRef = useRef<HTMLDivElement>(null);
  const lastId = messages.length ? messages[messages.length - 1].id : 0;

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [lastId]);

  return (
    <div className={`overflow-y-auto px-5 py-4 ${className}`} aria-live="polite">
      {messages.length === 0 ? (
        <p className="mx-auto mt-10 max-w-xs text-center text-sm text-ink-soft">{emptyText}</p>
      ) : (
        <ol className="space-y-3">
          {messages.map((m) => {
            const mine = m.sender === viewer;
            return (
              <li key={m.id} className={`flex ${mine ? "justify-end" : "justify-start"}`}>
                <div className="max-w-[78%]">
                  <div
                    className={`whitespace-pre-wrap rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
                      mine ? "rounded-br-md bg-brand-700 text-white" : "rounded-bl-md border border-line bg-white text-ink"
                    }`}
                  >
                    {m.text}
                  </div>
                  <div className={`mt-1 text-[11px] text-ink-faint ${mine ? "text-right" : ""}`}>
                    {mine ? "You" : m.senderName}
                    {m.createdAt ? `, ${formatClock(m.createdAt)}` : ""}
                    {mine && m.read ? "  Seen" : ""}
                  </div>
                </div>
              </li>
            );
          })}
        </ol>
      )}
      <div ref={endRef} />
    </div>
  );
}

export function MessageComposer({
  onSend,
  placeholder,
  quickReplies = [],
  sendLabel = "Send",
}: {
  onSend: (text: string) => Promise<boolean>;
  placeholder: string;
  quickReplies?: string[];
  sendLabel?: string;
}) {
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);

  const send = async (text: string) => {
    const t = text.trim();
    if (!t || sending) return;
    setSending(true);
    const ok = await onSend(t);
    setSending(false);
    if (ok) setDraft("");
  };

  return (
    <div className="border-t border-line bg-white">
      {quickReplies.length > 0 && (
        <div className="flex gap-2 overflow-x-auto px-4 pt-3">
          {quickReplies.map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => setDraft(q)}
              className="whitespace-nowrap rounded-full border border-line px-3 py-1 text-xs text-ink-soft hover:border-brand-200 hover:bg-brand-50 hover:text-brand-800"
            >
              {q}
            </button>
          ))}
        </div>
      )}
      <form
        className="flex items-end gap-2 p-3"
        onSubmit={(e) => {
          e.preventDefault();
          send(draft);
        }}
      >
        <label className="sr-only" htmlFor="composer">
          Message
        </label>
        <textarea
          id="composer"
          rows={2}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send(draft);
            }
          }}
          placeholder={placeholder}
          className="flex-1 resize-none rounded-lg border border-line bg-white px-3 py-2 text-sm focus:border-brand-600 focus:outline-none"
        />
        <button
          type="submit"
          disabled={!draft.trim() || sending}
          className="inline-flex h-10 items-center gap-1.5 rounded-lg bg-brand-700 px-4 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-40"
        >
          {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
          {sendLabel}
        </button>
      </form>
    </div>
  );
}
