import type { Message } from "@/lib/types";

const AGENTS: Record<Message["agent"], { name: string; dot: string }> = {
  preference: { name: "Tercih Analisti", dot: "bg-violet-500" },
  travel: { name: "Ulaşım & Konaklama", dot: "bg-sky-500" },
  activity: { name: "Aktivite & Rota", dot: "bg-emerald-500" },
  budget: { name: "Bütçe Denetçisi", dot: "bg-amber-500" },
  advisor: { name: "Öneri Ajanı", dot: "bg-rose-500" },
};

// Denetçinin geri gönderdiği satır "-> hedef: talimat" içerir
const isObjection = (m: Message) => m.agent === "budget" && m.text.includes(" -> ");

export default function AgentFlow({ messages, running }: { messages: Message[]; running: boolean }) {
  return (
    <ol className="space-y-2">
      {messages.map((message, index) => {
        const agent = AGENTS[message.agent];
        if (isObjection(message)) {
          const [problem, order] = message.text.split(" -> ");
          return (
            <li key={index} className="rounded-xl border-2 border-rose-500 bg-rose-50 p-3 shadow-md">
              <p className="text-sm font-bold uppercase tracking-wide text-rose-700">⚠ Denetçi planı reddetti</p>
              <p className="mt-1 text-sm">{problem}</p>
              <p className="mt-1 font-semibold text-rose-900">↩ {order.replace(/^(travel|activity): /, "")}</p>
            </li>
          );
        }
        return (
          <li key={index} className="flex gap-3 rounded-lg bg-white p-3 text-sm shadow-sm">
            <span className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${agent.dot}`} />
            <div className="min-w-0">
              <p className="font-semibold">
                {agent.name}
                {message.to && <span className="font-normal text-slate-400"> → {AGENTS[message.to].name}</span>}
              </p>
              <p className="break-words text-slate-600">{message.text}</p>
            </div>
          </li>
        );
      })}
      {running && <li className="animate-pulse p-3 text-sm text-slate-500">Ajanlar çalışıyor…</li>}
    </ol>
  );
}
