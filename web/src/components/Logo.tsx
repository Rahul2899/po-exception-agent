/** The brand mark: a plumb bob on a line. */
export function Logo({ size = 20 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="7" fill="var(--brand)" />
      <path d="M9 8h14M16 8v11" stroke="var(--bg)" strokeWidth="2.6" strokeLinecap="round" />
      <path d="M16 18.5l-4.5 6.5h9z" fill="var(--bg)" strokeLinejoin="round" />
    </svg>
  );
}
