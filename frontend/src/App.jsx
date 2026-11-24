import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Link, Navigate, Outlet, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import {
  Activity, ArrowDownToLine, ArrowRight, Building2, CalendarDays, Camera,
  Check, ChevronDown, ChevronLeft, ChevronRight, CircleHelp, Clock3, Edit3, Fingerprint,
  FileText, LayoutDashboard, LogOut, MapPin, Menu, Search, Settings, ShieldCheck, Trash2, Users, UserRound,
  KeyRound, Upload, X,
} from "lucide-react";
import api from "./api";
import StudentRegistration from "./StudentRegistration";
import { normalizeDepartmentSearch } from "./departmentSearch";
import {
  attachCameraStream,
  cameraErrorCode,
  cameraErrorMessage,
  captureCameraFrame,
  requestCameraStream,
} from "./cameraCapture";

const LocationMap = lazy(() => import("./LocationMap"));
const AttendanceTrendChart = lazy(() => import("./AttendanceTrendChart"));
const DepartmentAttendanceChart = lazy(() => import("./AttendanceAnalyticsCharts").then((module) => ({ default: module.DepartmentAttendanceChart })));
const MonthlyAttendanceChart = lazy(() => import("./AttendanceAnalyticsCharts").then((module) => ({ default: module.MonthlyAttendanceChart })));

function apiErrorMessage(error, fallback) {
  const detail = error.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (typeof detail?.message === "string") return detail.message;
  return error.message || fallback;
}

function apiErrorCode(error) {
  const detail = error.response?.data?.detail;
  return typeof detail?.code === "string" ? detail.code : error.code;
}

function logAttendanceEvent(event, details = {}) {
  if (import.meta.env.DEV) {
    console.info("[FaceTrack attendance]", { event, ...details });
  }
}

const EMPTY_LIVENESS_DIAGNOSTICS = {
  frames_attempted: 0,
  frames_captured: 0,
  frames_received: 0,
  frames_decoded: 0,
  frames_with_face: 0,
  frames_with_both_eyes: 0,
  face_detection_status: "pending",
  face_landmark_model_status: "not_started",
  retinaface_model_status: "not_started",
  anti_spoof_model_status: "not_started",
  left_eye_ear_latest: null,
  right_eye_ear_latest: null,
  ear_latest: null,
};
const LIVENESS_FRAMES_PER_ACTION = 12;
const LIVENESS_TOTAL_FRAMES = LIVENESS_FRAMES_PER_ACTION * 2;

const navItems = [
  { label: "Overview", path: "/", icon: LayoutDashboard },
  { label: "Student dashboard", path: "/student-dashboard", icon: Activity },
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
  const routeLocation = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [invitationToken, setInvitationToken] = useState("");
  const [resetToken, setResetToken] = useState(new URLSearchParams(window.location.search).get("token") || "");
  const [mode, setMode] = useState(
    routeLocation.pathname === "/reset-password"
      ? "reset"
      : routeLocation.pathname === "/student-login"
        ? "student-login"
        : "login",
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (routeLocation.pathname === "/student-login") {
      setMode("student-login");
    } else if (routeLocation.pathname === "/login") {
      setMode((currentMode) => currentMode === "student-login" ? "login" : currentMode);
    }
  }, [routeLocation.pathname]);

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
      setError(apiErrorMessage(err, "Unable to sign in. Check your connection and try again."));
    } finally { setBusy(false); }
  }
  async function requestReset(event) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const { data } = await api.post("/auth/password-reset/request", { email });
      setError(data.message);
    } catch (err) { setError(apiErrorMessage(err, "Password reset delivery is temporarily unavailable.")); }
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
        <div className="form-kicker">{mode === "register" ? "INVITATION" : mode === "reset" ? "ACCOUNT RECOVERY" : mode === "student-login" ? "STUDENT ACCESS" : "WELCOME BACK"}</div>
        <h2>{mode === "register" ? "Create your account" : mode === "reset" ? "Set a new password" : mode === "student-login" ? "Student sign in" : "Sign in to your workspace"}</h2>
        <p className="form-subtitle">{mode === "register" ? "Complete your invitation to join your organization." : mode === "reset" ? "Choose a new password for your account." : mode === "student-login" ? "Sign in after your application has been approved." : "Enter your credentials to continue."}</p>
        {mode === "register" && <><label htmlFor="full-name">Full name</label><input id="full-name" value={fullName} onChange={(e) => setFullName(e.target.value)} required /><label htmlFor="invite">Invitation token</label><input id="invite" value={invitationToken} onChange={(e) => setInvitationToken(e.target.value)} required /></>}
        {mode === "reset" && <><label htmlFor="reset-token">Reset token</label><input id="reset-token" value={resetToken} onChange={(e) => setResetToken(e.target.value)} required /></>}
        {(mode === "login" || mode === "student-login" || mode === "register") && <><label htmlFor="email">{mode === "student-login" ? "Student email" : "Work email"}</label>
        <input id="email" type="email" autoComplete="username" placeholder="you@organization.com" value={email} onChange={(e) => setEmail(e.target.value)} required /></>}
        {(mode === "login" || mode === "student-login") && <div className="label-row"><label htmlFor="password">Password</label>{mode === "login" && <button type="button" className="inline-link" onClick={() => setMode("forgot")}>Forgot password?</button>}</div>}
        {mode === "forgot" && <><label htmlFor="email">Work email</label><input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /><button type="submit" className="primary-btn login-btn" disabled={busy}>{busy ? "Sending..." : "Send reset link"}</button></>}
        {mode !== "forgot" && <>{mode !== "login" && mode !== "student-login" && <label htmlFor="password">Password</label>}
        <input id="password" type="password" autoComplete={mode === "login" || mode === "student-login" ? "current-password" : "new-password"} placeholder={mode === "login" || mode === "student-login" ? "Enter your password" : "At least 12 characters"} minLength={mode === "login" || mode === "student-login" ? 8 : 12} value={password} onChange={(e) => setPassword(e.target.value)} required /></>}
        {error && <div className="error-box" role="alert">{error}</div>}
        {mode !== "forgot" && <button className="primary-btn login-btn" disabled={busy}>{busy ? "Please wait..." : <>{mode === "login" || mode === "student-login" ? "Sign in" : mode === "reset" ? "Update password" : "Create account"} <ArrowRight size={17} /></>}</button>}
        {mode === "login" && <button type="button" className="inline-link account-link" onClick={() => setMode("register")}>Have an invitation? Register</button>}
        {mode === "login" && <Link className="inline-link account-link" to="/student-login">Student sign in</Link>}
        {mode === "student-login" && <><Link className="inline-link account-link" to="/student-register">Register with a student invitation</Link><Link className="inline-link account-link" to="/login">Back to organization sign in</Link></>}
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
    const destination = user?.role === "admin" || user?.role === "manager"
      ? "/"
      : user?.role === "student" ? "/student-dashboard" : "/attendance";
    return <Navigate to={destination} replace />;
  }
  return <Outlet />;
}

function Shell({ user, logout }) {
  const location = useLocation();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const current = navItems.find((item) => item.path === location.pathname);
  const visibleNavItems = user?.role === "admin" || user?.role === "manager"
    ? navItems.filter((item) => item.path !== "/student-dashboard")
    : user?.role === "student"
      ? navItems.filter((item) => ["/student-dashboard", "/attendance", "/profile"].includes(item.path))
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
  const [reviewMessage, setReviewMessage] = useState("");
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
  async function reviewDashboardCorrection(requestId, approve, requestType = "correction") {
    if (approve && requestType === "manual_exception" && !window.confirm("Approve this manual attendance exception? This creates a clearly labeled attendance record without face or location verification.")) return;
    setReviewingCorrection(requestId);
    try {
      const { data } = await api.post(`/attendance/corrections/${requestId}/review`, { approve });
      setReviewMessage(requestType === "manual_exception" && approve
        ? `Manual exception approved. Attendance record #${data.attendance_id} was created without face or location verification.`
        : `${requestType === "manual_exception" ? "Manual attendance request" : "Correction request"} ${approve ? "approved" : "rejected"}.`);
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
    <Toast message={reviewMessage} type="success" onDismiss={() => setReviewMessage("")} />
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
      <StatCard label="PRESENT TODAY" value={dashboard?.present_today ?? "—"} change="Attendance records; method is labeled" icon={Check} tone="mint" />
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
        {pageRecords.map((record) => <tr key={record.id}><td><div className="person-cell"><div className="table-avatar">{record.full_name?.[0]?.toUpperCase() || "U"}</div><span><b>{record.full_name || "Team member"}</b><small>{record.email || `Member #${record.user_id}`}</small></span></div></td><td>{formatOrgTime(record.checked_in_at, dashboard?.timezone)}</td><td><span className="role-pill">{record.record_source === "manual_exception" ? "Manual exception · " : ""}{record.day_status.replace("_", " ")}{record.late_minutes > 0 ? ` · ${record.late_minutes}m late` : ""}</span></td><td><span className="status-pill">{record.face_verified ? "Face" : "No face"} · {record.location_verified ? "GPS" : "No GPS"}</span></td><td>{record.site_name || `Location #${record.site_id}`}</td></tr>)}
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
        {dashboard?.pending_corrections?.length ? <div className="pending-list">{dashboard.pending_corrections.map((request) => { const manual = request.request_type === "manual_exception"; return <div className="pending-item" key={request.id}><div><b>{request.full_name}</b><small>{manual ? `Manual exception · ${request.requested_work_date} · ${request.requested_site_name || `Location #${request.requested_site_id}`}` : `Record #${request.attendance_id}`} · {formatOrgTime(request.created_at, dashboard?.timezone)}</small><p>{request.reason}</p>{manual ? request.requested_check_in && <p>Claimed check-in {formatOrgTime(request.requested_check_in, dashboard?.timezone)} · face/location not verified</p> : (request.requested_check_in || request.requested_check_out) && <p>Requested {request.requested_check_in ? `check-in ${formatOrgTime(request.requested_check_in, dashboard?.timezone)}` : ""}{request.requested_check_in && request.requested_check_out ? " · " : ""}{request.requested_check_out ? `check-out ${formatOrgTime(request.requested_check_out, dashboard?.timezone)}` : ""}</p>}<div className="correction-actions"><button className="table-action" disabled={reviewingCorrection === request.id} onClick={() => reviewDashboardCorrection(request.id, true, request.request_type)}>Approve</button><button className="table-action correction-reject" disabled={reviewingCorrection === request.id} onClick={() => reviewDashboardCorrection(request.id, false, request.request_type)}>Reject</button></div></div><span className="role-pill">Pending</span></div>; })}</div> : <EmptyState icon={Check} title="All caught up" body="There are no pending attendance requests." />}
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
  const [manualExceptionForm, setManualExceptionForm] = useState({ requested_work_date: "", requested_site_id: "", requested_check_in: "", reason: "" });
  const [position, setPosition] = useState(null);
  const [accuracy, setAccuracy] = useState(null);
  const [siteId, setSiteId] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [messageType, setMessageType] = useState("success");
  const [videoReady, setVideoReady] = useState(false);
  const [cameraStatus, setCameraStatus] = useState("off");
  const [faceEnrolled, setFaceEnrolled] = useState(false);
  const [faceProfileLoading, setFaceProfileLoading] = useState(true);
  const [faceProfileError, setFaceProfileError] = useState("");
  const [faceDetectionStatus, setFaceDetectionStatus] = useState("idle");
  const [faceVerificationStatus, setFaceVerificationStatus] = useState("idle");
  const [faceApiStatus, setFaceApiStatus] = useState("Not requested");
  const [livenessStatus, setLivenessStatus] = useState("idle");
  const [locationStatus, setLocationStatus] = useState("idle");
  const [captureStatus, setCaptureStatus] = useState("idle");
  const [captureProgress, setCaptureProgress] = useState(0);
  const [captureAttempts, setCaptureAttempts] = useState(0);
  const [livenessDiagnostics, setLivenessDiagnostics] = useState(EMPTY_LIVENESS_DIAGNOSTICS);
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
  const attendanceSubmissionRef = useRef(false);
  const faceEnrollmentSubmissionRef = useRef(false);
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
  const refreshFaceProfile = useCallback(async () => {
    setFaceProfileLoading(true);
    setFaceProfileError("");
    try {
      const { data } = await api.get("/auth/me");
      setFaceEnrolled(data.face_enrolled === true);
      setFaceProfileError("");
      logAttendanceEvent("face_profile_status_loaded", {
        enrolled: data.face_enrolled === true,
        status: 200,
      });
    } catch (error) {
      setFaceProfileError(apiErrorMessage(error, "Could not load face enrollment status."));
      setMessage(apiErrorMessage(error, "Could not load face enrollment status."));
      setMessageType("error");
      logAttendanceEvent("face_profile_status_failed", {
        status: error.response?.status,
        code: apiErrorCode(error),
      });
    } finally {
      setFaceProfileLoading(false);
    }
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
    refreshFaceProfile();
    api.get("/admin/policy").then(({ data }) => setPolicy(data)).catch(() => {});
    fetchRecords().catch(() => {});
    loadPersonalDashboard();
    return () => {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    };
  }, [fetchRecords, loadPersonalDashboard, refreshFaceProfile]);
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
    const stream = streamRef.current;
    logAttendanceEvent("camera_stopped");
    stream?.getTracks().forEach((track) => {
      track.onended = null;
      track.stop();
    });
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    setVideoReady(false);
    setCameraStatus("off");
    setLivenessPrompt("");
  }
  async function startCamera() {
    setCameraStatus("requesting");
    setMessage("");
    logAttendanceEvent("camera_initialization_started");
    let stream;
    try {
      stream = await requestCameraStream();
      streamRef.current = stream;
      const video = videoRef.current;
      await attachCameraStream(video, stream);
      if (streamRef.current !== stream) throw new Error("Camera preview was stopped before it became ready.");
      stream.getVideoTracks().forEach((track) => {
        track.onended = () => {
          if (streamRef.current !== stream) return;
          stopCamera();
          setCameraStatus("error");
          setMessage("The camera connection stopped. Turn the camera on and try again.");
          setMessageType("error");
        };
      });
      setVideoReady(true);
      setCameraStatus("ready");
      logAttendanceEvent("camera_ready", {
        videoWidth: video.videoWidth,
        videoHeight: video.videoHeight,
      });
    } catch (error) {
      stream?.getTracks().forEach((track) => {
        track.onended = null;
        track.stop();
      });
      if (streamRef.current === stream) streamRef.current = null;
      if (videoRef.current?.srcObject === stream) videoRef.current.srcObject = null;
      setVideoReady(false);
      setCameraStatus("error");
      setMessage(cameraErrorMessage(error));
      setMessageType("error");
      logAttendanceEvent("camera_initialization_failed", {
        code: cameraErrorCode(error),
      });
    }
  }
  function getLocation() {
    return new Promise((resolve, reject) => {
      if (!navigator.geolocation) {
        const error = new Error("Location access requires a supported browser and a secure page (HTTPS or localhost).");
        error.code = "LOCATION_UNAVAILABLE";
        return reject(error);
      }
      navigator.geolocation.getCurrentPosition(
        (value) => resolve({ latitude: value.coords.latitude, longitude: value.coords.longitude, accuracy: value.coords.accuracy }),
        (error) => {
          const locationErrors = {
            1: ["LOCATION_PERMISSION_DENIED", "Location access was denied. Allow location permission and try again."],
            2: ["LOCATION_UNAVAILABLE", "Your location could not be determined. Check device location services and try again."],
            3: ["LOCATION_TIMEOUT", "The location request timed out. Move to a place with a clearer GPS signal and try again."],
          };
          const [code, message] = locationErrors[error.code] || [
            "LOCATION_UNAVAILABLE",
            "Could not obtain your location. Check location permission and try again.",
          ];
          const locationError = new Error(message);
          locationError.code = code;
          reject(locationError);
        },
        { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 },
      );
    });
  }
  function markVerificationFailure(error, stage) {
    const code = apiErrorCode(error);
    const status = error.response?.status;
    const serverDiagnostics = error.response?.data?.detail?.diagnostics;
    if (serverDiagnostics && typeof serverDiagnostics === "object") {
      setLivenessDiagnostics((previous) => ({
        ...previous,
        ...serverDiagnostics,
        frames_received: serverDiagnostics.frames_received
          ?? (error.response ? previous.frames_captured : previous.frames_received),
      }));
    } else if (error.response) {
      setLivenessDiagnostics((previous) => ({
        ...previous,
        frames_received: previous.frames_captured,
      }));
    }
    const locationCodes = new Set([
      "GPS_LOCATION_REQUIRED",
      "GPS_COORDINATES_INVALID",
      "GPS_ACCURACY_INSUFFICIENT",
      "OUTSIDE_GEOFENCE",
      "LOCATION_PERMISSION_DENIED",
      "LOCATION_UNAVAILABLE",
      "LOCATION_TIMEOUT",
      "LOCATION_VERIFICATION_RESPONSE_INVALID",
    ]);
    const detectionCodes = new Set([
      "INVALID_IMAGE",
      "INVALID_IMAGE_FORMAT",
      "IMAGE_DIMENSIONS_INVALID",
      "IMAGE_TOO_DARK",
      "IMAGE_OVEREXPOSED",
      "IMAGE_BLURRY",
      "NO_FACE_DETECTED",
      "MULTIPLE_FACES_DETECTED",
      "FACE_PARTIALLY_OUT_OF_FRAME",
      "FACE_TOO_FAR",
      "FACE_QUALITY_TOO_LOW",
      "FACE_DETECTION_RESULT_INVALID",
      "FACE_DETECTION_FAILED",
    ]);
    const livenessCodes = new Set([
      "LIVENESS_REPLAYED_FRAMES",
      "BLINK_CHALLENGE_FAILED",
      "HEAD_TURN_CHALLENGE_FAILED",
    ]);

    if (locationCodes.has(code) || (stage === "location" && !code)) {
      setLocationStatus("failed");
    }
    if (stage === "preflight" || stage === "enrollment") {
      if (
        serverDiagnostics?.face_detection_status === "passed"
        || ["FACE_MISMATCH", "SPOOF_SUSPECTED", "BLINK_CHALLENGE_FAILED", "HEAD_TURN_CHALLENGE_FAILED"].includes(code)
      ) {
        setFaceDetectionStatus("verified");
      } else if (code === "NO_FACE_DETECTED") {
        setFaceDetectionStatus("not_detected");
      } else if (code === "MULTIPLE_FACES_DETECTED") {
        setFaceDetectionStatus("multiple_faces");
      } else if (code === "FACE_MODEL_UNAVAILABLE" || code === "LIVENESS_MODEL_UNAVAILABLE") {
        setFaceDetectionStatus("unavailable");
      } else if (detectionCodes.has(code)) {
        setFaceDetectionStatus("failed");
      } else {
        setFaceDetectionStatus("inconclusive");
      }
      setFaceApiStatus(status ? `HTTP ${status}` : "No response");
    }
    if (code === "FACE_PROFILE_REQUIRED") setFaceEnrolled(false);
    if (code === "FACE_PROFILE_EXISTS") setFaceEnrolled(true);
    if (detectionCodes.has(code)) {
      setFaceDetectionStatus("failed");
      setFaceVerificationStatus("failed");
      if (stage === "preflight" || stage === "enrollment") setLivenessStatus("inconclusive");
    } else if (code === "FACE_MISMATCH") {
      setFaceDetectionStatus("verified");
      setFaceVerificationStatus("failed");
      setLivenessStatus("verified");
    } else if (code === "SPOOF_SUSPECTED") {
      setLivenessStatus("inconclusive");
      setFaceVerificationStatus("inconclusive");
    } else if (code === "LIVENESS_MODEL_UNAVAILABLE" || livenessCodes.has(code)) {
      setLivenessStatus(status === 403 || livenessCodes.has(code) ? "failed" : "inconclusive");
      setFaceVerificationStatus("inconclusive");
    } else if (code?.startsWith("LIVENESS_") || status === 422 || status === 503) {
      setLivenessStatus("inconclusive");
      setFaceVerificationStatus("inconclusive");
    } else if (stage === "enrollment") {
      setLivenessStatus("inconclusive");
    } else if (!locationCodes.has(code) && (stage === "preflight" || stage === "submit")) {
      setFaceVerificationStatus("failed");
      if (stage === "preflight") setLivenessStatus("inconclusive");
    }
    const failureCode = apiErrorCode(error) || error.code || "";
    if (
      stage === "capture"
      || (typeof failureCode === "string" && (
        failureCode.startsWith("CAMERA_")
        || failureCode.startsWith("VIDEO_")
      ))
      || failureCode === "IMAGE_CAPTURE_FAILED"
    ) {
      setCaptureStatus("failed");
      setFaceDetectionStatus("inconclusive");
      setFaceVerificationStatus("inconclusive");
      setLivenessStatus("inconclusive");
    }
    setLivenessPrompt("");
    logAttendanceEvent("verification_failed", {
      stage,
      status,
      code,
      framesUploaded: serverDiagnostics?.frames_received,
      framesDecoded: serverDiagnostics?.frames_decoded,
      framesWithFace: serverDiagnostics?.frames_with_face,
    });
  }

  async function submitAttendance(event) {
    event.preventDefault();
    if (attendanceSubmissionRef.current) {
      logAttendanceEvent("duplicate_attendance_submission_ignored");
      return;
    }
    attendanceSubmissionRef.current = true;
    setBusy(true);
    setMessage("");
    setCaptureProgress(0);
    setCaptureAttempts(0);
    setCaptureStatus("idle");
    setFaceDetectionStatus("idle");
    setFaceVerificationStatus("idle");
    setFaceApiStatus("Not requested");
    setLivenessStatus("idle");
    setLocationStatus("idle");
    setPosition(null);
    setAccuracy(null);
    const checkingOut = Boolean(todayRecord);
    const operation = checkingOut ? "check_out" : "check_in";
    let stage = "preparation";
    try {
      if (!policy) throw new Error("Attendance policy is still loading. Please try again.");
      if (policy.require_face && faceProfileLoading) throw new Error("Checking your face enrollment status. Please wait.");
      if (policy.require_face && faceProfileError) throw new Error("Retry loading your face profile before attendance.");
      if (policy.require_face && !faceEnrolled) throw new Error("Enroll your face before checking in.");
      if (policy.require_face && !videoReady) throw new Error("Start the camera before checking in.");

      let faceVerificationToken;
      if (policy.require_face) {
        stage = "capture";
        const challenge = await captureLiveness();
        stage = "preflight";
        setFaceDetectionStatus("detecting");
        setFaceVerificationStatus("verifying");
        setLivenessStatus("verifying");
        setFaceApiStatus("Request in progress");
        setLivenessDiagnostics((previous) => ({
          ...previous,
          face_detection_status: "processing",
          face_landmark_model_status: "loading",
          retinaface_model_status: "loading",
          anti_spoof_model_status: "loading",
        }));
        setLivenessPrompt("Detecting face and verifying liveness...");
        const verificationForm = new FormData();
        verificationForm.append("challenge_id", challenge.challenge_id);
        verificationForm.append("operation", operation);
        challenge.frames.forEach((frame) => verificationForm.append("frames", frame, "challenge.jpg"));
        logAttendanceEvent("face_preflight_request_started", { operation });
        const verificationResponse = await api.post("/attendance/verify-face", verificationForm);
        setFaceApiStatus(`HTTP ${verificationResponse.status}`);
        setLivenessDiagnostics((previous) => ({
          ...previous,
          frames_received: challenge.frames.length,
          ...(verificationResponse.data?.diagnostics || {}),
        }));
        logAttendanceEvent("face_preflight_response_received", {
          operation,
          status: verificationResponse.status,
          faceVerified: verificationResponse.data?.face_verified === true,
          livenessVerified: verificationResponse.data?.liveness_verified === true,
          diagnostics: verificationResponse.data?.diagnostics,
        });
        if (
          verificationResponse.data?.face_verified !== true
          || verificationResponse.data?.liveness_verified !== true
          || typeof verificationResponse.data?.verification_token !== "string"
          || !verificationResponse.data.verification_token
        ) {
          const error = new Error("The server did not confirm face and liveness verification.");
          error.code = "FACE_VERIFICATION_RESPONSE_INVALID";
          throw error;
        }
        faceVerificationToken = verificationResponse.data.verification_token;
        setFaceDetectionStatus("verified");
        setFaceVerificationStatus("verified");
        setLivenessStatus("verified");
        setLivenessPrompt("");
      }

      const form = new FormData();
      if (policy.require_location) {
        stage = "location";
        setLocationStatus("requesting");
        logAttendanceEvent("location_permission_request_started");
        const coords = await getLocation();
        setPosition([coords.latitude, coords.longitude]);
        setAccuracy(coords.accuracy);
        form.append("latitude", String(coords.latitude));
        form.append("longitude", String(coords.longitude));
        form.append("accuracy_meters", String(coords.accuracy));
        setLocationStatus("verifying");
      }
      if (faceVerificationToken) {
        form.append("face_verification_token", faceVerificationToken);
      }
      if (!checkingOut) form.append("site_id", siteId);
      stage = "submit";
      const endpoint = checkingOut ? "/attendance/check-out" : "/attendance/check-in";
      logAttendanceEvent("attendance_request_started", { operation });
      const attendanceResponse = await api.post(endpoint, form);
      const locationVerified = checkingOut
        ? attendanceResponse.data?.check_out_location_verified === true
        : attendanceResponse.data?.location_verified === true;
      logAttendanceEvent("attendance_response_received", {
        operation,
        status: attendanceResponse.status,
        faceVerified: attendanceResponse.data?.face_verified === true,
        locationVerified,
      });
      if (policy.require_face && attendanceResponse.data?.face_verified !== true) {
        const error = new Error("The server did not confirm face verification for this attendance request.");
        error.code = "FACE_VERIFICATION_RESPONSE_INVALID";
        throw error;
      }
      if (policy.require_location && !locationVerified) {
        const error = new Error("The server did not confirm location verification for this attendance request.");
        error.code = "LOCATION_VERIFICATION_RESPONSE_INVALID";
        throw error;
      }
      if (policy.require_face) {
        setFaceDetectionStatus("verified");
        setFaceVerificationStatus("verified");
        setLivenessStatus("verified");
      }
      setLocationStatus(policy.require_location ? "verified" : "optional");
      setMessage("Attendance marked successfully.");
      setMessageType("success");
      try {
        await Promise.all([fetchRecords(), loadPersonalDashboard({
          start_date: personalDashboard?.range_start,
          end_date: personalDashboard?.range_end,
        })]);
      } catch (error) {
        logAttendanceEvent("attendance_refresh_failed", { status: error.response?.status });
      }
    } catch (err) {
      markVerificationFailure(err, stage);
      setMessage(apiErrorMessage(err, "Unable to verify this check-in."));
      setMessageType("error");
    } finally {
      attendanceSubmissionRef.current = false;
      setBusy(false);
    }
  }

  const delay = (milliseconds) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));
  async function captureLiveness() {
    setCaptureProgress(0);
    setCaptureAttempts(0);
    setCaptureStatus("capturing");
    setLivenessStatus("capturing");
    setLivenessDiagnostics({ ...EMPTY_LIVENESS_DIAGNOSTICS });
    logAttendanceEvent("liveness_challenge_request_started");
    try {
      const challengeResponse = await api.post("/attendance/liveness/challenge");
      const challenge = challengeResponse.data;
      logAttendanceEvent("liveness_challenge_received", { status: challengeResponse.status });
      if (
        !challenge?.challenge_id
        || !Array.isArray(challenge.actions)
        || challenge.actions.length !== 2
        || challenge.actions.some((step) => !step?.prompt)
      ) {
        const error = new Error("The server returned an invalid liveness challenge. Please try again.");
        error.code = "LIVENESS_CHALLENGE_INVALID";
        throw error;
      }
      const capturedFrames = [];
      for (const [index, step] of challenge.actions.entries()) {
        const prompt = `Step ${index + 1} of ${challenge.actions.length}: ${step.prompt}`;
        setLivenessPrompt(`${prompt} · Get ready.`);
        await delay(350);
        for (const countdown of [3, 2, 1]) {
          setLivenessPrompt(`${prompt} · Starting in ${countdown}...`);
          await delay(350);
        }
        for (let frame = 0; frame < LIVENESS_FRAMES_PER_ACTION; frame += 1) {
          const captureInstruction = step.action === "blink"
            ? frame < 3
              ? "Keep both eyes open"
              : frame < 9
                ? "Blink once now, then reopen"
                : "Keep both eyes open"
            : frame < 2
              ? "Face the camera directly"
              : frame < 9
                ? "Turn your head clearly to one side"
                : "Face the camera directly again";
          setLivenessPrompt(
            `Step ${index + 1} of ${challenge.actions.length}: ${captureInstruction} · Capturing frame ${frame + 1} of ${LIVENESS_FRAMES_PER_ACTION}`,
          );
          setCaptureAttempts(capturedFrames.length + 1);
          setLivenessDiagnostics((previous) => ({
            ...previous,
            frames_attempted: capturedFrames.length + 1,
          }));
          try {
            const image = await captureCameraFrame(videoRef.current);
            capturedFrames.push(image);
            setCaptureProgress(capturedFrames.length);
            setLivenessDiagnostics((previous) => ({
              ...previous,
              frames_captured: capturedFrames.length,
            }));
            logAttendanceEvent("camera_frame_captured", {
              frame: capturedFrames.length,
              totalFrames: LIVENESS_TOTAL_FRAMES,
              videoWidth: videoRef.current?.videoWidth,
              videoHeight: videoRef.current?.videoHeight,
              blobSizeBytes: image.size,
              mimeType: image.type,
            });
          } catch (error) {
            logAttendanceEvent("camera_frame_capture_failed", {
              frame: capturedFrames.length + 1,
              code: cameraErrorCode(error),
            });
            throw error;
          }
          await delay(step.action === "blink" ? 100 : 150);
        }
      }
      setCaptureStatus("captured");
      return { challenge_id: challenge.challenge_id, frames: capturedFrames };
    } catch (error) {
      setCaptureStatus("failed");
      setLivenessStatus("inconclusive");
      logAttendanceEvent("liveness_challenge_failed", {
        status: error.response?.status,
        code: apiErrorCode(error)
          || error.code
          || (error.response ? "LIVENESS_CHALLENGE_REQUEST_FAILED" : cameraErrorCode(error)),
      });
      throw error;
    } finally {
      setLivenessPrompt("");
    }
  }
  async function enrollFace() {
    if (faceEnrollmentSubmissionRef.current || attendanceSubmissionRef.current) return;
    faceEnrollmentSubmissionRef.current = true;
    setBusy(true); setMessage("");
    setCaptureProgress(0);
    setCaptureAttempts(0);
    setCaptureStatus("idle");
    setFaceApiStatus("Not requested");
    try {
      if (faceProfileLoading) throw new Error("Checking your face enrollment status. Please wait.");
      if (faceProfileError) throw new Error("Retry loading your face profile before enrolling.");
      if (faceEnrolled) throw new Error("Your face profile is already enrolled.");
      if (!videoReady) throw new Error("Enable your camera before enrolling.");
      if (!consent) throw new Error("Agree to biometric processing before enrollment.");
      setFaceDetectionStatus("detecting");
      setFaceVerificationStatus("not_applicable");
      const challenge = await captureLiveness();
      setFaceDetectionStatus("detecting");
      setLivenessStatus("verifying");
      setFaceApiStatus("Request in progress");
      setLivenessDiagnostics((previous) => ({
        ...previous,
        face_detection_status: "processing",
        face_landmark_model_status: "loading",
        retinaface_model_status: "loading",
        anti_spoof_model_status: "loading",
      }));
      setLivenessPrompt("Detecting face and verifying liveness...");
      const form = new FormData();
      form.append("challenge_id", challenge.challenge_id);
      form.append("consent", "true");
      challenge.frames.forEach((frame) => form.append("frames", frame, "enrollment.jpg"));
      logAttendanceEvent("face_enrollment_request_started", { frameCount: challenge.frames.length });
      const response = await api.post("/attendance/enroll", form);
      setFaceApiStatus(`HTTP ${response.status}`);
      if (response.data?.face_enrolled !== true) {
        const error = new Error("The server did not confirm that your face profile was saved.");
        error.code = "FACE_ENROLLMENT_RESPONSE_INVALID";
        throw error;
      }
      setLivenessDiagnostics((previous) => ({
        ...previous,
        frames_received: challenge.frames.length,
        ...(response.data?.diagnostics || {}),
      }));
      logAttendanceEvent("face_enrollment_response_received", {
        status: response.status,
        diagnostics: response.data?.diagnostics,
      });
      setFaceEnrolled(true);
      setFaceProfileError("");
      setFaceDetectionStatus("verified");
      setLivenessStatus("verified");
      setLivenessPrompt("");
      setMessage("Face profile enrolled successfully.");
      setMessageType("success");
    } catch (err) {
      markVerificationFailure(err, "enrollment");
      setMessage(apiErrorMessage(err, "Face enrollment failed."));
      setMessageType("error");
    } finally {
      faceEnrollmentSubmissionRef.current = false;
      setLivenessPrompt("");
      setBusy(false);
    }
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
  async function submitManualException(event) {
    event.preventDefault(); setBusy(true); setMessage("");
    try {
      await api.post("/attendance/manual-exceptions", {
        requested_work_date: manualExceptionForm.requested_work_date,
        requested_site_id: Number(manualExceptionForm.requested_site_id),
        requested_check_in: manualExceptionForm.requested_check_in,
        reason: manualExceptionForm.reason,
      });
      setMessage("Manual attendance review request submitted. Attendance remains unrecorded until an authorized reviewer approves it.");
      setMessageType("success");
      setManualExceptionForm({ ...manualExceptionForm, reason: "" });
      await fetchRecords();
    } catch (err) {
      setMessage(err.response?.data?.detail || "Could not submit the manual attendance review request.");
      setMessageType("error");
    } finally { setBusy(false); }
  }
  async function reviewCorrection(requestId, approve, requestType = "correction") {
    if (approve && requestType === "manual_exception" && !window.confirm("Approve this manual attendance exception? This creates a clearly labeled attendance record without face or location verification.")) return;
    setMessage("");
    try {
      const { data } = await api.post(`/attendance/corrections/${requestId}/review`, { approve });
      setMessage(requestType === "manual_exception" && approve
        ? `Manual exception approved. Attendance record #${data.attendance_id} was created without face or location verification.`
        : `${requestType === "manual_exception" ? "Manual attendance request" : "Correction request"} ${approve ? "approved" : "rejected"}.`);
      setMessageType("success");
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
          {personalDashboard.records.map((record) => <tr key={record.id}><td>{formatOrgTime(record.checked_in_at, personalDashboard.timezone)}</td><td><span className="role-pill">{record.record_source === "manual_exception" ? "Manual exception · " : ""}{record.day_status.replace("_", " ")}{record.late_minutes > 0 ? ` · ${record.late_minutes}m late` : ""}</span></td><td>{record.worked_minutes === null ? "—" : `${(record.worked_minutes / 60).toFixed(1)} h`}</td><td><span className="status-pill">{record.face_verified ? "Face" : "No face"} · {record.location_verified ? "GPS" : "No GPS"}</span></td><td>{record.site_name || "—"}</td></tr>)}
        </tbody></table></div> : <EmptyState icon={CalendarDays} title={personalDashboardLoading ? "Loading attendance" : "No matching attendance"} body={personalDashboardLoading ? "Your live attendance data is loading." : "Choose another date range or record your first check-in."} />}
      </section>
    </section>
    <div className="attendance-layout">
      <section className="panel checkin-card">
        <div className="panel-heading"><div><h2>{todayRecord ? todayRecord.checked_out_at ? "Attendance complete" : "Secure check-out" : "Secure check-in"}</h2><p>{todayRecord?.checked_out_at ? "Your check-in and check-out have both been recorded." : "Complete the verification checks required by your attendance policy."}</p></div><span className={`live-badge ${videoReady ? "camera-live" : ""}`}><span className="live-dot" /> {videoReady ? "CAMERA READY" : cameraStatus === "requesting" ? "CAMERA STARTING" : "CAMERA OFF"}</span></div>
        <div className="camera-frame"><video ref={videoRef} className={videoReady ? "video-active" : "video-hidden"} autoPlay muted playsInline aria-label="Live face camera preview" />{!videoReady && <div className="camera-placeholder" role="status"><div><Camera size={22} /></div><b>{cameraStatus === "requesting" ? "Camera is starting..." : cameraStatus === "error" ? "Camera unavailable" : "Camera is off"}</b><span>{cameraStatus === "requesting" ? "Allow camera permission in your browser." : cameraStatus === "error" ? "Check camera permission or device, then retry." : policy?.require_face ? "Turn on your camera when you are ready to enroll or verify." : "Face verification is not required by your policy."}</span></div>}{videoReady && <div className="camera-position-hint" aria-hidden="true">Position your face inside the frame</div>}<div className="camera-corners" /></div>
        {videoReady && <div className="camera-privacy-note" role="status"><span className="live-dot" /> Camera preview is active. Frames are sent only during enrollment or an explicit attendance action.</div>}
        {videoReady && policy?.require_face && <div className="liveness-instructions">Look directly at the camera and keep both eyes open. Wait for the blink instruction, blink naturally once, then follow the head-turn prompt.</div>}
        {livenessPrompt && <div className="liveness-prompt" role="status"><span className="live-dot" /> {livenessPrompt}</div>}
        {captureStatus !== "idle" && <div className="capture-progress" aria-live="polite"><div><b>{captureStatus === "capturing" ? "Capturing image..." : captureStatus === "captured" ? "Images captured" : "Capture failed"}</b><span>{captureAttempts} attempted · {captureProgress} JPEG frames captured / {LIVENESS_TOTAL_FRAMES}</span></div><progress value={captureProgress} max={LIVENESS_TOTAL_FRAMES} aria-label="JPEG camera capture progress" /></div>}
        {import.meta.env.DEV && policy?.require_face && <details className="face-diagnostics">
          <summary>Face diagnostics (development)</summary>
          <dl>
            <div><dt>Camera stream</dt><dd>{videoReady ? "Ready" : cameraStatus}</dd></div>
            <div><dt>Video dimensions</dt><dd>{videoRef.current?.videoWidth || 0} × {videoRef.current?.videoHeight || 0}</dd></div>
            <div><dt>Frames attempted</dt><dd>{livenessDiagnostics.frames_attempted}</dd></div>
            <div><dt>JPEG frames captured</dt><dd>{livenessDiagnostics.frames_captured}</dd></div>
            <div><dt>Frames uploaded</dt><dd>{livenessDiagnostics.frames_received}</dd></div>
            <div><dt>Frames decoded</dt><dd>{livenessDiagnostics.frames_decoded}</dd></div>
            <div><dt>Frames with one detected face</dt><dd>{livenessDiagnostics.frames_with_face}</dd></div>
            <div><dt>Face detector</dt><dd>{livenessDiagnostics.face_detector || "MediaPipe Face Mesh"}</dd></div>
            <div><dt>Face landmark detector</dt><dd>{livenessDiagnostics.face_landmark_detector || "Pending"}</dd></div>
            <div><dt>Landmark model status</dt><dd>{livenessDiagnostics.face_landmark_model_status || "Pending"}</dd></div>
            <div><dt>Identity detector</dt><dd>{livenessDiagnostics.identity_detector || "RetinaFace"}</dd></div>
            <div><dt>Identity model status</dt><dd>{livenessDiagnostics.retinaface_model_status || "Pending"}</dd></div>
            <div><dt>Anti-spoof detector</dt><dd>{livenessDiagnostics.anti_spoof_detector || "DeepFace FasNet"}</dd></div>
            <div><dt>Anti-spoof model status</dt><dd>{livenessDiagnostics.anti_spoof_model_status || "Pending"}</dd></div>
            <div><dt>Face detection status</dt><dd>{livenessDiagnostics.face_detection_status || "Pending"}</dd></div>
            <div><dt>Face detector confidence</dt><dd>{typeof livenessDiagnostics.face_detection_confidence === "number" ? livenessDiagnostics.face_detection_confidence.toFixed(3) : "Pending"}</dd></div>
            <div><dt>Face quality</dt><dd>{livenessDiagnostics.face_quality_passed ? "Passed" : livenessDiagnostics.frames_received ? "Not passed" : "Pending"}</dd></div>
            <div><dt>Left eye landmarks</dt><dd>{livenessDiagnostics.left_eye_landmarks_found ? "Detected" : livenessDiagnostics.frames_decoded ? "Not detected" : "Pending"}</dd></div>
            <div><dt>Right eye landmarks</dt><dd>{livenessDiagnostics.right_eye_landmarks_found ? "Detected" : livenessDiagnostics.frames_decoded ? "Not detected" : "Pending"}</dd></div>
            <div><dt>Latest left / right EAR</dt><dd>{typeof livenessDiagnostics.left_eye_ear_latest === "number" && typeof livenessDiagnostics.right_eye_ear_latest === "number" ? `${livenessDiagnostics.left_eye_ear_latest.toFixed(3)} / ${livenessDiagnostics.right_eye_ear_latest.toFixed(3)}` : "Pending"}</dd></div>
            <div><dt>EAR baseline / minimum</dt><dd>{typeof livenessDiagnostics.ear_baseline === "number" && typeof livenessDiagnostics.ear_minimum === "number" ? `${livenessDiagnostics.ear_baseline.toFixed(3)} / ${livenessDiagnostics.ear_minimum.toFixed(3)}` : "Pending"}</dd></div>
            <div><dt>Blink challenge</dt><dd>{livenessDiagnostics.blink_detected === true ? "Passed" : livenessDiagnostics.blink_detected === false && livenessDiagnostics.frames_received ? "Not detected" : "Pending"}</dd></div>
            <div><dt>Face enrollment</dt><dd>{faceEnrolled ? "Enrolled" : "Enrollment required"}</dd></div>
            <div><dt>Face API response</dt><dd>{faceApiStatus}</dd></div>
            <div><dt>Processing time</dt><dd>{typeof livenessDiagnostics.processing_ms === "number" ? `${livenessDiagnostics.processing_ms.toFixed(0)} ms` : "Pending"}</dd></div>
          </dl>
        </details>}
        {policy?.require_face && <>
          <div className="attendance-verification-status" aria-live="polite">
            <div><b>Camera</b><span data-state={videoReady ? "verified" : cameraStatus === "error" ? "failed" : cameraStatus}>{videoReady ? "Camera is ready." : cameraStatus === "requesting" ? "Camera is starting..." : cameraStatus === "error" ? "Camera unavailable · retry" : "Camera is off."}</span></div>
            <div><b>Face profile</b><span data-state={faceProfileLoading ? "pending" : faceProfileError ? "failed" : faceEnrolled ? "verified" : "pending"}>{faceProfileLoading ? "Checking enrollment..." : faceProfileError ? "Could not load · retry" : faceEnrolled ? "Enrolled" : "Enrollment required"}</span></div>
            <div><b>Image capture</b><span data-state={captureStatus === "failed" ? "failed" : captureStatus === "captured" ? "verified" : captureStatus === "capturing" ? "pending" : "idle"}>{captureStatus === "capturing" ? "Capturing image..." : captureStatus === "captured" ? "Capture ready" : captureStatus === "failed" ? "Capture failed" : "Waiting"}</span></div>
            <div><b>Face detection</b><span data-state={faceDetectionStatus}>{faceDetectionStatus === "detecting" ? "Detecting face..." : faceDetectionStatus === "verified" ? "Face detected successfully." : faceDetectionStatus === "not_detected" ? "Face not detected." : faceDetectionStatus === "multiple_faces" ? "Multiple faces detected." : faceDetectionStatus === "unavailable" ? "Face model unavailable." : faceDetectionStatus === "inconclusive" ? "Face detection inconclusive." : faceDetectionStatus === "failed" ? "Face detection failed." : "Waiting"}</span></div>
            <div><b>Face identity</b><span data-state={faceVerificationStatus}>{faceVerificationStatus === "verifying" ? "Verifying face identity..." : faceVerificationStatus === "verified" ? "Face verification successful." : faceVerificationStatus === "failed" ? "Verification failed" : faceVerificationStatus === "inconclusive" ? "Verification inconclusive" : faceVerificationStatus === "not_applicable" ? "Enrollment" : "Waiting"}</span></div>
            <div><b>Liveness</b><span data-state={livenessStatus}>{livenessStatus === "capturing" ? "Complete the liveness challenge." : livenessStatus === "verifying" ? "Verifying liveness..." : livenessStatus === "verified" ? "Liveness verified." : livenessStatus === "failed" ? "Liveness failed" : livenessStatus === "inconclusive" ? "Liveness inconclusive" : "Waiting"}</span></div>
            <div><b>Location</b><span data-state={locationStatus}>{locationStatus === "requesting" ? "Requesting current GPS..." : locationStatus === "verifying" ? "Validating location..." : locationStatus === "verified" ? "Location verification successful." : locationStatus === "failed" ? "Location verification failed" : locationStatus === "optional" || !policy.require_location ? "Not required" : "Waiting"}</span></div>
          </div>
          <button type="button" className="secondary-btn camera-button" onClick={videoReady ? stopCamera : startCamera} disabled={busy || cameraStatus === "requesting"}><Camera size={16} /> {videoReady ? "Turn camera off" : cameraStatus === "requesting" ? "Waiting for permission..." : cameraStatus === "error" ? "Retry camera" : "Enable camera"}</button>
          {faceProfileError && <button type="button" className="enroll-button" onClick={refreshFaceProfile} disabled={faceProfileLoading}>Retry face profile check</button>}
          {!faceEnrolled && !faceProfileLoading && !faceProfileError && <><label className="consent-label"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} /> I consent to FaceTrack processing brief camera frames in memory to create an encrypted face template for attendance. Raw frames are not retained, and I can withdraw consent by removing my profile. Webcam liveness checks are heuristic and cannot prevent every spoofing attempt.</label>
          <button type="button" className="enroll-button" onClick={enrollFace} disabled={busy || !videoReady || !consent}><Fingerprint size={15} /> Enroll face profile</button></>}
          {faceEnrolled && <><div className="face-enrolled-note" role="status"><Fingerprint size={15} /> FACE PROFILE ENROLLED · Encrypted template</div><button type="button" className="enroll-button remove-face-button" onClick={deleteFaceProfile} disabled={busy}>Remove face profile and withdraw consent</button></>}
        </>}
        <form onSubmit={submitAttendance}>
          {!todayRecord && <><label className="field-label" htmlFor="site">Attendance location</label>
          <select id="site" value={siteId} onChange={(e) => setSiteId(e.target.value)} required>
            {!sites.length && <option value="">No active sites configured</option>}
            {sites.map((site) => <option key={site.id} value={site.id}>{site.name} · {site.radius_meters}m geofence</option>)}
          </select></>}
          <div className="check-list"><div><span className="check-step"><Fingerprint size={16} /></span><span><b>Face verification</b><small>{policy?.require_face ? "Live camera capture with liveness check" : "Not required by attendance policy"}</small></span><span className={!policy?.require_face || (faceEnrolled && videoReady && !faceProfileLoading) ? "step-done" : "step-wait"}>{!policy?.require_face ? "Optional" : faceProfileLoading ? "Checking" : faceProfileError ? "Retry profile" : !faceEnrolled ? "Enroll first" : videoReady ? "Ready" : "Camera off"}</span></div>
            <div><span className="check-step"><MapPin size={16} /></span><span><b>Location verification</b><small>{!policy?.require_location ? "Not required by attendance policy" : locationStatus === "verified" ? "Location verification successful." : accuracy ? `GPS accuracy ±${Math.round(accuracy)}m · awaiting server validation` : "Precise location will be requested after face verification"}</small></span><span className={!policy?.require_location ? "step-done" : locationStatus === "verified" ? "step-done" : "step-wait"}>{!policy?.require_location ? "Optional" : locationStatus === "requesting" ? "Requesting" : locationStatus === "verifying" ? "Checking" : locationStatus === "verified" ? "Verified" : locationStatus === "failed" ? "Failed" : "Waiting"}</span></div></div>
          {!todayRecord?.checked_out_at && <button className="primary-btn submit-checkin" disabled={busy || (!todayRecord && !sites.length) || !policy || (policy?.require_face && (!faceEnrolled || !videoReady || faceProfileLoading || Boolean(faceProfileError)))}>{busy ? captureStatus === "capturing" ? "Capturing..." : "Verifying..." : faceVerificationStatus === "failed" || livenessStatus === "failed" || locationStatus === "failed" ? "Retry verification" : <>Verify & {todayRecord ? "check out" : "check in"} <ArrowRight size={16} /></>}</button>}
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
      {(user.role === "employee" || user.role === "student") && <section className="panel manual-exception-panel"><div className="panel-heading"><div><h2>Request manual attendance review</h2><p>For camera or accessibility failures only.</p></div><ShieldCheck size={18} className="panel-icon" /></div>
        <p className="form-note">This request does not mark attendance. An authorized manager or administrator must review it. If approved, the record is labeled manual and remains unverified by face and GPS.</p>
        <form className="stack-form" onSubmit={submitManualException}>
          <label>Attendance date (organization local)<input type="date" max={monthly?.today || undefined} required value={manualExceptionForm.requested_work_date} onChange={(event) => setManualExceptionForm({ ...manualExceptionForm, requested_work_date: event.target.value, requested_check_in: "" })} /></label>
          <label>Attendance location<select required value={manualExceptionForm.requested_site_id} onChange={(event) => setManualExceptionForm({ ...manualExceptionForm, requested_site_id: event.target.value })}><option value="">Select a location</option>{sites.map((site) => <option key={site.id} value={site.id}>{site.name}</option>)}</select></label>
          <label>Claimed check-in time (organization local)<input type="datetime-local" required value={manualExceptionForm.requested_check_in} onChange={(event) => setManualExceptionForm({ ...manualExceptionForm, requested_check_in: event.target.value })} /></label>
          <label>Reason<textarea minLength="5" maxLength="1000" required value={manualExceptionForm.reason} onChange={(event) => setManualExceptionForm({ ...manualExceptionForm, reason: event.target.value })} placeholder="Explain why camera verification was unavailable." /></label>
          <button className="secondary-btn" disabled={busy || !sites.length}>Submit manual review request</button>
        </form>
      </section>}
    </div>
    <section className="panel corrections-panel"><div className="panel-heading"><div><h2>{user.role === "admin" || user.role === "manager" ? "Department attendance requests" : "Your attendance requests"}</h2><p>Corrections and manual exception review history</p></div></div>
      {corrections.length ? <div className="table-scroll"><table><thead><tr><th>RECORD / REQUEST</th><th>REASON</th><th>STATUS</th>{(user.role === "admin" || user.role === "manager") && <th>REVIEW</th>}</tr></thead><tbody>{corrections.map((request) => { const manual = request.request_type === "manual_exception"; return <tr key={request.id}><td>{manual ? <><b>Manual exception · {request.requested_work_date}</b><small className="table-subtext">{request.requested_site_name || `Location #${request.requested_site_id}`} · no face/GPS verification</small></> : `Record #${request.attendance_id}`}</td><td>{request.reason}</td><td><span className="role-pill">{request.status}</span></td>{(user.role === "admin" || user.role === "manager") && <td>{request.status === "pending" && <><button className="table-action" onClick={() => reviewCorrection(request.id, true, request.request_type)}>Approve</button><button className="table-action" onClick={() => reviewCorrection(request.id, false, request.request_type)}>Reject</button></>}</td>}</tr>; })}</tbody></table></div> : <EmptyState icon={CalendarDays} title="No attendance requests" body="Submitted requests will appear here." />}
    </section>
  </>;
}

function StudentDashboard({ user }) {
  const [dashboard, setDashboard] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/attendance/my-dashboard");
      setDashboard(data);
      setError("");
    } catch (requestError) {
      setError(apiErrorMessage(requestError, "Could not load your attendance summary."));
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const requiredProfileFields = [
    user.phone_number,
    user.course,
    user.class_division,
    user.academic_year,
  ];
  const profileComplete = requiredProfileFields.every((value) => Boolean(value?.trim()));
  const records = dashboard?.records || [];
  const todayRecord = records.find((record) => record.work_date === dashboard?.today);
  const todayLocationStatus = todayRecord
    ? todayRecord.location_verified ? "Verified today" : "Not required"
    : "No check today";

  return <>
    <PageHeading
      eyebrow={dashboard?.today || "STUDENT OVERVIEW"}
      title={`Welcome, ${user.full_name}`}
      description="Your attendance, account setup, and recent activity."
      actions={<Link className="primary-btn" to="/attendance"><Camera size={16} /> Open attendance</Link>}
    />
    {error && <div className="notice error-box" role="alert">{error}</div>}
    <div className="stats-grid">
      <StatCard label="Attendance rate" value={loading ? "—" : `${dashboard?.attendance_percentage ?? 0}%`} change="Selected period" icon={Activity} tone="blue" />
      <StatCard label="Attendance days" value={loading ? "—" : dashboard?.attendance_days ?? 0} change="Recorded days" icon={CalendarDays} tone="green" />
      <StatCard label="Late days" value={loading ? "—" : dashboard?.late_days ?? 0} change="Current period" icon={Clock3} tone="rose" />
      <StatCard label="Today" value={loading ? "—" : todayRecord ? "Checked in" : "Not checked in"} change={todayRecord?.day_status?.replace("_", " ") || "No attendance record"} icon={MapPin} tone="green" />
    </div>
    <section className="panel student-onboarding-panel">
      <div className="panel-heading"><div><h2>Account setup</h2><p>Keep your student profile and verification status up to date.</p></div><ShieldCheck size={19} className="panel-icon" /></div>
      <div className="student-setup-grid">
        <article className={`student-setup-card ${profileComplete ? "complete" : ""}`}>
          <div><b>Student profile</b><span>{profileComplete ? "Complete" : "Needs details"}</span></div>
          <p>Phone, course, class/division, and academic year</p>
          <Link className="text-link" to="/profile">{profileComplete ? "Review profile" : "Complete profile"} <ArrowRight size={14} /></Link>
        </article>
        <article className={`student-setup-card ${user.face_enrolled ? "complete" : ""}`}>
          <div><b>Face profile</b><span>{user.face_enrolled ? "Enrolled" : "Not enrolled"}</span></div>
          <p>Face and liveness checks apply when required by your organization.</p>
          <Link className="text-link" to="/attendance">{user.face_enrolled ? "Open attendance" : "Enroll from attendance"} <ArrowRight size={14} /></Link>
        </article>
        <article className={`student-setup-card ${todayRecord?.location_verified ? "complete" : ""}`}>
          <div><b>Location check</b><span>{todayLocationStatus}</span></div>
          <p>GPS and geofence verification are enforced by the attendance policy.</p>
          <Link className="text-link" to="/attendance">View attendance <ArrowRight size={14} /></Link>
        </article>
      </div>
    </section>
    <section className="panel student-records-panel">
      <div className="panel-heading"><div><h2>Recent attendance</h2><p>Live records from your organization account.</p></div><Link className="text-link" to="/attendance">View history <ArrowRight size={14} /></Link></div>
      {records.length ? <div className="table-scroll"><table><thead><tr><th>DATE</th><th>SITE</th><th>CHECK-IN</th><th>CHECK-OUT</th><th>STATUS</th><th>LOCATION</th></tr></thead><tbody>
        {records.slice(0, 8).map((record) => <tr key={record.id}><td>{record.work_date}</td><td>{record.site_name}</td><td>{formatOrgTime(record.checked_in_at, dashboard?.timezone)}</td><td>{formatOrgTime(record.checked_out_at, dashboard?.timezone)}</td><td>{record.record_source === "manual_exception" ? "Manual exception · " : ""}{record.day_status?.replace("_", " ") || "—"}</td><td><span className={`status-pill ${record.location_verified ? "" : "inactive-pill"}`}>{record.location_verified ? "Verified" : "Not verified"}</span></td></tr>)}
      </tbody></table></div> : <EmptyState icon={CalendarDays} title={loading ? "Loading attendance" : "No attendance records yet"} body={loading ? "Your recent records will appear shortly." : "Completed check-ins will appear here."} />}
    </section>
  </>;
}

export function People({ actor }) {
  const [users, setUsers] = useState([]); const [error, setError] = useState("");
  const [studentRegistrations, setStudentRegistrations] = useState([]);
  const [invitations, setInvitations] = useState([]);
  const [invitationStatusFilter, setInvitationStatusFilter] = useState("all");
  const [reviewingRegistrationId, setReviewingRegistrationId] = useState(null);
  const [registrationReasons, setRegistrationReasons] = useState({});
  const [filter, setFilter] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [departmentFilter, setDepartmentFilter] = useState("");
  const [departmentSearchQuery, setDepartmentSearchQuery] = useState("");
  const [sortBy, setSortBy] = useState("full_name");
  const [page, setPage] = useState(0);
  const [total, setTotal] = useState(0);
  const [departments, setDepartments] = useState([]);
  const [managerOptions, setManagerOptions] = useState([]);
  const [form, setForm] = useState({ full_name: "", email: "", password: "", role: "employee", department_id: "", employee_number: "", student_number: "" });
  const [invite, setInvite] = useState({ email: "", role: "employee", department_id: "", employee_number: "", student_number: "", expires_in_days: "7" });
  const [inviteToken, setInviteToken] = useState("");
  const [inviteExpiresAt, setInviteExpiresAt] = useState("");
  const [inviteCopied, setInviteCopied] = useState(false);
  const [importedInvites, setImportedInvites] = useState([]);
  const [editingId, setEditingId] = useState(null);
  const [historyPerson, setHistoryPerson] = useState(null);
  const [historyRecords, setHistoryRecords] = useState([]);
  const [departmentName, setDepartmentName] = useState("");
  const [editingDepartmentId, setEditingDepartmentId] = useState(null);
  const [editingDepartmentName, setEditingDepartmentName] = useState("");
  const [departmentManagers, setDepartmentManagers] = useState({});
  const [inviteMode, setInviteMode] = useState(actor.role === "admin");
  const [saving, setSaving] = useState(false);
  const [successMessage, setSuccessMessage] = useState("");
  const [deletingStudentId, setDeletingStudentId] = useState(null);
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
      const [people, groups, managers, registrations, inviteList] = await Promise.all([
        api.get("/admin/users/directory", { params }),
        api.get("/admin/departments"),
        canEdit ? api.get("/admin/users/managers") : Promise.resolve({ data: [] }),
        canEdit ? api.get("/admin/student-registrations") : Promise.resolve({ data: [] }),
        canEdit ? api.get("/admin/invitations") : Promise.resolve({ data: [] }),
      ]);
      setUsers(people.data.items);
      setTotal(people.data.total);
      setDepartments(groups.data);
      setManagerOptions(managers.data);
      setStudentRegistrations(registrations.data);
      setInvitations(inviteList.data);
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
    event.preventDefault(); setSaving(true); setError(""); setSuccessMessage(""); setInviteToken("");
    try {
      const { data } = await api.post(canEdit ? "/admin/invitations" : "/admin/invites", {
        ...invite,
        expires_in_days: Number(invite.expires_in_days),
        department_id: invite.department_id ? Number(invite.department_id) : null,
        employee_number: invite.employee_number || null,
        student_number: invite.student_number || null,
      });
      setInviteToken(data.invitation_token);
      setInviteExpiresAt(data.expires_at);
      setInviteCopied(false);
      setInvite({ email: "", role: "employee", department_id: "", employee_number: "", student_number: "", expires_in_days: "7" });
      if (canEdit) await load();
    } catch (err) { setError(err.response?.data?.detail || "Could not create invitation."); }
    finally { setSaving(false); }
  }
  async function copyInvitationToken() {
    try {
      await navigator.clipboard.writeText(inviteToken);
      setInviteCopied(true);
    } catch {
      setError("Could not copy the token. Select and copy it manually.");
    }
  }
  async function revokeInvitation(invitation) {
    if (!window.confirm(`Revoke the ${invitation.role} invitation for ${invitation.email}?`)) return;
    setSaving(true); setError(""); setSuccessMessage("");
    try {
      await api.post(`/admin/invitations/${invitation.id}/revoke`);
      setSuccessMessage("Invitation revoked. It can no longer be used.");
      await load();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not revoke invitation.");
    } finally { setSaving(false); }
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
  async function reviewStudentRegistration(registration, approve) {
    setReviewingRegistrationId(registration.id);
    setError("");
    try {
      await api.post(`/admin/student-registrations/${registration.id}/review`, {
        approve,
        reason: registrationReasons[registration.id] || null,
      });
      setRegistrationReasons((reasons) => {
        const next = { ...reasons };
        delete next[registration.id];
        return next;
      });
      await load();
    } catch (err) {
      setError(apiErrorMessage(err, "Could not review this student application."));
    } finally {
      setReviewingRegistrationId(null);
    }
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
  async function deleteStudent(person) {
    if (!canEdit || person.role !== "student") return;
    const studentId = person.student_number || "No student ID";
    const confirmed = window.confirm(
      `Deactivate student "${person.full_name}" (ID: ${studentId})? Their account and biometric profile will be deactivated, while attendance and audit history are retained.`,
    );
    if (!confirmed) return;
    setDeletingStudentId(person.id);
    setError("");
    try {
      await api.delete(`/admin/students/${person.id}`);
      await load();
    } catch (err) {
      setError(apiErrorMessage(err, "Could not deactivate this student."));
    } finally {
      setDeletingStudentId(null);
    }
  }
  function selectDepartmentFilter(departmentId) {
    setDepartmentFilter(String(departmentId));
    setFilter("");
    setRoleFilter("");
    setPage(0);
    setDepartmentSearchQuery("");
  }
  const normalize = normalizeDepartmentSearch;
  const normalizedDepartmentQuery = normalize(departmentSearchQuery);
  const filteredDepartments = departments.filter((department) =>
    normalize(department.name).includes(normalizedDepartmentQuery)
  );
  const visibleInvitations = invitations.filter((invitation) =>
    invitationStatusFilter === "all" || invitation.status === invitationStatusFilter
  );
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  return <>
    <PageHeading eyebrow="DIRECTORY" title="People" description="Search, filter, edit, and export organization users." actions={<>{canEdit && <label className="secondary-btn upload-button"><Upload size={15} /> Import CSV<input type="file" accept=".csv,text/csv" onChange={importCsv} disabled={saving} /></label>}<button className="secondary-btn" onClick={exportCsv}><ArrowDownToLine size={15} /> Export CSV</button></>} />
    {canEdit && <p className="csv-hint">CSV imports create invitations, not accounts. Required headers: email, full_name, role. Student invitations also require student_number. Optional: department_id, employee_number.</p>}
    {error && <div className="notice error-box">{error}</div>}
    {successMessage && <div className="notice success-box" role="status">{successMessage}</div>}
    {importedInvites.length > 0 && <div className="invite-token imported-token"><b>{importedInvites.length} CSV invitation(s) created. Copy these one-time tokens now.</b>{importedInvites.map((item) => <code key={item.email}>{item.email}: {item.invitation_token}</code>)}</div>}
    {canEdit && <section className="panel invitations-panel">
      <div className="panel-heading"><div><h2>Registration invitations</h2><p>{invitations.filter((item) => item.status === "active").length} active · {invitations.filter((item) => item.status === "used").length} used</p></div><div className="heading-actions"><select aria-label="Filter invitations" value={invitationStatusFilter} onChange={(event) => setInvitationStatusFilter(event.target.value)}><option value="all">All invitations</option><option value="active">Active</option><option value="used">Used</option><option value="expired">Expired</option><option value="revoked">Revoked</option></select><button className="primary-btn" type="button" onClick={() => { resetForm(); setInviteMode(true); setInviteToken(""); }}>Generate invitation</button></div></div>
      {visibleInvitations.length ? <div className="table-scroll"><table><thead><tr><th>EMAIL</th><th>ROLE</th><th>DEPARTMENT</th><th>CREATED / EXPIRES</th><th>STATUS</th><th>ACTION</th></tr></thead><tbody>{visibleInvitations.map((invitation) => <tr key={invitation.id}><td>{invitation.email}<small className="table-subtext">{invitation.student_number || invitation.employee_number || ""}</small></td><td><span className="role-pill">{invitation.role}</span></td><td>{invitation.department_name || "—"}</td><td>{formatOrgTime(invitation.created_at, "UTC")}<small className="table-subtext">Expires {formatOrgTime(invitation.expires_at, "UTC")}</small>{invitation.used_at && <small className="table-subtext">Used {formatOrgTime(invitation.used_at, "UTC")}</small>}</td><td><span className={`status-pill ${invitation.status === "active" ? "" : "inactive-pill"}`}>{invitation.status}</span></td><td>{invitation.status === "active" && <button className="table-action correction-reject" disabled={saving} onClick={() => revokeInvitation(invitation)}>Revoke</button>}</td></tr>)}</tbody></table></div> : <EmptyState icon={Users} title="No invitations found" body="Generate an invitation for a new organization account." />}
    </section>}
    {canEdit && <section className="panel student-registrations-panel">
      <div className="panel-heading"><div><h2>Pending student applications</h2><p>{studentRegistrations.length} application(s) awaiting review.</p></div><ShieldCheck size={18} className="panel-icon" /></div>
      {studentRegistrations.length ? <div className="table-scroll"><table><thead><tr><th>STUDENT</th><th>ID / DEPARTMENT</th><th>COURSE / CLASS</th><th>ACADEMIC YEAR</th><th>SUBMITTED</th><th>REVIEW</th></tr></thead><tbody>
        {studentRegistrations.map((registration) => <tr key={registration.id}>
          <td><div className="person-cell"><span><b>{registration.full_name}</b><small>{registration.email}</small><small>{registration.phone_number}</small></span></div></td>
          <td>{registration.student_number}<small className="table-subtext">{registration.department_name || "No department"}</small></td>
          <td>{registration.course}<small className="table-subtext">{registration.class_division}</small></td>
          <td>{registration.academic_year}</td>
          <td>{formatOrgTime(registration.submitted_at, "UTC")}</td>
          <td><label className="registration-review-note">Review note<input aria-label={`Review note for ${registration.full_name}`} maxLength="500" value={registrationReasons[registration.id] || ""} onChange={(event) => setRegistrationReasons({ ...registrationReasons, [registration.id]: event.target.value })} /></label>
            <div className="registration-review-actions">
              <button className="table-action" disabled={reviewingRegistrationId === registration.id} onClick={() => reviewStudentRegistration(registration, true)}>Approve</button>
              <button className="table-action correction-reject" disabled={reviewingRegistrationId === registration.id} onClick={() => reviewStudentRegistration(registration, false)}>Reject</button>
            </div>
          </td>
        </tr>)}
      </tbody></table></div> : <EmptyState icon={Users} title="No pending student applications" body="Student requests appear here after invitation-bound registration." />}
    </section>}
    <div className="people-layout">
      <section className="panel"><div className="panel-heading"><div><h2>Team directory</h2><p>{total} people in your workspace</p></div><div className="search-field"><Search size={15} /><input placeholder="Search people" value={filter} onChange={(e) => { setFilter(e.target.value); setPage(0); }} /></div></div>
        <div className="directory-filters">
          <select aria-label="Filter by role" value={roleFilter} onChange={(e) => { setRoleFilter(e.target.value); setPage(0); }}><option value="">All roles</option><option value="admin">Admin</option><option value="manager">Manager</option><option value="employee">Employee</option><option value="student">Student</option></select>
          <select aria-label="Filter by department" value={departmentFilter} onChange={(e) => { setDepartmentFilter(e.target.value); setPage(0); }}><option value="">All departments</option>{departments.map((department) => <option key={department.id} value={department.id}>{department.name}</option>)}</select>
          <select aria-label="Filter by account status" value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setPage(0); }}><option value="">All statuses</option><option value="active">Active</option><option value="inactive">Inactive</option></select>
          <select aria-label="Sort people" value={sortBy} onChange={(e) => setSortBy(e.target.value)}><option value="full_name">Name</option><option value="email">Email</option><option value="role">Role</option><option value="created_at">Date added</option></select>
        </div>
        <div className="table-scroll"><table><thead><tr><th>PERSON</th><th>IDENTIFIER</th><th>ROLE</th><th>DEPARTMENT</th><th>STATUS</th><th>ACTIONS</th></tr></thead><tbody>{users.map((person) => <tr key={person.id}><td><div className="person-cell"><div className="table-avatar">{person.full_name[0]?.toUpperCase()}</div><span><b>{person.full_name}</b><small>{person.email}</small></span></div></td><td>{person.employee_number || person.student_number || "—"}</td><td><span className="role-pill">{person.role}</span></td><td>{person.department_name || departments.find((department) => department.id === person.department_id)?.name || "—"}</td><td><span className={`status-pill ${person.is_active ? "" : "inactive-pill"}`}><span className="live-dot" /> {person.registration_status === "pending" ? "Pending approval" : person.is_active ? "Active" : "Inactive"}</span></td><td className="directory-actions"><button className="table-action" disabled={["pending", "rejected"].includes(person.registration_status)} onClick={() => editPerson(person)} title={person.registration_status === "pending" || person.registration_status === "rejected" ? "Review the student application first" : "Edit user"}><Edit3 size={14} /></button><button className="table-action" onClick={() => showHistory(person)} title="View attendance history"><CalendarDays size={14} /></button>{canEdit && !["pending", "rejected"].includes(person.registration_status) && <button className="table-action" onClick={() => toggleActive(person)}>{person.is_active ? "Deactivate" : "Activate"}</button>}{canEdit && person.role === "student" && person.is_active && !["pending", "rejected"].includes(person.registration_status) && <button type="button" className="table-action student-delete-action" aria-label={`Delete student ${person.full_name} (${person.student_number || "No student ID"})`} title="Deactivate student and retain attendance history" disabled={deletingStudentId === person.id} onClick={() => deleteStudent(person)}><Trash2 size={14} /></button>}</td></tr>)}</tbody></table>{users.length === 0 && <EmptyState icon={Users} title="No people found" body="Adjust filters or create an account or invitation." />}</div>
        {total > pageSize && <div className="pagination-bar"><span>Page {page + 1} of {totalPages}</span><div><button className="secondary-btn" disabled={!page} onClick={() => setPage((value) => value - 1)}><ChevronLeft size={14} /> Previous</button><button className="secondary-btn" disabled={page + 1 >= totalPages} onClick={() => setPage((value) => value + 1)}>Next <ChevronRight size={14} /></button></div></div>}
      </section>
      <section className="panel create-user-panel"><div className="panel-heading"><div><h2>{editingId ? "Edit person" : inviteMode ? "Invite a person" : "Add a person"}</h2><p>{editingId ? "Update profile, role, identifiers, and department." : inviteMode ? "Create a single-use registration invitation." : "Create an organization account."}</p></div><button className="inline-link" type="button" onClick={() => { resetForm(); setInviteMode(!inviteMode); setInviteToken(""); }}>{inviteMode ? "Create directly" : "Invite instead"}</button></div>
        {inviteMode ? <form className="stack-form" onSubmit={createInvite}><label>Work email<input required type="email" value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} /></label>
          <label>Role<select value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value, employee_number: e.target.value === "employee" ? invite.employee_number : "", student_number: e.target.value === "student" ? invite.student_number : "" })}><option value="employee">Employee</option><option value="student">Student</option>{canEdit && <><option value="manager">Manager</option><option value="admin">Administrator</option></>}</select></label>
          <label>Department<select value={invite.department_id} onChange={(e) => setInvite({ ...invite, department_id: e.target.value })}><option value="">No department</option>{departments.map((department) => <option key={department.id} value={department.id}>{department.name}</option>)}</select></label>
          {(invite.role === "employee" || invite.role === "student") && <label>{invite.role === "student" ? "Student ID" : "Employee ID"}<input required={invite.role === "student"} maxLength="64" value={invite.role === "student" ? invite.student_number : invite.employee_number} onChange={(e) => setInvite({ ...invite, [invite.role === "student" ? "student_number" : "employee_number"]: e.target.value })} /></label>}
          <label>Expires in days (1–90)<input required type="number" min="1" max="90" value={invite.expires_in_days} onChange={(e) => setInvite({ ...invite, expires_in_days: e.target.value })} /></label>
          <button className="primary-btn" disabled={saving}>{saving ? "Creating..." : "Generate invitation"}</button>
          {inviteToken && <div className="invite-token"><b>Copy this one-time token and send it to the invitee.</b><code>{inviteToken}</code><button type="button" className="secondary-btn" onClick={copyInvitationToken}>{inviteCopied ? "Copied" : "Copy token"}</button><span>Expires {formatOrgTime(inviteExpiresAt, "UTC")}. The token is shown only once.</span></div>}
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
      {historyRecords.length ? <div className="table-scroll"><table><thead><tr><th>DATE</th><th>SITE</th><th>CHECK-IN</th><th>CHECK-OUT</th><th>STATUS</th><th>HOURS</th></tr></thead><tbody>{historyRecords.map((record) => <tr key={record.id}><td>{record.work_date}</td><td>{record.site_name}</td><td>{formatOrgTime(record.checked_in_at, "UTC")}</td><td>{formatOrgTime(record.checked_out_at, "UTC")}</td><td>{record.record_source === "manual_exception" ? "Manual exception · " : ""}{record.day_status.replace("_", " ")}</td><td>{record.worked_minutes == null ? "—" : `${(record.worked_minutes / 60).toFixed(1)} h`}</td></tr>)}</tbody></table></div> : <EmptyState icon={CalendarDays} title="No attendance history" body="The selected user has no attendance records yet." />}
    </section>}
    {canEdit && <section className="panel departments-panel"><div className="panel-heading"><div><h2>Departments</h2><p>Assign managers to scope departmental access.</p></div></div>
      <div className="department-course-search">
        <div className="search-field"><Search size={15} /><input aria-label="Search departments" placeholder="Search departments" value={departmentSearchQuery} onChange={(event) => setDepartmentSearchQuery(event.target.value)} />
          {departmentSearchQuery && <button type="button" className="table-action" aria-label="Clear department search" onClick={() => setDepartmentSearchQuery("")}><X size={14} /></button>}
        </div>
        {departmentSearchQuery.trim() && <span className="department-course-count" role="status">{filteredDepartments.length} matching department{filteredDepartments.length === 1 ? "" : "s"}</span>}
      </div>
      {departmentFilter && <div className="selected-directory-filter"><span>Directory filter: {departments.find((department) => String(department.id) === departmentFilter)?.name || "Department"}</span><button type="button" className="table-action" onClick={() => { setDepartmentFilter(""); setRoleFilter(""); setPage(0); }}>Clear selection</button></div>}
      <form className="department-create" onSubmit={createDepartment}><input placeholder="New department name" value={departmentName} onChange={(e) => setDepartmentName(e.target.value)} required /><button className="secondary-btn" disabled={saving}>Add department</button></form>
      {filteredDepartments.length ? filteredDepartments.map((department) => <div className="department-row" key={department.id}>
        {editingDepartmentId === department.id
          ? <form className="department-edit-form" onSubmit={saveDepartment}><input aria-label={`Department name ${department.name}`} required maxLength="120" value={editingDepartmentName} onChange={(event) => setEditingDepartmentName(event.target.value)} /><button className="table-action" disabled={saving}>Save name</button><button type="button" className="table-action" onClick={() => setEditingDepartmentId(null)}>Cancel</button></form>
          : <b>{department.name}</b>}
        <select aria-label={`Manager for ${department.name}`} value={departmentManagers[department.id] ?? department.manager_id ?? ""} onChange={(e) => setDepartmentManagers({ ...departmentManagers, [department.id]: e.target.value })}><option value="">Unassigned manager</option>{managerOptions.map((person) => <option key={person.id} value={person.id}>{person.full_name}</option>)}</select>
        <button type="button" className="table-action" aria-label={`Filter by ${department.name}`} onClick={() => selectDepartmentFilter(department.id)}><Search size={14} /></button>
        <button className="table-action" onClick={() => assignManager(department.id)}>Save manager</button>
        {editingDepartmentId !== department.id && <button className="table-action" onClick={() => { setEditingDepartmentId(department.id); setEditingDepartmentName(department.name); }} aria-label={`Rename ${department.name}`}><Edit3 size={14} /></button>}
        <button className="table-action" onClick={() => deleteDepartment(department)} aria-label={`Delete ${department.name}`}><X size={14} /></button>
      </div>) : <div className="department-course-empty" role="status">No matching departments found</div>}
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
  const [studentDetails, setStudentDetails] = useState({
    phone_number: user.phone_number || "",
    course: user.course || "",
    class_division: user.class_division || "",
    academic_year: user.academic_year || "",
  });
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
      const payload = { full_name: fullName };
      if (user.role === "student") Object.assign(payload, studentDetails);
      const { data } = await api.put("/auth/profile", payload);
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
      <section className="panel"><div className="panel-heading"><div><h2>Personal information</h2><p>{user.role === "student" ? "Update your contact and academic profile." : "Update your account name."}</p></div><UserRound size={18} className="panel-icon" /></div>
        <form className="stack-form" onSubmit={updateName}><label>Full name<input required maxLength="160" value={fullName} onChange={(event) => setFullName(event.target.value)} /></label><label>{user.role === "student" ? "Student email" : "Work email"}<input value={user.email} disabled /></label><label>Role<input value={user.role} disabled /></label>{user.employee_number && <label>Employee ID<input value={user.employee_number} disabled /></label>}{user.student_number && <label>Student ID<input value={user.student_number} disabled /></label>}
          {user.role === "student" && <>
            <label>Phone number<input required maxLength="32" autoComplete="tel" value={studentDetails.phone_number} onChange={(event) => setStudentDetails({ ...studentDetails, phone_number: event.target.value })} /></label>
            <label>Course<input required maxLength="120" value={studentDetails.course} onChange={(event) => setStudentDetails({ ...studentDetails, course: event.target.value })} /></label>
            <label>Class / Division<input required maxLength="80" value={studentDetails.class_division} onChange={(event) => setStudentDetails({ ...studentDetails, class_division: event.target.value })} /></label>
            <label>Academic year<input required maxLength="32" value={studentDetails.academic_year} onChange={(event) => setStudentDetails({ ...studentDetails, academic_year: event.target.value })} /></label>
          </>}
          <button className="primary-btn" disabled={busy}>{busy ? "Saving..." : "Save profile"}</button></form>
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
        : data.role === "admin" || data.role === "manager"
          ? "/"
          : data.role === "student" ? "/student-dashboard" : "/attendance";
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
    <Route path="/login" element={auth.user ? <Navigate to={auth.user.role === "student" ? "/student-dashboard" : "/"} replace /> : <Login onLogin={login} />} />
    <Route path="/student-login" element={auth.user ? <Navigate to={auth.user.role === "student" ? "/student-dashboard" : "/"} replace /> : <Login onLogin={login} />} />
    <Route path="/student-register" element={<StudentRegistration />} />
    <Route path="/reset-password" element={<Login onLogin={login} />} />
    <Route element={<RequireAuth user={auth.user} />}>
      <Route element={<Shell user={auth.user} logout={auth.logout} />}>
        <Route element={<RequireRole user={auth.user} roles={["student"]} />}>
          <Route path="student-dashboard" element={<StudentDashboard user={auth.user} />} />
        </Route>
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
