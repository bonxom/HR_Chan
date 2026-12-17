import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { Input } from "@/shared/components/ui/Input";
import { showToast } from "@/shared/components/ui/Toast";
import { ApiError } from "@/shared/services/client";
import { useAuth } from "@/features/auth/AuthProvider";
import { formatCompanyDateTime } from "@/features/applications/format";
import { describeSettingsError, updateSettings } from "../api";
import type { SettingChange, SettingItem, WorkingHours } from "../types";

export const SETTINGS_QUERY_KEY = ["admin-settings"];

export interface SettingField {
  key: string;
  label: string;
  hint: string;
}

/** Giữ thời điểm đọc lúc bắt đầu sửa, để lần tải nền không che mất thay đổi của người khác. */
interface Draft {
  value: string | WorkingHours;
  expectedUpdatedAt: string;
}

const isHours = (value: unknown): value is WorkingHours => typeof value === "object" && value !== null;
const toDraft = (value: number | WorkingHours) => (isHours(value) ? value : String(value));
const same = (left: string | WorkingHours, right: string | WorkingHours) =>
  isHours(left) && isHours(right) ? left.start === right.start && left.end === right.end : left === right;
const display = (value: number | WorkingHours) =>
  isHours(value) ? `${value.start}–${value.end}` : value.toLocaleString("vi-VN");

const unitOf = (item: SettingItem) => (item.unit ? ` ${item.unit}` : "");

/** Trả giá trị gửi đi hoặc thông báo lỗi; server vẫn kiểm tra lại. */
function parse(item: SettingItem, value: string | WorkingHours): { value: number | WorkingHours } | { error: string } {
  if (isHours(value)) {
    if (!value.start || !value.end) return { error: "Vui lòng nhập đủ giờ bắt đầu và giờ kết thúc." };
    return value.start < value.end ? { value } : { error: "Giờ bắt đầu phải trước giờ kết thúc." };
  }
  const text = value.trim().replace(",", ".");
  if (!/^-?\d+(\.\d+)?$/.test(text)) return { error: "Vui lòng nhập một số." };
  if ((text.split(".")[1]?.length ?? 0) > item.decimals) {
    return {
      error: item.decimals ? `Chỉ nhập tối đa ${item.decimals} chữ số thập phân.` : "Phải là số nguyên.",
    };
  }
  const number = Number(text);
  if ((item.min !== null && number < item.min) || (item.max !== null && number > item.max)) {
    return { error: `Giá trị phải từ ${item.min} đến ${item.max}.` };
  }
  return { value: number };
}

interface SettingsFormProps {
  fields: SettingField[];
  items: SettingItem[];
  /** Đọc lại cấu hình; trả false khi tải lỗi. */
  onReload: () => Promise<boolean>;
}

export function SettingsForm({ fields, items, onReload }: SettingsFormProps) {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [alert, setAlert] = useState<{ message: string; stale: boolean } | null>(null);

  const rows = fields.flatMap((field) => {
    const item = items.find((candidate) => candidate.key === field.key);
    return item ? [{ field, item, value: drafts[field.key]?.value ?? toDraft(item.value) }] : [];
  });
  const changed = rows.filter(({ item, value }) => !same(value, toDraft(item.value)));

  const save = useMutation({
    mutationFn: (changes: SettingChange[]) => authorized((token) => updateSettings(token, changes)),
    onSuccess: (updated) => {
      queryClient.setQueryData(SETTINGS_QUERY_KEY, updated);
      setDrafts({});
      showToast({ type: "success", message: "Đã lưu cấu hình." });
    },
    onError: (error) => {
      const found: Record<string, string> = {};
      if (error instanceof ApiError && error.status === 422) {
        for (const issue of error.validationIssues ?? []) {
          const key = issue.loc[issue.loc.length - 1];
          if (fields.some((field) => field.key === key)) found[key] = issue.msg;
        }
      }
      setErrors(found);
      if (Object.keys(found).length === 0) {
        setAlert({
          message: describeSettingsError(error),
          stale: error instanceof ApiError && error.code === "stale_settings",
        });
      }
    },
  });

  const edit = (item: SettingItem, value: string | WorkingHours) => {
    setDrafts((current) => ({
      ...current,
      [item.key]: {
        value,
        expectedUpdatedAt: current[item.key]?.expectedUpdatedAt ?? item.updatedAt,
      },
    }));
    setErrors((current) => {
      const next = { ...current };
      delete next[item.key];
      return next;
    });
  };

  const submit = () => {
    if (save.isPending) return;
    const found: Record<string, string> = {};
    const changes: SettingChange[] = [];
    for (const { item, value } of changed) {
      const result = parse(item, value);
      if ("error" in result) found[item.key] = result.error;
      else {
        changes.push({
          key: item.key,
          value: result.value,
          expectedUpdatedAt: drafts[item.key]?.expectedUpdatedAt ?? item.updatedAt,
        });
      }
    }
    setErrors(found);
    setAlert(null);
    if (Object.keys(found).length === 0 && changes.length > 0) save.mutate(changes);
  };

  const reload = async () => {
    if (!(await onReload())) return;
    setDrafts({});
    setErrors({});
    setAlert(null);
  };

  return (
    <Card>
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <fieldset disabled={save.isPending} className="divide-y divide-line/80">
          {rows.map(({ field, item, value }) => (
            <div
              key={field.key}
              data-testid={`setting-${field.key}`}
              className="grid gap-3 py-4 first:pt-0 md:grid-cols-[minmax(0,1fr)_minmax(0,18rem)]"
            >
              <div className="space-y-1">
                <h3 className="text-sm font-semibold text-ink">{field.label}</h3>
                <p className="text-xs text-ink-muted">{field.hint}</p>
                <p className="text-xs text-ink-subtle">
                  {item.min !== null && item.max !== null && `Cho phép ${item.min}–${item.max}${unitOf(item)}. `}
                  Mặc định {display(item.default)}{unitOf(item)}.
                </p>
                <p className="text-xs text-ink-subtle">
                  {item.updatedBy
                    ? `Sửa gần nhất: ${item.updatedBy}, ${formatCompanyDateTime(item.updatedAt)}`
                    : "Chưa có ai sửa."}
                </p>
              </div>
              <div className="space-y-2">
                {isHours(value) ? (
                  <div>
                    <div className="grid grid-cols-2 gap-2">
                      {(["start", "end"] as const).map((part) => (
                        <Input
                          key={part}
                          id={`${field.key}-${part}`}
                          type="time"
                          label={part === "start" ? "Giờ bắt đầu" : "Giờ kết thúc"}
                          value={value[part]}
                          aria-invalid={errors[field.key] ? true : undefined}
                          aria-describedby={errors[field.key] ? `${field.key}-error` : undefined}
                          onChange={(event) => edit(item, { ...value, [part]: event.target.value })}
                        />
                      ))}
                    </div>
                    {errors[field.key] && (
                      <p id={`${field.key}-error`} className="mt-1.5 text-xs text-danger-ink">
                        {errors[field.key]}
                      </p>
                    )}
                  </div>
                ) : (
                  <div className="flex items-start gap-2">
                    <Input
                      id={field.key}
                      aria-label={field.label}
                      inputMode={item.decimals ? "decimal" : "numeric"}
                      autoComplete="off"
                      value={value}
                      error={errors[field.key]}
                      onChange={(event) => edit(item, event.target.value)}
                    />
                    {item.unit && <span className="shrink-0 pt-2 text-xs text-ink-muted">{item.unit}</span>}
                  </div>
                )}
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  aria-label={`Khôi phục mặc định: ${field.label}`}
                  disabled={same(value, toDraft(item.default))}
                  onClick={() => edit(item, toDraft(item.default))}
                >
                  Khôi phục mặc định
                </Button>
              </div>
            </div>
          ))}
        </fieldset>
        <div className="flex flex-wrap items-center justify-end gap-3 border-t border-line/80 pt-4">
          {alert && (
            <div role="alert" className="mr-auto flex flex-wrap items-center gap-3 text-sm text-danger-ink">
              <span>{alert.message}</span>
              {alert.stale && (
                <Button type="button" size="sm" variant="outline" onClick={() => void reload()}>
                  Tải lại
                </Button>
              )}
            </div>
          )}
          <Button type="submit" size="sm" isLoading={save.isPending} disabled={changed.length === 0}>
            Lưu thay đổi
          </Button>
        </div>
      </form>
    </Card>
  );
}
