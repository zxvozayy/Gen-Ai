"use client";

import dynamic from "next/dynamic";
import { useRef, useState } from "react";
import AgentFlow from "@/components/AgentFlow";
import BudgetBar from "@/components/BudgetBar";
import DayProgram from "@/components/DayProgram";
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
  const controller = useRef<AbortController | null>(null);

  function reset() {
    controller.current?.abort();
    setMessages([]);
    setResult(null);
    setQuestion("");
    setAnswer("");
    setError("");
    setRunning(false);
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
        if (e.event === "result") setResult(e.data);
        if (e.event === "error") setError(e.data.message);
      }, current.signal);
    } catch (problem) {
      if (current.signal.aborted) return;
      setError(problem instanceof TypeError ? "Sunucuya ulaşılamadı. API çalışıyor mu?" : (problem as Error).message);
    }
    if (!current.signal.aborted) setRunning(false);
  }

  const selected = result?.offers.filter((o) => result.selected_ids.includes(o.id)) ?? [];
  const isMock = result && [...result.offers, ...result.places].some((x) => x.source.mode === "mock");

  return (
    <main className="mx-auto max-w-6xl space-y-4 p-4">
      <header>
        <h1 className="text-2xl font-bold">BütçeRota</h1>
        <p className="text-sm text-slate-600">Ajanlar araştırır, birbirini denetler; her fiyatın kaynağı görünür.</p>
      </header>

      <form
        className="rounded-xl bg-white p-4 shadow-sm"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) plan(text.trim());
        }}
      >
        <label htmlFor="request" className="text-sm font-semibold">Nasıl bir seyahat istiyorsun?</label>
        <textarea
          id="request"
          rows={2}
          value={text}
          onChange={(e) => setText(e.target.value)}
          className="mt-1 w-full rounded-lg border border-slate-300 p-2"
        />
        <div className="mt-2 flex flex-wrap gap-2">
          <button disabled={running || !text.trim()} className="rounded-lg bg-slate-900 px-4 py-2 font-semibold text-white disabled:opacity-50">
            {running ? "Planlanıyor…" : "Planla"}
          </button>
          <button type="button" onClick={showSample} className="rounded-lg border border-slate-300 px-4 py-2">
            Kayıtlı planı göster
          </button>
        </div>
      </form>

      {question && (
        <form
          className="rounded-xl border-2 border-sky-500 bg-sky-50 p-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (!answer.trim()) return;
            const full = `${text.trim()} ${answer.trim()}`;
            setText(full);
            plan(full);
          }}
        >
          <label htmlFor="answer" className="font-semibold">{question}</label>
          <div className="mt-2 flex gap-2">
            <input id="answer" value={answer} onChange={(e) => setAnswer(e.target.value)} className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white p-2" />
            <button className="rounded-lg bg-sky-700 px-4 py-2 font-semibold text-white">Gönder</button>
          </div>
        </form>
      )}

      {error && <p role="alert" className="rounded-xl bg-rose-100 p-4 text-rose-800">{error}</p>}

      {isMock && (
        <p className="rounded-xl bg-yellow-200 p-3 text-center text-sm font-bold text-yellow-900">
          ÖRNEK VERİ — fiyatlar gerçek değil
        </p>
      )}

      <div className="grid gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
        {(messages.length > 0 || running) && (
          <aside>
            <h2 className="mb-2 font-semibold">Ajan akışı</h2>
            <AgentFlow messages={messages} running={running} />
          </aside>
        )}
        {result && (
          <div className="min-w-0 space-y-4">
            <p className="text-sm text-slate-600">
              {result.request.destination} · {dateText(result.request.start_date)} · {result.request.nights} gece · {result.request.travelers} kişi
            </p>
            {result.recommendation && <RecommendationCard value={result.recommendation} />}
            <BudgetBar report={result.report} budget={result.request.budget_try} />
            <div className="grid gap-4 sm:grid-cols-2">
              {selected.map((offer) => <OfferCard key={offer.id} offer={offer} />)}
            </div>
            <Map days={result.days} places={result.places} hotel={selected.find((o) => o.kind === "hotel")} />
            <DayProgram days={result.days} places={result.places} />
          </div>
        )}
      </div>
    </main>
  );
}
