// POST /plan çağrısı ve SSE (text/event-stream) okuma
import type { Message, Result } from "./types";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type PlanEvent =
  | { event: "message"; data: Message }
  | { event: "question"; data: { question: string } }
  | { event: "result"; data: Result }
  | { event: "error"; data: { message: string } };

export async function streamPlan(
  text: string,
  onEvent: (e: PlanEvent) => void,
  signal: AbortSignal,
  previous?: Result["request"] | null,
) {
  const response = await fetch(`${API_URL}/plan`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(previous ? { text, previous } : { text }),
    signal,
  });
  if (!response.ok || !response.body) throw new Error(`Sunucu hatası (${response.status})`);

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let finished = false;
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";
    for (const block of blocks) {
      const event = block.match(/^event: (.*)$/m)?.[1];
      const data = block.match(/^data: (.*)$/m)?.[1];
      if (!event || !data) continue;
      if (event !== "message") finished = true;
      onEvent({ event, data: JSON.parse(data) } as PlanEvent);
    }
  }
  if (!finished) throw new Error("Bağlantı yarıda kesildi");
}
