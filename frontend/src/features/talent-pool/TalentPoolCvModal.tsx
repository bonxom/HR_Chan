import { useEffect, useRef, useState } from "react";
import { Download, ExternalLink, FileText, Mail, Phone, User } from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { formatCompanyDate } from "@/features/applications/format";
import { Button } from "@/shared/components/ui/Button";
import { Modal } from "@/shared/components/ui/Modal";
import { showToast } from "@/shared/components/ui/Toast";
import { describeTalentPoolError, downloadTalentPoolCv, getTalentPoolCvPreview } from "./api";
import type { TalentPoolItem } from "./types";

const PDF_MIME = "application/pdf";

type PreviewState =
  | { kind: "pdf"; url: string; filename: string }
  | { kind: "text"; filename: string; text: string; isTruncated: boolean };

function normalizeMime(mime: string | null | undefined): string {
  return mime ? mime.split(";")[0].trim().toLowerCase() : "";
}

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

interface TalentPoolCvModalProps {
  candidate: TalentPoolItem;
  onClose: () => void;
}

export function TalentPoolCvModal({ candidate, onClose }: TalentPoolCvModalProps) {
  const { authorized } = useAuth();
  const [preview, setPreview] = useState<PreviewState | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);

  const blobUrlRef = useRef<string | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (blobUrlRef.current) {
        URL.revokeObjectURL(blobUrlRef.current);
        blobUrlRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);

    const load = async () => {
      try {
        const mime = normalizeMime(candidate.cvMimeType);
        if (mime === PDF_MIME) {
          const { blob, filename } = await authorized((token) =>
            downloadTalentPoolCv(token, candidate.candidateId),
          );
          if (cancelled || !mountedRef.current) return;
          const url = URL.createObjectURL(blob);
          if (blobUrlRef.current) URL.revokeObjectURL(blobUrlRef.current);
          blobUrlRef.current = url;
          setPreview({ kind: "pdf", url, filename });
        } else {
          const extracted = await authorized((token) =>
            getTalentPoolCvPreview(token, candidate.candidateId),
          );
          if (cancelled || !mountedRef.current) return;
          setPreview({
            kind: "text",
            filename: extracted.filename,
            text: extracted.text,
            isTruncated: extracted.isTruncated,
          });
        }
      } catch (err) {
        if (!cancelled && mountedRef.current) {
          setError(describeTalentPoolError(err));
        }
      } finally {
        if (!cancelled && mountedRef.current) {
          setLoading(false);
        }
      }
    };

    void load();
    return () => {
      cancelled = true;
    };
  }, [authorized, candidate.candidateId, candidate.cvMimeType]);

  const handleDownload = async () => {
    if (downloading) return;
    setDownloading(true);
    try {
      const { blob, filename } = await authorized((token) =>
        downloadTalentPoolCv(token, candidate.candidateId),
      );
      saveBlob(blob, filename);
    } catch (err) {
      showToast({ type: "error", message: describeTalentPoolError(err) });
    } finally {
      if (mountedRef.current) setDownloading(false);
    }
  };

  return (
    <Modal
      isOpen
      onClose={onClose}
      title={`CV ứng viên: ${candidate.fullName}`}
      subtitle={candidate.jobTitle ? `Vị trí đã ứng tuyển: ${candidate.jobTitle}` : undefined}
      maxWidth="4xl"
    >
      <div className="space-y-4">
        <div className="p-3.5 bg-slate-50 border border-slate-200 rounded-xl flex flex-wrap items-center justify-between gap-3 text-xs">
          <div className="flex flex-wrap items-center gap-4 text-slate-700">
            <span className="font-semibold flex items-center gap-1.5">
              <User className="w-3.5 h-3.5 text-slate-400" /> {candidate.fullName}
            </span>
            <span className="flex items-center gap-1.5">
              <Mail className="w-3.5 h-3.5 text-slate-400" /> {candidate.email}
            </span>
            <span className="flex items-center gap-1.5">
              <Phone className="w-3.5 h-3.5 text-slate-400" /> {candidate.phone}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-slate-500">Lưu đến {formatCompanyDate(candidate.expiresAt)}</span>
            <Button
              variant="outline"
              size="sm"
              isLoading={downloading}
              onClick={() => void handleDownload()}
              leftIcon={<Download className="w-3.5 h-3.5" />}
            >
              Tải CV
            </Button>
          </div>
        </div>

        {loading && <p className="py-10 text-center text-sm text-slate-500">Đang tải bản xem trước CV...</p>}

        {!loading && error && (
          <div role="alert" className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700">
            {error}
          </div>
        )}

        {!loading && preview?.kind === "pdf" && (
          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs text-slate-500">
              <span className="flex items-center gap-1.5 font-medium">
                <FileText className="w-3.5 h-3.5" /> {preview.filename}
              </span>
              <a
                href={preview.url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 font-semibold text-emerald-700 hover:underline"
              >
                Mở tab mới <ExternalLink className="w-3.5 h-3.5" />
              </a>
            </div>
            <iframe
              title="Xem trước CV"
              src={preview.url}
              className="w-full h-[65vh] rounded-xl border border-slate-200 bg-white"
            />
          </div>
        )}

        {!loading && preview?.kind === "text" && (
          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs text-slate-500">
              <span className="flex items-center gap-1.5 font-medium">
                <FileText className="w-3.5 h-3.5" /> {preview.filename}
              </span>
              {preview.isTruncated && (
                <span className="text-amber-700 font-medium">
                  Nội dung dài đã được cắt ngắn — hãy tải CV để xem đầy đủ.
                </span>
              )}
            </div>
            <pre className="max-h-[60vh] overflow-y-auto whitespace-pre-wrap break-words rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs leading-relaxed text-slate-800 font-sans">
              {preview.text}
            </pre>
          </div>
        )}

        <div className="flex justify-end pt-2">
          <Button variant="outline" size="sm" onClick={onClose}>
            Đóng cửa sổ
          </Button>
        </div>
      </div>
    </Modal>
  );
}
