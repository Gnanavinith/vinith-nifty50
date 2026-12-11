export default function EmptyState({ title, description, action = null }) {
  return (
    <div className="rounded-[12px] border border-dashed border-[var(--border)] bg-[var(--surface-2)]/60 p-6 text-center space-y-2">
      <div className="text-[0.875rem] font-semibold text-[var(--text)]">{title}</div>
      {description && (
        <p className="text-[0.875rem] text-[var(--text-muted)] max-w-md mx-auto leading-relaxed">
          {description}
        </p>
      )}
      {action && <div className="pt-2 flex justify-center">{action}</div>}
    </div>
  );
}
