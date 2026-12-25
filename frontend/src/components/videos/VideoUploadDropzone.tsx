"use client";

import { useEffect, useRef, useState } from "react";
import { Film, UploadCloud } from "lucide-react";
import { isAbortError, uploadVideo } from "@/lib/api";
import { ALLOWED_VIDEO_EXTENSIONS, formatBytes, validateVideoFile } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { VideoResponse } from "@/lib/types";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { ProgressBar } from "@/components/ui/ProgressBar";

interface VideoUploadDropzoneProps {
  onUploaded: (video: VideoResponse) => void;
}

export function VideoUploadDropzone({ onUploaded }: VideoUploadDropzoneProps) {
  const { t } = useI18n();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [selectedName, setSelectedName] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    return () => {
      controllerRef.current?.abort();
    };
  }, []);

  const handleFile = async (file: File | undefined) => {
    if (!file || uploading) return;
    const validationError = validateVideoFile(file);
    if (validationError) {
      setError(validationError);
      return;
    }
    const controller = new AbortController();
    controllerRef.current = controller;
    setError(null);
    setSelectedName(`${file.name} (${formatBytes(file.size)})`);
    setUploading(true);
    setProgress(0);
    try {
      const created = await uploadVideo(file, {
        onProgress: (pct) => setProgress(pct),
        signal: controller.signal,
      });
      if (!controller.signal.aborted) {
        onUploaded(created);
        setSelectedName(null);
        if (inputRef.current) inputRef.current.value = "";
      }
    } catch (err) {
      if (isAbortError(err)) return;
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      if (!controller.signal.aborted) {
        setUploading(false);
      }
      if (controllerRef.current === controller) {
        controllerRef.current = null;
      }
    }
  };

  return (
    <div className="space-y-3">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          if (!uploading) setDragging(true);
        }}
        onDragLeave={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
            setDragging(false);
          }
        }}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          if (uploading) return;
          void handleFile(e.dataTransfer.files[0]);
        }}
        className={`liquid-glass flex flex-col items-center justify-center rounded-3xl p-10 text-center transition-all duration-200 ${
          dragging
            ? "border-emerald-400/50 bg-emerald-400/[0.08]"
            : "hover:bg-white/[0.06]"
        }`}
      >
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-white/[0.1] bg-white/[0.06] text-emerald-300 shadow-[inset_0_1px_0_0_rgba(255,255,255,0.14)]">
          {uploading ? (
            <Film className="h-6 w-6 animate-pulse motion-reduce:animate-none" />
          ) : (
            <UploadCloud className="h-6 w-6" />
          )}
        </div>
        <h2 className="mt-4 text-sm font-semibold text-zinc-100">
          {uploading ? `Uploading ${selectedName ?? "video"}...` : t.videos.dropTitle}
        </h2>
        <p className="mt-1 text-xs text-zinc-400">
          {ALLOWED_VIDEO_EXTENSIONS.join(", ").toUpperCase()} · Max 250 MB · Magic-byte &amp; ffprobe verified
        </p>

        <input
          ref={inputRef}
          type="file"
          accept={ALLOWED_VIDEO_EXTENSIONS.join(",")}
          disabled={uploading}
          aria-label="Select match video file"
          onChange={(e) => void handleFile(e.target.files?.[0])}
          className="sr-only"
        />
        <button
          type="button"
          disabled={uploading}
          onClick={() => inputRef.current?.click()}
          className="mt-5 inline-flex items-center gap-2 rounded-full bg-emerald-400 px-5 py-2 text-xs font-semibold text-zinc-950 shadow-[0_0_24px_-4px_rgba(52,211,153,0.45)] transition-all duration-200 hover:bg-emerald-300 active:scale-[0.98] disabled:opacity-50 motion-reduce:active:scale-100"
        >
          <UploadCloud className="h-4 w-4" />
          {uploading ? `Uploading (${progress}%)` : t.videos.chooseFile}
        </button>

        {uploading ? (
          <div className="mt-5 w-full max-w-md space-y-2">
            <ProgressBar value={progress} tone="emerald" label="Video upload progress" />
            <div className="flex items-center justify-between gap-2">
              <p className="text-[11px] text-zinc-400 tabular-nums">
                {progress < 100
                  ? `${progress}% transferred`
                  : "Running ffprobe & SHA-256 verification..."}
              </p>
              <button
                type="button"
                onClick={() => {
                  controllerRef.current?.abort();
                  setUploading(false);
                  setSelectedName(null);
                  setProgress(0);
                }}
                className="text-[11px] font-medium text-rose-300 hover:underline"
              >
                {t.common.cancel}
              </button>
            </div>
          </div>
        ) : null}
      </div>

      {error ? <ErrorBanner title="Video Upload Error" message={error} /> : null}
    </div>
  );
}
