/**
 * Shared test setup.
 *
 * Only two things are global: the jest-dom matchers and per-test cleanup.
 * Session storage is cleared so an auth test can never leak into the next one.
 */

import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
});
