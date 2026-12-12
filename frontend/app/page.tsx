"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";
import AgentFlow, { isObjection } from "@/components/AgentFlow";
import BudgetBar from "@/components/BudgetBar";
import DayProgram from "@/components/DayProgram";
import FlightPath from "@/components/FlightPath";
import OfferCard from "@/components/OfferCard";
import RecommendationCard from "@/components/RecommendationCard";
import { streamPlan } from "@/lib/api";
import { dateText } from "@/lib/format";
import sample from "@/lib/sample_result.json";
import type { Message, Result } from "@/lib/types";

const Map = dynamic(() => import("@/components/Map"), { ssr: false });

export default function Home() {
  const [text, setText] = useState("Ankara'dan 4 gece Roma, 40.000 TL, müze ve yemek seviyorum.");
  const [messages, setMessages] = useState<Message[]>([]);
  const [result, setResult] = useState<Result | null>(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [error, setError] = useState("");
  const [running, setRunning] = useState(false);
  const [count, setCount] = useState(0); // ekranda açılmış mesaj sayısı
  const [tab, setTab] = useState<"advice" | "offers" | "trip">("advice");
  const [activeDay, setActiveDay] = useState<number | null>(null);
  const controller = useRef<AbortController | null>(null);
  const previous = useRef<Result["request"] | null>(null); // son plan: "bütçe 80 bin olsun" diyebilmek için
  const [remembered, setRemembered] = useState(false);

  function reset() {
    controller.current?.abort();
    setMessages([]);
    setResult(null);
    setQuestion("");
    setAnswer("");
    setError("");
    setRunning(false);
    setCount(0);
    setTab("advice");
    setActiveDay(null);
  }

  function showSample() {
    reset();
    setMessages(sample.log as Message[]);
    setResult(sample as unknown as Result);
  }

  async function plan(request: string) {
    reset();
    const current = new AbortController();
    controller.current = current;
    setRunning(true);
    try {
      await streamPlan(request, (e) => {
        if (current.signal.aborted) return;
        if (e.event === "message") setMessages((list) => [...list, e.data]);
        if (e.event === "question") setQuestion(e.data.question);
        if (e.event === "result") {
          previous.current = e.data.request;
          setRemembered(true);
          setResult(e.data);
        }
        if (e.event === "error") setError(e.data.message);
      }, current.signal, previous.current);
    } catch (problem) {
      if (current.signal.aborted) return;
      setError(problem instanceof TypeError ? "Sunucuya ulaşılamadı. API çalışıyor mu?" : (problem as Error).message);
    }
    if (!current.signal.aborted) setRunning(false);
  }

  // Mesajlar tek tek açılır; böylece ajanların sırası ve itiraz izlenebilir
  useEffect(() => {
    if (count >= messages.length) return;
    const wait = count === 0 ? 200 : isObjection(messages[count - 1]) ? 1800 : 700;
    const timer = setTimeout(() => setCount((c) => c + 1), wait);
    return () => clearTimeout(timer);
  }, [count, messages]);

  const busy = running || count < messages.length;
  const ready = result && !busy ? result : null;

  const selected = result?.offers.filter((o) => result.selected_ids.includes(o.id)) ?? [];
  const mockPrices = result?.offers.some((x) => x.source.mode === "mock");
  const mockPlaces = result?.places.some((x) => x.source.mode === "mock");

  // Açılış ekranı: her şey ortada, tek bir grup halinde
  const empty = messages.length === 0 && !running && !question && !error;

  const tabs = [["advice", "Öneri"], ["offers", "Uçuş ve otel"], ["trip", "Harita ve program"]] as const;
  const slide = { advice: "", offers: "translate-x-full", trip: "translate-x-[200%]" }[tab];

  return (
    <main className={`mx-auto flex flex-col p-3 ${empty ? "min-h-dvh max-w-4xl justify-center gap-6" : "max-w-7xl gap-3 lg:h-dvh lg:min-h-[640px]"}`}>
      <header className={`flex flex-wrap items-center gap-3 ${empty ? "rise flex-col text-center" : ""}`}>
        <h1 className={`font-extrabold ${empty ? "text-4xl md:text-5xl" : "text-xl"}`}>BütçeRota</h1>
        <p className={`text-slate-600 ${empty ? "" : "hidden text-sm md:block"}`}>Ajanlar araştırır, birbirini denetler; her fiyatın kaynağı görünür.</p>
        {ready && (mockPrices || mockPlaces) && (
          <p className="rise ml-auto rounded-full bg-[#ffd43b] px-4 py-1 text-sm font-bold">
            {mockPrices ? "Örnek veri, fiyatlar gerçek değil" : "Gezilecek yerler örnek veridir"}
          </p>
        )}
      </header>

      {empty && <h2 className="rise text-center text-2xl font-bold">Nasıl bir seyahat istiyorsun?</h2>}

      <form
        className="flex flex-col gap-2 rounded-2xl bg-navy p-3 shadow-lg md:flex-row"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) plan(text.trim());
        }}
      >
        <label htmlFor="request" className="sr-only">Nasıl bir seyahat istiyorsun?</label>
        <input
          id="request"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Nasıl bir seyahat istiyorsun?"
          className="min-w-0 flex-1 rounded-xl bg-white px-4 py-2.5"
        />
        <button disabled={busy || !text.trim()} className="rounded-xl bg-teal px-8 py-2.5 font-bold text-white transition hover:brightness-110 active:scale-95 disabled:opacity-50">
          {busy ? "Planlanıyor…" : "Planla"}
        </button>
        <button type="button" onClick={showSample} className="rounded-xl border border-white/40 px-4 py-2.5 font-bold text-white transition hover:bg-white/10">
          Kayıtlı planı göster
        </button>
      </form>

      {remembered && !busy && (
        <p className="flex flex-wrap items-center justify-between gap-2 px-1 text-sm text-slate-600">
          <span>Bu planı değiştirebilirsin: “bütçe 80 bin olsun”, “müze yerine doğa”, “direkt uçuş istiyorum”.</span>
          <button type="button" className="font-bold text-teal-dark underline"
            onClick={() => { previous.current = null; setRemembered(false); reset(); setText(""); }}>
            Sıfırdan yeni plan
          </button>
        </p>
      )}

      {question && (
        <form
          className="rise rounded-2xl border-2 border-teal bg-white p-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (!answer.trim()) return;
            const full = `${text.trim()} ${answer.trim()}`;
            setText(full);
            plan(full);
          }}
        >
          <label htmlFor="answer" className="font-bold">{question}</label>
          <div className="mt-2 flex gap-2">
            <input id="answer" value={answer} onChange={(e) => setAnswer(e.target.value)} className="min-w-0 flex-1 rounded-xl border border-slate-300 px-4 py-2" />
            <button className="rounded-xl bg-teal px-6 font-bold text-white">Gönder</button>
          </div>
        </form>
      )}

      {error && <p role="alert" className="rise rounded-2xl bg-rose-100 p-3 text-rose-800">{error}</p>}

      {empty && (
        <div className="rise flex justify-center">
          <FlightPath />
        </div>
      )}

      {(messages.length > 0 || running) && (
        <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-[300px_minmax(0,1fr)] lg:grid-rows-[minmax(0,1fr)]">
          <aside className="min-h-0">
            <AgentFlow messages={messages.slice(0, count)} running={busy} approved={result?.report.within_budget} />
          </aside>

          {!ready && (
            <div className="grid place-items-center rounded-2xl border-2 border-dashed border-slate-300 p-8 text-slate-500">
              <p className="animate-pulse font-semibold">Plan hazırlanıyor…</p>
            </div>
          )}

          {ready && (
            <div className="flex min-h-0 min-w-0 flex-col gap-3">
              <div className="shrink-0"><BudgetBar report={ready.report} budget={ready.request.budget_try} /></div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div role="tablist" className="relative grid grid-cols-3 rounded-full bg-white p-1 shadow-sm">
                  <span className={`absolute inset-y-1 left-1 w-[calc((100%-0.5rem)/3)] rounded-full bg-navy transition-transform duration-300 ${slide}`} />
                  {tabs.map(([id, label]) => (
                    <button key={id} role="tab" aria-selected={tab === id} type="button" onClick={() => setTab(id)}
                      className={`relative px-3 py-1.5 text-sm font-bold sm:px-5 transition-colors ${tab === id ? "text-white" : "text-navy"}`}>
                      {label}
                    </button>
                  ))}
                </div>
                <p className="text-sm font-semibold text-slate-600">
                  {ready.request.destination} · {dateText(ready.request.start_date)} · {ready.request.nights} gece · {ready.request.travelers} kişi
                </p>
              </div>

              {tab === "advice" ? (
                <div key="advice" className="rise min-h-0 flex-1 overflow-y-auto">
                  {ready.recommendation && <RecommendationCard value={ready.recommendation} />}
                </div>
              ) : tab === "offers" ? (
                <div key="offers" className="grid min-h-0 flex-1 gap-3 overflow-y-auto md:grid-cols-2">
                  {selected.map((offer, index) => (
                    <div key={offer.id} className="rise" style={{ animationDelay: `${index * 140}ms` }}>
                      <div className="lift h-full rounded-2xl">
                        <OfferCard
                          offer={offer}
                          totalTry={offer.kind === "flight" ? ready.report.flights_try : ready.report.hotel_try}
                          nights={ready.request.nights}
                          travelers={ready.request.travelers}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div key="trip" className="rise grid min-h-0 flex-1 gap-3 md:grid-cols-2 md:grid-rows-[minmax(0,1fr)]">
                  <div className="min-h-72">
                    <Map days={ready.days} places={ready.places} hotel={selected.find((o) => o.kind === "hotel")} active={activeDay} />
                  </div>
                  <div className="min-h-0">
                    <DayProgram days={ready.days} places={ready.places} start={ready.request.start_date} active={activeDay} onSelect={setActiveDay} />
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </main>
  );
}
