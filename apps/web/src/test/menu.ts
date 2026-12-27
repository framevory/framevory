import { fireEvent, screen } from "@testing-library/react";

/** Open an actions menu and select one of its entries. */
export async function selectAction(menu: string, action: string) {
  fireEvent.click(await screen.findByRole("button", { name: menu }));
  fireEvent.click(screen.getByRole("menuitem", { name: action }));
}
