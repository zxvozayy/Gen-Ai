export default function Card({ label, title, children }: { label?: string; title?: string; children: React.ReactNode }) {
  return (
    <section className="rise h-full rounded-2xl bg-white p-4 shadow-lg shadow-slate-200/70">
      {label && <p className="text-xs font-bold uppercase tracking-wide text-accent-dark">{label}</p>}
      {title && <h2 className="text-lg font-bold">{title}</h2>}
      {children}
    </section>
  );
}
