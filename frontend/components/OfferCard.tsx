import { dateText, MODE_LABEL, money } from "@/lib/format";
import type { Offer } from "@/lib/types";

export default function OfferCard({ offer }: { offer: Offer }) {
  const d = offer.details;
  const rows: [string, string | number | null | undefined][] =
    offer.kind === "flight"
      ? [
          ["Havayolu", d.airline],
          ["Gidiş", d.depart && dateText(d.depart, true)],
          ["Varış", d.arrive && dateText(d.arrive, true)],
          ["Dönüş", d.return_depart && dateText(d.return_depart, true)],
          ["Dönüş varışı", d.return_arrive && dateText(d.return_arrive, true)],
          ["Aktarma", d.stops == null ? null : d.stops === 0 ? "Direkt" : d.stops],
          ["Puan", d.rating],
        ]
      : [
          ["Adres", d.address],
          ["Giriş", d.checkin && dateText(d.checkin)],
          ["Çıkış", d.checkout && dateText(d.checkout)],
          ["Puan", d.rating],
        ];
  const { source } = offer;
  return (
    <article className="flex flex-col rounded-xl bg-white p-4 shadow-sm">
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-semibold uppercase text-slate-500">{offer.kind === "flight" ? "Uçuş" : "Otel"}</p>
        {source.mode === "mock" && (
          <span className="rounded-full bg-yellow-200 px-2 py-0.5 text-xs font-bold text-yellow-900">örnek veri</span>
        )}
      </div>
      <h3 className="mt-1 break-words font-semibold">{offer.title}</h3>
      <p className="text-2xl font-bold">{money(offer.price, offer.currency)}</p>
      <dl className="mt-2 space-y-1 text-sm">
        {rows.filter(([, value]) => value != null && value !== "").map(([label, value]) => (
          <div key={label} className="flex justify-between gap-3">
            <dt className="text-slate-500">{label}</dt>
            <dd className="text-right">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-auto pt-3 text-xs text-slate-500">
        Kaynak:{" "}
        {source.url?.startsWith("http") ? (
          <a className="underline" href={source.url} target="_blank" rel="noreferrer">{source.provider}</a>
        ) : (
          source.provider
        )}{" "}
        · {MODE_LABEL[source.mode]} · {dateText(source.fetched_at)}
      </p>
    </article>
  );
}
