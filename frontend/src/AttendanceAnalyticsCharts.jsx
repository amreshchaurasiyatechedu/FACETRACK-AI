import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

export function DepartmentAttendanceChart({ data }) {
  return <ResponsiveContainer width="100%" height="100%">
    <BarChart data={data} margin={{ top: 8, right: 12, bottom: 8, left: -18 }}>
      <CartesianGrid stroke="var(--ft-chart-grid)" vertical={false} />
      <XAxis dataKey="department_name" tick={{ fill: "var(--ft-ink-muted)", fontSize: 10 }} axisLine={false} tickLine={false} />
      <YAxis domain={[0, 100]} tick={{ fill: "var(--ft-ink-muted)", fontSize: 10 }} axisLine={false} tickLine={false} />
      <Tooltip formatter={(value) => [`${value}%`, "Attendance"]} />
      <Bar dataKey="attendance_percentage" fill="var(--ft-forest)" radius={[6, 6, 0, 0]} />
    </BarChart>
  </ResponsiveContainer>;
}

export function MonthlyAttendanceChart({ data }) {
  return <ResponsiveContainer width="100%" height="100%">
    <LineChart data={data} margin={{ top: 8, right: 12, bottom: 8, left: -18 }}>
      <CartesianGrid stroke="var(--ft-chart-grid)" vertical={false} />
      <XAxis dataKey="month" tick={{ fill: "var(--ft-ink-muted)", fontSize: 10 }} axisLine={false} tickLine={false} />
      <YAxis allowDecimals={false} tick={{ fill: "var(--ft-ink-muted)", fontSize: 10 }} axisLine={false} tickLine={false} />
      <Tooltip />
      <Line type="monotone" dataKey="count" name="Check-ins" stroke="var(--ft-sky)" strokeWidth={2.5} dot={{ r: 3, fill: "var(--ft-burgundy)" }} />
    </LineChart>
  </ResponsiveContainer>;
}
