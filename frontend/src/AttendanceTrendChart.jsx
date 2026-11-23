import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

export default function AttendanceTrendChart({ trend }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={trend} margin={{ top: 14, right: 12, left: -20, bottom: 0 }}>
        <defs>
          <linearGradient id="chartFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--ft-burgundy)" stopOpacity={0.2} />
            <stop offset="100%" stopColor="var(--ft-rose)" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke="var(--ft-chart-grid)" vertical={false} />
        <XAxis dataKey="day" axisLine={false} tickLine={false} tick={{ fill: "var(--ft-ink-muted)", fontSize: 11 }} dy={10} />
        <YAxis axisLine={false} tickLine={false} tick={{ fill: "var(--ft-ink-muted)", fontSize: 11 }} allowDecimals={false} />
        <Tooltip contentStyle={{ border: "1px solid var(--ft-border)", borderRadius: 10, fontSize: 12, boxShadow: "0 8px 24px rgb(27 77 46 / 12%)", backgroundColor: "#fff" }} />
        <Area type="monotone" dataKey="count" name="Check-ins" stroke="var(--ft-burgundy)" strokeWidth={2.5} fill="url(#chartFill)" />
      </AreaChart>
    </ResponsiveContainer>
  );
}
