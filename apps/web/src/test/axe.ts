import axe from "axe-core";
import { expect } from "vitest";

/** Fail with the rule and the elements when axe finds accessibility problems on the page. */
export async function expectAccessible(root: Element = document.body) {
  const result = await axe.run(root, {
    rules: { "color-contrast": { enabled: false } }, // jsdom has no layout or colors
  });
  const problems = result.violations.map(
    (violation) =>
      `${violation.id}: ${violation.nodes.map((node) => node.target.join(" ")).join(", ")}`,
  );
  expect(problems).toEqual([]);
}
