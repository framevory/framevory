/** On and off control that acts at once; the label and the hint stand beside it. */
export function Switch({
  checked,
  labelledBy,
  describedBy,
  disabled = false,
  onChange,
}: {
  checked: boolean;
  labelledBy: string;
  describedBy?: string;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-labelledby={labelledBy}
      aria-describedby={describedBy}
      disabled={disabled}
      className={`relative h-6 w-10 shrink-0 rounded-full disabled:cursor-not-allowed disabled:opacity-55 motion-safe:transition-colors ${checked ? "bg-solid" : "bg-line-strong"}`}
      onClick={() => {
        onChange(!checked);
      }}
    >
      <span
        aria-hidden
        className={`absolute left-0.75 top-0.75 size-4.5 rounded-full bg-panel motion-safe:transition-transform ${checked ? "translate-x-4" : ""}`}
      />
    </button>
  );
}
