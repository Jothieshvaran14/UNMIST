/**
 * Route guard regression.
 *
 * Every workspace screen must require a session. An anonymous visitor asking
 * for a protected path is sent to sign-in and the requested path is preserved
 * in navigation state so they can return after authenticating.
 */

import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import App from "@/App";

describe("protected routes", () => {
  beforeEach(() => {
    sessionStorage.clear();
    localStorage.clear();
    window.history.pushState({}, "", "/questions");
  });

  it("redirects an anonymous visitor to sign in", async () => {
    render(<App />);

    expect(await screen.findByRole("heading", { name: /sign in/i })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/login");
  });
});
