import { useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { companyToday, formatDate, toLocalInput } from "./ProbationParts";
import type { ProbationTask } from "./types";

const WEEKDAYS = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"];

/** YYYY-MM-DD of the due time in company time. */
export function dueDay(task: ProbationTask): string {
  return toLocalInput(task.dueAt).slice(0, 10);
}

function parse(day: string): Date {
  const [year, month, date] = day.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, date));
}

function iso(date: Date): string {
  return date.toISOString().slice(0, 10);
}

function isWeekend(day: string): boolean {
  const weekday = parse(day).getUTCDay();
  return weekday === 0 || weekday === 6;
}

/** Tasks in progress on ``day``: from the start day to the due day, ordered by due time. */
export function tasksOn(tasks: ProbationTask[], day: string): ProbationTask[] {
  return tasks
    .filter((task) => task.startsOn <= day && day <= dueDay(task))
    .sort((a, b) => a.dueAt.localeCompare(b.dueAt));
}

/** Red dot: a working day (Monday–Friday) inside some task, or any task's due day. */
export function hasDot(tasks: ProbationTask[], day: string): boolean {
  return tasks.some((task) => dueDay(task) === day || (!isWeekend(day) && task.startsOn <= day && day <= dueDay(task)));
}

function monthOf(day: string): string {
  return day.slice(0, 7);
}

function shiftMonth(month: string, by: number): string {
  const date = parse(`${month}-01`);
  date.setUTCMonth(date.getUTCMonth() + by);
  return iso(date).slice(0, 7);
}

function monthGrid(month: string): (string | null)[] {
  const first = parse(`${month}-01`);
  const lead = (first.getUTCDay() + 6) % 7; // thứ Hai là cột đầu
  const cells: (string | null)[] = Array.from({ length: lead }, () => null);
  for (const date = new Date(first); iso(date).startsWith(month); date.setUTCDate(date.getUTCDate() + 1)) {
    cells.push(iso(date));
  }
  while (cells.length % 7) cells.push(null);
  return cells;
}

function monthLabel(month: string): string {
  const [year, value] = month.split("-");
  return `Tháng ${Number(value)}/${year}`;
}

export function ProbationCalendar({
  tasks,
  startDate,
  endDate,
  today = companyToday(),
  renderTask,
}: {
  tasks: ProbationTask[];
  startDate: string;
  endDate: string;
  today?: string;
  renderTask: (task: ProbationTask) => ReactNode;
}) {
  const firstMonth = monthOf([startDate, ...tasks.map((task) => task.startsOn)].sort()[0]);
  const lastMonth = monthOf([endDate, ...tasks.map(dueDay)].sort().at(-1)!);
  const initial = today < startDate ? startDate : today > endDate ? endDate : today;
  const [month, setMonth] = useState(monthOf(initial));
  const [selected, setSelected] = useState(initial);
  const dayTasks = tasksOn(tasks, selected);

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,22rem)_1fr]">
      <section aria-label="Lịch task" className="rounded-2xl border border-slate-200 bg-white p-4 self-start">
        <div className="flex items-center justify-between mb-3">
          <button
            type="button"
            aria-label="Tháng trước"
            disabled={month <= firstMonth}
            onClick={() => setMonth(shiftMonth(month, -1))}
            className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100 disabled:opacity-30"
          >
            <ChevronLeft className="w-4 h-4" />
          </button>
          <h3 className="text-sm font-bold text-slate-900">{monthLabel(month)}</h3>
          <button
            type="button"
            aria-label="Tháng sau"
            disabled={month >= lastMonth}
            onClick={() => setMonth(shiftMonth(month, 1))}
            className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100 disabled:opacity-30"
          >
            <ChevronRight className="w-4 h-4" />
          </button>
        </div>
        <div className="grid grid-cols-7 gap-1 text-center">
          {WEEKDAYS.map((label) => (
            <span key={label} className="text-[11px] font-semibold text-slate-400 py-1">
              {label}
            </span>
          ))}
          {monthGrid(month).map((day, index) => {
            if (!day) return <span key={`empty-${index}`} />;
            const dot = hasDot(tasks, day);
            const isSelected = day === selected;
            const label = `${formatDate(day)}${dot ? ", có task" : ""}${day === today ? ", hôm nay" : ""}`;
            return (
              <button
                key={day}
                type="button"
                aria-label={label}
                aria-pressed={isSelected}
                onClick={() => setSelected(day)}
                className={`relative h-10 rounded-lg text-xs font-medium transition-colors ${
                  isSelected
                    ? "bg-slate-900 text-white"
                    : day === today
                      ? "border border-slate-900 text-slate-900"
                      : "text-slate-700 hover:bg-slate-100"
                }`}
              >
                {Number(day.slice(8))}
                {dot && (
                  <span
                    data-testid={`dot-${day}`}
                    aria-hidden
                    className="absolute bottom-1 left-1/2 -translate-x-1/2 w-1.5 h-1.5 rounded-full bg-rose-500"
                  />
                )}
              </button>
            );
          })}
        </div>
        <p className="mt-3 flex items-center gap-1.5 text-[11px] text-slate-500">
          <span aria-hidden className="w-1.5 h-1.5 rounded-full bg-rose-500" /> Ngày có task đang thực hiện hoặc
          đến hạn
        </p>
      </section>

      <section aria-label={`Task ngày ${formatDate(selected)}`} className="space-y-4">
        <h3 className="text-sm font-bold text-slate-900">
          Task ngày {formatDate(selected)}
          {selected === today && <span className="font-normal text-slate-500"> (hôm nay)</span>}
        </h3>
        {dayTasks.length === 0 ? (
          <p className="text-xs text-slate-500">Không có task nào trong ngày này.</p>
        ) : (
          dayTasks.map((task) => <div key={task.id}>{renderTask(task)}</div>)
        )}
      </section>
    </div>
  );
}
