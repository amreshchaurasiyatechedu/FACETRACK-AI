# FaceTrack AI

**A face- and location-verified attendance management system for organizations.**

FaceTrack AI combines a role-based web application, a FastAPI backend, computer-vision checks, and server-side geofence validation to record and review employee and student attendance.

![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/Frontend-React%2018-149ECA?logo=react&logoColor=white)
![MySQL](https://img.shields.io/badge/Database-MySQL%208-4479A1?logo=mysql&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Run-Docker%20Compose-2496ED?logo=docker&logoColor=white)

> These are technology badges, not CI or release-status badges. No public repository URL, CI workflow, or license is declared in this checkout.

## Table of contents

- [Overview](#overview)
- [Features and implementation status](#features-and-implementation-status)
- [Screenshots](#screenshots)
- [Technology stack](#technology-stack)
- [Architecture](#architecture)
- [Attendance workflow](#attendance-workflow)
- [Project structure](#project-structure)
- [Database](#database)
- [Getting started on Windows](#getting-started-on-windows)
- [Configuration](#configuration)
- [API reference](#api-reference)
- [Security and privacy](#security-and-privacy)
- [Testing](#testing)
- [Deployment notes](#deployment-notes)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)
- [Author and project metadata](#author-and-project-metadata)

## Overview

Manual attendance registers and standalone time clocks make it difficult to confirm who checked in and whether they were at an approved site. FaceTrack AI provides an organization-managed workflow in which attendance can be checked against an enrolled face and a configured site geofence.

The application includes administrator and manager tools for people, departments, sites, policies, attendance corrections, analytics, and exports. Employees and students get a personal attendance view. Face and location checks are performed by the backend; the browser is not trusted to assert that a person matched or was inside a geofence.

The codebase is suitable for experimenting with an **AI attendance management system**, a **face recognition attendance system**, or a **GPS attendance system**. Biometric and location signals have important limitations; see [Security and privacy](#security-and-privacy) before considering real-world use.

## Features and implementation status

### Implemented

- **Authentication and roles:** Invitation-based registration, sign-in, access and refresh tokens, logout, password changes and resets, active-session management, and API-enforced role and department scopes.
- **Face enrollment and verification:** Consent-based enrollment; encrypted face embeddings; image quality and single-face checks; DeepFace/RetinaFace anti-spoof signals; randomized blink and head-turn challenges evaluated with MediaPipe landmarks.
- **GPS and geofencing:** Location is requested during an attendance action, and the API checks submitted coordinates, reported accuracy, and distance to an active site. Sites can be organization-wide or assigned to departments.
- **Attendance:** Check-in and check-out, daily and monthly records, attendance summaries and trends, policy-based lateness and early departure, holidays, correction requests, and audited manual exception review.
- **Role dashboards:** Live management dashboard data with date filters, department analytics, attendance records, correction approvals, and Excel/CSV/PDF exports; employee and student dashboards with personal statistics, trends, attendance records, and self-scoped exports.
- **Administration:** People directory, invitation and CSV import workflows, departments and managers, sites and geofences, organization attendance policy, holidays, audit logs, login history, recognition attempts, and location-verification review.
- **Reports:** Daily, weekly, monthly, employee, student, department, late-arrival, absence, working-hours, and administrator-only location-verification reports. Available formats are CSV, Excel, and PDF.
- **Privacy and retention:** Consent recorded for face enrollment, encrypted embeddings, no persisted raw camera frames, and scheduled cleanup/scrubbing of attendance, location, and security records.
- **Responsive web interface:** React dashboards, attendance calendar, charts, directory, settings, and Leaflet-based site map.

### Partially implemented

- Database models exist for **notifications** and **devices**, but the current API and interface do not provide complete user-facing notification or device-management workflows.
- The repository includes one login screenshot; screenshots for the dashboards and attendance flows have not been added.
- The available automated tests are backend and frontend component/API tests. The repository does not include a full deployed-browser end-to-end suite.

### Planned or optional improvements

These are suggestions, not claims about existing functionality or committed milestones:

- Add end-to-end browser coverage for complete manager and attendance journeys.
- Add complete notification and trusted-device workflows if required by the product.
- Add additional current screenshots and a short demonstration recording.
- Evaluate stronger, independently validated liveness approaches and production operational controls.
- Consider native mobile clients or additional notification integrations.

## Screenshots

The repository currently contains this application screenshot:

![FaceTrack AI sign-in page](docs/screenshots/login.png)

Dashboard, face enrollment, attendance check-in, GPS verification, attendance history, and reports screenshots are not currently available in the repository.

## Technology stack

| Area | Technologies present in the project |
| --- | --- |
| Frontend | React 18, Vite, JavaScript, React Router, Axios, Tailwind CSS configuration, Recharts, Lucide React, Leaflet, React Leaflet |
| Backend | Python 3.11–3.12, FastAPI, SQLAlchemy 2, Pydantic Settings, Alembic, Uvicorn |
| Computer vision | OpenCV, DeepFace, RetinaFace, MediaPipe, NumPy |
| Database and background work | MySQL 8 in Docker Compose, Redis 7, Celery |
| Reports | pandas, openpyxl, ReportLab |
| Tests | pytest, HTTPX, Vitest, Testing Library, jsdom |
| Local container setup | Docker Compose, Nginx |

The configured face model defaults to DeepFace `Facenet512`. The backend uses RetinaFace for face detection and MediaPipe landmarks for the blink/head-turn challenge. Model and detector behavior should be evaluated on representative, consented data before deployment.
On first use, DeepFace may download face and anti-spoof model weights to its local user cache; allow outbound access to the model host during setup. Subsequent requests use the cached weights.

## Architecture

```mermaid
flowchart LR
    Browser["Browser<br/>React + Vite"]
    Proxy["Nginx<br/>static app + API proxy"]
    API["FastAPI<br/>authentication, roles, validation"]
    CV["Face services<br/>OpenCV, DeepFace, RetinaFace, MediaPipe"]
    Geo["Geolocation service<br/>accuracy + Haversine geofence"]
    DB[("MySQL<br/>organizations, users, attendance")]
    Redis[("Redis")]
    Worker["Celery worker<br/>retention task"]
    Beat["Celery Beat<br/>daily schedule"]

    Browser -->|"HTTPS in production; API requests"| Proxy
    Proxy --> API
    API --> CV
    API --> Geo
    API <--> DB
    API --> Redis
    Worker <--> Redis
    Worker --> DB
    Beat --> Redis
```

In the Compose setup, Nginx serves the frontend and forwards API traffic to FastAPI. The API authenticates requests and enforces roles and data scopes before using face, attendance, report, or location services. MySQL stores application records. Redis is the Celery broker/backend; the worker and scheduler run the retention task.

## Attendance workflow

```mermaid
flowchart TD
    A["User signs in"] --> B{"Face policy enabled?"}
    B -->|"Enrollment needed"| C["User gives enrollment consent"]
    C --> D["Browser captures challenge frames"]
    D --> E["API checks liveness and face quality"]
    E -->|"Pass"| F["API encrypts and stores face embedding"]
    E -->|"Fail or inconclusive"| X["No enrollment; user can retry"]
    B -->|"Already enrolled or not required"| G["User starts check-in or check-out"]
    F --> G
    G --> H["Browser captures challenge frames"]
    H --> I["API verifies liveness and face; returns short-lived proof"]
    I -->|"Pass"| J["Browser requests GPS"]
    J --> K["API validates GPS accuracy and site geofence"]
    K -->|"All required checks pass"| L["API consumes proof and writes attendance"]
    I -->|"Fail or inconclusive"| X
    K -->|"Any required check fails"| X
    L --> M["Dashboards, attendance history, and reports read saved data"]
```

The browser captures twelve frames for each of two randomized liveness prompts (24 total), giving the blink prompt a wider sampling window while keeping the request within the API's 32-frame cap. The API validates decoded frames with temporal MediaPipe Face Mesh tracking, tolerates isolated face-landmark misses only when each prompt still has sufficient face coverage, and evaluates a blink relative to that capture's open-eye baseline. It then chooses a clear, open-eye frame from the blink segment for RetinaFace anti-spoof screening and face matching; it does not use a possibly turned final frame as the identity image. It submits those frames to `/attendance/verify-face` before requesting GPS. When face and liveness verification pass, the API returns a short-lived, user- and operation-bound proof. The browser then requests GPS and submits the proof with the attendance request; the API validates the location and consumes the proof in the same transaction that writes attendance. Failed or inconclusive face/liveness checks do not request GPS or record attendance, and the proof cannot be reused. Camera and location access are initiated for the relevant action; location is not collected continuously in the background.

Face image and liveness failures return an HTTP `detail` object with a stable `code` and a user-facing `message`. Codes distinguish invalid or poor-quality images, missing or multiple faces, faces outside the frame or too far away, model availability, face mismatch, and failed versus inconclusive liveness. Development responses include aggregate frame, face, eye-landmark, and blink diagnostics; production responses do not expose those diagnostics, and no response or log contains raw frames or biometric templates. The capture counter distinguishes attempted and successfully encoded JPEG frames from frames the backend actually received, decoded, and analyzed. An anti-spoof model flag is returned as `SPOOF_SUSPECTED` and recorded as inconclusive, not as proof that a spoof occurred; it still rejects the operation and requires a retry. A failed or inconclusive result never records attendance or completes enrollment. Webcam blink thresholds remain heuristic and must be validated on the deployment's actual cameras and lighting; automated tests do not substitute for that calibration.

For a legitimate camera or accessibility failure, employees and students can submit a separate manual attendance exception with a date, site, claimed check-in time, and reason. Submission never creates attendance. An administrator or department-authorized manager must approve it; only then is a record created with `record_source=manual_exception`, `face_verified=false`, `location_verified=false`, and no claimed GPS coordinates. This is an audited manual exception, not face/GPS verification or an automatic fallback. Approval is blocked if a record already exists for that user and date.

Student self-registration is invitation-bound. Administrators can generate organization-scoped invitations from People, choose a role and an expiry from 1 to 90 days, list/filter invitations, and revoke unused tokens. The token is shown only once and only its hash is stored. `/student-register` validates the invitation and accepts student invitations only; single-use tokens are consumed transactionally after the student account and pending approval request are created. Course suggestions search complete student course values and department names within the invitation's organization using case-insensitive substring matching; choosing a suggestion is optional, and the department remains fixed by the invitation. Submissions create an inactive account and a pending approval request; they do not issue authentication tokens. Administrators review the request from People or the student-registration API. Pending and rejected requests cannot be activated through the general account-activation route. Once approved, the student can sign in at `/student-login`, complete their profile, view the student dashboard, and use attendance subject to the organization's existing face and location policy.

The People directory supports department and course filters. Student removal is a soft deactivation: only administrators can perform it; active sessions and the stored face profile are revoked/removed, while attendance and audit history are retained. Permanent user deletion is not exposed by this workflow.

## Project structure

```text
.
├── backend/
│   ├── app/
│   │   ├── core/                 # Settings and security helpers
│   │   ├── routers/              # Authentication, administration, attendance APIs
│   │   ├── services/             # Face, location, attendance, reports, email, retention
│   │   ├── main.py               # FastAPI app and API prefixes
│   │   ├── models.py             # SQLAlchemy entities
│   │   ├── schemas.py            # API schemas
│   │   ├── dependencies.py       # Authentication and role dependencies
│   │   └── celery_app.py         # Worker and scheduled task
│   ├── migrations/versions/      # Alembic database migrations
│   ├── scripts/seed.py           # Initial organization and administrator
│   ├── tests/                    # Backend tests
│   ├── .env.example
│   ├── Dockerfile
│   ├── alembic.ini
│   └── pyproject.toml
├── frontend/
│   ├── src/
│   │   ├── __tests__/            # Frontend tests
│   │   ├── App.jsx               # Pages, routes, and shared layout
│   │   ├── api.js                # Axios client and token refresh
│   │   ├── LocationMap.jsx
│   │   ├── AttendanceAnalyticsCharts.jsx
│   │   ├── AttendanceTrendChart.jsx
│   │   └── styles.css
│   ├── Dockerfile
│   ├── nginx.conf
│   ├── package.json
│   └── vite.config.js
├── docs/
│   └── screenshots/login.png
├── .env.example                  # Docker Compose MySQL credentials
├── docker-compose.yml
└── README.md
```

## Database

The SQLAlchemy models and Alembic migrations define the schema. Docker Compose configures MySQL 8; tests use an isolated test database. The principal entities and relationships are:

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ USERS : contains
    ROLES ||--o{ USERS : assigns
    ORGANIZATIONS ||--o{ DEPARTMENTS : contains
    DEPARTMENTS o|--o{ USERS : groups
    USERS o|--o{ DEPARTMENTS : manages
    ORGANIZATIONS ||--o{ SITES : owns
    SITES ||--o| GEOFENCES : configures
    SITES ||--o{ SITE_DEPARTMENT_ASSIGNMENTS : maps
    DEPARTMENTS ||--o{ SITE_DEPARTMENT_ASSIGNMENTS : maps
    USERS ||--o| FACE_PROFILES : enrolls
    ORGANIZATIONS ||--o| ATTENDANCE_POLICIES : configures
    ORGANIZATIONS ||--o{ ATTENDANCE_HOLIDAYS : defines
    USERS ||--o{ ATTENDANCE_RECORDS : records
    SITES ||--o{ ATTENDANCE_RECORDS : hosts
    ATTENDANCE_RECORDS ||--o{ LOCATION_VERIFICATIONS : verifies
    USERS ||--o{ LOCATION_VERIFICATIONS : submits
    ATTENDANCE_RECORDS ||--o{ ATTENDANCE_CORRECTION_REQUESTS : corrected_by
    USERS ||--o{ AUTH_SESSIONS : authenticates
    ORGANIZATIONS ||--o{ REGISTRATION_INVITES : issues
    DEPARTMENTS o|--o{ REGISTRATION_INVITES : scopes
    ROLES ||--o{ REGISTRATION_INVITES : grants
    USERS ||--o{ NOTIFICATIONS : receives
    USERS ||--o{ DEVICES : registers
```

Primary tables include `organizations`, `roles`, `users`, `departments`, `student_profiles`, `student_registration_requests`, `sites`, `site_department_assignments`, `geofences`, `attendance_policies`, `attendance_holidays`, `face_profiles`, `attendance_records`, `location_verifications`, and `attendance_correction_requests`. Authentication, audit, and verification records are stored in `auth_sessions`, `login_events`, `password_reset_tokens`, `registration_invites`, `liveness_challenges`, `recognition_attempts`, and `audit_logs`; `notifications` and `devices` currently have schema support only.

An attendance record is unique per user and work date. Employee and student numbers are unique within an organization; user email is globally unique in the current schema. Apply schema changes with `alembic upgrade head`; do not edit the database schema manually.

## Getting started on Windows

### Prerequisites

- Windows 10/11 with PowerShell.
- Docker Desktop with Docker Compose (recommended for the complete stack).
- For running services directly: Python 3.11 or 3.12, Node.js 22, MySQL 8, and Redis 7.
- Git is needed if cloning from a repository; this checkout does not declare a public clone URL.

### Option 1: Run the complete stack with Docker Compose

From the project root:

```powershell
Copy-Item .env.example .env
Copy-Item backend\.env.example backend\.env
```

Edit both files before starting:

- In the root `.env`, set distinct strong values for `MYSQL_PASSWORD` and `MYSQL_ROOT_PASSWORD`. Use URL-safe characters in `MYSQL_PASSWORD`; Compose inserts it into the SQLAlchemy URL without URL-encoding it.
- In `backend\.env`, set a unique `BOOTSTRAP_ADMIN_PASSWORD` of at least 12 characters. Set `SECRET_KEY` and `FACE_ENCRYPTION_KEY` as described in [Configuration](#configuration).
- Keep `.env` files private; they are local configuration and must not be committed.

Start the services:

```powershell
docker compose up --build
```

When the services are healthy, open:

- Web application: `http://localhost:5173`
- Swagger UI: `http://localhost:5173/docs`
- ReDoc: `http://localhost:5173/redoc`
- Health check: `http://localhost:5173/health`

The API migration and seed commands run during API startup. Sign in with `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` from `backend\.env`. The seed script creates a demo organization and site if needed; it does not create an enrolled face profile.

Stop the services with `Ctrl+C`. To run them again, use `docker compose up`. The named MySQL and Redis volumes preserve their data between restarts.

### Option 2: Run the API and frontend directly

Install and start MySQL 8 and Redis 7 separately. Create a database and least-privilege application user in MySQL, then configure `DATABASE_URL` in `backend\.env` for `127.0.0.1:3306` and `REDIS_URL` for the Redis server at `localhost:6379`. The Compose hostname `mysql` or `redis` is only resolvable inside the Compose network.

For example, after installing the MySQL command-line client, connect as a local MySQL administrator and create the application database and user (replace the placeholder password):

```sql
CREATE DATABASE facetrack CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'facetrack'@'localhost' IDENTIFIED BY 'replace-with-a-unique-password';
GRANT ALL PRIVILEGES ON facetrack.* TO 'facetrack'@'localhost';
```

Set `DATABASE_URL` to use that application account, URL-encoding reserved characters in its password. Do not use the MySQL root account for the application.

From the project root, create the Python environment and install the backend:

```powershell
Copy-Item backend\.env.example backend\.env
Set-Location backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

Edit `backend\.env` with the MySQL URL, local Redis URL, a bootstrap administrator password, and local CORS/frontend URLs. Then, from the `backend` directory:

```powershell
alembic upgrade head
python -m scripts.seed
uvicorn app.main:app --reload
```

In a second PowerShell terminal, install and start the frontend:

```powershell
Set-Location frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api`, `/health`, `/docs`, `/openapi.json`, and `/redoc` to `http://localhost:8000`.

The direct API command does not start the Celery worker or Beat scheduler. Run both against the configured Redis service if scheduled retention cleanup is required; the Compose stack starts them automatically.

## Configuration

Configuration examples are provided in the root `.env.example` and `backend/.env.example`. The examples contain placeholders, not usable credentials.

| Variable | Purpose | Required |
| --- | --- | --- |
| `MYSQL_PASSWORD`, `MYSQL_ROOT_PASSWORD` | MySQL application and root credentials used by Docker Compose | Yes for Compose |
| `APP_NAME`, `ENVIRONMENT` | API display name and environment mode | Optional; defaults are provided |
| `SECRET_KEY` | JWT signing secret; production requires at least 32 non-placeholder characters | Yes for production |
| `FACE_ENCRYPTION_KEY` | Fernet key used to encrypt face embeddings; required in production | Yes for production |
| `DATABASE_URL` | SQLAlchemy database connection | Yes when not using the Compose override |
| `REDIS_URL` | Celery broker and result-backend connection | Yes for background jobs |
| `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD` | Initial administrator account; password must be at least 12 characters and not a placeholder | Yes to seed |
| `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS` | Access- and refresh-token lifetimes | Optional |
| `FACE_MODEL`, `FACE_DISTANCE_THRESHOLD` | Face embedding model and match threshold | Optional; validate before deployment |
| `FACE_DETECTION_CONFIDENCE_THRESHOLD`, `FACE_DUPLICATE_IOU_THRESHOLD`, `FACE_MIN_WIDTH_RATIO`, `FACE_MIN_HEIGHT_RATIO` | Single-face confidence, duplicate-box suppression, and minimum frame-relative face size | Optional; calibrate with consented camera tests |
| `FACE_PROCESSING_TIMEOUT_SECONDS` | Maximum time allowed for liveness, face matching, and enrollment processing (1–300 seconds; default 60) | Optional |
| `FACE_MESH_DETECTION_CONFIDENCE`, `FACE_MESH_TRACKING_CONFIDENCE`, `FACE_LIVENESS_FRAME_COVERAGE` | Landmark tracking thresholds and minimum usable-frame coverage | Optional; validate on deployment cameras |
| `FACE_BLINK_CLOSED_EAR_RATIO`, `FACE_BLINK_OPEN_EAR_RATIO`, `FACE_BLINK_MINIMUM_OPEN_EAR`, `FACE_HEAD_TURN_MINIMUM_DELTA`, `FACE_HEAD_RETURN_MAX_DELTA` | Blink and head-movement challenge thresholds | Optional; validate with consented users and accessibility review |
| `MAX_IMAGE_BYTES`, `MAX_LIVENESS_UPLOAD_BYTES`, `MAX_GPS_ACCURACY_METERS` | Image, challenge-upload, and location-accuracy limits | Optional |
| `CORS_ORIGINS`, `FRONTEND_BASE_URL` | Allowed browser origins and password-reset links | Set for each environment |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL` | SMTP delivery for password-reset messages | Optional; needed for email delivery |
| `LOGIN_RATE_LIMIT`, `LOGIN_RATE_WINDOW_MINUTES` | Login-failure throttling settings | Optional |
| `VITE_API_URL` | Frontend API base URL; defaults to `/api/v1` | Optional |

Generate secrets locally and put the results in the appropriate `.env` file:

```powershell
py -3.12 -c "import secrets; print(secrets.token_urlsafe(48))"
py -3.12 -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
```

Keep a protected backup of `FACE_ENCRYPTION_KEY`; losing it makes existing encrypted face embeddings unreadable. Use separate random values for the signing key, encryption key, and database passwords. In production, set `ENVIRONMENT=production` and use HTTPS, trusted CORS origins, and a secure SMTP relay if password-reset email is enabled.

## API reference

The API is mounted at both `/api` (compatibility prefix) and `/api/v1` (recommended prefix). Swagger UI at `/docs` and the OpenAPI schema at `/openapi.json` are authoritative for request and response schemas.

`/api/v1` is used below; prepend `/api` instead when using the compatibility prefix. All routes under `/auth`, `/admin`, and `/attendance` require a bearer access token unless the authentication column says otherwise.

### Authentication

| Method | Endpoint | Purpose | Authentication |
| --- | --- | --- | --- |
| `POST` | `/auth/register` | Register an invited user | Valid invitation; no bearer token |
| `POST` | `/auth/invitations/validate` | Validate an unused, unexpired, non-revoked invitation and return its role and organization details | Valid invitation; public |
| `POST` | `/auth/student-registration/preview` | Verify a student invitation and return its bound organization/student ID | Valid student invitation; public |
| `POST` | `/auth/student-registration/course-options?search=...` | Search existing student course and department names for the invitation's organization | Valid student invitation; public |
| `POST` | `/auth/student-registration` | Submit a pending student application without issuing tokens | Valid single-use student invitation; public |
| `POST` | `/auth/login` | Sign in and issue tokens | Public |
| `POST` | `/auth/refresh` | Rotate access and refresh tokens | Refresh token |
| `POST` | `/auth/logout` | Revoke the current session | Bearer token |
| `GET` | `/auth/me` | Read current user | Bearer token |
| `GET` | `/auth/sessions` | List active sessions | Bearer token |
| `DELETE` | `/auth/sessions/{session_id}` | Revoke a session | Bearer token |
| `POST` | `/auth/password-reset/request` | Request a password-reset message | Public |
| `POST` | `/auth/password-reset/confirm` | Set a password with a reset token | Reset token; no bearer token |
| `PUT` | `/auth/profile` | Update the current user's profile | Bearer token |
| `PUT` | `/auth/password` | Change the current user's password | Bearer token |

### Users and administration

Manager access includes administrators; manager results are limited to assigned departments where applicable. Administrator-only routes are marked.

| Method | Endpoint | Purpose | Access |
| --- | --- | --- | --- |
| `GET` | `/admin/users` | List users | Admin or manager; scoped |
| `GET` | `/admin/users/directory` | Search, filter (including exact course), sort, and paginate the directory | Admin or manager; scoped |
| `GET` | `/admin/department-course-options?search=...` | Search organization departments and existing student course names | Bearer token; organization/department-scoped |
| `GET` | `/admin/users/export.csv` | Export the user directory | Admin or manager; scoped |
| `POST` | `/admin/users/import` | Import CSV and issue invitations | Admin only |
| `POST` | `/admin/users` | Create a user | Admin or manager; scoped |
| `POST` | `/admin/invitations` | Create an organization-scoped invitation with a configurable expiry | Admin only |
| `GET` | `/admin/invitations?status=all` | List invitations; `status` may be `all`, `active`, `used`, `expired`, or `revoked` | Admin only |
| `POST` | `/admin/invitations/{invitation_id}/revoke` | Revoke an unused invitation | Admin only |
| `POST` | `/admin/invites` | Create a manager-scoped employee invitation (compatibility endpoint) | Admin or manager; scoped |
| `GET` | `/admin/users/managers` | List managers | Admin only |
| `PUT` | `/admin/users/{user_id}` | Update a user | Admin or manager; scoped |
| `PATCH` | `/admin/users/{user_id}/activation` | Activate or deactivate a user | Admin only |
| `DELETE` | `/admin/students/{student_id}` | Soft-deactivate a student, remove their face profile, and preserve attendance/audit history | Admin only |
| `GET` | `/admin/student-registrations?status=pending` | List organization student applications by review status | Admin only |
| `POST` | `/admin/student-registrations/{registration_id}/review` | Approve or reject a student application | Admin only |
| `GET` | `/admin/users/{user_id}/attendance` | Read a user's attendance history | Admin or manager; scoped |
| `GET` | `/admin/departments` | List departments | Admin or manager; scoped |
| `POST` | `/admin/departments` | Create a department | Admin only |
| `PATCH` | `/admin/departments/{department_id}` | Update a department | Admin only |
| `DELETE` | `/admin/departments/{department_id}` | Delete a department | Admin only |
| `PUT` | `/admin/departments/{department_id}/manager` | Assign a department manager | Admin only |
| `GET` | `/admin/sites` | List sites available to the current user | Bearer token; organization/department-scoped |
| `POST` | `/admin/sites` | Create a site and geofence | Admin only |
| `PATCH` | `/admin/sites/{site_id}` | Update a site or geofence | Admin only |
| `GET` | `/admin/policy` | Read attendance policy | Bearer token |
| `PUT` | `/admin/policy` | Update attendance policy | Admin only |
| `GET` | `/admin/holidays` | List organization holidays | Bearer token |
| `POST` | `/admin/holidays` | Create a holiday | Admin only |
| `DELETE` | `/admin/holidays/{holiday_id}` | Delete a holiday | Admin only |
| `GET` | `/admin/login-history` | Read login history | Admin only |
| `GET` | `/admin/audit-logs` | Read organization audit logs | Admin only |
| `GET` | `/admin/recognition-attempts` | Read face verification attempts | Admin only |
| `GET` | `/admin/location-verifications` | Review recorded location checks | Admin only |
| `GET` | `/admin/organization` | Read organization information | Admin or manager |

### Face, attendance, and reports

Attendance records are limited to the current user or to the management role's permitted scope. Correction review and management analytics use department-aware authorization.

| Method | Endpoint | Purpose | Access |
| --- | --- | --- | --- |
| `POST` | `/attendance/liveness/challenge` | Create a short-lived liveness challenge | Bearer token |
| `POST` | `/attendance/enroll` | Enroll a face profile from challenge frames; returns enrollment confirmation and development-only aggregate diagnostics | Bearer token; current user |
| `POST` | `/attendance/verify-face` | Verify challenge frames before the client requests GPS; returns a short-lived proof | Bearer token; current user |
| `DELETE` | `/attendance/face-profile` | Remove the current user's face profile and consent | Bearer token; current user |
| `POST` | `/attendance/check-in` | Submit GPS and the one-time face proof to check in | Bearer token; current user |
| `POST` | `/attendance/check-out` | Submit GPS and the one-time face proof to check out | Bearer token; current user |
| `GET` | `/attendance/records` | Read attendance records | Bearer token; owner or authorized admin/manager, with manager scope |
| `GET` | `/attendance/monthly` | Read a monthly attendance calendar/summary | Bearer token; current user |
| `POST` | `/attendance/corrections` | Request a correction to an existing attendance record | Bearer token; current user |
| `POST` | `/attendance/manual-exceptions` | Submit a pending camera/accessibility exception; does not create attendance | Employee or student; current user |
| `GET` | `/attendance/corrections` | List permitted correction and manual exception requests | Bearer token; owner or authorized admin/manager, with manager scope |
| `POST` | `/attendance/corrections/{request_id}/review` | Approve or reject a correction or manual exception | Admin or manager; department-scoped |
| `GET` | `/attendance/summary` | Read management attendance summary | Admin or manager; scoped |
| `GET` | `/attendance/trend` | Read management attendance trends | Admin or manager; scoped |
| `GET` | `/attendance/dashboard` | Read management dashboard data | Admin or manager; scoped |
| `GET` | `/attendance/my-dashboard` | Read personal dashboard data | Bearer token; current user |
| `GET` | `/attendance/export` | Export management attendance as Excel, CSV, or PDF (`format`) | Admin or manager; scoped |
| `GET` | `/attendance/export.xlsx` | Excel compatibility export | Admin or manager; scoped |
| `GET` | `/attendance/my-export` | Export the current user's attendance as Excel, CSV, or PDF (`format`) | Bearer token; current user |
| `GET` | `/attendance/reports` | Generate a supported report as Excel, CSV, or PDF | Admin or manager; scope applies |

### Service health

| Method | Endpoint | Purpose | Authentication |
| --- | --- | --- | --- |
| `GET` | `/health` | Return API health status | Public |

The report endpoint's supported `report_type` values, query parameters, validation, and response schemas are defined by the OpenAPI document. Location-verification reports are administrator-only. UI visibility is not an authorization boundary; the backend enforces access independently.

## Security and privacy

- **Authentication:** Passwords are hashed; API requests use signed access tokens and rotating refresh tokens. Sessions can be revoked. Login failures are throttled.
- **Authorization:** Admin and manager APIs enforce roles and department scope server-side. Personal attendance endpoints return only the authenticated user's data.
- **Face information:** Enrollment requires consent. The stored face embedding is Fernet-encrypted. Captured frames are processed in memory and are not saved as raw image files by the application. Protect and back up the encryption key.
- **Liveness limitations:** Blink/head-turn checks, landmark analysis, and model anti-spoof signals are heuristic. They are not proof of identity and cannot prevent every replay, camera-injection, presentation, or deepfake attack. False accepts and false rejects remain possible.
- **Location limitations:** GPS coordinates and accuracy are browser/device-reported and may be spoofed; they are not cryptographic proof of physical presence. The app does not collect location continuously or in the background.
- **Retention:** The scheduled cleanup removes attendance and linked correction records after three years, removes location-verification rows and scrubs retained attendance location/face-distance fields after 30 days, and deletes login, audit, recognition-attempt, and liveness-challenge records after 90 days. The cleanup is scheduled daily at 02:00 UTC by Celery Beat.
- **Deployment:** Do not commit `.env` files or expose MySQL, Redis, or an unprotected API to the public internet. Use HTTPS outside localhost, set production secrets, and review retention, consent, accessibility, accommodation, and data-subject deletion requirements before using biometric data in a real organization.

These controls do not replace a security assessment, legal review, informed consent, a non-biometric accommodation path, or an organization's own incident-response and data-governance policies.

## Testing

### Backend

Backend tests are located in `backend/tests/` and use pytest. The suite includes API/authentication, attendance policies, face and liveness behavior, geolocation, migrations, and retention.

```powershell
Set-Location backend
python -m pip install -e ".[dev]"
python -m pytest
```

### Frontend

Frontend tests use Vitest, Testing Library, and jsdom. Tests are in `frontend/src/__tests__/`.

```powershell
Set-Location frontend
npm install
npm test
npm run build
```

No coverage percentage or CI test badge is published because the repository does not configure a coverage threshold or CI workflow.

## Deployment notes

Docker Compose is the checked-in way to run the complete local stack. It starts MySQL, Redis, FastAPI, a Celery worker, Celery Beat, and an Nginx-served frontend. The Compose file publishes the frontend on port `5173`; MySQL and Redis are not published to the host.

The Compose configuration is a starting point, not a complete production deployment. Before production, configure HTTPS at a trusted proxy, production secrets and CORS origins, durable and protected database backups, monitoring and alerting, resource limits, access controls, and a reviewed retention policy. No cloud deployment, Kubernetes manifests, or hosted service URL is included in this repository.

## Roadmap

### Implemented in the current codebase

- [x] Role-based administrator, manager, employee, and student experiences
- [x] Face enrollment, liveness challenge, and encrypted embeddings
- [x] Server-validated GPS/geofence attendance
- [x] Attendance history, correction requests, and management review
- [x] Management and personal dashboards, date filters, analytics, and exports
- [x] User, department, site, policy, and holiday management
- [x] Alembic migrations, backend/frontend tests, and Docker Compose stack

### Not complete in the current codebase

- [ ] User-facing notification and trusted-device management workflows (database models exist)
- [ ] Full deployed-browser end-to-end test suite
- [ ] Screenshots beyond the sign-in page
- [ ] Production-specific deployment and observability configuration

These checklists describe the repository as inspected; they are not release commitments.

## Contributing

Contributions are welcome when a repository hosting URL is available. Before opening a pull request:

1. Create a focused branch from the current default branch.
2. Keep changes scoped and avoid committing credentials, `.env` files, biometric data, or attendance exports.
3. Add or update tests for behavior changes.
4. Run the backend tests, frontend tests, and frontend production build.
5. Update this README when API, schema, privacy, configuration, or deployment behavior changes.
6. Describe the change, validation performed, and any migration or privacy impact in the pull request.

No `CONTRIBUTING.md` or commit-message convention is currently defined.

## License

No `LICENSE` file or license declaration is present in the repository. No license is claimed here; add a license before describing the project as open source or granting reuse and redistribution rights.

## Author and project metadata

No verified author profile, contact address, or public repository URL is included in this checkout. Add those links when they are available rather than publishing guessed information.

**Suggested GitHub repository description**

> FaceTrack AI is a React and FastAPI attendance management system that combines face verification, liveness checks, GPS geofencing, role-based dashboards, and attendance reports.

**Suggested GitHub topics**

`face-recognition` · `attendance-management` · `computer-vision` · `opencv-python` · `deepface` · `fastapi` · `react` · `gps-attendance` · `geofencing` · `student-attendance` · `employee-attendance` · `python-project`
