"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { Camera, ImagePlus, Loader2, RotateCcw, UploadCloud, X } from "lucide-react";

/** Largest side we send to the server. Keeps photos well under the backend's 4 MB limit. */
const MAX_SIDE = 2000;
const MAX_BYTES = 3.5 * 1024 * 1024;

function loadImage(blob: Blob): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      resolve(img);
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("not an image"));
    };
    img.src = url;
  });
}

/** Shrinks big photos and screenshots to a JPEG the server accepts. Small files pass through unchanged. */
export async function prepareImage(input: Blob, name = "lab-report.jpg"): Promise<File> {
  const file = input instanceof File ? input : new File([input], name, { type: input.type || "image/jpeg" });
  try {
    const img = await loadImage(file);
    const longest = Math.max(img.naturalWidth, img.naturalHeight);
    if (file.size <= MAX_BYTES && longest <= MAX_SIDE * 1.2) return file;
    const scale = Math.min(1, MAX_SIDE / longest);
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(img.naturalWidth * scale);
    canvas.height = Math.round(img.naturalHeight * scale);
    const ctx = canvas.getContext("2d");
    if (!ctx) return file;
    ctx.fillStyle = "#ffffff"; // transparent PNG screenshots become white, not black
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    const blob: Blob | null = await new Promise((res) => canvas.toBlob(res, "image/jpeg", 0.85));
    return blob ? new File([blob], name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }) : file;
  } catch {
    return file;
  }
}

type Props = {
  onFile: (file: File) => void;
  busy?: boolean;
  busyText?: string;
  disabled?: boolean;
  disabledText?: string;
  title?: string;
};

/**
 * Three ways to add a lab report photo:
 *  1. Take a photo with the camera (webcam on a laptop, back camera on a phone)
 *  2. Choose a file, or drag and drop it
 *  3. Paste an image with Ctrl+V / Cmd+V anywhere on the page
 */
export function LabImageInput({
  onFile,
  busy = false,
  busyText = "Reading the report. This can take 2 to 3 minutes",
  disabled = false,
  disabledText = "",
  title = "Add a photo of the report",
}: Props) {
  const fileRef = useRef<HTMLInputElement>(null);
  const phoneCameraRef = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);
  const [preview, setPreview] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [cameraOpen, setCameraOpen] = useState(false);

  const blocked = disabled || busy;

  const send = useCallback(
    async (blob: Blob | null | undefined, name?: string) => {
      if (!blob || blocked) return;
      if (blob.type && !blob.type.startsWith("image/")) {
        setNote("That file is not an image. Use a PNG or JPG photo of the report.");
        return;
      }
      setNote("");
      const file = await prepareImage(blob, name);
      setPreview((old) => {
        if (old) URL.revokeObjectURL(old);
        return URL.createObjectURL(file);
      });
      onFile(file);
    },
    [blocked, onFile]
  );

  // Ctrl+V / Cmd+V anywhere on the page
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const item = Array.from(e.clipboardData?.items || []).find((i) => i.kind === "file" && i.type.startsWith("image/"));
      if (!item) return; // plain text paste: leave it alone
      e.preventDefault();
      if (blocked) {
        setNote(disabled && disabledText ? disabledText : "Wait for the current report to finish.");
        return;
      }
      send(item.getAsFile(), "pasted-report.png");
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [blocked, disabled, disabledText, send]);

  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const openCamera = () => {
    if (blocked) return;
    const canUseWebcam = typeof navigator !== "undefined" && !!navigator.mediaDevices?.getUserMedia && window.isSecureContext;
    if (canUseWebcam) setCameraOpen(true);
    else phoneCameraRef.current?.click(); // phones on plain http: the OS camera via the file input
  };

  const fromInput = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    send(f);
  };

  return (
    <div>
      <input type="file" accept="image/*" ref={fileRef} onChange={fromInput} className="hidden" />
      <input type="file" accept="image/*" capture="environment" ref={phoneCameraRef} onChange={fromInput} className="hidden" />

      <button
        type="button"
        onClick={() => !blocked && fileRef.current?.click()}
        disabled={blocked}
        onDragOver={(e) => {
          e.preventDefault();
          if (!blocked) setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          send(e.dataTransfer.files?.[0]);
        }}
        className={`flex w-full flex-col items-center rounded-xl border-2 border-dashed px-4 py-8 text-center transition-colors disabled:cursor-not-allowed disabled:opacity-60 ${
          dragOver ? "border-brand-600 bg-brand-50" : "border-brand-200 bg-brand-50/50 hover:bg-brand-50"
        }`}
      >
        {busy ? (
          <Loader2 className="mb-2 h-8 w-8 animate-spin text-brand-700" />
        ) : (
          <UploadCloud className="mb-2 h-8 w-8 text-brand-700" />
        )}
        <span className="font-medium">{busy ? busyText : disabled && disabledText ? disabledText : title}</span>
        <span className="mt-1 text-xs text-ink-soft">
          Click to choose, drop a photo here, or press <kbd className="rounded border border-line bg-white px-1 font-sans">Ctrl</kbd>
          +<kbd className="rounded border border-line bg-white px-1 font-sans">V</kbd> to paste
        </span>
      </button>

      <div className="mt-3 grid grid-cols-2 gap-2">
        <button
          type="button"
          onClick={openCamera}
          disabled={blocked}
          className="inline-flex items-center justify-center gap-2 rounded-lg bg-brand-700 px-3 py-2.5 text-sm font-semibold text-white hover:bg-brand-600 disabled:opacity-50"
        >
          <Camera className="h-4 w-4" /> Take a photo
        </button>
        <button
          type="button"
          onClick={() => fileRef.current?.click()}
          disabled={blocked}
          className="inline-flex items-center justify-center gap-2 rounded-lg border border-line bg-white px-3 py-2.5 text-sm font-semibold hover:border-brand-200 hover:bg-brand-50 disabled:opacity-50"
        >
          <ImagePlus className="h-4 w-4" /> Choose file
        </button>
      </div>

      {note && <p className="mt-3 text-sm text-caution">{note}</p>}

      {preview && (
        <figure className="mt-4">
          <figcaption className="mb-1.5 text-xs text-ink-soft">Last image sent</figcaption>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={preview} alt="Lab report that was sent" className="max-h-40 rounded-lg border border-line object-contain" />
        </figure>
      )}

      {cameraOpen && (
        <CameraDialog
          onClose={() => setCameraOpen(false)}
          onCapture={(blob) => {
            setCameraOpen(false);
            send(blob, "camera-report.jpg");
          }}
          onUnavailable={(msg) => {
            setCameraOpen(false);
            setNote(msg);
            phoneCameraRef.current?.click();
          }}
        />
      )}
    </div>
  );
}

function CameraDialog({
  onClose,
  onCapture,
  onUnavailable,
}: {
  onClose: () => void;
  onCapture: (blob: Blob) => void;
  onUnavailable: (message: string) => void;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [ready, setReady] = useState(false);
  const [shot, setShot] = useState<{ blob: Blob; url: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false })
      .then((stream) => {
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          videoRef.current.play().catch(() => {});
        }
      })
      .catch((err: DOMException) => {
        onUnavailable(
          err?.name === "NotAllowedError"
            ? "Camera permission was blocked. Allow the camera in the browser, or choose a photo instead."
            : "No camera was found. Choose a photo of the report instead."
        );
      });
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => {
      cancelled = true;
      window.removeEventListener("keydown", onKey);
      streamRef.current?.getTracks().forEach((t) => t.stop());
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => () => {
    if (shot) URL.revokeObjectURL(shot.url);
  }, [shot]);

  const capture = () => {
    const v = videoRef.current;
    if (!v || !v.videoWidth) return;
    const canvas = document.createElement("canvas");
    canvas.width = v.videoWidth;
    canvas.height = v.videoHeight;
    canvas.getContext("2d")?.drawImage(v, 0, 0);
    canvas.toBlob((blob) => blob && setShot({ blob, url: URL.createObjectURL(blob) }), "image/jpeg", 0.9);
  };

  return (
    <div role="dialog" aria-modal="true" aria-label="Take a photo of the lab report" className="fixed inset-0 z-50 flex items-center justify-center bg-ink/70 p-4">
      <div className="w-full max-w-2xl overflow-hidden rounded-2xl bg-white">
        <div className="flex items-center justify-between border-b border-line px-5 py-3">
          <div>
            <h2 className="font-semibold">Take a photo of the report</h2>
            <p className="text-xs text-ink-soft">Fit the whole page in the frame, in good light.</p>
          </div>
          <button onClick={onClose} aria-label="Close camera" className="rounded-lg p-2 text-ink-soft hover:bg-paper hover:text-ink">
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="relative aspect-video bg-ink">
          {shot ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={shot.url} alt="Captured lab report" className="h-full w-full object-contain" />
          ) : (
            <video ref={videoRef} playsInline muted onLoadedData={() => setReady(true)} className="h-full w-full object-contain" />
          )}
          {!shot && !ready && (
            <div className="absolute inset-0 flex items-center justify-center text-sm text-white/80">
              <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Starting camera
            </div>
          )}
        </div>

        <div className="flex justify-end gap-2 px-5 py-4">
          {shot ? (
            <>
              <button
                onClick={() => setShot(null)}
                className="inline-flex items-center gap-2 rounded-lg border border-line px-4 py-2.5 text-sm font-semibold hover:bg-paper"
              >
                <RotateCcw className="h-4 w-4" /> Retake
              </button>
              <button
                onClick={() => onCapture(shot.blob)}
                className="rounded-lg bg-brand-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-600"
              >
                Use this photo
              </button>
            </>
          ) : (
            <button
              onClick={capture}
              disabled={!ready}
              className="inline-flex items-center gap-2 rounded-lg bg-brand-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-600 disabled:opacity-50"
            >
              <Camera className="h-4 w-4" /> Capture
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
