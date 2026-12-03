// Settings shell navigation (work item #271): the desktop settings nav lists
// DEBUG immediately before ABOUT, and the /settings/debug route renders its
// page through the shell outlet.

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";

import { SettingsShell } from "./SettingsShell";

function renderShell(initialPath: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/settings/*" element={<SettingsShell />}>
            <Route path="debug" element={<div>DEBUG-PAGE-BODY</div>} />
            <Route path="about" element={<div>ABOUT-PAGE-BODY</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("SettingsShell navigation", () => {
  it("lists DEBUG immediately before ABOUT", () => {
    renderShell("/settings/about");
    const nav = screen.getByRole("navigation");
    const labels = within(nav)
      .getAllByRole("link")
      .map((el) => el.textContent?.trim());
    const aboutIndex = labels.indexOf("ABOUT");
    expect(aboutIndex).toBeGreaterThan(0);
    expect(labels[aboutIndex - 1]).toBe("DEBUG");
    expect(labels).not.toContain("SERVERS");
  });

  it("renders the debug page through the /settings/debug route", () => {
    renderShell("/settings/debug");
    expect(screen.getByText("DEBUG-PAGE-BODY")).toBeTruthy();
    expect(screen.getByText("settings / debug")).toBeTruthy();
  });
});
