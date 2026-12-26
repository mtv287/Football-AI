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
        className={`flex flex-col items-center justify-center rounded-[10px] border border-dashed px-6 py-9 text-center transition-colors duration-150 ${
          dragging
            ? "border-emerald-500/60 bg-emerald-500/10"
            : "border-[#303b4a] bg-[#0d1015] hover:border-[#415064] hover:bg-[#101318]"
        }`}
      >
        <div className="flex h-10 w-10 items-center justify-center rounded-md border border-[#232b36] bg-[#161b22] text-emerald-400">
          {uploading ? (
            <Film className="h-5 w-5 animate-pulse motion-reduce:animate-none" />
          ) : (
            <UploadCloud className="h-5 w-5" />
          )}
        </div>
        <h2 className="mt-3.5 text-sm font-semibold text-slate-100">
          {uploading ? `Uploading ${selectedName ?? "video"}...` : t.videos.dropTitle}
        </h2>
        <p className="mt-1 font-mono text-[11px] text-[#788496]">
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
          className="mt-4 inline-flex items-center gap-2 rounded-md bg-emerald-500 px-4 py-2 text-xs font-semibold text-[#04130a] transition-colors duration-150 hover:bg-emerald-400 disabled:opacity-50"
        >
          <UploadCloud className="h-3.5 w-3.5" />
          {uploading ? `Uploading (${progress}%)` : t.videos.chooseFile}
        </button>

        {uploading ? (
          <div className="mt-5 w-full max-w-md space-y-2">
            <ProgressBar value={progress} tone="emerald" label="Video upload progress" />
            <div className="flex items-center justify-between gap-2">
              <p className="font-mono text-[11px] text-[#9ca8b8] tabular-nums">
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
