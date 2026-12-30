import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { api, ApiError, PROXY_TOO_LARGE } from "../api";
import { describeError } from "../apiErrors";
import { useToast } from "./ToastContext";

const VIDEO_EXTS = new Set([".mp4", ".mkv", ".webm", ".m4v", ".mov"]);
const VIDEO_TYPES = [...VIDEO_EXTS].join(", ");

function isVideoFile(file: File): boolean {
  const name = file.name.toLowerCase();
  const dot = name.lastIndexOf(".");
  if (dot < 0) return false;
  return VIDEO_EXTS.has(name.slice(dot));
}

export interface UploadItem {
  id: string;
  name: string;
  size: number;
  pct: number;
  status: "queued" | "uploading" | "done" | "error";
  error?: string;
  /** The reverse proxy refused it, not Horde. */
  byProxy?: boolean;
}

interface ImportUploadContextValue {
  uploads: UploadItem[];
  /** False again once every file chosen together has been sent or has failed. */
  uploading: boolean;
  uploadFiles: (files: File[]) => Promise<void>;
  dismissUpload: (id: string) => void;
}

const ImportUploadContext = createContext<ImportUploadContextValue | null>(
  null
);

/** The uploads of the Import page. They go on while other pages are open, so
 *  they are kept here, where coming back to Import finds them. */
export function ImportUploadProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const { showToast, showError } = useToast();
  const [uploads, setUploads] = useState<UploadItem[]>([]);
  const [uploading, setUploading] = useState(false);
  const uploadingRef = useRef(false);

  // Closing or reloading the tab would end the upload: let the browser ask.
  useEffect(() => {
    if (!uploading) return;
    const ask = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = true; // Chrome before 119
    };
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [uploading]);

  const uploadFiles = useCallback(
    async (files: File[]) => {
      const videos = files.filter(isVideoFile);
      if (videos.length === 0) {
        showToast(`No supported video files (${VIDEO_TYPES})`);
        return;
      }
      if (uploadingRef.current) {
        showToast("Wait for the current upload to finish");
        return;
      }
      const skipped = files.filter((f) => !isVideoFile(f)).map((f) => f.name);
      const leftOut: UploadItem[] = [];
      if (skipped.length > 0) {
        const one = skipped.length === 1;
        const only = `Only ${VIDEO_TYPES} files can be imported.`;
        leftOut.push({
          id: `${Date.now()}-left-out`,
          name: one ? skipped[0] : `${skipped.length} files`,
          size: 0,
          pct: 0,
          status: "error",
          error: one ? only : `${only} Left out: ${skipped.join(", ")}`,
        });
        showError(
          `Could not upload ${one ? `“${skipped[0]}”` : `${skipped.length} files`}`,
          { key: "upload" }
        );
      }
      uploadingRef.current = true;
      setUploading(true);
      const batch: UploadItem[] = videos.map((f, i) => ({
        id: `${Date.now()}-${i}-${f.name}`,
        name: f.name,
        size: f.size,
        pct: 0,
        status: "queued" as const,
      }));
      // What failed stays until it is dismissed or tried again.
      setUploads((prev) => [
        ...prev.filter(
          (u) => u.status === "error" && !videos.some((f) => f.name === u.name)
        ),
        ...leftOut,
        ...batch,
      ]);

      for (let i = 0; i < videos.length; i++) {
        const file = videos[i];
        const id = batch[i].id;
        const change = (to: Partial<UploadItem>) =>
          setUploads((prev) =>
            prev.map((u) => (u.id === id ? { ...u, ...to } : u))
          );
        change({ status: "uploading" });
        try {
          await api.uploadImportVideo(file, (pct) => change({ pct }));
          change({ status: "done", pct: 100 });
        } catch (err) {
          change({
            status: "error",
            error: describeError(err, "Upload failed"),
            byProxy: err instanceof ApiError && err.code === PROXY_TOO_LARGE,
          });
          showError(`Could not upload “${file.name}”`, { key: "upload" });
        }
      }

      uploadingRef.current = false;
      setUploading(false);
      window.setTimeout(() => {
        setUploads((prev) =>
          prev.every((u) => u.status === "done" || u.status === "error")
            ? prev.filter((u) => u.status === "error")
            : prev
        );
      }, 2500);
    },
    [showError, showToast]
  );

  const dismissUpload = useCallback(
    (id: string) => setUploads((prev) => prev.filter((u) => u.id !== id)),
    []
  );

  const value = useMemo(
    () => ({ uploads, uploading, uploadFiles, dismissUpload }),
    [uploads, uploading, uploadFiles, dismissUpload]
  );
  return (
    <ImportUploadContext.Provider value={value}>
      {children}
    </ImportUploadContext.Provider>
  );
}

export function useImportUploads(): ImportUploadContextValue {
  const ctx = useContext(ImportUploadContext);
  if (!ctx)
    throw new Error(
      "useImportUploads must be used within ImportUploadProvider"
    );
  return ctx;
}
