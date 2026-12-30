"use client";
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer,
  Scatter, ScatterChart, Tooltip, XAxis, YAxis,
} from "recharts";
import { num } from "./ui";

const PALETTE = ["#4f46e5", "#0891b2", "#d97706", "#059669", "#db2777", "#7c3aed", "#dc2626", "#64748b"];

type Props = { type: string; data: Record<string, unknown>[]; x: string; y: string; series?: string };

function Heatmap({ data, x, y, series }: Omit<Props, "type"> & { series: string }) {
  const across = [...new Set(data.map((r) => String(r[x])))];
  const down = [...new Set(data.map((r) => String(r[series])))];
  const cells = new Map(data.map((r) => [JSON.stringify([String(r[x]), String(r[series])]), Number(r[y])]));
  const values = [...cells.values()];
  const low = Math.min(...values), span = Math.max(...values) - low || 1;
  return (
    <div className="overflow-x-auto" data-testid="chart">
      <table className="w-full border-separate border-spacing-0.5 text-xs">
        <thead><tr><th className="text-left font-medium">{series} / {x}</th>{across.map((a) => <th key={a} className="px-2 py-1 font-medium">{a}</th>)}</tr></thead>
        <tbody>
          {down.map((d) => (
            <tr key={d}>
              <th className="whitespace-nowrap pr-2 text-left font-medium">{d}</th>
              {across.map((a) => {
                const value = cells.get(JSON.stringify([a, d]));
                const strength = value === undefined ? 0 : (value - low) / span;
                return (
                  <td key={a} className="rounded px-2 py-2 text-center tabular-nums"
                    style={{ background: value === undefined ? "#f8fafc" : `rgba(79,70,229,${0.08 + 0.87 * strength})`, color: strength > 0.5 ? "#fff" : "#0f172a" }}>
                    {value === undefined ? "—" : num(value)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Chart({ type, data, x, y, series }: Props) {
  if (type === "heatmap" && series) return <Heatmap data={data} x={x} y={y} series={series} />;
  const axes = (
    <>
      <CartesianGrid strokeDasharray="3 3" vertical={false} />
      <XAxis dataKey={x} tick={{ fontSize: 12 }} />
      <YAxis tick={{ fontSize: 12 }} width={70} tickFormatter={(v: number) => num(v)} />
      <Tooltip formatter={(v) => num(Number(v))} />
    </>
  );
  return (
    <div className="h-72 w-full" data-testid="chart">
      <ResponsiveContainer width="100%" height="100%">
        {type === "pie" ? (
          <PieChart>
            <Pie data={data} dataKey={y} nameKey={x} outerRadius="80%" isAnimationActive={false}>
              {data.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}
            </Pie>
            <Tooltip formatter={(v) => num(Number(v))} /><Legend />
          </PieChart>
        ) : type === "histogram" ? (
          <BarChart data={data} barCategoryGap={1}>{axes}<Bar dataKey={y} fill="#4f46e5" isAnimationActive={false} /></BarChart>
        ) : type === "line" ? (
          <LineChart data={data}>{axes}<Line dataKey={y} stroke="#4f46e5" strokeWidth={2} isAnimationActive={false} /></LineChart>
        ) : type === "scatter" ? (
          <ScatterChart>{axes}<Scatter data={data} dataKey={y} fill="#4f46e5" isAnimationActive={false} /></ScatterChart>
        ) : (
          <BarChart data={data}>{axes}<Bar dataKey={y} fill="#4f46e5" radius={[4, 4, 0, 0]} isAnimationActive={false} /></BarChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}
