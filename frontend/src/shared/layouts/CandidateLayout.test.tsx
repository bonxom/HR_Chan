// Header cổng ứng viên chỉ được trỏ tới trang có thật: /about chưa có route nên không được hiện.
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";
import { CandidateLayout } from "./CandidateLayout";

function renderLayout() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <Routes>
        <Route path="/" element={<CandidateLayout />}>
          <Route index element={<p>Nội dung trang</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

describe("CandidateLayout — điều hướng header", () => {
  it("does not link to the missing /about page", () => {
    renderLayout();
    const nav = screen.getByRole("navigation");
    expect(within(nav).queryByRole("link", { name: "Văn hóa doanh nghiệp" })).not.toBeInTheDocument();
    const hrefs = within(nav).getAllByRole("link").map((link) => link.getAttribute("href"));
    expect(hrefs).toEqual(["/", "/app"]);
  });
});
