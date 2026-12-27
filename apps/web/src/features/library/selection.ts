import { createContext, useContext } from "react";

export const MAX_SELECTED = 200;

export interface Selection {
  count: number;
  has: (id: string) => boolean;
  toggle: (id: string, range: boolean) => void;
}

export const SelectionContext = createContext<Selection | undefined>(undefined);

/** Return the selection of the list around a tile, if its files can be selected. */
export function useSelection(): Selection | undefined {
  return useContext(SelectionContext);
}

/** Return the ids from the last changed file to this one, in the order of the list. */
export function idsBetween(order: readonly string[], anchor: string, id: string): string[] {
  const ends = [order.indexOf(anchor), order.indexOf(id)];
  if (ends.includes(-1)) return [id];
  return order.slice(Math.min(...ends), Math.max(...ends) + 1);
}
