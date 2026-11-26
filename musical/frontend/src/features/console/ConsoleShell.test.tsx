





import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import { INSPECTOR_COLLAPSED_KEY } from "../../lib/storage/keys";
import { useInstanceUiStore } from "../../stores/instanceUi";
import { useOpenSessionStore } from "../../stores/openSession";
import { usePanelsStore } from "../../stores/panels";
import { useServersStore } from "../../stores/servers";
import { useUiStore } from "../../stores/ui";
import { ConsoleShell, InspectorSlot } from "./ConsoleShell";

function renderSlot() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/"]}>
        <InspectorSlot />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  useUiStore.setState({ skin: "terminal", inspectorCollapsed: false });
  useInstanceUiStore.setState({ byKey: {} });
  usePanelsStore.setState({ byServer: {} });
  useServersStore.setState({ servers: [], activeServerId: null });
});

describe("global inspector collapse preference", () => {
  it("default expand: render complete panel", () => {
    const { container } = renderSlot();
    expect(container.querySelector('[data-layout="inspector"]')).not.toBeNull();
    expect(container.querySelector('[data-layout="inspector-strip"]')).toBeNull();
  });

  it("click Collapse panel", () => {
    const { container } = renderSlot();
    fireEvent.click(screen.getByRole("button", { name: "Collapse panel" }));
    expect(container.querySelector('[data-layout="inspector-strip"]')).not.toBeNull();
    expect(localStorage.getItem(INSPECTOR_COLLAPSED_KEY)).toBe("true");
  });

  it("collapse after automatic expand (regression:)", () => {
    const { container } = renderSlot();
    fireEvent.click(screen.getByRole("button", { name: "Collapse panel" }));
    expect(container.querySelector('[data-layout="inspector-strip"]')).not.toBeNull();


    useInstanceUiStore.getState().save("srv_a/s1", { timelineScroll: 10 });
    useInstanceUiStore.getState().clear("srv_a/s1");

    expect(container.querySelector('[data-layout="inspector-strip"]')).not.toBeNull();
    expect(useUiStore.getState().inspectorCollapsed).toBe(true);
  });

  it("Expand panel", () => {
    useUiStore.getState().setInspectorCollapsed(true);
    const { container } = renderSlot();
    expect(container.querySelector('[data-layout="inspector-strip"]')).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Expand panel" }));
    expect(container.querySelector('[data-layout="inspector"]')).not.toBeNull();
    expect(localStorage.getItem(INSPECTOR_COLLAPSED_KEY)).toBe("false");
  });
});

describe("(2026-11-04 user / without)", () => {
  it("hovered 0.5s complete inspector", () => {
    vi.useFakeTimers();
    useUiStore.setState({ inspectorCollapsed: true });
    const { container } = renderSlot();
    const strip = container.querySelector('[data-layout="inspector-strip"]')!;

    expect(strip.className).not.toContain("inspectorRailOpen");

    fireEvent.mouseOver(strip);
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(strip.className).not.toContain("inspectorRailOpen");
    act(() => {
      vi.advanceTimersByTime(200);
    });

    expect(strip.className).toContain("inspectorRailOpen");

    expect(strip.querySelector('[role="tablist"]')).not.toBeNull();

    fireEvent.mouseOut(strip);
    expect(strip.className).not.toContain("inspectorRailOpen");
    vi.useRealTimers();
  });

  it("content click FILES (regression:)", () => {
    vi.useFakeTimers();
    useUiStore.setState({ inspectorCollapsed: true });
    const { container } = renderSlot();
    const strip = container.querySelector('[data-layout="inspector-strip"]')!;
    fireEvent.mouseOver(strip);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(strip.className).toContain("inspectorRailOpen");


    const filesTab = strip.querySelector('[role="tab"][aria-selected="false"]')!;
    const filesName = filesTab.textContent ?? "";
    fireEvent.click(filesTab);
    expect(strip.querySelector('[role="tab"][aria-selected="true"]')!.textContent).toBe(filesName);

    expect(strip.className).toContain("inspectorRailOpen");
    vi.useRealTimers();
  });

  it("hovered 0.5s", () => {
    vi.useFakeTimers();

    vi.stubGlobal("ResizeObserver", class {
      observe(): void {
        return undefined;
      }
      unobserve(): void {
        return undefined;
      }
      disconnect(): void {
        return undefined;
      }
    });
    useServersStore.setState({
      servers: [
        {
          id: "srv_local",
          name: "local",
          baseUrl: "http://127.0.0.1:4099",
          auth: { type: "none" },
          createdAt: "2026-11-04T10:00:00",
        },
      ],
      activeServerId: "srv_local",
    });
    usePanelsStore.setState({ byServer: { srv_local: { sidebarCollapsed: true } } });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/"]}>
          <ConsoleShell />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const rail = container.querySelector('[data-layout="sidebar"]')!;

    expect(container.querySelector('[data-layout="sidebar-rail"]')).not.toBeNull();
    expect(rail.className).not.toContain("sidebarRailOpen");
    fireEvent.mouseOver(rail);
    act(() => {
      vi.advanceTimersByTime(500);
    });

    expect(rail.className).toContain("sidebarRailOpen");
    expect(container.querySelectorAll('[data-layout="sidebar"]').length).toBe(1);

    expect(rail.querySelector('[data-layout="sidebar-rail"]')).toBeNull();



    const newSessionButton = Array.from(rail.querySelectorAll("button")).find(
      (button) => button.textContent?.includes("NEW SESSION"),
    )!;
    fireEvent.click(newSessionButton);
    expect(useOpenSessionStore.getState().open).toBe(true);
    expect(rail.className).toContain("sidebarRailOpen");
    fireEvent.mouseOut(rail);
    expect(rail.className).not.toContain("sidebarRailOpen");
    vi.useRealTimers();
  });

  it("after when (regression)", () => {
    vi.useFakeTimers();
    vi.stubGlobal("ResizeObserver", class {
      observe(): void {
        return undefined;
      }
      unobserve(): void {
        return undefined;
      }
      disconnect(): void {
        return undefined;
      }
    });
    useServersStore.setState({
      servers: [
        {
          id: "srv_local",
          name: "local",
          baseUrl: "http://127.0.0.1:4099",
          auth: { type: "none" },
          createdAt: "2026-11-04T10:00:00",
        },
      ],
      activeServerId: "srv_local",
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/"]}>
          <ConsoleShell />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const collapseButton = container.querySelector('[aria-label="Collapse sidebar"]')!;
    fireEvent.click(collapseButton);
    const rail = container.querySelector('[data-layout="sidebar"]')!;
    expect(rail.querySelector('[data-layout="sidebar-rail"]')).not.toBeNull();

    fireEvent.mouseMove(rail);
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(rail.className).not.toContain("sidebarRailOpen");
    expect(rail.querySelector('[data-layout="sidebar-rail"]')).not.toBeNull();

    fireEvent.mouseOut(rail);
    fireEvent.mouseOver(rail);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(rail.className).toContain("sidebarRailOpen");
    vi.useRealTimers();
  });

  it("Collapse panel after when (regression)", () => {
    vi.useFakeTimers();
    const { container } = renderSlot();


    fireEvent.click(screen.getByRole("button", { name: "Collapse panel" }));
    const strip = container.querySelector('[data-layout="inspector-strip"]')!;

    fireEvent.mouseMove(strip);
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(strip.className).not.toContain("inspectorRailOpen");

    fireEvent.mouseOut(strip);
    fireEvent.mouseOver(strip);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(strip.className).toContain("inspectorRailOpen");
    vi.useRealTimers();
  });
});
