import { useWindowVirtualizer } from "@tanstack/react-virtual";
import {
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
  useEffect,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";

import { Button } from "../../components/ui";
import { useSelection } from "./selection";

const MIN_TILE = 200; // px
const GAP = 18; // px between tiles
const PICTURE_RATIO = 3 / 4; // height of a thumbnail to its width
const TILE_TEXT = 32; // px below the thumbnail
const TOP_BAR = 80; // px that the search bar covers while scrolling
const DEFAULT_COLUMNS = 4;

interface Box {
  width: number;
  top: number;
}

/** Follow the width of an element and its distance from the top of the page. */
function useBox(ref: RefObject<HTMLElement | null>): Box {
  const [box, setBox] = useState<Box>({ width: 0, top: 0 });
  useEffect(() => {
    const element = ref.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      setBox({
        width: element.clientWidth,
        top: element.getBoundingClientRect().top + globalThis.scrollY,
      });
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, [ref]);
  return box;
}

/** Return how many tiles fit in a row; two at least, four before the first measure. */
function columnsFor(width: number): number {
  if (width <= 0) return DEFAULT_COLUMNS;
  return Math.max(2, Math.floor((width + GAP) / (MIN_TILE + GAP)));
}

/** Return the index that a navigation key moves to, if it is one. */
function nextIndex(key: string, ctrl: boolean, current: number, columns: number, count: number) {
  const rowStart = current - (current % columns);
  switch (key) {
    case "ArrowRight":
      return current + 1;
    case "ArrowLeft":
      return current - 1;
    case "ArrowDown":
      return current + columns;
    case "ArrowUp":
      return current - columns;
    case "Home":
      return ctrl ? 0 : rowStart;
    case "End":
      return ctrl ? count - 1 : Math.min(count - 1, rowStart + columns - 1);
    default:
      return undefined;
  }
}

interface AssetGridProps<T extends { id: string }> {
  items: readonly T[];
  label: string;
  renderItem: (item: T, focusable: boolean) => ReactNode;
  hasMore?: boolean;
  loadingMore?: boolean;
  onLoadMore?: () => void;
}

/** Virtualized grid of tiles with arrow-key focus and loading while scrolling. */
export function AssetGrid<T extends { id: string }>({
  items,
  label,
  renderItem,
  hasMore = false,
  loadingMore = false,
  onLoadMore,
}: AssetGridProps<T>) {
  const { t } = useTranslation();
  const selection = useSelection();
  const grid = useRef<HTMLDivElement>(null);
  const box = useBox(grid);
  const columns = columnsFor(box.width);
  const rowCount = Math.ceil(items.length / columns);
  const tile = box.width > 0 ? (box.width - GAP * (columns - 1)) / columns : 200;
  const [active, setActive] = useState(0);
  const pendingFocus = useRef<number | null>(null);
  const activeIndex = Math.min(active, items.length - 1);

  const virtualizer = useWindowVirtualizer({
    count: rowCount,
    estimateSize: () => tile * PICTURE_RATIO + TILE_TEXT + GAP,
    overscan: 3,
    scrollMargin: box.top,
    scrollPaddingStart: TOP_BAR,
  });
  const rows = virtualizer.getVirtualItems();
  const lastRow = rows.at(-1)?.index ?? -1;

  useEffect(() => {
    if (onLoadMore && hasMore && !loadingMore && lastRow >= rowCount - 2) onLoadMore();
  }, [onLoadMore, hasMore, loadingMore, lastRow, rowCount]);

  useEffect(() => {
    const index = pendingFocus.current;
    if (index === null) return;
    const target = grid.current?.querySelector<HTMLElement>(
      `[data-grid-index="${String(index)}"] [data-grid-focus]`,
    );
    if (target) {
      target.focus();
      pendingFocus.current = null;
    }
  });

  const indexOf = (target: EventTarget): number | undefined => {
    if (!(target instanceof HTMLElement)) return undefined;
    const cell = target.closest<HTMLElement>("[data-grid-index]");
    return cell ? Number(cell.dataset.gridIndex) : undefined;
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const current = indexOf(event.target);
    if (current === undefined) return;
    const next = nextIndex(event.key, event.ctrlKey, current, columns, items.length);
    if (next === undefined) return;
    event.preventDefault();
    if (next >= items.length && hasMore) onLoadMore?.();
    const target = Math.max(0, Math.min(items.length - 1, next));
    setActive(target);
    pendingFocus.current = target;
    virtualizer.scrollToIndex(Math.floor(target / columns));
  };

  return (
    <div className="space-y-4">
      <div
        ref={grid}
        role="grid"
        aria-label={label}
        aria-rowcount={rowCount}
        aria-colcount={columns}
        aria-multiselectable={selection ? true : undefined}
        onKeyDown={onKeyDown}
        onFocus={(event) => {
          const index = indexOf(event.target);
          if (index !== undefined) setActive(index);
        }}
        className="relative"
        style={{ height: virtualizer.getTotalSize() }}
      >
        {rows.map((row) => (
          <div
            key={row.key}
            role="row"
            aria-rowindex={row.index + 1}
            data-index={row.index}
            ref={virtualizer.measureElement}
            className="absolute left-0 top-0 grid w-full"
            style={{
              transform: `translateY(${String(row.start - box.top)}px)`,
              gridTemplateColumns: `repeat(${String(columns)}, minmax(0, 1fr))`,
              columnGap: GAP,
              paddingBottom: GAP,
            }}
          >
            {items.slice(row.index * columns, (row.index + 1) * columns).map((item, column) => {
              const index = row.index * columns + column;
              return (
                <div
                  key={item.id}
                  role="gridcell"
                  aria-colindex={column + 1}
                  aria-selected={selection?.has(item.id)}
                  data-grid-index={index}
                  className="min-w-0"
                >
                  {renderItem(item, index === activeIndex)}
                </div>
              );
            })}
          </div>
        ))}
      </div>
      {onLoadMore && hasMore && (
        <div className="flex justify-center">
          <Button variant="secondary" busy={loadingMore} onClick={onLoadMore}>
            {t("common.loadMore")}
          </Button>
        </div>
      )}
    </div>
  );
}
