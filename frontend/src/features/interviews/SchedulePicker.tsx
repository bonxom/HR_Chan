import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { describeApplicationError } from "@/features/applications/api";
import { companyToday, formatCompanyTime } from "@/features/applications/format";
import { getScheduleDay, getScheduleMonth } from "./api";

const WEEKDAYS = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"];
const STATUS_TEXT: Record<string, string> = {
  SCHEDULED: "Chờ xác nhận",
  CONFIRMED: "Đã xác nhận",
  RESCHEDULE_REQUESTED: "Yêu cầu đổi lịch",
};

function shiftMonth(month: string, delta: number): string {
  const [year, value] = month.split("-").map(Number);
  const date = new Date(Date.UTC(year, value - 1 + delta, 1));
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, "0")}`;
}

function dayLabel(date: string): string {
  const [year, month, day] = date.split("-");
  return `${day}/${month}/${year}`;
}

/** Monday-first offset of the month's first day (0 = Monday). */
function leadingBlanks(month: string): number {
  const [year, value] = month.split("-").map(Number);
  return (new Date(Date.UTC(year, value - 1, 1)).getUTCDay() + 6) % 7;
}

interface SchedulePickerProps {
  interviewerId: string;
  /** start_at of the chosen slot, exactly as the backend returned it. */
  selected: string | null;
  onSelect: (startAt: string | null) => void;
  disabled?: boolean;
  /** Increase to reload the month and the open day (for example after a slot conflict). */
  refreshKey?: number;
  name: string;
}

/**
 * Lịch tháng của người phỏng vấn: ngày đã có lịch có chấm đỏ, bấm vào ngày để xem lịch cụ thể
 * và chọn giờ trống. Chỉ các giờ backend trả về mới chọn được, nên khớp kiểm tra khi mời/xếp lịch.
 */
export function SchedulePicker({
  interviewerId,
  selected,
  onSelect,
  disabled = false,
  refreshKey = 0,
  name,
}: SchedulePickerProps) {
  const { authorized } = useAuth();
  const [month, setMonth] = useState(() => companyToday().slice(0, 7));
  const [day, setDay] = useState<string | null>(null);
  const checkedFirstMonth = useRef(false);

  const monthQuery = useQuery({
    queryKey: ["schedule", "month", interviewerId, month],
    queryFn: () => authorized((token) => getScheduleMonth(token, interviewerId, month)),
    staleTime: 0,
  });
  const dayQuery = useQuery({
    queryKey: ["schedule", "day", interviewerId, day],
    queryFn: () => authorized((token) => getScheduleDay(token, interviewerId, day as string)),
    enabled: day !== null,
    staleTime: 0,
  });

  // Đổi người phỏng vấn thì ngày và giờ đã chọn không còn đúng.
  useEffect(() => {
    setDay(null);
  }, [interviewerId]);

  useEffect(() => {
    if (refreshKey === 0) return;
    void monthQuery.refetch();
    if (day) void dayQuery.refetch();
    // Chỉ chạy khi parent yêu cầu tải lại.
  }, [refreshKey]);

  const pickDay = (date: string) => {
    setDay(date);
    onSelect(null);
  };

  const data = monthQuery.data;
  const shown = data?.month ?? month;
  const refreshing = dayQuery.isFetching;

  useEffect(() => {
    if (checkedFirstMonth.current || !data || data.month !== month) return;
    checkedFirstMonth.current = true;
    const earliestMonth = data.earliestDate.slice(0, 7);
    if (month < earliestMonth) setMonth(earliestMonth);
  }, [data, month]);

  return (
    <div className="space-y-3">
      <div className="rounded-xl border border-slate-200 bg-white p-3">
        <div className="mb-2 flex items-center justify-between">
          <button
            type="button"
            aria-label="Tháng trước"
            onClick={() => setMonth(shiftMonth(shown, -1))}
            className="rounded-lg p-1 text-slate-500 hover:bg-slate-100"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
          <span className="font-semibold text-slate-800">Tháng {shown.slice(5)}/{shown.slice(0, 4)}</span>
          <button
            type="button"
            aria-label="Tháng sau"
            onClick={() => setMonth(shiftMonth(shown, 1))}
            className="rounded-lg p-1 text-slate-500 hover:bg-slate-100"
          >
            <ChevronRight className="h-4 w-4" />
          </button>
        </div>
        {monthQuery.isPending ? (
          <p className="py-6 text-center text-slate-500">Đang tải lịch...</p>
        ) : monthQuery.isError || !data ? (
          <p role="alert" className="py-4 text-rose-600">
            {describeApplicationError(monthQuery.error)}
          </p>
        ) : (
          <div className="grid grid-cols-7 gap-1 text-center">
            {WEEKDAYS.map((weekday) => (
              <span key={weekday} className="py-1 text-[11px] font-semibold text-slate-400">
                {weekday}
              </span>
            ))}
            {Array.from({ length: leadingBlanks(data.month) }, (_, index) => (
              <span key={`blank-${index}`} />
            ))}
            {data.days.map((item) => {
              const label = `${dayLabel(item.date)}${item.events ? `, ${item.events} lịch` : ""}`;
              const hint = `${label}${item.selectable ? ", bấm xem khung giờ" : ", chưa thể đặt lịch"}`;
              const active = day === item.date;
              return (
                <button
                  key={item.date}
                  type="button"
                  aria-label={label}
                  title={hint}
                  aria-pressed={active}
                  onClick={() => pickDay(item.date)}
                  disabled={disabled}
                  className={`relative flex h-9 flex-col items-center justify-center rounded-lg text-xs transition-colors ${
                    active
                      ? "bg-indigo-600 font-bold text-white"
                      : item.selectable
                        ? `text-slate-800 hover:bg-indigo-50 ${item.events ? "ring-1 ring-emerald-300" : ""}`
                        : "text-slate-300 hover:bg-slate-50"
                  }`}
                >
                  {Number(item.date.slice(8))}
                  {item.events > 0 && (
                    <span
                      data-testid="busy-dot"
                      className={`absolute bottom-1 h-1.5 w-1.5 rounded-full ${active ? "bg-white" : "bg-rose-500"}`}
                    />
                  )}
                </button>
              );
            })}
          </div>
        )}
        <p className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-500">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-rose-500" /> Chấm đỏ: đã có lịch, vẫn bấm được để xem giờ còn trống · ngày mờ chưa đặt được
        </p>
      </div>

      {day && (
        <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/60 p-3">
          <p className="font-semibold text-slate-800">Lịch ngày {dayLabel(day)}</p>
          {dayQuery.isPending ? (
            <p className="text-slate-500">Đang tải lịch ngày...</p>
          ) : dayQuery.isError || !dayQuery.data ? (
            <p role="alert" className="text-rose-600">
              {describeApplicationError(dayQuery.error)}
            </p>
          ) : (
            <>
              {dayQuery.data.events.length === 0 ? (
                <p className="text-slate-500">Người phỏng vấn chưa có lịch nào trong ngày.</p>
              ) : (
                <ul className="space-y-1">
                  {dayQuery.data.events.map((event, index) => (
                    <li key={index} className="flex flex-wrap items-center gap-2 text-slate-700">
                      <span className="h-1.5 w-1.5 rounded-full bg-rose-500" />
                      <span className="font-medium">
                        {formatCompanyTime(event.startAt)}–{formatCompanyTime(event.endAt)} · {event.title}
                      </span>
                      {event.status && STATUS_TEXT[event.status] && (
                        <span className="text-slate-500">({STATUS_TEXT[event.status]})</span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
              {!dayQuery.data.selectable ? (
                <p className="text-slate-500">
                  Ngày này không đặt lịch được (cuối tuần, ngày lễ hoặc trước ngày sớm nhất
                  {data ? ` ${dayLabel(data.earliestDate)}` : ""}).
                </p>
              ) : dayQuery.data.slots.length === 0 ? (
                <p className="text-slate-600">Không còn khung giờ trống trong ngày này.</p>
              ) : (
                <fieldset className="space-y-1.5">
                  <legend className="mb-1 font-semibold text-slate-700">Khung giờ trống (giờ Việt Nam)</legend>
                  {refreshing && <p className="text-slate-500">Đang tải lại khung giờ...</p>}
                  <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3">
                    {dayQuery.data.slots.map((slot) => (
                      <label
                        key={slot.startAt}
                        className={`flex cursor-pointer items-center gap-2 rounded-lg border px-2 py-1.5 ${
                          selected === slot.startAt ? "border-indigo-400 bg-indigo-50" : "border-slate-200 bg-white"
                        }`}
                      >
                        <input
                          type="radio"
                          name={name}
                          value={slot.startAt}
                          checked={selected === slot.startAt}
                          disabled={disabled || refreshing}
                          onChange={() => onSelect(slot.startAt)}
                        />
                        <span>
                          {formatCompanyTime(slot.startAt)} – {formatCompanyTime(slot.endAt)}
                        </span>
                      </label>
                    ))}
                  </div>
                </fieldset>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
