import { useState, type DragEvent } from "react";
import { FileText, UploadCloud, X } from "lucide-react";

function formatSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function accepted(file: File, accept: string): boolean {
  const extensions = accept.split(",").map((value) => value.trim().toLowerCase());
  return extensions.some((extension) => file.name.toLowerCase().endsWith(extension));
}

/**
 * A clickable, drag-and-drop file field that lists the chosen files with a remove button.
 * Single mode replaces the file; multiple mode appends (same name replaces) up to ``max``.
 */
export function FileDropzone({
  id,
  label,
  hint,
  accept,
  files,
  onChange,
  multiple = false,
  max = multiple ? Infinity : 1,
  disabled = false,
}: {
  id: string;
  label: string;
  hint?: string;
  accept: string;
  files: File[];
  onChange: (files: File[]) => void;
  multiple?: boolean;
  max?: number;
  disabled?: boolean;
}) {
  const [dragging, setDragging] = useState(false);
  const full = files.length >= max;

  const add = (incoming: File[]) => {
    const usable = incoming.filter((file) => accepted(file, accept));
    if (usable.length === 0) return;
    if (!multiple) return onChange(usable.slice(0, 1));
    const names = new Set(usable.map((file) => file.name));
    onChange([...files.filter((file) => !names.has(file.name)), ...usable].slice(0, max));
  };

  const drop = (event: DragEvent<HTMLLabelElement>) => {
    event.preventDefault();
    setDragging(false);
    if (!disabled) add(Array.from(event.dataTransfer.files));
  };

  return (
    <div className="space-y-2">
      <span className="block text-xs font-bold text-slate-700">{label}</span>
      <label
        htmlFor={id}
        onDragOver={(event) => {
          event.preventDefault();
          if (!disabled) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={drop}
        className={`flex flex-col items-center justify-center gap-1 rounded-xl border-2 border-dashed px-4 py-5 text-center transition-colors focus-within:ring-2 focus-within:ring-emerald-500 ${
          disabled
            ? "cursor-not-allowed border-slate-200 bg-slate-50 opacity-60"
            : dragging
              ? "cursor-pointer border-emerald-500 bg-emerald-50"
              : "cursor-pointer border-slate-300 bg-white hover:border-emerald-400 hover:bg-emerald-50/40"
        }`}
      >
        <UploadCloud className="w-6 h-6 text-emerald-600" aria-hidden />
        <span className="text-sm font-semibold text-slate-800">
          {multiple && files.length > 0 && !full ? "Thêm tệp" : files.length > 0 ? "Đổi tệp" : "Chọn tệp"}
        </span>
        <span className="text-xs text-slate-500">Bấm để chọn hoặc kéo thả vào đây</span>
        {hint && <span className="text-[11px] text-slate-400">{hint}</span>}
        <input
          id={id}
          type="file"
          accept={accept}
          multiple={multiple}
          disabled={disabled || (multiple && full)}
          aria-label={label}
          className="sr-only"
          onChange={(event) => {
            add(Array.from(event.target.files ?? []));
            event.target.value = ""; // chọn lại đúng tệp vừa gỡ vẫn nhận
          }}
        />
      </label>
      {files.length > 0 && (
        <ul className="space-y-1.5">
          {files.map((file) => (
            <li
              key={file.name}
              className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700"
            >
              <FileText className="w-4 h-4 shrink-0 text-slate-400" aria-hidden />
              <span className="min-w-0 flex-1 truncate font-medium" title={file.name}>
                {file.name}
              </span>
              <span className="shrink-0 text-slate-400">{formatSize(file.size)}</span>
              <button
                type="button"
                aria-label={`Gỡ ${file.name}`}
                disabled={disabled}
                onClick={() => onChange(files.filter((item) => item !== file))}
                className="shrink-0 rounded p-0.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700 disabled:opacity-40"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
