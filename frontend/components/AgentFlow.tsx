import { useEffect, useRef } from "react";
import type { Message } from "@/lib/types";
import Card from "./Card";

export const AGENTS: Record<Message["agent"], string> = {
  preference: "Preference Analyst",
  travel: "Travel & Stay",
  activity: "Activity & Route",
  budget: "Budget Auditor",
  verifier: "Verifier Agent",
  advisor: "Advisor Agent",
};

// Denetçinin geri gönderdiği satır "-> hedef: talimat" içerir
export const isObjection = (m: Message) => m.agent === "budget" && m.text.includes(" -> ");

export default function AgentFlow({ messages, running, approved }: { messages: Message[]; running: boolean; approved?: boolean }) {
  const rounds = messages.filter(isObjection).length + 1;
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight, behavior: "smooth" });
  }, [messages.length]);
  return (
    <Card label="Agent feed">
      <div className="flex h-[calc(100%-1rem)] flex-col">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-lg font-bold">Six agents, one plan</h2>
        {approved != null && !running && (
          <span className={`shrink-0 text-xs font-bold uppercase tracking-wide ${approved ? "text-accent-dark" : "text-rose-600"}`}>
            {approved ? `approved in round ${rounds}` : "not approved"}
          </span>
        )}
      </div>
      <ol ref={list} className="mt-3 min-h-0 flex-1 overflow-y-auto pr-1">
        {messages.map((message, index) => {
          const objection = isObjection(message);
          const [problem, order] = message.text.split(" -> ");
          const retry = index > 0 && isObjection(messages[index - 1]);
          const last = index === messages.length - 1;
          // Aktivite ajanının "otel uzak" itirazı da dikkat çeksin
          const complaint = message.agent === "activity" && message.to === "travel";
          return (
            <li key={index} className="slide relative flex gap-3 pb-3 last:pb-0">
              {!last && <span className="absolute left-[11px] top-6 bottom-0 w-0.5 bg-slate-200" />}
              <span className={`z-10 grid h-6 w-6 shrink-0 place-items-center rounded-full text-sm font-bold ${objection ? "bg-rose-500 text-white ring-4 ring-rose-100" : complaint ? "bg-amber-500 text-white ring-4 ring-amber-100" : "bg-accent text-white"}`}>
                {objection || complaint ? "!" : "✓"}
              </span>
              <div className="min-w-0 flex-1">
                {retry && <p className="mb-1 text-xs font-bold text-slate-500">Retry</p>}
                <p className="text-sm font-bold">
                  {AGENTS[message.agent]}
                  {message.to && <span className="font-normal text-slate-400"> → {AGENTS[message.to]}</span>}
                </p>
                {objection ? (
                  <div className="mt-2 rounded-xl border border-l-4 border-rose-300 border-l-rose-500 bg-rose-50 p-3 text-sm shadow-md shadow-rose-100">
                    <p className="font-bold text-rose-700">Auditor rejected the plan: {problem}</p>
                    <p className="mt-1">{order.replace(/^(travel|activity): /, "")}</p>
                  </div>
                ) : (
                  <p className={`break-words text-sm ${complaint ? "mt-2 rounded-xl border-l-4 border-amber-500 bg-amber-50 p-3" : message.agent === "advisor" && approved ? "mt-2 rounded-xl border-l-2 border-accent pl-3" : "text-slate-600"}`}>
                    {message.text}
                  </p>
                )}
              </div>
            </li>
          );
        })}
      </ol>
      {running && <p className="mt-2 animate-pulse text-sm text-accent-dark">Agents are working…</p>}
      </div>
    </Card>
  );
}
