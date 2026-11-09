/**
 * Shell behaviour: navigation, breadcrumbs, account menu, drawer, and the
 * persisted desktop collapse state. These tests render the real AppShell with
 * the API and auth boundary mocked, so they assert UI behaviour only.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "@/layouts/AppShell";
import * as api from "@/services/api";
import type { HealthResponse } from "@/types/api";

const { signOutMock } = vi.hoisted(() => ({ signOutMock: vi.fn() }));

vi.mock("@/services/api", () => ({
  getHealth: vi.fn(),
}));

vi.mock("@/auth/AuthContext", () => ({
  useAuth: () => ({
    user: {
      id: "user-1",
      email: "ada@example.com",
      display_name: "Ada Lovelace",
      email_verified: true,
      created_at: "2026-01-01T00:00:00Z",
      organizations: [
        {
          org_id: "org-1",
          org_name: "Analytical",
          org_slug: "analytical",
          role: "owner",
          joined_at: "2026-01-01T00:00:00Z",
        },
      ],
    },
    signOut: signOutMock,
  }),
}));

const getHealth = vi.mocked(api.getHealth);

function renderShell(initialEntry = "/documents") {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Routes>
        <Route path="/login" element={<div>login page</div>} />
        <Route element={<AppShell />}>
          <Route path="/" element={<div>overview page</div>} />
          <Route path="/documents" element={<div>documents page</div>} />
          <Route path="/documents/:documentId" element={<div>document page</div>} />
          <Route path="/documents/:documentId/segments" element={<div>segments page</div>} />
          <Route path="/settings" element={<div>settings page</div>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

describe("AppShell", () => {
  beforeEach(() => {
    getHealth.mockReset();
    // Default to a pending request so tests that do not assert connectivity
    // never produce an out-of-band state update.
    getHealth.mockReturnValue(new Promise<HealthResponse>(() => {}));
    signOutMock.mockReset();
    signOutMock.mockResolvedValue(undefined);
  });

  it("renders the real navigation and marks the current destination", async () => {
    getHealth.mockResolvedValue({ status: "ok", version: "0.1.0", environment: "test" });
    renderShell("/documents");

    const nav = screen.getByRole("navigation", { name: "Workspace navigation" });
    expect(within(nav).getByRole("link", { name: "Overview" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Knowledge" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "LearnTrace" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Settings" })).toBeInTheDocument();

    const documents = within(nav).getByRole("link", { name: "Documents" });
    expect(documents).toHaveClass("is-active");
    expect(documents).toHaveAttribute("aria-current", "page");

    expect(await screen.findByText("API connected")).toBeInTheDocument();
  });

  it("shows parent breadcrumbs for a nested route", () => {
    renderShell("/documents/doc-1/segments");

    const crumbs = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(crumbs).getByRole("link", { name: "Documents" })).toHaveAttribute(
      "href",
      "/documents",
    );
    expect(within(crumbs).getByRole("link", { name: "Document" })).toHaveAttribute(
      "href",
      "/documents/doc-1",
    );
    expect(within(crumbs).getByText("Segment review")).toHaveAttribute("aria-current", "page");
  });

  it("opens the account menu and signs out from it", async () => {
    const user = userEvent.setup();
    renderShell("/documents");

    await user.click(screen.getByRole("button", { name: "Account menu" }));
    expect(screen.getByRole("menu", { name: "Account" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /settings/i })).toBeInTheDocument();

    await user.click(screen.getByRole("menuitem", { name: /sign out/i }));

    expect(signOutMock).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("login page")).toBeInTheDocument();
  });

  it("closes the account menu with Escape", async () => {
    const user = userEvent.setup();
    renderShell("/documents");

    await user.click(screen.getByRole("button", { name: "Account menu" }));
    expect(screen.getByRole("menu", { name: "Account" })).toBeInTheDocument();

    await user.keyboard("{Escape}");

    expect(screen.queryByRole("menu", { name: "Account" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Account menu" })).toHaveFocus();
  });

  it("persists the desktop collapse state", async () => {
    const user = userEvent.setup();
    renderShell("/documents");

    const app = document.querySelector(".app");
    expect(app).not.toHaveClass("is-collapsed");

    await user.click(screen.getByRole("button", { name: "Collapse sidebar" }));

    expect(document.querySelector(".app")).toHaveClass("is-collapsed");
    expect(window.localStorage.getItem("unmist.sidebar.collapsed")).toBe("1");
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeInTheDocument();
  });

  it("opens and closes the mobile navigation drawer", async () => {
    const user = userEvent.setup();
    renderShell("/documents");

    await user.click(screen.getByRole("button", { name: "Open navigation" }));
    expect(screen.getByRole("complementary", { name: "Primary navigation" })).toHaveClass("is-open");

    await user.keyboard("{Escape}");

    expect(screen.getByRole("complementary", { name: "Primary navigation" })).not.toHaveClass(
      "is-open",
    );
  });
});
