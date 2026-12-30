"use client";
import { useState } from "react";
import { upload } from "@/lib/api";
import type { Dataset } from "@/lib/types";
import { Alert } from "./ui";

export function UploadForm({ datasetId, onDone }: { datasetId?: string; onDone: (d: Dataset) => void }) {
  const [percent, setPercent] = useState<number | null>(null);
  const [error, setError] = useState("");

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const element = e.currentTarget;
    const form = new FormData(element);
    if (datasetId) form.set("dataset_id", datasetId);
    setError(""); setPercent(0);
    try {
      const dataset = await upload<Dataset>(form, setPercent);
      element.reset();
      onDone(dataset);
    } catch (err) { setError((err as Error).message); }
    finally { setPercent(null); }
  }

  return (
    <form onSubmit={submit} className="card mb-6">
      <h2 className="mb-3 font-semibold">{datasetId ? "Replace with a new version" : "Upload a CSV"}</h2>
      <Alert>{error}</Alert>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
        <label className="flex-1"><span className="label">File</span>
          <input className="input" type="file" name="file" accept=".csv,.tsv,.txt" required /></label>
        {!datasetId && (
          <label className="flex-1"><span className="label">Name (optional)</span>
            <input className="input" name="name" maxLength={120} /></label>
        )}
        <button className="btn" disabled={percent !== null}>
          {percent === null ? "Upload" : `Uploading ${percent}%`}
        </button>
      </div>
    </form>
  );
}
