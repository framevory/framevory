/** The mark of Framevory: a letter F in a rounded square. */
export function Logo({ className = "size-6" }: { className?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 24 24" fill="none" className={`shrink-0 ${className}`}>
      <rect x="2" y="2" width="20" height="20" rx="6" className="fill-solid" />
      <path
        d="M7.5 17V7.5H17M7.5 12.3H14"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="stroke-on-solid"
      />
    </svg>
  );
}
