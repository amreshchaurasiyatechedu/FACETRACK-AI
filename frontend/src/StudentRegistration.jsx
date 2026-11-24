import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Fingerprint, ShieldCheck, X } from "lucide-react";
import api from "./api";
import HighlightedMatch from "./HighlightedMatch";

const emptyDetails = {
  full_name: "",
  phone_number: "",
  course: "",
  class_division: "",
  academic_year: "",
  password: "",
  password_confirmation: "",
};

function errorMessage(error) {
  const detail = error.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (typeof detail?.message === "string") return detail.message;
  return "The request could not be completed. Check your connection and try again.";
}

export default function StudentRegistration() {
  const [invitationToken, setInvitationToken] = useState("");
  const [invitation, setInvitation] = useState(null);
  const [details, setDetails] = useState(emptyDetails);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [courseSuggestions, setCourseSuggestions] = useState([]);
  const [courseSearchLoading, setCourseSearchLoading] = useState(false);
  const [courseSearchError, setCourseSearchError] = useState("");

  useEffect(() => {
    const search = details.course.trim();
    if (!invitation || !search) {
      setCourseSuggestions([]);
      setCourseSearchLoading(false);
      setCourseSearchError("");
      return undefined;
    }
    let active = true;
    setCourseSearchLoading(true);
    setCourseSearchError("");
    const timer = window.setTimeout(() => {
      api.post("/auth/student-registration/course-options", { invitation_token: invitationToken }, {
        params: { search },
      })
        .then(({ data }) => {
          if (active) setCourseSuggestions(data);
        })
        .catch((requestError) => {
          if (active) {
            setCourseSuggestions([]);
            setCourseSearchError(errorMessage(requestError));
          }
        })
        .finally(() => {
          if (active) setCourseSearchLoading(false);
        });
    }, 250);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [details.course, invitation, invitationToken]);

  async function verifyInvitation(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setInvitation(null);
    setSubmitted(false);
    try {
      const { data } = await api.post("/auth/invitations/validate", {
        invitation_token: invitationToken,
      });
      if (data.role !== "student" || !data.student_number) {
        setError("This invitation is not for a student account.");
        return;
      }
      setInvitation(data);
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setBusy(false);
    }
  }

  async function submitRegistration(event) {
    event.preventDefault();
    setError("");
    if (details.password !== details.password_confirmation) {
      setError("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await api.post("/auth/student-registration", {
        invitation_token: invitationToken,
        email: invitation.email,
        student_number: invitation.student_number,
        full_name: details.full_name,
        phone_number: details.phone_number,
        course: details.course,
        class_division: details.class_division,
        academic_year: details.academic_year,
        password: details.password,
      });
      setSubmitted(true);
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setBusy(false);
    }
  }

  const courseQuery = details.course.trim();
  const normalizedCourseQuery = courseQuery.toLocaleLowerCase();
  const matchingCourseSuggestions = courseSuggestions.filter((course) =>
    course.toLocaleLowerCase().includes(normalizedCourseQuery)
  );

  return <main className="login-page">
    <div className="login-art">
      <div className="brand"><div className="brand-mark"><Fingerprint size={22} /></div><span>FaceTrack<span className="brand-light"> AI</span></span></div>
      <div className="login-pitch">
        <div className="eyebrow"><span className="live-dot" /> STUDENT ONBOARDING</div>
        <h1>One secure<br /><span>first step.</span></h1>
        <p>Use the invitation provided by your organization. An administrator reviews each application before account access is enabled.</p>
        <div className="trust-row"><ShieldCheck size={16} /> Invitation-bound registration <span>·</span> Admin approval</div>
      </div>
      <div className="login-art-footer">© 2026 FaceTrack AI <span>BUILT FOR TEAMS THAT MOVE</span></div>
      <div className="orb orb-one" /><div className="orb orb-two" />
    </div>
    <div className="login-form-wrap">
      <form className="login-form student-registration-form" onSubmit={invitation ? submitRegistration : verifyInvitation}>
        <div className="mobile-brand brand"><div className="brand-mark"><Fingerprint size={22} /></div><span>FaceTrack<span className="brand-light"> AI</span></span></div>
        <div className="form-kicker">STUDENT APPLICATION</div>
        <h2>{submitted ? "Application received" : "Create your student account"}</h2>
        <p className="form-subtitle">
          {submitted
            ? "Your application is pending administrator approval."
            : "Verify your invitation, then submit your student details for approval."}
        </p>
        {submitted ? <div className="registration-pending" role="status">
          <ShieldCheck size={20} />
          <span>Your account remains inactive until an administrator approves it. You can sign in after approval.</span>
        </div> : <>
          <label htmlFor="student-invitation">Invitation token</label>
          <input
            id="student-invitation"
            autoComplete="off"
            minLength="20"
            maxLength="200"
            required
            value={invitationToken}
            onChange={(event) => {
              setInvitationToken(event.target.value);
              setInvitation(null);
              setDetails(emptyDetails);
              setCourseSuggestions([]);
              setCourseSearchError("");
              setError("");
            }}
          />
          {!invitation && <button className="secondary-btn" disabled={busy}>
            {busy ? "Verifying invitation..." : "Verify invitation"}
          </button>}
          {invitation && <div className="student-registration-fields">
            <label htmlFor="student-email">Invited email<input id="student-email" type="email" value={invitation.email} readOnly /></label>
            <label htmlFor="student-number">Student ID<input id="student-number" value={invitation.student_number} readOnly /></label>
            <label htmlFor="student-organization">Organization<input id="student-organization" value={invitation.organization_name} readOnly /></label>
            <label htmlFor="student-department">Department<input id="student-department" value={invitation.department_name || "Not assigned"} readOnly /></label>
            <label htmlFor="student-name">Full name<input id="student-name" maxLength="160" required value={details.full_name} onChange={(event) => setDetails({ ...details, full_name: event.target.value })} /></label>
            <label htmlFor="student-phone">Phone number<input id="student-phone" autoComplete="tel" maxLength="32" required value={details.phone_number} onChange={(event) => setDetails({ ...details, phone_number: event.target.value })} /></label>
            <div className="course-search-input">
              <label htmlFor="student-course">Course</label>
              <div>
                <input id="student-course" maxLength="120" required autoComplete="off" role="combobox" aria-autocomplete="list" aria-expanded={Boolean(courseQuery)} aria-controls="student-course-options" value={details.course} onChange={(event) => setDetails({ ...details, course: event.target.value })} />
                {courseQuery && <button type="button" aria-label="Clear course search" onClick={() => setDetails({ ...details, course: "" })}><X size={15} /></button>}
              </div>
            </div>
            {courseQuery && <div id="student-course-options" className="course-search-results" role="listbox" aria-label="Matching courses" aria-live="polite">
              {courseSearchLoading ? <span className="form-hint">Searching courses…</span> : courseSearchError
                ? <span className="course-search-error" role="alert">{courseSearchError}</span>
                : matchingCourseSuggestions.length
                  ? <>
                    <span className="course-match-count" role="status">{matchingCourseSuggestions.length} matching course{matchingCourseSuggestions.length === 1 ? "" : "s"}</span>
                    {matchingCourseSuggestions.map((course) => <button type="button" role="option" aria-label={course} aria-selected={details.course === course} key={course} onClick={() => setDetails({ ...details, course })}><HighlightedMatch text={course} query={courseQuery} /></button>)}
                  </>
                  : <span className="form-hint">No matching courses found. You can enter a new course name.</span>}
            </div>}
            <label htmlFor="student-class">Class / Division<input id="student-class" maxLength="80" required value={details.class_division} onChange={(event) => setDetails({ ...details, class_division: event.target.value })} /></label>
            <label htmlFor="student-year">Academic year<input id="student-year" maxLength="32" required value={details.academic_year} onChange={(event) => setDetails({ ...details, academic_year: event.target.value })} /></label>
            <label htmlFor="student-password">Password<input id="student-password" type="password" autoComplete="new-password" minLength="12" maxLength="128" required value={details.password} onChange={(event) => setDetails({ ...details, password: event.target.value })} /></label>
            <label htmlFor="student-password-confirmation">Confirm password<input id="student-password-confirmation" type="password" autoComplete="new-password" minLength="12" maxLength="128" required value={details.password_confirmation} onChange={(event) => setDetails({ ...details, password_confirmation: event.target.value })} /></label>
            <button className="primary-btn login-btn student-registration-submit" disabled={busy}>
              {busy ? "Submitting application..." : <>Submit application <ArrowRight size={17} /></>}
            </button>
          </div>}
        </>}
        {error && <div className="error-box" role="alert">{error}</div>}
        <Link className="inline-link account-link" to="/student-login">Already approved? Student sign in</Link>
        <div className="secure-note"><ShieldCheck size={15} /> Your connection is secure and encrypted</div>
      </form>
      <div className="login-terms">Need an invitation? Ask your organization administrator.</div>
    </div>
  </main>;
}
