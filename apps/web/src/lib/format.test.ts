import { describe, expect, it } from "vitest";

import { formatDuration } from "./format";

describe("formatDuration", () => {
  it("shows minutes and seconds, and hours only for long videos", () => {
    expect([-5, 0, 9_999, 61_000, 3_600_000, 3_725_000].map(formatDuration)).toEqual([
      "0:00",
      "0:00",
      "0:09",
      "1:01",
      "1:00:00",
      "1:02:05",
    ]);
  });
});
