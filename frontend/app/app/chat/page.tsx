"use client";
import { useEffect, useRef, useState } from "react";
import { AnswerCard } from "@/components/answer";
import { Alert, Title, useApi } from "@/components/ui";
import { api, stream } from "@/lib/api";
import type { Answer, Dataset } from "@/lib/types";

const STEPS: Record<string, string> = {
  understanding: "Understood the question", sql_generation: "Wrote the query", validation: "Checked the query",
  repair: "Corrected the query", execution: "Ran the query", analysis_step: "Analysed the results",
  response: "Wrote the answer", visualization: "Chose a chart",
};
type Conversation = { id: string; title: string; dataset_id: string; mine: boolean };

export default function Chat() {
  const datasets = useApi<Dataset[]>("/datasets");
  const history = useApi<Conversation[]>("/conversations");
  const ready = datasets.data?.filter((d) => d.current_version) ?? [];
  const [datasetId, setDatasetId] = useState("");
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Answer[]>([]);
  const [steps, setSteps] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [question, setQuestion] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const selected = datasetId || ready[0]?.id || "";

  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [messages, steps]);

  function reset(id = "") { setDatasetId(id || selected); setConversationId(null); setMessages([]); setError(""); }

  async function open(c: Conversation) {
    const full = await api<{ messages: Answer[] }>(`/conversations/${c.id}`);
    setDatasetId(c.dataset_id); setMessages(full.messages); setConversationId(c.mine ? c.id : null); setError("");
  }

  async function ask(e: React.FormEvent) {
    e.preventDefault();
    if (!question.trim() || !selected) return;
    setBusy(true); setError(""); setSteps([]);
    try {
      await stream("/chat/ask", { question, dataset_id: selected, conversation_id: conversationId }, (name, data) => {
        if (name === "step") setSteps((s) => [...s, STEPS[data.step] ?? data.step]);
        if (name === "error") setError(data.detail);
        if (name === "result") {
          setMessages((m) => [...m, data]); setConversationId(data.conversation_id); setQuestion(""); history.reload();
        }
      });
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); setSteps([]); }
  }

  return (
    <>
      <Title hint="Answers come from read-only queries on the selected dataset.">AI Analyst</Title>
      <div className="grid gap-6 lg:grid-cols-[14rem_1fr]">
        <aside className="order-2 lg:order-1">
          <button className="btn mb-3 w-full" onClick={() => reset()}>New conversation</button>
          {history.data?.map((c) => (
            <button key={c.id} onClick={() => open(c)} className={`block w-full truncate rounded px-2 py-1.5 text-left text-sm hover:bg-slate-100 ${c.id === conversationId ? "bg-indigo-50" : ""}`}>{c.title}</button>
          ))}
        </aside>
        <div className="order-1 min-w-0 space-y-4 lg:order-2">
          <label className="block max-w-sm"><span className="label">Dataset</span>
            <select className="input" value={selected} onChange={(e) => reset(e.target.value)}>
              {ready.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select></label>
          {datasets.data && !ready.length && <Alert tone="info">Upload a dataset first.</Alert>}
          {messages.map((m) => <AnswerCard key={m.run_id} answer={m} />)}
          {busy && <div className="card text-sm" aria-live="polite">{steps.map((s, i) => <p key={i}>✓ {s}</p>)}<p className="animate-pulse text-slate-500">Working…</p></div>}
          <Alert>{error}</Alert>
          <form onSubmit={ask} className="flex gap-2">
            <input className="input" aria-label="Question" placeholder="Which product made the most revenue?" value={question} maxLength={1000} onChange={(e) => setQuestion(e.target.value)} />
            <button className="btn" disabled={busy || !selected || !question.trim()}>Ask</button>
          </form>
          <div ref={end} />
        </div>
      </div>
    </>
  );
}
