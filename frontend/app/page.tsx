"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";
import AgentFlow, { isObjection } from "@/components/AgentFlow";
import BudgetBar from "@/components/BudgetBar";
import Conversation from "@/components/Conversation";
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
  const [text, setText] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [result, setResult] = useState<Result | null>(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [error, setError] = useState("");
  const [running, setRunning] = useState(false);
  const [count, setCount] = useState(0); // ekranda açılmış mesaj sayısı
  const [tab, setTab] = useState<"advice" | "offers" | "trip">("advice");
  const [activeDay, setActiveDay] = useState<number | null>(null);
  const [seen, setSeen] = useState(false); // konuşma ekranı geçildi mi
  const [panel, setPanel] = useState(true); // soldaki ajan akışı açık mı
  const controller = useRef<AbortController | null>(null);
  const previous = useRef<Result["request"] | null>(null); // son plan: "bütçe 80 bin olsun" diyebilmek için
  const [remembered, setRemembered] = useState(false);
  const run = useRef(0); // geçmişteki kayıtlar hangi plana ait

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
    setSeen(false);
  }

  // Tarayıcının geri tuşu: sonuçlar -> konuşma -> ana ekran
  function remember(view: "talk" | "results") {
    window.history.pushState({ view, run: run.current }, "");
  }

  function startRun() {
    reset();
    run.current += 1;
    remember("talk");
  }

  function forget() {
    previous.current = null;
    setRemembered(false);
  }

  function goHome() {
    reset();
    forget(); // ana ekrandan yazılan cümle eski planla karışmasın
    run.current += 1;
  }

  function showResults() {
    setSeen(true);
    remember("results");
  }

  useEffect(() => {
    function onBack(event: PopStateEvent) {
      const view = event.state?.view;
      if (!view) {
        reset();
        forget();
      }
      else if (event.state.run !== run.current) window.history.back(); // eski planın kaydını atla
      else setSeen(view === "results");
    }
    window.addEventListener("popstate", onBack);
    return () => window.removeEventListener("popstate", onBack);
  }, []);

  function showSample() {
    startRun();
    setMessages(sample.log as Message[]);
    setResult(sample as unknown as Result);
  }

  async function plan(request: string) {
    startRun();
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
      setError(problem instanceof TypeError ? "Could not reach the server. Is the API running?" : (problem as Error).message);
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
  const ready = result && !busy && seen ? result : null;
  const finished = Boolean(result) && !busy;

  const selected = result?.offers.filter((o) => result.selected_ids.includes(o.id)) ?? [];
  const mockPrices = result?.offers.some((x) => x.source.mode === "mock");
  const mockPlaces = result?.places.some((x) => x.source.mode === "mock");

  // Açılış ekranı: her şey ortada, tek bir grup halinde
  const empty = messages.length === 0 && !running && !question && !error;

  const talking = !empty && !question && !error && !seen;

  const tabs = [["advice", "Recommendation"], ["offers", "Flight and hotel"], ["trip", "Map and itinerary"]] as const;
  const slide = { advice: "", offers: "translate-x-full", trip: "translate-x-[200%]" }[tab];

  return (
    <main className={`mx-auto flex flex-col p-3 ${empty ? "min-h-dvh max-w-4xl justify-center gap-6" : "max-w-7xl gap-3 lg:h-dvh lg:min-h-[640px]"}`}>
      <header className={`flex flex-wrap items-center gap-3 ${empty ? "rise flex-col text-center" : ""}`}>
        <h1 className={`font-extrabold ${empty ? "text-4xl md:text-5xl" : "text-xl"}`}>
          <button type="button" onClick={goHome} title="Back to home">BütçeRota</button>
        </h1>
        <p className={`text-slate-600 ${empty ? "" : "hidden text-sm md:block"}`}>Agents research and check each other; every price shows its source.</p>
        {ready && (mockPrices || mockPlaces) && (
          <p className="rise ml-auto border-b-4 border-[#ffd43b] text-sm font-bold">
            {mockPrices ? "Sample data, prices are not real" : "Places to visit are sample data"}
          </p>
        )}
      </header>

      {empty && <h2 className="rise text-center text-2xl font-bold">What kind of trip do you want?</h2>}

      <form
        className="flex flex-col gap-2 rounded-2xl bg-navy p-3 shadow-lg md:flex-row"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) plan(text.trim());
        }}
      >
        <label htmlFor="request" className="sr-only">What kind of trip do you want?</label>
        <input
          id="request"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="e.g. From Ankara on 2 January 2027, 4 nights in Rome, 45,000 TL, I like history and food"
          className="min-w-0 flex-1 rounded-xl bg-white px-4 py-2.5 placeholder:text-slate-400"
        />
        <button disabled={busy || !text.trim()} className="rounded-xl bg-accent px-8 py-2.5 font-bold text-white transition hover:brightness-110 active:scale-95 disabled:opacity-50">
          {busy ? "Planning…" : "Plan"}
        </button>
        <button type="button" onClick={showSample} className="rounded-xl border border-white/40 px-4 py-2.5 font-bold text-white transition hover:bg-white/10">
          Show saved plan
        </button>
      </form>

      {remembered && !busy && (
        <p className="flex flex-wrap items-center justify-between gap-2 px-1 text-sm text-slate-600">
          <span>You can change this plan: “make the budget 80,000”, “nature instead of museums”, “I want a direct flight”.</span>
          <button type="button" className="font-bold text-accent-dark underline"
            onClick={() => { goHome(); setText(""); }}>
            Start a new plan
          </button>
        </p>
      )}

      {question && (
        <form
          className="rise rounded-2xl border-2 border-accent bg-white p-4"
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
            <button className="rounded-xl bg-accent px-6 font-bold text-white">Send</button>
          </div>
        </form>
      )}

      {error && <p role="alert" className="rise rounded-2xl bg-rose-100 p-3 text-rose-800">{error}</p>}

      {empty && (
        <div className="rise flex justify-center">
          <FlightPath />
        </div>
      )}

      {talking && (
        <Conversation messages={messages.slice(0, count)} typing={busy} ready={finished} onContinue={showResults} />
      )}

      {!talking && messages.length > 0 && (
        <div className={`grid min-h-0 flex-1 transition-[grid-template-columns] duration-500 lg:grid-rows-[minmax(0,1fr)] ${panel ? "gap-3 lg:grid-cols-[300px_20px_minmax(0,1fr)]" : "gap-3 lg:grid-cols-[0px_20px_minmax(0,1fr)] lg:gap-x-1.5"}`}>
          <aside className={`min-h-0 min-w-0 overflow-hidden ${panel ? "" : "hidden lg:invisible lg:block"}`}>
            <div className="h-full lg:w-[300px]">
              <AgentFlow messages={messages.slice(0, count)} running={busy} approved={result?.report.within_budget} />
            </div>
          </aside>
          <button type="button" onClick={() => setPanel((open) => !open)} aria-expanded={panel}
            aria-label={panel ? "Hide agent feed" : "Show agent feed"} title={panel ? "Hide agent feed" : "Show agent feed"}
            className="rounded-lg bg-white py-1 text-lg font-bold text-accent-dark shadow-sm transition-colors hover:bg-navy hover:text-white">
            {panel ? "‹" : "›"}
          </button>

          {ready && (
            <div className="flex min-h-0 min-w-0 flex-col gap-3">
              <div className="shrink-0"><BudgetBar report={ready.report} budget={ready.request.budget_try} /></div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div role="tablist" className="relative grid grid-cols-3 border-b border-navy/20">
                  <span className={`absolute -bottom-px left-0 h-0.5 w-1/3 bg-navy transition-transform duration-300 ${slide}`} />
                  {tabs.map(([id, label]) => (
                    <button key={id} role="tab" aria-selected={tab === id} type="button" onClick={() => setTab(id)}
                      className={`relative px-3 py-1.5 text-sm font-bold sm:px-5 transition-colors ${tab === id ? "text-navy" : "text-slate-500 hover:text-navy"}`}>
                      {label}
                    </button>
                  ))}
                </div>
                <p className="text-sm font-semibold text-slate-600">
                  {ready.destination_name ?? ready.request.destination} · {dateText(ready.request.start_date)} · {ready.request.nights} {ready.request.nights === 1 ? "night" : "nights"} · {ready.request.travelers} {ready.request.travelers === 1 ? "traveler" : "travelers"}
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
