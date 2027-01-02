import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { showToast, ToastContainer } from "./Toast";

afterEach(() => {
  vi.clearAllTimers();
  vi.useRealTimers();
});

it("cancels outstanding toast timers when the container unmounts", () => {
  vi.useFakeTimers();
  const { unmount } = render(<ToastContainer />);
  act(() => {
    showToast({ type: "success", message: "Saved" });
    showToast({ type: "info", message: "Updated" });
  });
  expect(screen.getByText("Saved")).toBeInTheDocument();
  expect(vi.getTimerCount()).toBe(2);
  unmount();
  expect(vi.getTimerCount()).toBe(0);
  act(() => showToast({ type: "info", message: "After close" }));
  expect(vi.getTimerCount()).toBe(0);
});

it("removes a visible toast after its display duration", () => {
  vi.useFakeTimers();
  render(<ToastContainer />);
  act(() => showToast({ type: "success", message: "Saved" }));
  act(() => vi.advanceTimersByTime(4000));
  expect(screen.queryByText("Saved")).not.toBeInTheDocument();
});
