/** A line of text with one highlighted phrase: the product in one mark. */
export function Logo({ className = '' }: { className?: string }) {
  return (
    <span className={`inline-flex items-center text-lg font-bold tracking-tight ${className}`}>
      Local
      <span className="relative isolate px-0.5">
        <span
          aria-hidden
          className="absolute inset-x-0 bottom-0.5 -z-10 h-2.5 rounded-xs bg-mark-strong/70"
        />
        Mind
      </span>
    </span>
  )
}
