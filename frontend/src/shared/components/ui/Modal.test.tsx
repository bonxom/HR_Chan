import { useState } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { Modal } from "./Modal";

function Harness({ showTrigger = true }: { showTrigger?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      {showTrigger && (
        <button type="button" onClick={() => setOpen(true)}>
          Mở hộp thoại
        </button>
      )}
      <Modal isOpen={open} onClose={() => setOpen(false)} title="Hộp thoại thử">
        <button type="button">Nút đầu</button>
        <button type="button">Nút cuối</button>
      </Modal>
    </div>
  );
}

describe("Modal — focus", () => {
  it("mở thì focus vào phần tử đầu tiên trong hộp thoại", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const trigger = screen.getByRole("button", { name: "Mở hộp thoại" });
    trigger.focus();
    await user.click(trigger);

    const dialog = screen.getByRole("dialog", { name: "Hộp thoại thử" });
    expect(within(dialog).getByRole("button", { name: "Đóng" })).toHaveFocus();
  });

  it("Tab ở phần tử cuối quay về phần tử đầu; Shift+Tab ở phần tử đầu quay về phần tử cuối", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: "Mở hộp thoại" }));

    const dialog = screen.getByRole("dialog", { name: "Hộp thoại thử" });
    const first = within(dialog).getByRole("button", { name: "Đóng" });
    const last = within(dialog).getByRole("button", { name: "Nút cuối" });

    first.focus();
    await user.tab({ shift: true });
    expect(last).toHaveFocus();

    await user.tab();
    expect(first).toHaveFocus();
  });

  it("đóng hộp thoại trả focus về nút đã mở nó", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const trigger = screen.getByRole("button", { name: "Mở hộp thoại" });
    await user.click(trigger);
    expect(screen.getByRole("dialog")).toBeInTheDocument();

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });
});
