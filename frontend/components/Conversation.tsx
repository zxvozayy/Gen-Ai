"use client";
// Plan hazırlanırken ajanların konuşması: kim kime ne dedi, neye itiraz etti
import { useEffect, useRef } from "react";
import type { Message } from "@/lib/types";
import { AGENTS, isObjection } from "./AgentFlow";

const STYLE: Record<Message["agent"], { short: string; color: string }> = {
  preference: { short: "PA", color: "#021f42" },
  travel: { short: "TS", color: "#8f7e4f" },
  activity: { short: "AR", color: "#4a93ad" },
  budget: { short: "BA", color: "#524632" },
  verifier: { short: "VA", color: "#6b7a4b" },
  advisor: { short: "AA", color: "#5b7394" },
};
const ORDER = Object.keys(STYLE) as Message["agent"][];

function Avatar({ agent, small }: { agent: Message["agent"]; small?: boolean }) {
  return (
    <span aria-hidden className={`grid shrink-0 place-items-center rounded-full font-bold text-white ${small ? "h-7 w-7 text-[10px]" : "h-10 w-10 text-xs"}`} style={{ background: STYLE[agent].color }}>
      {STYLE[agent].short}
    </span>
  );
}

export default function Conversation({ messages, typing, ready, onContinue }: {
  messages: Message[]; typing: boolean; ready: boolean; onContinue: () => void;
}) {
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight, behavior: "smooth" });
  }, [messages.length, typing]);
  const speaker = messages.at(-1)?.agent;

  return (
    <section className="rise mx-auto flex min-h-[420px] w-full max-w-3xl flex-1 flex-col overflow-hidden rounded-2xl bg-white shadow-lg shadow-slate-300/60 lg:min-h-0">
      <header className="border-b border-slate-200 p-4">
        <h2 className="text-lg font-bold">{typing ? "The agents are discussing the plan" : "The agents have decided"}</h2>
        <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-2">
          {ORDER.map((agent) => (
            <li key={agent} className={`flex items-center gap-2 text-xs font-bold transition-opacity duration-500 ${messages.some((m) => m.agent === agent) ? "" : "opacity-35"} ${speaker === agent ? "border-b-2 border-navy" : "border-b-2 border-transparent"} pb-1`}>
              <Avatar agent={agent} small />
              {AGENTS[agent]}
            </li>
          ))}
        </ul>
      </header>

      <ol ref={list} aria-live="polite" className="min-h-0 flex-1 space-y-4 overflow-y-auto bg-slate-50 p-4">
        {messages.map((message, index) => {
          const objection = isObjection(message);
          const complaint = message.agent === "activity" && message.to === "travel";
          const [first, order] = message.text.split(" -> ");
          return (
            <li key={index} className="slide flex gap-3">
              <Avatar agent={message.agent} />
              <div className="min-w-0 max-w-[85%]">
                <p className="text-xs font-bold">
                  {AGENTS[message.agent]}
                  {message.to && <span className="font-normal text-slate-500"> → {AGENTS[message.to]}</span>}
                </p>
                <div className={`mt-1 rounded-2xl rounded-tl-none border p-3 text-sm ${objection ? "border-rose-300 bg-rose-50" : complaint ? "border-amber-300 bg-amber-50" : "border-slate-200 bg-white"}`}>
                  {(objection || complaint) && (
                    <p className={`mb-1 text-xs font-bold uppercase tracking-wide ${objection ? "text-rose-700" : "text-amber-700"}`}>Objecting</p>
                  )}
                  <p className="break-words">{first}</p>
                  {order && <p className="mt-1 font-bold text-rose-800">{order.replace(/^(travel|activity): /, "")}</p>}
                </div>
              </div>
            </li>
          );
        })}
        {typing && (
          <li className="flex items-center gap-1.5 pl-[52px]" aria-label="Agents are typing">
            {[0, 1, 2].map((i) => <span key={i} className="h-2 w-2 animate-bounce rounded-full bg-accent" style={{ animationDelay: `${i * 150}ms` }} />)}
          </li>
        )}
      </ol>

      <footer className="flex items-center justify-between gap-3 border-t border-slate-200 p-3">
        <p className="text-sm text-slate-500">{messages.length} {messages.length === 1 ? "message" : "messages"}</p>
        <button type="button" onClick={onContinue} disabled={!ready} className="rounded-xl bg-accent px-6 py-2 font-bold text-white transition hover:brightness-110 disabled:opacity-40">
          Show results
        </button>
      </footer>
    </section>
  );
}
