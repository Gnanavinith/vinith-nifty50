export default function Card({ children, className = "", padding = "p-4 sm:p-6" }) {
  return (
    <section
      className={`bg-[var(--surface)] border border-[var(--border)] rounded-[12px] shadow-[var(--shadow-sm)] ${padding} ${className}`}
    >
      {children}
    </section>
  );
}
