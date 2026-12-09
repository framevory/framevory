import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AssetGrid } from "./AssetGrid";

const ITEMS = Array.from({ length: 10 }, (_, index) => ({
  id: `item-${String(index)}`,
  name: `Item ${String(index)}`,
}));

/** Render a grid of buttons; the default grid has four columns in tests. */
function renderGrid(props: { hasMore?: boolean; onLoadMore?: () => void } = {}) {
  render(
    <AssetGrid
      items={ITEMS}
      label="Items"
      {...props}
      renderItem={(item, focusable) => (
        <button type="button" data-grid-focus tabIndex={focusable ? 0 : -1}>
          {item.name}
        </button>
      )}
    />,
  );
}

/** Return the button of an item. */
function item(index: number) {
  return screen.getByRole("button", { name: `Item ${String(index)}` });
}

describe("asset grid", () => {
  it("keeps one tab stop and moves focus with arrow keys", () => {
    renderGrid();
    expect(screen.getByRole("grid", { name: "Items" })).toBeInTheDocument();
    expect(item(0)).toHaveAttribute("tabindex", "0");
    expect(item(1)).toHaveAttribute("tabindex", "-1");

    item(0).focus();
    fireEvent.keyDown(item(0), { key: "ArrowRight" });
    expect(item(1)).toHaveFocus();
    expect(item(1)).toHaveAttribute("tabindex", "0");
    expect(item(0)).toHaveAttribute("tabindex", "-1");

    fireEvent.keyDown(item(1), { key: "ArrowDown" });
    expect(item(5)).toHaveFocus();
    fireEvent.keyDown(item(5), { key: "End" });
    expect(item(7)).toHaveFocus();
    fireEvent.keyDown(item(7), { key: "Home" });
    expect(item(4)).toHaveFocus();
    fireEvent.keyDown(item(4), { key: "End", ctrlKey: true });
    expect(item(9)).toHaveFocus();
    fireEvent.keyDown(item(9), { key: "ArrowDown" });
    expect(item(9)).toHaveFocus();
    fireEvent.keyDown(item(9), { key: "Home", ctrlKey: true });
    expect(item(0)).toHaveFocus();
    fireEvent.keyDown(item(0), { key: "ArrowUp" });
    expect(item(0)).toHaveFocus();
  });

  it("loads more items when asked or when the end is near", () => {
    const onLoadMore = vi.fn();
    renderGrid({ hasMore: true, onLoadMore });
    expect(onLoadMore).toHaveBeenCalled();
    onLoadMore.mockClear();
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(onLoadMore).toHaveBeenCalledTimes(1);
  });
});
