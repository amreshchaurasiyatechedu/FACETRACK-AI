import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Link, Navigate, Outlet, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import {
  Activity, ArrowDownToLine, ArrowRight, Building2, CalendarDays, Camera,
  Check, ChevronDown, ChevronLeft, ChevronRight, CircleHelp, Clock3, Edit3, Fingerprint,
  FileText, LayoutDashboard, LogOut, MapPin, Menu, Search, Settings, ShieldCheck, Users, UserRound,
  KeyRound, Upload, X,
} from "lucide-react";
import api from "./api";

const LocationMap = lazy(() => import("./LocationMap"));
const AttendanceTrendChart = lazy(() => import("./AttendanceTrendChart"));
const DepartmentAttendanceChart = lazy(() => import("./AttendanceAnalyticsCharts").then((module) => ({ default: module.DepartmentAttendanceChart })));
const MonthlyAttendanceChart = lazy(() => import("./AttendanceAnalyticsCharts").then((module) => ({ default: module.MonthlyAttendanceChart })));

const navItems = [
  { label: "Overview", path: "/", icon: LayoutDashboard },
  { label: "Reports", path: "/reports", icon: FileText },
  { label: "Attendance", path: "/attendance", icon: CalendarDays },
  { label: "People", path: "/people", icon: Users },
  { label: "Locations", path: "/locations", icon: MapPin },
  { label: "Settings", path: "/settings", icon: Settings },
  { label: "My profile", path: "/profile", icon: UserRound },
];

function useAuth() {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(Boolean(localStorage.getItem("facetrack_token")));
  const logout = useCallback(() => {
    const token = localStorage.getItem("facetrack_token");
    if (token) api.post("/auth/logout", {}, { headers: { Authorization: `Bearer ${token}` } }).catch(() => {});
    localStorage.removeItem("facetrack_token");
    localStorage.removeItem("facetrack_refresh");
    setUser(null);
  }, []);
  useEffect(() => {
    if (!localStorage.getItem("facetrack_token")) { setLoading(false); return; }
    api.get("/auth/me")
      .then(({ data }) => setUser(data))
      .catch(logout)
      .finally(() => setLoading(false));
  }, [logout]);
  return { user, setUser, loading, logout };
}

function Login({ onLogin }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [invitationToken, setInvitationToken] = useState("");
  const [resetToken, setResetToken] = useState(new URLSearchParams(window.location.search).get("token") || "");
  const [mode, setMode] = useState(window.location.pathname === "/reset-password" ? "reset" : "login");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      if (mode === "reset") {
        await api.post("/auth/password-reset/confirm", { token: resetToken, new_password: password });
        setMode("login"); setPassword(""); setError("Password updated. Sign in with your new password.");
      } else if (mode === "register") {
        const { data } = await api.post("/auth/register", { invitation_token: invitationToken, full_name: fullName, password });
        localStorage.setItem("facetrack_token", data.access_token);
        localStorage.setItem("facetrack_refresh", data.refresh_token);
        await onLogin();
      } else {
        const { data } = await api.post("/auth/login", { email, password });
        localStorage.setItem("facetrack_token", data.access_token);
        localStorage.setItem("facetrack_refresh", data.refresh_token);
        await onLogin();
      }
    } catch (err) {
      setError(err.response?.data?.detail || "Unable to sign in. Check your connection and try again.");
    } finally { setBusy(false); }
  }
  async function requestReset(event) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const { data } = await api.post("/auth/password-reset/request", { email });
      setError(data.message);
    } catch (err) { setError(err.response?.data?.detail || "Password reset delivery is temporarily unavailable."); }
    finally { setBusy(false); }
  }
  return <main className="login-page">
    <div className="login-art">
      <div className="brand"><div className="brand-mark"><Fingerprint size={22} /></div><span>FaceTrack<span className="brand-light"> AI</span></span></div>
      <div className="login-pitch">
        <div className="eyebrow"><span className="live-dot" /> TRUSTED PRESENCE, MADE SIMPLE</div>
        <h1>Every check-in.<br /><span>Verified.</span></h1>
        <p>One secure place to manage people, locations, and attendance — with confidence built in.</p>
        <div className="trust-row"><ShieldCheck size={16} /> Face + location verification <span>·</span> Privacy-first</div>
      </div>
      <div className="login-art-footer">© 2026 FaceTrack AI <span>BUILT FOR TEAMS THAT MOVE</span></div>
      <div className="orb orb-one" /><div className="orb orb-two" />
    </div>
    <div className="login-form-wrap">
      <form className="login-form" onSubmit={mode === "forgot" ? requestReset : submit}>
        <div className="mobile-brand brand"><div className="brand-mark"><Fingerprint size={22} /></div><span>FaceTrack<span className="brand-light"> AI</span></span></div>
        <div className="form-kicker">{mode === "register" ? "INVITATION" : mode === "reset" ? "ACCOUNT RECOVERY" : "WELCOME BACK"}</div>
        <h2>{mode === "register" ? "Create your account" : mode === "reset" ? "Set a new password" : "Sign in to your workspace"}</h2>
        <p className="form-subtitle">{mode === "register" ? "Complete your invitation to join your organization." : mode === "reset" ? "Choose a new password for your account." : "Enter your credentials to continue."}</p>
        {mode === "register" && <><label htmlFor="full-name">Full name</label><input id="full-name" value={fullName} onChange={(e) => setFullName(e.target.value)} required /><label htmlFor="invite">Invitation token</label><input id="invite" value={invitationToken} onChange={(e) => setInvitationToken(e.target.value)} required /></>}
        {mode === "reset" && <><label htmlFor="reset-token">Reset token</label><input id="reset-token" value={resetToken} onChange={(e) => setResetToken(e.target.value)} required /></>}
        {(mode === "login" || mode === "register") && <><label htmlFor="email">Work email</label>
        <input id="email" type="email" autoComplete="username" placeholder="you@organization.com" value={email} onChange={(e) => setEmail(e.target.value)} required /></>}
        {mode === "login" && <div className="label-row"><label htmlFor="password">Password</label><button type="button" className="inline-link" onClick={() => setMode("forgot")}>Forgot password?</button></div>}
        {mode === "forgot" && <><label htmlFor="email">Work email</label><input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /><button type="submit" className="primary-btn login-btn" disabled={busy}>{busy ? "Sending..." : "Send reset link"}</button></>}
        {mode !== "forgot" && <>{mode !== "login" && <label htmlFor="password">Password</label>}
        <input id="password" type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} placeholder={mode === "login" ? "Enter your password" : "At least 12 characters"} minLength={mode === "login" ? 8 : 12} value={password} onChange={(e) => setPassword(e.target.value)} required /></>}
        {error && <div className="error-box" role="alert">{error}</div>}
        {mode !== "forgot" && <button className="primary-btn login-btn" disabled={busy}>{busy ? "Please wait..." : <>{mode === "login" ? "Sign in" : mode === "reset" ? "Update password" : "Create account"} <ArrowRight size={17} /></>}</button>}
        {mode === "login" && <button type="button" className="inline-link account-link" onClick={() => setMode("register")}>Have an invitation? Register</button>}
        {(mode === "forgot" || mode === "register" || mode === "reset") && <button type="button" className="inline-link account-link" onClick={() => setMode("login")}>Back to sign in</button>}
        <div className="secure-note"><ShieldCheck size={15} /> Your connection is secure and encrypted</div>
      </form>
      <div className="login-terms">Need an account? Ask your organization administrator.</div>
    </div>
  </main>;
}

function RequireAuth({ user }) {
  const location = useLocation();
  return user
    ? <Outlet />
    : <Navigate to="/login" state={{ from: location }} replace />;
}

function RequireRole({ user, roles }) {
  if (!roles.includes(user?.role)) {
    return <Navigate to={user?.role === "admin" || user?.role === "manager" ? "/" : "/attendance"} replace />;
  }
  return <Outlet />;
}

function Shell({ user, logout }) {
  const location = useLocation();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const current = navItems.find((item) => item.path === location.pathname);
  const visibleNavItems = user?.role === "admin" || user?.role === "manager"
    ? navItems
    : navItems.filter((item) => item.path === "/attendance" || item.path === "/profile");
  return <div className="app-shell">
    {open && <button className="mobile-scrim" aria-label="Close menu" onClick={() => setOpen(false)} />}
    <aside className={`sidebar ${open ? "sidebar-open" : ""}`}>
      <Link to="/" className="brand"><div className="brand-mark"><Fingerprint size={21} /></div><span>FaceTrack<span className="brand-light"> AI</span></span></Link>
      <div className="workspace-switch"><div className="workspace-icon"><Building2 size={16} /></div><div><b>Workspace</b><small>Organization</small></div><ChevronDown size={15} /></div>
      <div className="nav-caption">WORKSPACE</div>
      <nav className="side-nav">
        {visibleNavItems.map(({ label, path, icon: Icon }) => <Link key={path} to={path} onClick={() => setOpen(false)} className={`nav-link ${location.pathname === path ? "active" : ""}`}>
          <Icon size={18} strokeWidth={1.8} /><span>{label}</span>{label === "Attendance" && <span className="nav-count">Today</span>}
        </Link>)}
      </nav>
      <div className="sidebar-bottom">
        <div className="help-card"><div className="help-icon"><CircleHelp size={17} /></div><b>Need a hand?</b><p>Our team is here to help you get set up.</p><button onClick={() => window.open("mailto:support@facetrack.ai")}>Contact support <ArrowRight size={14} /></button></div>
        <button className="profile-button" onClick={() => { logout(); navigate("/login"); }}>
          <div className="avatar">{(user?.full_name || "U").slice(0, 1).toUpperCase()}</div>
          <div className="profile-copy"><b>{user?.full_name || "User"}</b><small>{user?.role || "member"}</small></div>
          <LogOut size={16} />
        </button>
      </div>
    </aside>
    <main className="main-area">
      <header className="topbar">
        <button className="icon-btn menu-toggle" onClick={() => setOpen(!open)} aria-label="Toggle menu"><Menu size={19} /></button>
        <div className="crumb">Workspace <span>/</span> <b>{current?.label || "Dashboard"}</b></div>
        <div className="topbar-actions"><div className="today-label"><span className="live-dot" /> SYSTEM OPERATIONAL</div><a className="icon-btn" href="mailto:support@facetrack.ai" aria-label="Contact support"><CircleHelp size={18} /></a><div className="topbar-divider" /><div className="top-avatar">{(user?.full_name || "U").slice(0, 1).toUpperCase()}</div></div>
      </header>
      <div className="page-content"><Outlet /></div>
    </main>
  </div>;
}

function PageHeading({ eyebrow, title, description, actions }) {
  return <div className="page-heading"><div><div className="page-eyebrow">{eyebrow}</div><h1>{title}</h1><p>{description}</p></div>{actions && <div className="heading-actions">{actions}</div>}</div>;
}

function formatOrgTime(value, timezone) {
  if (!value) return "—";
  return new Intl.DateTimeFormat(undefined, {
    timeZone: timezone || "UTC",
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

function Dashboard() {
  const [dashboard, setDashboard] = useState(null);
  const [policy, setPolicy] = useState(null);
  const [error, setError] = useState("");
  const [rangeStart, setRangeStart] = useState("");
  const [rangeEnd, setRangeEnd] = useState("");
  const [recordSearch, setRecordSearch] = useState("");
  const [recordStatus, setRecordStatus] = useState("all");
  const [recordSite, setRecordSite] = useState("");
  const [recordSort, setRecordSort] = useState("checked_in_at");
  const [recordPage, setRecordPage] = useState(0);
  const [exportFormat, setExportFormat] = useState("xlsx");
  const [reviewingCorrection, setReviewingCorrection] = useState(null);
  const load = useCallback(async (range) => {
    try {
      const params = range || (rangeStart && rangeEnd ? { start_date: rangeStart, end_date: rangeEnd } : {});
      const [dashboardRes, policyRes] = await Promise.all([
        api.get("/attendance/dashboard", { params }),
        api.get("/admin/policy"),
      ]);
      setDashboard(dashboardRes.data);
      setPolicy(policyRes.data);
      if (!rangeStart) setRangeStart(dashboardRes.data.range_start);
      if (!rangeEnd) setRangeEnd(dashboardRes.data.range_end);
      setError("");
    } catch (err) { setError(err.response?.data?.detail || "Could not load dashboard data."); }
  }, [rangeStart, rangeEnd]);
  useEffect(() => { load(); }, [load]);
  function applyDateRange(event) {
    event.preventDefault();
    setRecordPage(0);
    load({ start_date: rangeStart, end_date: rangeEnd });
  }
  async function exportFile() {
    try {
      const params = dashboard ? { start_date: dashboard.range_start, end_date: dashboard.range_end } : {};
      const { data } = await api.get("/attendance/export", {
        params: { ...params, format: exportFormat },
        responseType: "blob",
      });
      const url = URL.createObjectURL(data); const link = document.createElement("a");
      link.href = url; link.download = `attendance.${exportFormat}`; link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      const body = err.response?.data;
      let detail = body?.detail;
      if (body instanceof Blob) {
        try { detail = JSON.parse(await body.text()).detail; } catch { /* use the standard message */ }
      }
      setError(detail || "Could not export attendance.");
    }
  }
  async function reviewDashboardCorrection(requestId, approve) {
    setReviewingCorrection(requestId);
    try {
      await api.post(`/attendance/corrections/${requestId}/review`, { approve });
      await load(dashboard ? { start_date: dashboard.range_start, end_date: dashboard.range_end } : undefined);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not review correction request.");
    } finally {
      setReviewingCorrection(null);
    }
  }
  const dashboardDate = dashboard?.today
    ? new Intl.DateTimeFormat("en-US", {
      timeZone: dashboard.timezone || "UTC",
      weekday: "long",
      month: "long",
      day: "numeric",
      year: "numeric",
    }).format(new Date(`${dashboard.today}T12:00:00Z`)).toUpperCase()
    : "";
  const filteredRecords = (dashboard?.recent_records || [])
    .filter((record) => `${record.full_name || ""} ${record.email || ""} ${record.site_name || ""}`.toLowerCase().includes(recordSearch.toLowerCase()))
    .filter((record) => recordStatus === "all" || (recordStatus === "late" ? record.late_minutes > 0 : record.day_status === recordStatus))
    .filter((record) => !recordSite || record.site_name === recordSite)
    .sort((left, right) => recordSort === "full_name"
      ? (left.full_name || "").localeCompare(right.full_name || "")
      : new Date(right.checked_in_at) - new Date(left.checked_in_at));
  const recordPageCount = Math.max(1, Math.ceil(filteredRecords.length / 10));
  const pageRecords = filteredRecords.slice(recordPage * 10, recordPage * 10 + 10);
  return <>
    <PageHeading eyebrow={dashboardDate || "ORGANIZATION OVERVIEW"} title="Attendance dashboard" description="Organization attendance, staffing, and verification activity." actions={<><select aria-label="Export format" value={exportFormat} onChange={(event) => setExportFormat(event.target.value)}><option value="xlsx">Excel</option><option value="csv">CSV</option><option value="pdf">PDF</option></select><button className="secondary-btn" onClick={exportFile}><ArrowDownToLine size={16} /> Export report</button><Link className="primary-btn" to="/attendance"><Camera size={16} /> Check in</Link></>} />
    {error && <div className="notice error-box" role="alert">{error}</div>}
    <form className="dashboard-filter-bar" onSubmit={applyDateRange}>
      <label>From<input type="date" value={rangeStart} max={rangeEnd || undefined} onChange={(event) => setRangeStart(event.target.value)} required /></label>
      <label>To<input type="date" value={rangeEnd} min={rangeStart || undefined} onChange={(event) => setRangeEnd(event.target.value)} required /></label>
      <button className="secondary-btn"><CalendarDays size={15} /> Apply date range</button>
      <span>Attendance percentage uses scheduled workdays and configured holidays.</span>
    </form>
    <section className="stats-grid">
      <StatCard label="TOTAL USERS" value={dashboard?.total_users ?? "—"} change="Active accounts" icon={Users} tone="mint" />
      <StatCard label="EMPLOYEES" value={dashboard?.employee_count ?? "—"} change="Active employee accounts" icon={UserRound} tone="blue" />
      <StatCard label="STUDENTS" value={dashboard?.student_count ?? "—"} change="Active student accounts" icon={Building2} tone="violet" />
      <StatCard label="PRESENT TODAY" value={dashboard?.present_today ?? "—"} change="Verified attendance records" icon={Check} tone="mint" />
      <StatCard label="ABSENT TODAY" value={dashboard?.absent_today ?? "—"} change="Confirmed after closing time" icon={Activity} tone="blue" />
      <StatCard label="LATE TODAY" value={dashboard?.late_today ?? "—"} change="After the configured grace period" icon={Clock3} tone="amber" />
      <StatCard label="ATTENDANCE RATE" value={`${dashboard?.attendance_percentage ?? 0}%`} change="Selected period · scheduled days" icon={CalendarDays} tone="violet" />
    </section>
    <div className="dashboard-grid">
      <section className="panel attendance-chart">
        <div className="panel-heading"><div><h2>Weekly attendance trend</h2><p>Daily check-ins · {dashboard?.timezone || "organization time"}</p></div><div className="chart-legend"><span /> Check-ins</div></div>
        <div className="chart-wrap"><Suspense fallback={<div className="chart-loading">Loading attendance trend...</div>}><AttendanceTrendChart trend={dashboard?.weekly_trend || []} /></Suspense></div>
      </section>
      <section className="panel verification-panel">
        <div className="panel-heading"><div><h2>Verification status</h2><p>Your attendance safeguards</p></div><ShieldCheck size={19} className="panel-icon" /></div>
        <div className="verification-row"><span className="verify-icon mint-bg"><Fingerprint size={17} /></span><span><b>Face recognition</b><small>Identity confirmation</small></span><span className="status-pill">{policy?.require_face ? "Required" : "Optional"}</span></div>
        <div className="verification-row"><span className="verify-icon blue-bg"><MapPin size={17} /></span><span><b>Location check</b><small>Authorized site geofence</small></span><span className="status-pill">{policy?.require_location ? "Required" : "Optional"}</span></div>
        <div className="verification-note"><Check size={14} /> Attendance follows the checks enabled by your organization policy.</div>
        <Link to="/settings" className="text-link">View attendance policy <ArrowRight size={14} /></Link>
      </section>
    </div>
    <div className="dashboard-grid analytics-grid">
      <section className="panel attendance-chart">
        <div className="panel-heading"><div><h2>Department attendance</h2><p>Attendance percentage for the selected period</p></div></div>
        {dashboard?.department_stats?.length ? <div className="analytics-chart"><Suspense fallback={<div className="chart-loading">Loading department statistics...</div>}><DepartmentAttendanceChart data={dashboard.department_stats} /></Suspense></div> : <EmptyState icon={Building2} title="No department data" body="Create departments and assign staff to see comparisons." />}
      </section>
      <section className="panel attendance-chart">
        <div className="panel-heading"><div><h2>Monthly attendance trend</h2><p>Daily check-in totals grouped by month</p></div></div>
        {dashboard?.monthly_trend?.length ? <div className="analytics-chart"><Suspense fallback={<div className="chart-loading">Loading monthly statistics...</div>}><MonthlyAttendanceChart data={dashboard.monthly_trend} /></Suspense></div> : <EmptyState icon={Activity} title="No attendance trends yet" body="Check-ins will appear here after they are recorded." />}
      </section>
    </div>
    <section className="panel recent-panel">
      <div className="panel-heading"><div><h2>Attendance records</h2><p>{filteredRecords.length} matching records · latest 500 in the selected range</p></div><Link to="/attendance" className="text-link">View attendance <ArrowRight size={14} /></Link></div>
      <div className="table-toolbar">
        <div className="search-field"><Search size={15} /><input placeholder="Search name, email, site" value={recordSearch} onChange={(event) => { setRecordSearch(event.target.value); setRecordPage(0); }} /></div>
        <select aria-label="Filter attendance records" value={recordStatus} onChange={(event) => { setRecordStatus(event.target.value); setRecordPage(0); }}><option value="all">All statuses</option><option value="late">Late arrivals</option><option value="incomplete">In progress</option><option value="full_day">Full day</option><option value="half_day">Half day</option></select>
        <select aria-label="Filter by location" value={recordSite} onChange={(event) => { setRecordSite(event.target.value); setRecordPage(0); }}><option value="">All locations</option>{Array.from(new Set((dashboard?.recent_records || []).map((record) => record.site_name).filter(Boolean))).map((site) => <option key={site} value={site}>{site}</option>)}</select>
        <select aria-label="Sort attendance records" value={recordSort} onChange={(event) => setRecordSort(event.target.value)}><option value="checked_in_at">Newest first</option><option value="full_name">Name A–Z</option></select>
      </div>
      {pageRecords.length ? <div className="table-scroll"><table><thead><tr><th>PERSON</th><th>DATE & TIME</th><th>STATUS</th><th>VERIFICATION</th><th>LOCATION</th></tr></thead><tbody>
        {pageRecords.map((record) => <tr key={record.id}><td><div className="person-cell"><div className="table-avatar">{record.full_name?.[0]?.toUpperCase() || "U"}</div><span><b>{record.full_name || "Team member"}</b><small>{record.email || `Member #${record.user_id}`}</small></span></div></td><td>{formatOrgTime(record.checked_in_at, dashboard?.timezone)}</td><td><span className="role-pill">{record.day_status.replace("_", " ")}{record.late_minutes > 0 ? ` · ${record.late_minutes}m late` : ""}</span></td><td><span className="status-pill">{record.face_verified ? "Face" : "No face"} · {record.location_verified ? "GPS" : "No GPS"}</span></td><td>{record.site_name || `Location #${record.site_id}`}</td></tr>)}
      </tbody></table></div> : <EmptyState icon={CalendarDays} title="No matching attendance" body="Adjust the search, filters, or date range." />}
      {filteredRecords.length > 10 && <div className="pagination-bar"><span>Page {recordPage + 1} of {recordPageCount}</span><div><button className="secondary-btn" disabled={recordPage === 0} onClick={() => setRecordPage((page) => page - 1)}><ChevronLeft size={14} /> Previous</button><button className="secondary-btn" disabled={recordPage + 1 >= recordPageCount} onClick={() => setRecordPage((page) => page + 1)}>Next <ChevronRight size={14} /></button></div></div>}
    </section>
    <div className="dashboard-grid analytics-grid dashboard-bottom-grid">
      <section className="panel recent-panel">
        <div className="panel-heading"><div><h2>Department statistics</h2><p>Present and late totals with period attendance rate</p></div><Link to="/people" className="text-link">Manage people <ArrowRight size={14} /></Link></div>
        {dashboard?.department_stats?.length ? <div className="table-scroll"><table><thead><tr><th>DEPARTMENT</th><th>USERS</th><th>PRESENT TODAY</th><th>LATE TODAY</th><th>PERIOD RATE</th></tr></thead><tbody>{dashboard.department_stats.map((department) => <tr key={department.department_id ?? "unassigned"}><td>{department.department_name}</td><td>{department.users}</td><td>{department.present_today}</td><td>{department.late_today}</td><td>{department.attendance_percentage}%</td></tr>)}</tbody></table></div> : <EmptyState icon={Building2} title="No department statistics" body="Assign people to departments to see the breakdown." />}
      </section>
      <section className="panel recent-panel">
        <div className="panel-heading"><div><h2>Pending corrections</h2><p>{dashboard?.pending_correction_count || 0} request(s) awaiting review</p></div><Link to="/attendance" className="text-link">Review requests <ArrowRight size={14} /></Link></div>
        {dashboard?.pending_corrections?.length ? <div className="pending-list">{dashboard.pending_corrections.map((request) => <div className="pending-item" key={request.id}><div><b>{request.full_name}</b><small>Record #{request.attendance_id} · {formatOrgTime(request.created_at, dashboard?.timezone)}</small><p>{request.reason}</p>{(request.requested_check_in || request.requested_check_out) && <p>Requested {request.requested_check_in ? `check-in ${formatOrgTime(request.requested_check_in, dashboard?.timezone)}` : ""}{request.requested_check_in && request.requested_check_out ? " · " : ""}{request.requested_check_out ? `check-out ${formatOrgTime(request.requested_check_out, dashboard?.timezone)}` : ""}</p>}<div className="correction-actions"><button className="table-action" disabled={reviewingCorrection === request.id} onClick={() => reviewDashboardCorrection(request.id, true)}>Approve</button><button className="table-action correction-reject" disabled={reviewingCorrection === request.id} onClick={() => reviewDashboardCorrection(request.id, false)}>Reject</button></div></div><span className="role-pill">Pending</span></div>)}</div> : <EmptyState icon={Check} title="All caught up" body="There are no pending correction requests." />}
      </section>
    </div>
  </>;
}

function StatCard({ label, value, change, icon: Icon, tone }) {
  return <article className="stat-card"><div className="stat-top"><span>{label}</span><div className={`stat-icon ${tone}`}><Icon size={17} /></div></div>{value === "—" ? <div className="stat-value"><span className="stat-skeleton" aria-label="Loading value" /></div> : <div className="stat-value">{value}</div>}<div className="stat-change">{change}</div></article>;
}

function Toast({ message, type, onDismiss }) {
  useEffect(() => {
    if (!message) return undefined;
    const timeout = window.setTimeout(onDismiss, 5000);
    return () => window.clearTimeout(timeout);
  }, [message, onDismiss]);
  if (!message) return null;
  return <div className={`toast-toast ${type}`} role={type === "error" ? "alert" : "status"} aria-live={type === "error" ? "assertive" : "polite"}>
    <span className="toast-icon">{type === "error" ? <ShieldCheck size={17} /> : <Check size={17} />}</span>
    <span>{message}</span>
    <button type="button" aria-label="Dismiss notification" onClick={onDismiss}><X size={15} /></button>
  </div>;
}

function Reports({ actor }) {
  const [reportType, setReportType] = useState("daily");
  const [fileFormat, setFileFormat] = useState("xlsx");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [departmentId, setDepartmentId] = useState("");
  const [departments, setDepartments] = useState([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    api.get("/admin/departments")
      .then(({ data }) => setDepartments(data))
      .catch((err) => setError(err.response?.data?.detail || "Could not load report departments."));
  }, []);
  async function generate(event) {
    event.preventDefault();
    setBusy(true); setError(""); setMessage("");
    try {
      const { data } = await api.get("/attendance/reports", {
        params: {
          report_type: reportType,
          format: fileFormat,
          start_date: startDate || undefined,
          end_date: endDate || undefined,
          department_id: departmentId ? Number(departmentId) : undefined,
        },
        responseType: "blob",
      });
      const url = URL.createObjectURL(data);
      const link = document.createElement("a");
      link.href = url;
      link.download = `facetrack_${reportType}_${startDate || "last-30-days"}_${endDate || "today"}.${fileFormat}`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setMessage(`${reportType.replace("_", " ")} report downloaded as ${fileFormat.toUpperCase()}.`);
    } catch (err) {
      const body = err.response?.data;
      let detail = err.response?.statusText;
      if (body instanceof Blob) {
        const text = await body.text();
        try { detail = JSON.parse(text).detail || detail; }
        catch { detail = text || detail; }
      } else {
        detail = body?.detail || detail;
      }
      setError(typeof detail === "string" ? detail : "Could not generate the report.");
    } finally { setBusy(false); }
  }
  const types = [
    ["daily", "Daily attendance"],
    ["weekly", "Weekly attendance"],
    ["monthly", "Monthly attendance"],
    ["employee", "Employee-wise"],
    ["student", "Student-wise"],
    ["department", "Department-wise"],
    ["late", "Late arrivals"],
    ["absence", "Absences"],
    ["working_hours", "Working hours"],
    ...(actor.role === "admin" ? [["location_verification", "Location verification"]] : []),
  ];
  return <>
    <PageHeading eyebrow="REPORTING" title="Reports & analytics" description="Generate time-bounded attendance and verification reports." />
    <Toast message={error} type="error" onDismiss={() => setError("")} />
    <Toast message={message} type="success" onDismiss={() => setMessage("")} />
    <section className="panel report-generator">
      <div className="panel-heading"><div><h2>Build a report</h2><p>Choose the report, time period, and download format.</p></div><FileText size={19} className="panel-icon" /></div>
      <form className="report-form" onSubmit={generate}>
        <label>Report type<select value={reportType} onChange={(event) => setReportType(event.target.value)}>{types.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <label>Start date<input type="date" value={startDate} max={endDate || undefined} onChange={(event) => setStartDate(event.target.value)} /></label>
        <label>End date<input type="date" value={endDate} min={startDate || undefined} onChange={(event) => setEndDate(event.target.value)} /></label>
        <label>Department<select value={departmentId} onChange={(event) => setDepartmentId(event.target.value)}><option value="">All accessible departments</option>{departments.map((department) => <option key={department.id} value={department.id}>{department.name}</option>)}</select></label>
        <label>File format<select value={fileFormat} onChange={(event) => setFileFormat(event.target.value)}><option value="xlsx">Excel (.xlsx)</option><option value="csv">CSV (.csv)</option><option value="pdf">PDF (.pdf)</option></select></label>
        <button className="primary-btn" disabled={busy}>{busy ? "Generating..." : <><ArrowDownToLine size={15} /> Generate report</>}</button>
      </form>
      <p className="report-note">Leave dates blank for the last 30 days through today. Reports are limited to 366 days and 50,000 rows. Attendance times use the organization time zone; location verification reports are administrator-only.</p>
    </section>
    <section className="report-type-grid">
      <article><b>Period summaries</b><span>Daily, weekly, or monthly check-ins, absences, late arrivals, worked hours, and attendance rates.</span></article>
      <article><b>People and departments</b><span>Employee, student, and department summaries with full/half days and attendance percentages.</span></article>
      <article><b>Exceptions</b><span>Late arrivals, confirmed absences, working hours, and administrator-only location verification details.</span></article>
    </section>
  </>;
}

function EmptyState({ icon: Icon, title, body }) {
  return <div className="empty-state"><div><Icon size={21} /></div><b>{title}</b><p>{body}</p></div>;
}

export function Attendance({ user }) {
  const [sites, setSites] = useState([]);
  const [records, setRecords] = useState([]);
  const [monthly, setMonthly] = useState(null);
  const [calendarData, setCalendarData] = useState(null);
  const [corrections, setCorrections] = useState([]);
  const [correctionForm, setCorrectionForm] = useState({ attendance_id: "", reason: "", requested_check_in: "", requested_check_out: "" });
  const [position, setPosition] = useState(null);
  const [accuracy, setAccuracy] = useState(null);
  const [siteId, setSiteId] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [messageType, setMessageType] = useState("success");
  const [videoReady, setVideoReady] = useState(false);
  const [cameraStatus, setCameraStatus] = useState("off");
  const [faceEnrolled, setFaceEnrolled] = useState(false);
  const [policy, setPolicy] = useState(null);
  const [consent, setConsent] = useState(false);
  const [livenessPrompt, setLivenessPrompt] = useState("");
  const [todayRecord, setTodayRecord] = useState(null);
  const [personalDashboard, setPersonalDashboard] = useState(null);
  const [personalRangeStart, setPersonalRangeStart] = useState("");
  const [personalRangeEnd, setPersonalRangeEnd] = useState("");
  const [personalExportFormat, setPersonalExportFormat] = useState("xlsx");
  const [personalDashboardError, setPersonalDashboardError] = useState("");
  const [personalDashboardLoading, setPersonalDashboardLoading] = useState(false);
  const videoRef = useRef(null); const streamRef = useRef(null);
  const loadPersonalDashboard = useCallback(async (params = {}) => {
    setPersonalDashboardLoading(true);
    try {
      const { data } = await api.get("/attendance/my-dashboard", { params });
      setPersonalDashboard(data);
      setPersonalDashboardError("");
      setPersonalRangeStart((value) => value || data.range_start);
      setPersonalRangeEnd((value) => value || data.range_end);
    } catch (err) {
      setPersonalDashboardError(err.response?.data?.detail || "Could not load your attendance dashboard.");
    } finally {
      setPersonalDashboardLoading(false);
    }
  }, []);
  const fetchRecords = useCallback(async () => {
    const [recordResponse, monthlyResponse, correctionResponse] = await Promise.all([
      api.get("/attendance/records", { params: { mine: true } }),
      api.get("/attendance/monthly"),
      api.get("/attendance/corrections"),
    ]);
    setRecords(recordResponse.data);
    setMonthly(monthlyResponse.data);
    setCalendarData(monthlyResponse.data);
    setCorrections(correctionResponse.data);
    setTodayRecord(recordResponse.data.find((record) => record.work_date === monthlyResponse.data.today) || null);
    setCorrectionForm((previous) => ({
      ...previous,
      attendance_id: previous.attendance_id || String(recordResponse.data[0]?.id || ""),
    }));
  }, []);
  async function changeCalendarMonth(offset) {
    if (!calendarData?.month) return;
    const [year, month] = calendarData.month.split("-").map(Number);
    const nextMonthDate = new Date(Date.UTC(year, month - 1 + offset, 1));
    const nextMonth = `${nextMonthDate.getUTCFullYear()}-${String(nextMonthDate.getUTCMonth() + 1).padStart(2, "0")}`;
    if (nextMonth > (monthly?.today || "").slice(0, 7)) return;
    try {
      const { data } = await api.get("/attendance/monthly", { params: { month: nextMonth } });
      setCalendarData(data);
    } catch (err) {
      setMessage(err.response?.data?.detail || "Could not load attendance calendar.");
      setMessageType("error");
    }
  }
  useEffect(() => {
    api.get("/admin/sites").then(({ data }) => { const activeSites = data.filter((site) => site.is_active); setSites(activeSites); if (activeSites.length) setSiteId(String(activeSites[0].id)); }).catch(() => {});
    api.get("/auth/me").then(({ data }) => setFaceEnrolled(data.face_enrolled)).catch(() => {});
    api.get("/admin/policy").then(({ data }) => setPolicy(data)).catch(() => {});
    fetchRecords().catch(() => {});
    loadPersonalDashboard();
    return () => {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    };
  }, [fetchRecords, loadPersonalDashboard]);
  async function applyPersonalDateRange(event) {
    event.preventDefault();
    await loadPersonalDashboard({
      start_date: personalRangeStart || undefined,
      end_date: personalRangeEnd || undefined,
    });
  }
  async function exportPersonalAttendance() {
    setPersonalDashboardError("");
    try {
      const { data } = await api.get("/attendance/my-export", {
        params: {
          start_date: personalDashboard?.range_start,
          end_date: personalDashboard?.range_end,
          format: personalExportFormat,
        },
        responseType: "blob",
      });
      const url = URL.createObjectURL(data);
      const link = document.createElement("a");
      link.href = url;
      link.download = `my-attendance.${personalExportFormat}`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      let detail = err.response?.data?.detail;
      if (err.response?.data instanceof Blob) {
        try { detail = JSON.parse(await err.response.data.text()).detail; } catch { detail = ""; }
      }
      setPersonalDashboardError(detail || "Could not export your attendance.");
    }
  }
  function stopCamera() {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    setVideoReady(false);
    setCameraStatus("off");
    setLivenessPrompt("");
  }
  async function startCamera() {
    if (!navigator.mediaDevices?.getUserMedia) {
      setCameraStatus("error");
      setMessage("Camera access requires a supported browser and a secure page (HTTPS or localhost).");
      setMessageType("error");
      return;
    }
    setCameraStatus("requesting");
    setMessage("");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } } });
      if (!videoRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        throw new Error("Camera preview is unavailable. Reload the page and try again.");
      }
      streamRef.current = stream;
      videoRef.current.srcObject = stream;
      await videoRef.current.play();
      setVideoReady(true);
      setCameraStatus("ready");
    } catch (error) {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
      if (videoRef.current) videoRef.current.srcObject = null;
      setVideoReady(false);
      setCameraStatus("error");
      const cameraErrors = {
        NotAllowedError: "Camera access was denied. Allow camera permission and try again.",
        SecurityError: "Camera access requires HTTPS or localhost.",
        NotFoundError: "No camera was found. Connect a camera and try again.",
        NotReadableError: "The camera is busy in another app. Close it and try again.",
      };
      setMessage(cameraErrors[error?.name] || error?.message || "Could not start the camera.");
      setMessageType("error");
    }
  }
  function getLocation() {
    return new Promise((resolve, reject) => {
      if (!navigator.geolocation) return reject(new Error("Location access requires a supported browser and a secure page (HTTPS or localhost)."));
      navigator.geolocation.getCurrentPosition(
        (value) => resolve({ latitude: value.coords.latitude, longitude: value.coords.longitude, accuracy: value.coords.accuracy }),
        (error) => {
          const locationErrors = {
            1: "Location access was denied. Allow location permission and try again.",
            2: "Your location could not be determined. Check device location services and try again.",
            3: "The location request timed out. Move to a place with a clearer GPS signal and try again.",
          };
          reject(new Error(locationErrors[error.code] || "Could not obtain your location. Check location permission and try again."));
        },
        { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 },
      );
    });
  }
  async function submitAttendance(event) {
    event.preventDefault(); setBusy(true); setMessage("");
    try {
      if (!policy) throw new Error("Attendance policy is still loading. Please try again.");
      const form = new FormData();
      if (policy.require_location) {
        const coords = await getLocation(); setPosition([coords.latitude, coords.longitude]); setAccuracy(coords.accuracy);
        form.append("latitude", String(coords.latitude)); form.append("longitude", String(coords.longitude));
        form.append("accuracy_meters", String(coords.accuracy));
      }
      if (policy.require_face) {
        if (!videoReady) throw new Error("Start the camera before checking in.");
        const challenge = await captureLiveness();
        form.append("challenge_id", challenge.challenge_id);
        challenge.frames.forEach((frame) => form.append("frames", frame, "challenge.jpg"));
      }
      const checkingOut = Boolean(todayRecord);
      if (!checkingOut) form.append("site_id", siteId);
      await api.post(checkingOut ? "/attendance/check-out" : "/attendance/check-in", form);
      setMessage(checkingOut ? "Check-out verified and recorded." : "Check-in verified and recorded.");
      setMessageType("success");
      await Promise.all([fetchRecords(), loadPersonalDashboard({
        start_date: personalDashboard?.range_start,
        end_date: personalDashboard?.range_end,
      })]);
    } catch (err) {
      setMessage(err.response?.data?.detail || err.message || "Unable to verify this check-in."); setMessageType("error");
    } finally { setBusy(false); }
  }
  async function captureImage() {
    if (!videoRef.current?.videoWidth) throw new Error("Wait for the camera preview to become ready.");
    const canvas = document.createElement("canvas");
    canvas.width = videoRef.current.videoWidth; canvas.height = videoRef.current.videoHeight;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("The browser could not prepare a camera frame.");
    context.drawImage(videoRef.current, 0, 0);
    const image = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.88));
    if (!image) throw new Error("Could not capture an image from the camera.");
    return image;
  }
  const delay = (milliseconds) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));
  async function captureLiveness() {
    const { data: challenge } = await api.post("/attendance/liveness/challenge");
    if (
      !challenge?.challenge_id
      || !Array.isArray(challenge.actions)
      || challenge.actions.length !== 2
      || challenge.actions.some((step) => !step?.prompt)
    ) {
      throw new Error("The server returned an invalid liveness challenge. Please try again.");
    }
    const capturedFrames = [];
    try {
      for (const [index, step] of challenge.actions.entries()) {
        setLivenessPrompt(`Step ${index + 1} of ${challenge.actions.length}: ${step.prompt}`);
        await delay(800);
        for (let frame = 0; frame < 8; frame += 1) {
          capturedFrames.push(await captureImage());
          await delay(300);
        }
      }
      return { challenge_id: challenge.challenge_id, frames: capturedFrames };
    } finally {
      setLivenessPrompt("");
    }
  }
  async function enrollFace() {
    setBusy(true); setMessage("");
    try {
      if (!videoReady) throw new Error("Enable your camera before enrolling.");
      if (!consent) throw new Error("Agree to biometric processing before enrollment.");
      const challenge = await captureLiveness();
      const form = new FormData();
      form.append("challenge_id", challenge.challenge_id);
      form.append("consent", "true");
      challenge.frames.forEach((frame) => form.append("frames", frame, "enrollment.jpg"));
      await api.post("/attendance/enroll", form);
      setFaceEnrolled(true); setMessage("Face profile enrolled securely."); setMessageType("success");
    } catch (err) {
      setMessage(err.response?.data?.detail || err.message || "Face enrollment failed."); setMessageType("error");
    } finally { setLivenessPrompt(""); setBusy(false); }
  }
  async function deleteFaceProfile() {
    if (!window.confirm("Remove your encrypted face profile? You will need to enroll again before your next face-verified check-in.")) return;
    setBusy(true); setMessage("");
    try {
      await api.delete("/attendance/face-profile");
      setFaceEnrolled(false); setConsent(false); setMessage("Face profile removed."); setMessageType("success");
    } catch (err) {
      setMessage(err.response?.data?.detail || "Could not remove the face profile."); setMessageType("error");
    } finally { setBusy(false); }
  }
  async function submitCorrection(event) {
    event.preventDefault(); setBusy(true); setMessage("");
    try {
      await api.post("/attendance/corrections", {
        attendance_id: Number(correctionForm.attendance_id),
        reason: correctionForm.reason,
        requested_check_in: correctionForm.requested_check_in ? new Date(correctionForm.requested_check_in).toISOString() : null,
        requested_check_out: correctionForm.requested_check_out ? new Date(correctionForm.requested_check_out).toISOString() : null,
      });
      setMessage("Correction request submitted for review."); setMessageType("success");
      setCorrectionForm({ ...correctionForm, reason: "", requested_check_in: "", requested_check_out: "" });
      await fetchRecords();
    } catch (err) {
      setMessage(err.response?.data?.detail || "Could not submit correction request."); setMessageType("error");
    } finally { setBusy(false); }
  }
  async function reviewCorrection(requestId, approve) {
    setMessage("");
    try {
      await api.post(`/attendance/corrections/${requestId}/review`, { approve });
      setMessage(`Correction request ${approve ? "approved" : "rejected"}.`); setMessageType("success");
      await fetchRecords();
    } catch (err) {
      setMessage(err.response?.data?.detail || "Could not review correction request."); setMessageType("error");
    }
  }
  const calendarMonth = calendarData?.month || monthly?.month || "";
  const [calendarYear, calendarMonthNumber] = calendarMonth.split("-").map(Number);
  const calendarDays = calendarMonth
    ? new Date(Date.UTC(calendarYear, calendarMonthNumber, 0)).getUTCDate()
    : 0;
  const calendarOffset = calendarMonth
    ? new Date(Date.UTC(calendarYear, calendarMonthNumber - 1, 1)).getUTCDay()
    : 0;
  const calendarRecords = new Map((calendarData?.records || []).map((record) => [record.work_date, record]));
  const calendarHolidays = new Set(calendarData?.holidays || []);
  const calendarCells = [
    ...Array.from({ length: calendarOffset }, (_, index) => ({ key: `pad-${index}` })),
    ...Array.from({ length: calendarDays }, (_, index) => {
      const dayNumber = index + 1;
      const dateKey = `${calendarMonth}-${String(dayNumber).padStart(2, "0")}`;
      const record = calendarRecords.get(dateKey);
      const weekday = new Date(Date.UTC(calendarYear, calendarMonthNumber - 1, dayNumber)).getUTCDay();
      const isScheduledDay = weekday !== 0 && weekday !== 6 && !calendarHolidays.has(dateKey);
      const isPast = dateKey < (calendarData?.today || "");
      const status = record
        ? record.day_status
        : calendarHolidays.has(dateKey) ? "holiday"
          : isScheduledDay && isPast ? "absent"
            : isScheduledDay ? "scheduled" : "weekend";
      return { key: dateKey, dayNumber, dateKey, status, record };
    }),
  ];
  const monthlyWorkedMinutes = (calendarData?.records || []).reduce(
    (totalMinutes, record) => totalMinutes + (record.worked_minutes || 0),
    0,
  );
  return <>
    <PageHeading eyebrow="PRESENCE" title="Attendance" description="Verify your identity and location to record today's attendance." />
    <Toast message={message} type={messageType} onDismiss={() => setMessage("")} />
    <section className="personal-dashboard">
      <div className="panel-heading personal-dashboard-heading">
        <div><h2>Your attendance dashboard</h2><p>Live attendance from your records · {personalDashboard?.timezone || "organization time"}</p></div>
        <div className="personal-export-controls">
          <select aria-label="Personal export format" value={personalExportFormat} onChange={(event) => setPersonalExportFormat(event.target.value)}><option value="xlsx">Excel</option><option value="csv">CSV</option><option value="pdf">PDF</option></select>
          <button className="secondary-btn" onClick={exportPersonalAttendance} disabled={!personalDashboard}><ArrowDownToLine size={15} /> Export</button>
        </div>
      </div>
      {personalDashboardError && <div className="notice error-box" role="alert">{personalDashboardError}</div>}
      <form className="dashboard-filter-bar" onSubmit={applyPersonalDateRange}>
        <label>From<input type="date" value={personalRangeStart} max={personalRangeEnd || undefined} onChange={(event) => setPersonalRangeStart(event.target.value)} required /></label>
        <label>To<input type="date" value={personalRangeEnd} min={personalRangeStart || undefined} onChange={(event) => setPersonalRangeEnd(event.target.value)} required /></label>
        <button className="secondary-btn" disabled={personalDashboardLoading}><CalendarDays size={15} /> {personalDashboardLoading ? "Loading..." : "Apply date range"}</button>
        <span>{personalDashboard?.range_start || "—"} to {personalDashboard?.range_end || "—"} · excludes weekends, holidays, and incomplete current workdays</span>
      </form>
      <section className="stats-grid personal-stats-grid">
        <StatCard label="ATTENDANCE DAYS" value={personalDashboard?.attendance_days ?? "—"} change="Selected period" icon={Check} tone="mint" />
        <StatCard label="ABSENT DAYS" value={personalDashboard?.absent_days ?? "—"} change="Confirmed workdays" icon={Activity} tone="amber" />
        <StatCard label="LATE ARRIVALS" value={personalDashboard?.late_days ?? "—"} change="Selected period" icon={Clock3} tone="blue" />
        <StatCard label="ATTENDANCE RATE" value={personalDashboard ? `${personalDashboard.attendance_percentage}%` : "—"} change="Completed scheduled days" icon={CalendarDays} tone="violet" />
        <StatCard label="FULL DAYS" value={personalDashboard?.full_days ?? "—"} change="Completed attendance" icon={Check} tone="mint" />
        <StatCard label="WORKED HOURS" value={personalDashboard?.worked_hours ?? "—"} change="Selected period" icon={Clock3} tone="blue" />
      </section>
      <div className="dashboard-grid analytics-grid personal-analytics-grid">
        <section className="panel attendance-chart">
          <div className="panel-heading"><div><h2>Attendance trend</h2><p>Daily check-ins · most recent 30 days of selected range</p></div></div>
          {personalDashboard?.trend?.length ? <div className="chart-wrap"><Suspense fallback={<div className="chart-loading">Loading attendance trend...</div>}><AttendanceTrendChart trend={personalDashboard.trend} /></Suspense></div> : <EmptyState icon={Activity} title="No attendance trends yet" body="Your check-ins will appear here." />}
        </section>
        <section className="panel personal-period-summary">
          <div className="panel-heading"><div><h2>Period summary</h2><p>{personalDashboard?.expected_workdays ?? 0} completed scheduled workdays</p></div></div>
          <div className="monthly-summary"><span><b>{personalDashboard?.full_days ?? 0}</b> full days</span><span><b>{personalDashboard?.half_days ?? 0}</b> half days</span><span><b>{personalDashboard?.incomplete_days ?? 0}</b> in progress</span></div>
        </section>
      </div>
      <section className="panel personal-records-panel">
        <div className="panel-heading"><div><h2>Your attendance records</h2><p>{personalDashboard?.records?.length ?? 0} records in the selected date range</p></div></div>
        {personalDashboard?.records?.length ? <div className="table-scroll"><table><thead><tr><th>DATE & TIME</th><th>STATUS</th><th>HOURS</th><th>VERIFICATION</th><th>LOCATION</th></tr></thead><tbody>
          {personalDashboard.records.map((record) => <tr key={record.id}><td>{formatOrgTime(record.checked_in_at, personalDashboard.timezone)}</td><td><span className="role-pill">{record.day_status.replace("_", " ")}{record.late_minutes > 0 ? ` · ${record.late_minutes}m late` : ""}</span></td><td>{record.worked_minutes === null ? "—" : `${(record.worked_minutes / 60).toFixed(1)} h`}</td><td><span className="status-pill">{record.face_verified ? "Face" : "No face"} · {record.location_verified ? "GPS" : "No GPS"}</span></td><td>{record.site_name || "—"}</td></tr>)}
        </tbody></table></div> : <EmptyState icon={CalendarDays} title={personalDashboardLoading ? "Loading attendance" : "No matching attendance"} body={personalDashboardLoading ? "Your live attendance data is loading." : "Choose another date range or record your first check-in."} />}
      </section>
    </section>
    <div className="attendance-layout">
      <section className="panel checkin-card">
        <div className="panel-heading"><div><h2>{todayRecord ? todayRecord.checked_out_at ? "Attendance complete" : "Secure check-out" : "Secure check-in"}</h2><p>{todayRecord?.checked_out_at ? "Your check-in and check-out have both been recorded." : "Complete the verification checks required by your attendance policy."}</p></div><span className={`live-badge ${videoReady ? "camera-live" : ""}`}><span className="live-dot" /> {videoReady ? "CAMERA READY" : "CAMERA OFF"}</span></div>
        <div className="camera-frame"><video ref={videoRef} className={videoReady ? "video-active" : "video-hidden"} autoPlay muted playsInline aria-label="Live face camera preview" />{!videoReady && <div className="camera-placeholder" role="status"><div><Camera size={22} /></div><b>{cameraStatus === "requesting" ? "Requesting camera access" : "Camera is off"}</b><span>{cameraStatus === "requesting" ? "Allow camera permission in your browser." : policy?.require_face ? "Turn on your camera when you are ready to enroll or verify." : "Face verification is not required by your policy."}</span></div>}<div className="camera-corners" /></div>
        {videoReady && <div className="camera-privacy-note" role="status"><span className="live-dot" /> Camera preview is active. Frames are sent only during enrollment or an explicit attendance action.</div>}
        {livenessPrompt && <div className="liveness-prompt" role="status"><span className="live-dot" /> {livenessPrompt}</div>}
        {policy?.require_face && <><button type="button" className="secondary-btn camera-button" onClick={videoReady ? stopCamera : startCamera} disabled={busy || cameraStatus === "requesting"}><Camera size={16} /> {videoReady ? "Turn camera off" : cameraStatus === "requesting" ? "Waiting for permission..." : "Enable camera"}</button>
        {!faceEnrolled && <><label className="consent-label"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} /> I consent to FaceTrack processing brief camera frames in memory to create an encrypted face template for attendance. Raw frames are not retained, and I can withdraw consent by removing my profile. Webcam liveness checks are heuristic and cannot prevent every spoofing attempt.</label>
        <button type="button" className="enroll-button" onClick={enrollFace} disabled={busy || !videoReady || !consent}><Fingerprint size={15} /> Enroll face profile</button></>}
        {faceEnrolled && <><div className="face-enrolled-note" role="status"><Fingerprint size={15} /> Encrypted face profile enrolled</div><button type="button" className="enroll-button remove-face-button" onClick={deleteFaceProfile} disabled={busy}>Remove face profile and withdraw consent</button></>}</>}
        <form onSubmit={submitAttendance}>
          {!todayRecord && <><label className="field-label" htmlFor="site">Attendance location</label>
          <select id="site" value={siteId} onChange={(e) => setSiteId(e.target.value)} required>
            {!sites.length && <option value="">No active sites configured</option>}
            {sites.map((site) => <option key={site.id} value={site.id}>{site.name} · {site.radius_meters}m geofence</option>)}
          </select></>}
          <div className="check-list"><div><span className="check-step"><Fingerprint size={16} /></span><span><b>Face verification</b><small>{policy?.require_face ? "Live camera capture with liveness check" : "Not required by attendance policy"}</small></span><span className={!policy?.require_face || videoReady ? "step-done" : "step-wait"}>{!policy?.require_face ? "Optional" : videoReady ? "Ready" : "Waiting"}</span></div>
            <div><span className="check-step"><MapPin size={16} /></span><span><b>Location verification</b><small>{!policy?.require_location ? "Not required by attendance policy" : accuracy ? `GPS accuracy ±${Math.round(accuracy)}m` : "Precise location will be requested"}</small></span><span className={!policy?.require_location || position ? "step-done" : "step-wait"}>{!policy?.require_location ? "Optional" : position ? "Located" : "Waiting"}</span></div></div>
          {!todayRecord?.checked_out_at && <button className="primary-btn submit-checkin" disabled={busy || (!todayRecord && !sites.length) || !policy || (policy?.require_face && !faceEnrolled)}>{busy ? "Verifying..." : <>Verify & {todayRecord ? "check out" : "check in"} <ArrowRight size={16} /></>}</button>}
        </form>
      </section>
      <section className="panel personal-history"><div className="panel-heading"><div><h2>Your recent activity</h2><p>Up to 500 most recent records</p></div></div>
        {records.length ? <div className="history-list">{records.slice(0, 8).map((record) => <div className="history-item" key={record.id}><div className="history-icon"><Check size={15} /></div><div><b>{formatOrgTime(record.checked_in_at, monthly?.timezone)}</b><small>{record.day_status === "full_day" ? `${(record.worked_minutes / 60).toFixed(1)} hours · full day` : record.day_status === "half_day" ? `${(record.worked_minutes / 60).toFixed(1)} hours · half day` : "Check-out pending"}{record.late_minutes > 0 ? ` · ${record.late_minutes} minutes late` : ""}{record.early_departure_minutes > 0 ? ` · ${record.early_departure_minutes} minutes early` : ""}</small></div><span className="status-pill">{record.day_status === "incomplete" ? "In progress" : record.day_status === "half_day" ? "Half day" : "Full day"}</span></div>)}</div> : <EmptyState icon={Clock3} title="No recent attendance" body="Your verified check-ins will appear here." />}
      </section>
    </div>
    <section className="panel attendance-calendar-panel">
      <div className="panel-heading"><div><h2>Attendance calendar</h2><p>{calendarMonth || "Current month"} · holidays and scheduled workdays follow your organization policy</p></div><div className="calendar-month-controls"><button className="secondary-btn" onClick={() => changeCalendarMonth(-1)} aria-label="Previous month"><ChevronLeft size={15} /></button><b>{calendarMonth ? new Date(`${calendarMonth}-01T00:00:00Z`).toLocaleDateString(undefined, { month: "long", year: "numeric", timeZone: "UTC" }) : "Loading"}</b><button className="secondary-btn" onClick={() => changeCalendarMonth(1)} disabled={calendarMonth >= (monthly?.today || "").slice(0, 7)} aria-label="Next month"><ChevronRight size={15} /></button></div></div>
      <div className="calendar-legend"><span><i className="calendar-mark calendar-full" /> Full day</span><span><i className="calendar-mark calendar-half" /> Half day</span><span><i className="calendar-mark calendar-absent" /> Absence</span><span><i className="calendar-mark calendar-holiday" /> Holiday</span></div>
      <div className="attendance-calendar-grid">{["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((day) => <b className="calendar-weekday" key={day}>{day}</b>)}{calendarCells.map((cell) => cell.dayNumber ? <div className={`calendar-day calendar-${cell.status}`} key={cell.key} title={cell.record ? `${cell.dateKey}: ${cell.status.replace("_", " ")}` : `${cell.dateKey}: ${cell.status}`}><b>{cell.dayNumber}</b>{cell.status === "full_day" ? <span>Full</span> : cell.status === "half_day" ? <span>Half</span> : cell.status === "absent" ? <span>Absent</span> : cell.status === "holiday" ? <span>Holiday</span> : cell.status === "incomplete" ? <span>In progress</span> : null}</div> : <div className="calendar-day calendar-empty" key={cell.key} />)}</div>
      <div className="calendar-hours-summary"><div><b>{(monthlyWorkedMinutes / 60).toFixed(1)} h</b><span>Working hours this month</span></div><div><b>{calendarData?.attendance_percentage ?? 0}%</b><span>Attendance rate · completed days</span></div><div><b>{calendarData?.absent_days ?? 0}</b><span>Absences</span></div><div><b>{calendarData?.late_days ?? 0}</b><span>Late arrivals</span></div></div>
    </section>
    <div className="attendance-lower-grid">
      <section className="panel"><div className="panel-heading"><div><h2>Monthly attendance</h2><p>{monthly?.month || "Current month"} · {monthly?.timezone || "local time"}</p></div><div className="monthly-percent">{monthly?.attendance_percentage ?? 0}%</div></div>
        <div className="monthly-summary"><span><b>{monthly?.full_days ?? 0}</b> full days</span><span><b>{monthly?.half_days ?? 0}</b> half days</span><span><b>{monthly?.absent_days ?? 0}</b> absences</span><span><b>{monthly?.late_days ?? 0}</b> late</span><span><b>{monthly?.working_days_so_far ?? 0}</b> working days</span></div>
      </section>
      <section className="panel"><div className="panel-heading"><div><h2>Request a correction</h2><p>Submit attendance changes for review.</p></div></div>
        <form className="stack-form" onSubmit={submitCorrection}>
          <label>Attendance record<select value={correctionForm.attendance_id} onChange={(event) => setCorrectionForm({ ...correctionForm, attendance_id: event.target.value })} required><option value="">Select a date</option>{(monthly?.records || []).map((record) => <option key={record.id} value={record.id}>{record.work_date}</option>)}</select></label>
          <label>Reason<textarea minLength="5" maxLength="1000" required value={correctionForm.reason} onChange={(event) => setCorrectionForm({ ...correctionForm, reason: event.target.value })} placeholder="Explain the correction needed." /></label>
          <label>Requested check-in time<input type="datetime-local" value={correctionForm.requested_check_in} onChange={(event) => setCorrectionForm({ ...correctionForm, requested_check_in: event.target.value })} /></label>
          <label>Requested check-out time<input type="datetime-local" value={correctionForm.requested_check_out} onChange={(event) => setCorrectionForm({ ...correctionForm, requested_check_out: event.target.value })} /></label>
          <button className="secondary-btn" disabled={busy || !(monthly?.records || []).length}>Submit correction request</button>
        </form>
      </section>
    </div>
    <section className="panel corrections-panel"><div className="panel-heading"><div><h2>{user.role === "admin" || user.role === "manager" ? "Department correction requests" : "Your correction requests"}</h2><p>Review and approval history</p></div></div>
      {corrections.length ? <div className="table-scroll"><table><thead><tr><th>RECORD</th><th>REASON</th><th>STATUS</th>{(user.role === "admin" || user.role === "manager") && <th>REVIEW</th>}</tr></thead><tbody>{corrections.map((request) => <tr key={request.id}><td>{request.attendance_id}</td><td>{request.reason}</td><td><span className="role-pill">{request.status}</span></td>{(user.role === "admin" || user.role === "manager") && <td>{request.status === "pending" && <><button className="table-action" onClick={() => reviewCorrection(request.id, true)}>Approve</button><button className="table-action" onClick={() => reviewCorrection(request.id, false)}>Reject</button></>}</td>}</tr>)}</tbody></table></div> : <EmptyState icon={CalendarDays} title="No correction requests" body="Submitted requests will appear here." />}
    </section>
  </>;
}

export function People({ actor }) {
  const [users, setUsers] = useState([]); const [error, setError] = useState("");
  const [filter, setFilter] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [departmentFilter, setDepartmentFilter] = useState("");
  const [sortBy, setSortBy] = useState("full_name");
  const [page, setPage] = useState(0);
  const [total, setTotal] = useState(0);
  const [departments, setDepartments] = useState([]);
  const [managerOptions, setManagerOptions] = useState([]);
  const [form, setForm] = useState({ full_name: "", email: "", password: "", role: "employee", department_id: "", employee_number: "", student_number: "" });
  const [invite, setInvite] = useState({ email: "", role: "employee", department_id: "", employee_number: "", student_number: "" });
  const [inviteToken, setInviteToken] = useState("");
  const [importedInvites, setImportedInvites] = useState([]);
  const [editingId, setEditingId] = useState(null);
  const [historyPerson, setHistoryPerson] = useState(null);
  const [historyRecords, setHistoryRecords] = useState([]);
  const [departmentName, setDepartmentName] = useState("");
  const [editingDepartmentId, setEditingDepartmentId] = useState(null);
  const [editingDepartmentName, setEditingDepartmentName] = useState("");
  const [departmentManagers, setDepartmentManagers] = useState({});
  const [inviteMode, setInviteMode] = useState(false);
  const [saving, setSaving] = useState(false);
  const canEdit = actor.role === "admin";
  const pageSize = 20;
  const load = useCallback(async () => {
    try {
      const params = {
        search: filter || undefined,
        role: roleFilter || undefined,
        active: statusFilter === "" ? undefined : statusFilter === "active",
        department_id: departmentFilter ? Number(departmentFilter) : undefined,
        sort_by: sortBy,
        offset: page * pageSize,
        limit: pageSize,
      };
      const [people, groups, managers] = await Promise.all([
        api.get("/admin/users/directory", { params }),
        api.get("/admin/departments"),
        canEdit ? api.get("/admin/users/managers") : Promise.resolve({ data: [] }),
      ]);
      setUsers(people.data.items);
      setTotal(people.data.total);
      setDepartments(groups.data);
      setManagerOptions(managers.data);
      setError("");
    } catch (err) { setError(err.response?.data?.detail || "Could not load people."); }
  }, [canEdit, departmentFilter, filter, page, roleFilter, sortBy, statusFilter]);
  useEffect(() => {
    const timer = window.setTimeout(() => load(), 250);
    return () => window.clearTimeout(timer);
  }, [load]);
  function resetForm() {
    setForm({ full_name: "", email: "", password: "", role: "employee", department_id: "", employee_number: "", student_number: "" });
    setEditingId(null);
  }
  function updateRole(role) {
    setForm({ ...form, role, employee_number: role === "employee" ? form.employee_number : "", student_number: role === "student" ? form.student_number : "" });
  }
  async function create(event) {
    event.preventDefault(); setSaving(true); setError("");
    try {
      const payload = {
        ...form,
        department_id: form.department_id ? Number(form.department_id) : null,
        employee_number: form.employee_number || null,
        student_number: form.student_number || null,
      };
      if (editingId) {
        delete payload.password;
        await api.put(`/admin/users/${editingId}`, payload);
      } else {
        await api.post("/admin/users", payload);
      }
      resetForm(); await load();
    }
    catch (err) { setError(err.response?.data?.detail || (editingId ? "Could not update account." : "Could not create account.")); }
    finally { setSaving(false); }
  }
  function editPerson(person) {
    setEditingId(person.id);
    setInviteMode(false);
    setForm({
      full_name: person.full_name,
      email: person.email,
      password: "",
      role: person.role,
      department_id: person.department_id ? String(person.department_id) : "",
      employee_number: person.employee_number || "",
      student_number: person.student_number || "",
    });
  }
  async function createInvite(event) {
    event.preventDefault(); setSaving(true); setError(""); setInviteToken("");
    try {
      const { data } = await api.post("/admin/invites", {
        ...invite,
        department_id: invite.department_id ? Number(invite.department_id) : null,
        employee_number: invite.employee_number || null,
        student_number: invite.student_number || null,
      });
      setInviteToken(data.invitation_token);
      setInvite({ email: "", role: "employee", department_id: "", employee_number: "", student_number: "" });
    } catch (err) { setError(err.response?.data?.detail || "Could not create invitation."); }
    finally { setSaving(false); }
  }
  async function importCsv(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    setSaving(true); setError(""); setImportedInvites([]);
    try {
      const body = new FormData();
      body.append("upload", file);
      const { data } = await api.post("/admin/users/import", body);
      setImportedInvites(data.invitations);
      await load();
    } catch (err) {
      const detail = err.response?.data?.detail;
      setError(typeof detail === "string" ? detail : detail?.errors?.join("; ") || detail?.message || "Could not import CSV invitations.");
    } finally { setSaving(false); event.target.value = ""; }
  }
  async function exportCsv() {
    setError("");
    try {
      const { data } = await api.get("/admin/users/export.csv", { responseType: "blob" });
      const url = URL.createObjectURL(data);
      const link = document.createElement("a");
      link.href = url; link.download = "facetrack-users.csv"; link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) { setError(err.response?.data?.detail || "Could not export users."); }
  }
  async function showHistory(person) {
    setHistoryPerson(person); setHistoryRecords([]); setError("");
    try {
      const { data } = await api.get(`/admin/users/${person.id}/attendance`);
      setHistoryRecords(data);
    } catch (err) { setError(err.response?.data?.detail || "Could not load attendance history."); }
  }
  async function createDepartment(event) {
    event.preventDefault(); setSaving(true); setError("");
    try { await api.post("/admin/departments", { name: departmentName }); setDepartmentName(""); await load(); }
    catch (err) { setError(err.response?.data?.detail || "Could not create department."); }
    finally { setSaving(false); }
  }
  async function saveDepartment(event) {
    event.preventDefault();
    setSaving(true); setError("");
    try {
      await api.patch(`/admin/departments/${editingDepartmentId}`, { name: editingDepartmentName });
      setEditingDepartmentId(null);
      setEditingDepartmentName("");
      await load();
    } catch (err) { setError(err.response?.data?.detail || "Could not update department."); }
    finally { setSaving(false); }
  }
  async function deleteDepartment(department) {
    if (!window.confirm(`Delete "${department.name}"? Departments with users, invitations, or locations assigned cannot be deleted.`)) return;
    setError("");
    try {
      await api.delete(`/admin/departments/${department.id}`);
      await load();
    } catch (err) { setError(err.response?.data?.detail || "Could not delete department."); }
  }
  async function assignManager(departmentId) {
    setError("");
    try {
      await api.put(`/admin/departments/${departmentId}/manager`, { manager_id: departmentManagers[departmentId] ? Number(departmentManagers[departmentId]) : null });
      await load();
    } catch (err) { setError(err.response?.data?.detail || "Could not assign department manager."); }
  }
  async function toggleActive(person) {
    setError("");
    try {
      await api.patch(`/admin/users/${person.id}/activation`, { is_active: !person.is_active });
      await load();
    } catch (err) { setError(err.response?.data?.detail || "Could not change account status."); }
  }
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  return <>
    <PageHeading eyebrow="DIRECTORY" title="People" description="Search, filter, edit, and export organization users." actions={<>{canEdit && <label className="secondary-btn upload-button"><Upload size={15} /> Import CSV<input type="file" accept=".csv,text/csv" onChange={importCsv} disabled={saving} /></label>}<button className="secondary-btn" onClick={exportCsv}><ArrowDownToLine size={15} /> Export CSV</button></>} />
    {canEdit && <p className="csv-hint">CSV imports create invitations, not accounts. Required headers: email, full_name, role. Optional: department_id, employee_number, student_number.</p>}
    {error && <div className="notice error-box">{error}</div>}
    {importedInvites.length > 0 && <div className="invite-token imported-token"><b>{importedInvites.length} CSV invitation(s) created. Copy these one-time tokens now.</b>{importedInvites.map((item) => <code key={item.email}>{item.email}: {item.invitation_token}</code>)}</div>}
    <div className="people-layout">
      <section className="panel"><div className="panel-heading"><div><h2>Team directory</h2><p>{total} people in your workspace</p></div><div className="search-field"><Search size={15} /><input placeholder="Search people" value={filter} onChange={(e) => { setFilter(e.target.value); setPage(0); }} /></div></div>
        <div className="directory-filters">
          <select aria-label="Filter by role" value={roleFilter} onChange={(e) => { setRoleFilter(e.target.value); setPage(0); }}><option value="">All roles</option><option value="admin">Admin</option><option value="manager">Manager</option><option value="employee">Employee</option><option value="student">Student</option></select>
          <select aria-label="Filter by department" value={departmentFilter} onChange={(e) => { setDepartmentFilter(e.target.value); setPage(0); }}><option value="">All departments</option>{departments.map((department) => <option key={department.id} value={department.id}>{department.name}</option>)}</select>
          <select aria-label="Filter by account status" value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setPage(0); }}><option value="">All statuses</option><option value="active">Active</option><option value="inactive">Inactive</option></select>
          <select aria-label="Sort people" value={sortBy} onChange={(e) => setSortBy(e.target.value)}><option value="full_name">Name</option><option value="email">Email</option><option value="role">Role</option><option value="created_at">Date added</option></select>
        </div>
        <div className="table-scroll"><table><thead><tr><th>PERSON</th><th>IDENTIFIER</th><th>ROLE</th><th>DEPARTMENT</th><th>STATUS</th><th>ACTIONS</th></tr></thead><tbody>{users.map((person) => <tr key={person.id}><td><div className="person-cell"><div className="table-avatar">{person.full_name[0]?.toUpperCase()}</div><span><b>{person.full_name}</b><small>{person.email}</small></span></div></td><td>{person.employee_number || person.student_number || "—"}</td><td><span className="role-pill">{person.role}</span></td><td>{departments.find((department) => department.id === person.department_id)?.name || "—"}</td><td><span className={`status-pill ${person.is_active ? "" : "inactive-pill"}`}><span className="live-dot" /> {person.is_active ? "Active" : "Inactive"}</span></td><td className="directory-actions"><button className="table-action" onClick={() => editPerson(person)} title="Edit user"><Edit3 size={14} /></button><button className="table-action" onClick={() => showHistory(person)} title="View attendance history"><CalendarDays size={14} /></button>{canEdit && <button className="table-action" onClick={() => toggleActive(person)}>{person.is_active ? "Deactivate" : "Activate"}</button>}</td></tr>)}</tbody></table>{users.length === 0 && <EmptyState icon={Users} title="No people found" body="Adjust filters or create an account or invitation." />}</div>
        {total > pageSize && <div className="pagination-bar"><span>Page {page + 1} of {totalPages}</span><div><button className="secondary-btn" disabled={!page} onClick={() => setPage((value) => value - 1)}><ChevronLeft size={14} /> Previous</button><button className="secondary-btn" disabled={page + 1 >= totalPages} onClick={() => setPage((value) => value + 1)}>Next <ChevronRight size={14} /></button></div></div>}
      </section>
      <section className="panel create-user-panel"><div className="panel-heading"><div><h2>{editingId ? "Edit person" : inviteMode ? "Invite a person" : "Add a person"}</h2><p>{editingId ? "Update profile, role, identifiers, and department." : inviteMode ? "Create a single-use registration invitation." : "Create an organization account."}</p></div><button className="inline-link" type="button" onClick={() => { resetForm(); setInviteMode(!inviteMode); setInviteToken(""); }}>{inviteMode ? "Create directly" : "Invite instead"}</button></div>
        {inviteMode ? <form className="stack-form" onSubmit={createInvite}><label>Work email<input required type="email" value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} /></label>
          <label>Role<select value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value, employee_number: e.target.value === "employee" ? invite.employee_number : "", student_number: e.target.value === "student" ? invite.student_number : "" })}><option value="employee">Employee</option><option value="student">Student</option>{canEdit && <><option value="manager">Manager</option><option value="admin">Administrator</option></>}</select></label>
          <label>Department<select value={invite.department_id} onChange={(e) => setInvite({ ...invite, department_id: e.target.value })}><option value="">No department</option>{departments.map((department) => <option key={department.id} value={department.id}>{department.name}</option>)}</select></label>
          {(invite.role === "employee" || invite.role === "student") && <label>{invite.role === "student" ? "Student ID" : "Employee ID"}<input maxLength="64" value={invite.role === "student" ? invite.student_number : invite.employee_number} onChange={(e) => setInvite({ ...invite, [invite.role === "student" ? "student_number" : "employee_number"]: e.target.value })} /></label>}
          <button className="primary-btn" disabled={saving}>{saving ? "Creating..." : "Generate invitation"}</button>
          {inviteToken && <div className="invite-token"><b>Copy this one-time token and send it to the invitee.</b><code>{inviteToken}</code><span>Expires in 7 days. The token is shown only once.</span></div>}
        </form> : <form className="stack-form" onSubmit={create}><label>Full name<input required maxLength="160" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} placeholder="Jordan Lee" /></label>
          <label>Work email<input required type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="jordan@company.com" /></label>
          {!editingId && <label>Temporary password<input required type="password" minLength="12" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder="At least 12 characters" /></label>}
          <label>Role<select value={form.role} onChange={(e) => updateRole(e.target.value)}><option value="employee">Employee</option>{canEdit && <><option value="student">Student</option><option value="manager">Manager</option><option value="admin">Administrator</option></>}</select></label>
          <label>Department<select value={form.department_id} onChange={(e) => setForm({ ...form, department_id: e.target.value })}><option value="">No department</option>{departments.map((department) => <option key={department.id} value={department.id}>{department.name}</option>)}</select></label>
          {(form.role === "employee" || form.role === "student") && <label>{form.role === "student" ? "Student ID" : "Employee ID"}<input maxLength="64" value={form.role === "student" ? form.student_number : form.employee_number} onChange={(e) => setForm({ ...form, [form.role === "student" ? "student_number" : "employee_number"]: e.target.value })} /></label>}
          <button className="primary-btn" disabled={saving}>{saving ? "Saving..." : <>{editingId ? "Save changes" : "Create account"} <ArrowRight size={15} /></>}</button>
          {editingId && <button type="button" className="secondary-btn" onClick={resetForm}>Cancel editing</button>}
        </form>}
      </section>
    </div>
    {historyPerson && <section className="panel history-panel"><div className="panel-heading"><div><h2>{historyPerson.full_name} · attendance history</h2><p>{historyRecords.length} record(s) · most recent 500</p></div><button className="table-action" onClick={() => setHistoryPerson(null)} aria-label="Close history"><X size={16} /></button></div>
      {historyRecords.length ? <div className="table-scroll"><table><thead><tr><th>DATE</th><th>SITE</th><th>CHECK-IN</th><th>CHECK-OUT</th><th>STATUS</th><th>HOURS</th></tr></thead><tbody>{historyRecords.map((record) => <tr key={record.id}><td>{record.work_date}</td><td>{record.site_name}</td><td>{formatOrgTime(record.checked_in_at, "UTC")}</td><td>{formatOrgTime(record.checked_out_at, "UTC")}</td><td>{record.day_status.replace("_", " ")}</td><td>{record.worked_minutes == null ? "—" : `${(record.worked_minutes / 60).toFixed(1)} h`}</td></tr>)}</tbody></table></div> : <EmptyState icon={CalendarDays} title="No attendance history" body="The selected user has no attendance records yet." />}
    </section>}
    {canEdit && <section className="panel departments-panel"><div className="panel-heading"><div><h2>Departments</h2><p>Assign managers to scope departmental access.</p></div></div>
      <form className="department-create" onSubmit={createDepartment}><input placeholder="New department name" value={departmentName} onChange={(e) => setDepartmentName(e.target.value)} required /><button className="secondary-btn" disabled={saving}>Add department</button></form>
      {departments.map((department) => <div className="department-row" key={department.id}>
        {editingDepartmentId === department.id
          ? <form className="department-edit-form" onSubmit={saveDepartment}><input aria-label={`Department name ${department.name}`} required maxLength="120" value={editingDepartmentName} onChange={(event) => setEditingDepartmentName(event.target.value)} /><button className="table-action" disabled={saving}>Save name</button><button type="button" className="table-action" onClick={() => setEditingDepartmentId(null)}>Cancel</button></form>
          : <b>{department.name}</b>}
        <select aria-label={`Manager for ${department.name}`} value={departmentManagers[department.id] ?? department.manager_id ?? ""} onChange={(e) => setDepartmentManagers({ ...departmentManagers, [department.id]: e.target.value })}><option value="">Unassigned manager</option>{managerOptions.map((person) => <option key={person.id} value={person.id}>{person.full_name}</option>)}</select>
        <button className="table-action" onClick={() => assignManager(department.id)}>Save manager</button>
        {editingDepartmentId !== department.id && <button className="table-action" onClick={() => { setEditingDepartmentId(department.id); setEditingDepartmentName(department.name); }} aria-label={`Rename ${department.name}`}><Edit3 size={14} /></button>}
        <button className="table-action" onClick={() => deleteDepartment(department)} aria-label={`Delete ${department.name}`}><X size={14} /></button>
      </div>)}
    </section>}
  </>;
}

function Locations({ canEdit }) {
  const [sites, setSites] = useState([]); const [error, setError] = useState("");
  const [departments, setDepartments] = useState([]);
  const [form, setForm] = useState({ name: "", latitude: "", longitude: "", radius_meters: 150, department_ids: [] });
  const [editingId, setEditingId] = useState(null);
  const [verifications, setVerifications] = useState([]);
  const [verificationStart, setVerificationStart] = useState("");
  const [verificationEnd, setVerificationEnd] = useState("");
  const [saving, setSaving] = useState(false);
  const load = useCallback(async () => {
    try {
      const requests = [api.get("/admin/sites"), api.get("/admin/departments")];
      if (canEdit) requests.push(api.get("/admin/location-verifications"));
      const [siteResponse, departmentResponse, verificationResponse] = await Promise.all(requests);
      setSites(siteResponse.data);
      setDepartments(departmentResponse.data);
      if (verificationResponse) setVerifications(verificationResponse.data);
      setError("");
    } catch (err) { setError(err.response?.data?.detail || "Could not load locations."); }
  }, [canEdit]);
  useEffect(() => { load(); }, [load]);
  function resetForm() {
    setForm({ name: "", latitude: "", longitude: "", radius_meters: 150, department_ids: [] });
    setEditingId(null);
  }
  function editSite(site) {
    setEditingId(site.id);
    setForm({
      name: site.name,
      latitude: String(site.latitude),
      longitude: String(site.longitude),
      radius_meters: site.radius_meters,
      department_ids: site.department_ids || [],
    });
  }
  async function create(event) {
    event.preventDefault(); setSaving(true); setError("");
    try {
      const payload = { ...form, latitude: Number(form.latitude), longitude: Number(form.longitude), radius_meters: Number(form.radius_meters), department_ids: form.department_ids.map(Number) };
      if (editingId) await api.patch(`/admin/sites/${editingId}`, payload);
      else await api.post("/admin/sites", payload);
      resetForm();
      await load();
    }
    catch (err) { setError(err.response?.data?.detail || "Could not save location. Administrator access is required."); }
    finally { setSaving(false); }
  }
  async function toggleSite(site) {
    setSaving(true); setError("");
    try { await api.patch(`/admin/sites/${site.id}`, { is_active: !site.is_active }); await load(); }
    catch (err) { setError(err.response?.data?.detail || "Could not change location status."); }
    finally { setSaving(false); }
  }
  async function searchVerifications(event) {
    event.preventDefault(); setError("");
    try {
      const { data } = await api.get("/admin/location-verifications", {
        params: {
          start_date: verificationStart || undefined,
          end_date: verificationEnd || undefined,
        },
      });
      setVerifications(data);
    } catch (err) { setError(err.response?.data?.detail || "Could not load location verification history."); }
  }
  const center = sites.length ? [sites[0].latitude, sites[0].longitude] : [37.422, -122.0841];
  return <>
    <PageHeading eyebrow="GEOFENCES" title="Locations" description="Manage geofence coverage, department access, and verification records." />
    {error && <div className="notice error-box">{error}</div>}
    <div className="locations-layout"><section className="panel map-panel"><div className="panel-heading"><div><h2>Authorized locations</h2><p>OpenStreetMap · {sites.filter((site) => site.is_active).length} active / {sites.length} configured</p></div><span className="status-pill"><span className="live-dot" /> Geofencing on</span></div>
      <div className="map-view"><Suspense fallback={<div className="chart-loading">Loading map...</div>}><LocationMap sites={sites} center={center} /></Suspense></div>
      <div className="site-list">{sites.map((site) => <div className={`site-row ${!site.is_active ? "site-disabled" : ""}`} key={site.id}><div className="site-pin"><MapPin size={17} /></div><div><b>{site.name}</b><small>{site.latitude.toFixed(5)}, {site.longitude.toFixed(5)} · {site.department_ids?.length ? site.department_ids.map((id) => departments.find((department) => department.id === id)?.name || `#${id}`).join(", ") : "All departments"}</small></div><span className="role-pill">{site.radius_meters}m radius</span>{canEdit && <span className="site-actions"><button className="table-action" onClick={() => editSite(site)} title="Edit location"><Edit3 size={14} /></button><button className="table-action" onClick={() => toggleSite(site)} disabled={saving}>{site.is_active ? "Disable" : "Enable"}</button></span>}</div>)}{!sites.length && <EmptyState icon={MapPin} title="No locations configured" body="An administrator can add the first geofence." />}</div>
    </section>
    {canEdit && <section className="panel create-user-panel"><div className="panel-heading"><div><h2>{editingId ? "Edit location" : "Add a location"}</h2><p>Enter coordinates, geofence radius, and department access.</p></div>{editingId && <button className="table-action" onClick={resetForm}>Cancel</button>}</div>
      <form className="stack-form" onSubmit={create}><label>Location name<input required maxLength="120" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Main campus" /></label>
        <label>Latitude<input required type="number" step="any" min="-90" max="90" value={form.latitude} onChange={(e) => setForm({ ...form, latitude: e.target.value })} placeholder="37.4220" /></label>
        <label>Longitude<input required type="number" step="any" min="-180" max="180" value={form.longitude} onChange={(e) => setForm({ ...form, longitude: e.target.value })} placeholder="-122.0841" /></label>
        <label>Radius (meters)<input required type="number" min="1" max="5000" value={form.radius_meters} onChange={(e) => setForm({ ...form, radius_meters: e.target.value })} /></label>
        <label>Departments<select multiple className="multi-select" value={form.department_ids.map(String)} onChange={(event) => setForm({ ...form, department_ids: Array.from(event.target.selectedOptions, (option) => Number(option.value)) })}>{departments.map((department) => <option key={department.id} value={department.id}>{department.name}</option>)}</select><small className="form-hint">No selection makes this location available to all departments.</small></label>
        <button className="primary-btn" disabled={saving}>{saving ? "Saving..." : <>{editingId ? "Save location" : "Add geofence"} <ArrowRight size={15} /></>}</button>
      </form>
    </section>}</div>
    {canEdit && <section className="panel verification-history-panel"><div className="panel-heading"><div><h2>Location verification history</h2><p>Successful attendance location checks, including GPS accuracy and geofence distance.</p></div></div>
      <form className="verification-filters" onSubmit={searchVerifications}><label>From<input type="date" value={verificationStart} onChange={(event) => setVerificationStart(event.target.value)} /></label><label>To<input type="date" value={verificationEnd} onChange={(event) => setVerificationEnd(event.target.value)} /></label><button className="secondary-btn">Filter history</button></form>
      {verifications.length ? <div className="table-scroll"><table><thead><tr><th>PERSON</th><th>DATE / ACTION</th><th>LOCATION</th><th>GPS ACCURACY</th><th>DISTANCE</th><th>RESULT</th></tr></thead><tbody>{verifications.map((record, index) => <tr key={`${record.user_id}-${record.timestamp}-${index}`}><td><div className="person-cell"><span><b>{record.full_name}</b><small>{record.email}</small></span></div></td><td>{record.work_date} · {record.action.replace("_", " ")}<small className="table-subtext">{formatOrgTime(record.timestamp)}</small></td><td>{record.site_name}</td><td>{record.accuracy_meters == null ? "Not required" : `±${record.accuracy_meters} m`}</td><td>{record.distance_meters == null ? "Not required" : `${record.distance_meters.toFixed(1)} m`}</td><td><span className={`status-pill ${record.verified ? "" : "inactive-pill"}`}>{record.verified ? "Verified" : "Not required"}</span></td></tr>)}</tbody></table></div> : <EmptyState icon={MapPin} title="No location verification records" body="Validated check-in and check-out locations will appear here." />}
    </section>}
  </>;
}

function SettingsPage({ canEdit }) {
  const [policy, setPolicy] = useState(null); const [message, setMessage] = useState("");
  const [error, setError] = useState(""); const [saving, setSaving] = useState(false);
  const [holidays, setHolidays] = useState([]);
  const [holidayForm, setHolidayForm] = useState({ holiday_date: "", name: "" });
  const load = useCallback(async () => {
    try {
      const [policyResponse, holidayResponse] = await Promise.all([
        api.get("/admin/policy"),
        api.get("/admin/holidays"),
      ]);
      setPolicy(policyResponse.data);
      setHolidays(holidayResponse.data);
      setError("");
    } catch (err) {
      setError(err.response?.data?.detail || "Could not load attendance settings.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  async function save(event) {
    event.preventDefault(); setSaving(true); setMessage(""); setError("");
    try { const { data } = await api.put("/admin/policy", policy); setPolicy(data); setMessage("Attendance policy saved."); }
    catch (err) { setError(err.response?.data?.detail || "Could not save policy. Administrator access is required."); }
    finally { setSaving(false); }
  }
  async function addHoliday(event) {
    event.preventDefault(); setSaving(true); setMessage(""); setError("");
    try {
      await api.post("/admin/holidays", holidayForm);
      setHolidayForm({ holiday_date: "", name: "" });
      setMessage("Holiday added to the organization calendar.");
      await load();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not add holiday.");
    } finally { setSaving(false); }
  }
  async function deleteHoliday(holidayId) {
    setSaving(true); setMessage(""); setError("");
    try {
      await api.delete(`/admin/holidays/${holidayId}`);
      setMessage("Holiday removed from the organization calendar.");
      await load();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not remove holiday.");
    } finally { setSaving(false); }
  }
  if (error && !policy) return <><PageHeading eyebrow="CONFIGURATION" title="Settings" description="Configure the verification requirements for your organization." /><div className="notice error-box">{error}</div></>;
  return <>
    <PageHeading eyebrow="CONFIGURATION" title="Settings" description="Configure the verification requirements for your organization." />
    {message && <div className="notice success-box">{message}</div>}{error && <div className="notice error-box">{error}</div>}
    {policy && <section className="panel policy-panel"><div className="panel-heading"><div><h2>Attendance policy</h2><p>Set the verification checks required for every check-in.</p></div><ShieldCheck size={19} className="panel-icon" /></div>
      <form onSubmit={save} className="policy-form">
        <label className="policy-toggle"><span className="policy-icon mint-bg"><Fingerprint size={18} /></span><span><b>Require face and liveness verification</b><small>Match the enrolled face after the randomized blink and head-movement challenge.</small></span><input type="checkbox" disabled={!canEdit} checked={policy.require_face} onChange={(e) => setPolicy({ ...policy, require_face: e.target.checked })} /></label>
        <label className="policy-toggle"><span className="policy-icon blue-bg"><MapPin size={18} /></span><span><b>Require location verification</b><small>Check GPS coordinates against an authorized site geofence.</small></span><input type="checkbox" disabled={!canEdit} checked={policy.require_location} onChange={(e) => setPolicy({ ...policy, require_location: e.target.checked })} /></label>
        <label className="field-label">Maximum face distance threshold <span className="muted-inline">Lower is stricter</span><input className="wide-input" disabled={!canEdit} type="number" min="0.01" max="1" step="0.01" value={policy.face_distance_threshold} onChange={(e) => setPolicy({ ...policy, face_distance_threshold: Number(e.target.value) })} /></label>
        <label className="field-label">Maximum GPS accuracy (meters)<input className="wide-input" disabled={!canEdit} type="number" min="1" max="1000" step="1" value={policy.max_gps_accuracy_meters} onChange={(e) => setPolicy({ ...policy, max_gps_accuracy_meters: Number(e.target.value) })} /></label>
        <label className="field-label">Organization time zone <span className="muted-inline">IANA name, e.g. Asia/Kolkata</span><input className="wide-input" disabled={!canEdit} required maxLength="64" value={policy.timezone} onChange={(e) => setPolicy({ ...policy, timezone: e.target.value })} /></label>
        <label className="field-label">Office start time<input className="wide-input" disabled={!canEdit} type="time" required value={policy.office_start_time?.slice(0, 5) || ""} onChange={(e) => setPolicy({ ...policy, office_start_time: e.target.value })} /></label>
        <label className="field-label">Office closing time<input className="wide-input" disabled={!canEdit} type="time" required value={policy.office_closing_time?.slice(0, 5) || ""} onChange={(e) => setPolicy({ ...policy, office_closing_time: e.target.value })} /></label>
        <label className="field-label">Grace period (minutes)<input className="wide-input" disabled={!canEdit} type="number" min="0" max="180" step="1" required value={policy.grace_period_minutes} onChange={(e) => setPolicy({ ...policy, grace_period_minutes: Number(e.target.value) })} /></label>
        <label className="field-label">Minimum hours for a full day<input className="wide-input" disabled={!canEdit} type="number" min="0.25" max="24" step="0.25" required value={policy.minimum_working_hours} onChange={(e) => setPolicy({ ...policy, minimum_working_hours: Number(e.target.value) })} /></label>
        <div className="policy-footer"><span>{canEdit ? "Verification changes apply to future attendance; schedule values are used in reports." : "Only administrators can change this policy."}</span>{canEdit && <button className="primary-btn" disabled={saving}>{saving ? "Saving..." : "Save policy"}</button>}</div>
      </form>
    </section>}
    <section className="panel policy-panel"><div className="panel-heading"><div><h2>Organization holidays</h2><p>Holidays are excluded from weekday absence totals. Weekend days are not scheduled.</p></div><CalendarDays size={19} className="panel-icon" /></div>
      {canEdit && <form className="holiday-create" onSubmit={addHoliday}>
        <label>Holiday date<input type="date" required value={holidayForm.holiday_date} onChange={(event) => setHolidayForm({ ...holidayForm, holiday_date: event.target.value })} /></label>
        <label>Holiday name<input type="text" required maxLength="120" value={holidayForm.name} onChange={(event) => setHolidayForm({ ...holidayForm, name: event.target.value })} placeholder="Organization holiday" /></label>
        <button className="secondary-btn" disabled={saving}>{saving ? "Saving..." : "Add holiday"}</button>
      </form>}
      {holidays.length ? <div className="holiday-list">{holidays.map((holiday) => <div className="holiday-row" key={holiday.id}><span><b>{holiday.name}</b><small>{holiday.holiday_date}</small></span>{canEdit && <button type="button" className="table-action" disabled={saving} onClick={() => deleteHoliday(holiday.id)}>Remove</button>}</div>)}</div> : <EmptyState icon={CalendarDays} title="No holidays configured" body="Weekdays without attendance will count as absences unless added here." />}
    </section>
    <section className="panel privacy-panel"><ShieldCheck size={19} /><div><b>Biometric data is encrypted</b><p>Face embeddings are encrypted before storage. Uploaded check-in images are processed in memory and are not retained.</p></div></section>
  </>;
}

function Profile({ user, onUpdated }) {
  const [fullName, setFullName] = useState(user.full_name);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [sessions, setSessions] = useState([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const loadSessions = useCallback(() => api.get("/auth/sessions").then(({ data }) => setSessions(data)), []);
  useEffect(() => { loadSessions().catch((err) => setError(err.response?.data?.detail || "Could not load active sessions.")); }, [loadSessions]);
  async function updateName(event) {
    event.preventDefault(); setBusy(true); setMessage(""); setError("");
    try {
      const { data } = await api.put("/auth/profile", { full_name: fullName });
      onUpdated(data); setMessage("Profile updated.");
    } catch (err) { setError(err.response?.data?.detail || "Could not update profile."); }
    finally { setBusy(false); }
  }
  async function updatePassword(event) {
    event.preventDefault(); setBusy(true); setMessage(""); setError("");
    try {
      await api.put("/auth/password", { current_password: currentPassword, new_password: newPassword });
      setCurrentPassword(""); setNewPassword(""); setMessage("Password updated. Other sessions were signed out.");
    } catch (err) { setError(err.response?.data?.detail || "Could not update password."); }
    finally { setBusy(false); }
  }
  async function revokeSession(sessionId) {
    try { await api.delete(`/auth/sessions/${sessionId}`); await loadSessions(); setMessage("Session revoked."); }
    catch (err) { setError(err.response?.data?.detail || "Could not revoke session."); }
  }
  return <>
    <PageHeading eyebrow="ACCOUNT" title="My profile" description="Manage your personal information and sign-in security." />
    {message && <div className="notice success-box">{message}</div>}{error && <div className="notice error-box">{error}</div>}
    <div className="profile-layout">
      <section className="panel"><div className="panel-heading"><div><h2>Personal information</h2><p>Update your account name.</p></div><UserRound size={18} className="panel-icon" /></div>
        <form className="stack-form" onSubmit={updateName}><label>Full name<input required maxLength="160" value={fullName} onChange={(event) => setFullName(event.target.value)} /></label><label>Work email<input value={user.email} disabled /></label><label>Role<input value={user.role} disabled /></label>{user.employee_number && <label>Employee ID<input value={user.employee_number} disabled /></label>}{user.student_number && <label>Student ID<input value={user.student_number} disabled /></label>}<button className="primary-btn" disabled={busy}>Save profile</button></form>
      </section>
      <section className="panel"><div className="panel-heading"><div><h2>Change password</h2><p>Use a unique password with at least 12 characters.</p></div><KeyRound size={18} className="panel-icon" /></div>
        <form className="stack-form" onSubmit={updatePassword}><label>Current password<input type="password" autoComplete="current-password" minLength="8" value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} required /></label><label>New password<input type="password" autoComplete="new-password" minLength="12" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} required /></label><button className="primary-btn" disabled={busy}>Update password</button></form>
      </section>
    </div>
    <section className="panel sessions-panel"><div className="panel-heading"><div><h2>Active sessions</h2><p>Revoke access from browsers you no longer use.</p></div></div>
      {sessions.map((session) => <div className="session-row" key={session.id}><div><b>{session.current ? "This session" : "Signed-in session"}</b><small>Last active {new Date(session.last_seen_at).toLocaleString()} · Expires {new Date(session.expires_at).toLocaleDateString()}</small></div>{!session.current && <button className="table-action" onClick={() => revokeSession(session.id)}>Revoke</button>}</div>)}
      {!sessions.length && <div className="muted-inline">No active sessions found.</div>}
    </section>
  </>;
}

export default function App() {
  const auth = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const login = useCallback(async () => {
    try {
      const { data } = await api.get("/auth/me");
      auth.setUser(data);
      const requestedPath = location.state?.from?.pathname;
      const destination = requestedPath && requestedPath !== "/login" && requestedPath !== "/reset-password"
        ? requestedPath
        : data.role === "admin" || data.role === "manager" ? "/" : "/attendance";
      navigate(destination, { replace: true });
    } catch (error) {
      localStorage.removeItem("facetrack_token");
      localStorage.removeItem("facetrack_refresh");
      throw error;
    }
  }, [auth.setUser, location.state, navigate]);
  if (auth.loading) return <div className="loading-screen"><div className="brand-mark"><Fingerprint size={22} /></div><span>Loading your workspace...</span></div>;
  const managementRoles = ["admin", "manager"];
  return <Routes>
    <Route path="/login" element={auth.user ? <Navigate to="/" replace /> : <Login onLogin={login} />} />
    <Route path="/reset-password" element={<Login onLogin={login} />} />
    <Route element={<RequireAuth user={auth.user} />}>
      <Route element={<Shell user={auth.user} logout={auth.logout} />}>
        <Route element={<RequireRole user={auth.user} roles={managementRoles} />}>
          <Route index element={<Dashboard />} />
          <Route path="reports" element={<Reports actor={auth.user} />} />
          <Route path="people" element={<People actor={auth.user} />} />
          <Route path="locations" element={<Locations canEdit={auth.user?.role === "admin"} />} />
          <Route path="settings" element={<SettingsPage canEdit={auth.user?.role === "admin"} />} />
        </Route>
        <Route path="attendance" element={<Attendance user={auth.user} />} />
        <Route path="profile" element={<Profile user={auth.user} onUpdated={auth.setUser} />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Route>
    <Route path="*" element={<Navigate to={auth.user ? "/" : "/login"} replace />} />
  </Routes>;
}
