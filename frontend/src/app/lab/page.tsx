"use client";
import { useState } from "react";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, ArrowLeft } from "lucide-react";
import { API_BASE_URL, AuthError, LabResult, doctorFetch, normaliseToken } from "../../lib/api";
import { Brand, LabTable, labTone } from "../../components/ui";
import { LabImageInput } from "../../components/lab-image-input";

export default function LabDeskPage() {
  const [token, setToken] = useState("");
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const [needsSignIn, setNeedsSignIn] = useState(false);
  const [result, setResult] = useState<{ token: string; labs: LabResult[] } | null>(null);

  const cleanToken = normaliseToken(token);

  const uploadFile = async (file: File) => {
    if (!cleanToken) return;
    setUploading(true);
    setError("");
    setResult(null);
    const form = new FormData();
    form.append("token", cleanToken);
    form.append("file", file);
    try {
      const res = await doctorFetch("/api/ocr-lab", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) {
        setError(data.detail || "The report could not be read. Upload a clearer image.");
        return;
      }
      setResult({ token: cleanToken, labs: data.labResults || [] });
    } catch (err) {
      if (err instanceof AuthError) {
        setNeedsSignIn(true);
        return;
      }
      setError(`Can't reach the MedTriage server at ${API_BASE_URL}. Make sure the backend is running.`);
    } finally {
      setUploading(false);
    }
  };

  const abnormal = result ? result.labs.filter((l) => labTone(l.status) === "abnormal").length : 0;
  const manual = result ? result.labs.filter((l) => labTone(l.status) === "manual").length : 0;

  return (
    <div className="min-h-screen">
      <header className="bg-brand-950 text-white">
        <div className="mx-auto flex h-16 max-w-4xl items-center justify-between px-6">
          <Brand subtitle="Lab desk" inverted />
          <Link href="/" className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm text-brand-100 hover:bg-white/10 hover:text-white">
            <ArrowLeft className="h-4 w-4" /> Patient check-in
          </Link>
        </div>
      </header>

      <main className="mx-auto max-w-4xl px-6 py-10">
        <h1 className="text-2xl font-semibold">Upload a lab report</h1>
        <p className="mt-1.5 max-w-xl text-sm text-ink-soft">
          Enter the patient&apos;s token, then choose a photo or scan of the report. Values are read automatically, checked
          against their reference ranges, and sent to the doctor&apos;s queue.
        </p>

        <div className="mt-8 grid gap-6 md:grid-cols-[260px_1fr]">
          <div>
            <label htmlFor="lab-token" className="mb-1.5 block text-sm font-medium">
              Patient token
            </label>
            <input
              id="lab-token"
              value={token}
              onChange={(e) => setToken(e.target.value.toUpperCase())}
              placeholder="T-104"
              autoComplete="off"
              className="tabular w-full rounded-lg border border-line bg-white px-3.5 py-2.5 text-lg font-semibold focus:border-brand-600 focus:outline-none"
            />
          </div>

          <div>
            <span className="mb-1.5 block text-sm font-medium">Report image</span>
            <LabImageInput
              onFile={uploadFile}
              busy={uploading}
              disabled={!cleanToken}
              disabledText="Enter the patient's token first"
              title={cleanToken ? `Add the report for ${cleanToken}` : "Add a photo of the report"}
            />
          </div>
        </div>

        {needsSignIn && (
          <p role="alert" className="mt-6 rounded-lg bg-caution-soft px-4 py-3 text-sm text-caution">
            Only hospital staff can upload from the lab desk.{" "}
            <Link href="/doctor/login?next=/lab" className="font-semibold underline">
              Sign in as staff
            </Link>{" "}
            and try again.
          </p>
        )}

        {error && (
          <p role="alert" className="mt-6 flex gap-2 rounded-lg bg-urgent-soft px-4 py-3 text-sm text-urgent">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /> {error}
          </p>
        )}

        {result && (
          <section className="mt-8">
            <p role="status" className="mb-4 flex items-start gap-2 rounded-lg bg-stable-soft px-4 py-3 text-sm text-stable">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                Sent to the doctor for {result.token}: {result.labs.length} values read
                {abnormal > 0 && `, ${abnormal} outside the reference range`}
                {manual > 0 && `, ${manual} need checking against the paper report`}.
              </span>
            </p>
            <LabTable results={result.labs} />
          </section>
        )}
      </main>
    </div>
  );
}
