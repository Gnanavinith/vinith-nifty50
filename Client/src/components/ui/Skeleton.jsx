export function Skeleton({ className = "h-4 w-full" }) {
  return (
    <div
      aria-hidden="true"
      className={`animate-pulse rounded-[8px] bg-[var(--surface-2)] ${className}`}
    />
  );
}

export function StatCardSkeleton() {
  return (
    <div className="bg-[var(--surface)] border border-[var(--border)] rounded-[12px] p-4 space-y-2 min-h-[116px]">
      <Skeleton className="h-3 w-24" />
      <Skeleton className="h-7 w-28" />
      <Skeleton className="h-3 w-36" />
    </div>
  );
}

export function HeroSkeleton() {
  return (
    <div className="bg-[var(--surface)] border border-[var(--border)] rounded-[12px] p-4 sm:p-6 space-y-4 min-h-[340px]">
      <div className="space-y-2 border-b border-[var(--border)] pb-4">
        <Skeleton className="h-4 w-36" />
        <Skeleton className="h-9 w-56" />
        <Skeleton className="h-12 w-full" />
      </div>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
        {Array.from({ length: 8 }).map((_, i) => (
          <Skeleton key={i} className="h-14 w-full" />
        ))}
      </div>
      <Skeleton className="h-20 w-full" />
    </div>
  );
}

export function PanelSkeleton({ height = "min-h-[240px]" }) {
  return (
    <div className={`bg-[var(--surface)] border border-[var(--border)] rounded-[12px] p-4 sm:p-6 space-y-4 ${height}`}>
      <div className="flex justify-between items-center">
        <Skeleton className="h-5 w-48" />
        <Skeleton className="h-8 w-28" />
      </div>
      <Skeleton className="h-36 w-full" />
    </div>
  );
}

export default Skeleton;
