import Link from "next/link";

const FEATURES = [
  ["Upload your data", "Sales, inventory, customers or expenses as CSV. Column types and data problems are detected for you."],
  ["Ask in plain English", "Every answer shows the query that produced it, so you can check it."],
  ["Charts and reports", "See trends and comparisons, then download PDF, Excel or CSV."],
  ["Your data stays yours", "Each organisation has its own database space and role-based access."],
];

export default function Landing() {
  return (
    <main className="mx-auto max-w-4xl px-4 py-16">
      <p className="font-semibold text-indigo-700">Enterprise AI Analyst</p>
      <h1 className="mt-3 text-4xl font-semibold tracking-tight">Answers from your business data, without writing SQL</h1>
      <p className="mt-4 max-w-2xl text-slate-600">Upload a spreadsheet export, ask a question and get a checked, read-only query, a chart and a report.</p>
      <div className="mt-8 flex gap-3">
        <Link href="/register" className="btn">Create your workspace</Link>
        <Link href="/login" className="btn-light">Sign in</Link>
      </div>
      <div className="mt-12 grid gap-4 sm:grid-cols-2">
        {FEATURES.map(([title, text]) => (
          <div key={title} className="card"><h2 className="font-semibold">{title}</h2><p className="mt-1 text-sm text-slate-600">{text}</p></div>
        ))}
      </div>
    </main>
  );
}
