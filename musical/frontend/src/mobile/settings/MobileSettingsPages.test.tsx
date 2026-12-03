// Mobile settings (work item #271): the Debug page is desktop-only — the
// mobile settings list has no DEBUG row and the detail route answers the
// unknown-page fallback for "debug".

import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";

import { MobileSettingsDetail, MobileSettingsRoot } from "./MobileSettingsPages";

describe("mobile settings entries", () => {
  it("the settings root list has no DEBUG row", () => {
    render(
      <MemoryRouter>
        <MobileSettingsRoot />
      </MemoryRouter>,
    );
    expect(screen.getByText("ABOUT")).toBeTruthy();
    expect(screen.queryByText("DEBUG")).toBeNull();
    expect(screen.queryByText("SERVERS")).toBeNull();
  });

  it("the detail route answers unknown page for debug", () => {
    render(
      <MemoryRouter initialEntries={["/m/settings/debug"]}>
        <Routes>
          <Route path="/m/settings/:page" element={<MobileSettingsDetail />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("Unknown settings page")).toBeTruthy();
  });
});
