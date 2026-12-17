import "@testing-library/jest-dom/vitest";
import "../i18n";

import { cleanup, configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";

configure({ asyncUtilTimeout: 5000 }); // ms, for slow CI runners

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
