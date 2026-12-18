import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useAuth } from "@/features/auth/AuthProvider";
import { Button } from "@/shared/components/ui/Button";
import { describeApplicationError, getOfferOptions, sendProbationOffer } from "./api";
import { formatCompanyDateTime } from "./format";
import type { ProbationOffer } from "./types";

const LOCATION_MAX = 200;
const DURATION_MAX = 180;

/** "2026-12-14" → "14/12/2026" (a calendar date, no time zone shift). */
export function plainDate(value: string): string {
  const [year, month, day] = value.split("-");
  return `${day}/${month}/${year}`;
}

function isWeekend(value: string): boolean {
  const day = new Date(`${value}T00:00:00Z`).getUTCDay();
  return day === 0 || day === 6;
}

interface ProbationOfferPanelProps {
  applicationId: number;
  version: number;
  /** True while the detail is reloading; the version may be about to change. */
  locked: boolean;
  onCancel: () => void;
  onSuccess: () => void;
  onFailure: (error: unknown) => void;
  onPendingChange: (pending: boolean) => void;
}

// HR nhập điều khoản thử việc; backend kiểm tra lại ngày làm việc, ngày lễ và quản lý.
export function ProbationOfferPanel({
  applicationId,
  version,
  locked,
  onCancel,
  onSuccess,
  onFailure,
  onPendingChange,
}: ProbationOfferPanelProps) {
  const { authorized } = useAuth();
  const optionsQuery = useQuery({
    queryKey: ["probation-offer-options", applicationId],
    queryFn: () => authorized((token) => getOfferOptions(token, applicationId)),
    staleTime: 0,
  });
  const options = optionsQuery.data;
  const [startDate, setStartDate] = useState("");
  const [duration, setDuration] = useState("60");
  const [location, setLocation] = useState("");
  const [managerId, setManagerId] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!options) return;
    setStartDate((current) => current || options.earliestStartDate);
    setLocation((current) => current || options.defaultLocation);
    if (options.managers.length === 1) setManagerId(options.managers[0].id);
  }, [options]);

  const mutation = useMutation({
    mutationFn: () =>
      authorized((token) =>
        sendProbationOffer(token, applicationId, {
          startDate,
          durationDays: Number(duration),
          location,
          managerId,
          version,
        }),
      ),
    retry: false,
    onMutate: () => onPendingChange(true),
    onSettled: () => onPendingChange(false),
    onSuccess,
    onError: onFailure,
  });

  const submit = () => {
    if (mutation.isPending || locked || !options) return;
    const days = Number(duration);
    if (!startDate || startDate < options.earliestStartDate || isWeekend(startDate)) {
      setError(`Ngày bắt đầu phải là ngày làm việc, từ ${plainDate(options.earliestStartDate)} trở đi.`);
      return;
    }
    if (!Number.isInteger(days) || days < 1 || days > DURATION_MAX) {
      setError(`Thời gian thử việc phải từ 1 đến ${DURATION_MAX} ngày.`);
      return;
    }
    const place = location.trim();
    if (!place || place.length > LOCATION_MAX) {
      setError(`Địa điểm làm việc cần từ 1 đến ${LOCATION_MAX} ký tự.`);
      return;
    }
    if (!managerId) {
      setError("Vui lòng chọn người quản lý trực tiếp.");
      return;
    }
    setError(null);
    mutation.mutate();
  };

  if (optionsQuery.isPending) return <p className="p-2 text-xs text-slate-500">Đang tải...</p>;
  if (optionsQuery.isError || !options) {
    return <p className="p-2 text-xs text-rose-600">{describeApplicationError(optionsQuery.error)}</p>;
  }

  const field = "w-full bg-white border border-slate-300 rounded-lg p-2";
  return (
    <div className="p-4 bg-emerald-50/60 border border-emerald-200 rounded-xl space-y-3 text-xs">
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="space-y-1">
          <span className="block font-semibold text-slate-700">Ngày bắt đầu</span>
          <input
            type="date"
            aria-label="Ngày bắt đầu"
            min={options.earliestStartDate}
            value={startDate}
            onChange={(event) => setStartDate(event.target.value)}
            className={field}
          />
        </label>
        <label className="space-y-1">
          <span className="block font-semibold text-slate-700">Số ngày thử việc</span>
          <input
            type="number"
            aria-label="Số ngày thử việc"
            min={1}
            max={DURATION_MAX}
            value={duration}
            onChange={(event) => setDuration(event.target.value)}
            className={field}
          />
        </label>
        <label className="space-y-1 sm:col-span-2">
          <span className="block font-semibold text-slate-700">Địa điểm làm việc</span>
          <input
            aria-label="Địa điểm làm việc"
            maxLength={LOCATION_MAX + 50}
            value={location}
            onChange={(event) => setLocation(event.target.value)}
            className={field}
          />
        </label>
        <label className="space-y-1 sm:col-span-2">
          <span className="block font-semibold text-slate-700">Quản lý trực tiếp</span>
          {options.managers.length === 0 ? (
            <p className="p-2 text-rose-600">Phòng ban của tin chưa có Trưởng bộ phận đang hoạt động.</p>
          ) : (
            <select
              aria-label="Quản lý trực tiếp"
              value={managerId}
              onChange={(event) => setManagerId(event.target.value)}
              className={field}
            >
              <option value="">Chọn người quản lý</option>
              {options.managers.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.fullName}
                </option>
              ))}
            </select>
          )}
        </label>
      </div>
      <p className="text-slate-500">
        Ứng viên phản hồi qua đường dẫn trong email; hạn phản hồi ghi trong thư, quá hạn được xem là từ chối.
      </p>
      {error && (
        <p role="alert" className="text-rose-700 font-semibold">
          {error}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button variant="outline" size="sm" onClick={onCancel} disabled={mutation.isPending}>
          Hủy
        </Button>
        <Button
          size="sm"
          onClick={submit}
          disabled={mutation.isPending || locked || options.managers.length === 0}
          isLoading={mutation.isPending}
        >
          Gửi lời mời
        </Button>
      </div>
    </div>
  );
}

const STATE_LABELS: Record<string, string> = {
  PENDING: "Đang chờ ứng viên phản hồi",
  ACCEPTED: "Ứng viên đã đồng ý – chờ Admin cấp tài khoản",
  DECLINED: "Ứng viên đã từ chối",
  EXPIRED: "Quá hạn phản hồi – xem như từ chối",
  INVALIDATED: "Đường dẫn phản hồi đã bị vô hiệu",
};

export function ProbationOfferSummary({ offer }: { offer: ProbationOffer }) {
  return (
    <div className="p-5 bg-slate-50 border border-slate-200 rounded-2xl space-y-2 text-xs" data-testid="probation-offer">
      <h4 className="font-bold text-slate-700">Lời mời thử việc</h4>
      <p className="font-semibold text-slate-800">{STATE_LABELS[offer.responseState] ?? offer.responseState}</p>
      <dl className="grid gap-1 sm:grid-cols-2 text-slate-700">
        <div>
          <dt className="inline text-slate-500">Ngày bắt đầu: </dt>
          <dd className="inline">{plainDate(offer.startDate)}</dd>
        </div>
        <div>
          <dt className="inline text-slate-500">Thời gian: </dt>
          <dd className="inline">{offer.durationDays} ngày</dd>
        </div>
        <div>
          <dt className="inline text-slate-500">Địa điểm: </dt>
          <dd className="inline">{offer.location}</dd>
        </div>
        <div>
          <dt className="inline text-slate-500">Quản lý: </dt>
          <dd className="inline">{offer.managerName ?? "—"}</dd>
        </div>
        {offer.responseState === "PENDING" && offer.expiresAt && (
          <div className="sm:col-span-2">
            <dt className="inline text-slate-500">Hạn phản hồi: </dt>
            <dd className="inline">{formatCompanyDateTime(offer.expiresAt)}</dd>
          </div>
        )}
        {offer.declineReason && (
          <div className="sm:col-span-2">
            <dt className="inline text-slate-500">Lý do: </dt>
            <dd className="inline">{offer.declineReason}</dd>
          </div>
        )}
      </dl>
    </div>
  );
}
