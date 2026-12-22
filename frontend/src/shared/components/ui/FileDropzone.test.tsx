import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { FileDropzone } from "./FileDropzone";

function Harness({ multiple = false, max }: { multiple?: boolean; max?: number }) {
  const [files, setFiles] = useState<File[]>([]);
  return (
    <FileDropzone
      id="docs"
      label="Tài liệu"
      accept=".pdf,.docx"
      multiple={multiple}
      max={max}
      files={files}
      onChange={setFiles}
    />
  );
}

const file = (name: string) => new File(["x"], name);

describe("FileDropzone", () => {
  it("lists the chosen file, replaces it in single mode and removes it", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(screen.getByText("Chọn tệp")).toBeInTheDocument();
    await user.upload(screen.getByLabelText("Tài liệu"), file("a.pdf"));
    expect(screen.getByText("a.pdf")).toBeInTheDocument();
    expect(screen.getByText("Đổi tệp")).toBeInTheDocument();
    await user.upload(screen.getByLabelText("Tài liệu"), file("b.docx"));
    expect(screen.queryByText("a.pdf")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Gỡ b.docx" }));
    expect(screen.queryByText("b.docx")).not.toBeInTheDocument();
  });

  it("accepts dropped files, skips other types and stops at the maximum", () => {
    render(<Harness multiple max={2} />);
    const zone = screen.getByText("Bấm để chọn hoặc kéo thả vào đây").closest("label")!;
    fireEvent.drop(zone, { dataTransfer: { files: [file("a.pdf"), file("anh.png")] } });
    expect(screen.getByText("a.pdf")).toBeInTheDocument();
    expect(screen.queryByText("anh.png")).not.toBeInTheDocument();
    fireEvent.drop(zone, { dataTransfer: { files: [file("b.pdf"), file("c.docx")] } });
    expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      expect.stringContaining("a.pdf"),
      expect.stringContaining("b.pdf"),
    ]);
    expect(screen.getByLabelText("Tài liệu")).toBeDisabled();
  });
});
