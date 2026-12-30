"use client";
import {
  Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Scatter, ScatterChart,
  Tooltip, XAxis, YAxis,
} from "recharts";
import { num } from "./ui";

type Props = { type: string; data: Record<string, unknown>[]; x: string; y: string };

export function Chart({ type, data, x, y }: Props) {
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
        {type === "line" ? (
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
