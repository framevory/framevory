/** Command for a terminal of the server. */
export function Command({ children }: { children: string }) {
  return (
    <code className="mt-1.5 block w-fit rounded-md bg-hover px-2 py-1 font-mono text-xs text-ink wrap-anywhere">
      {children}
    </code>
  );
}
