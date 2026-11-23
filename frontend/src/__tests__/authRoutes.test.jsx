import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";

import api from "../api";
import App from "../App";

vi.mock("../api", () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
  },
}));

vi.mock("../AttendanceTrendChart", () => ({ default: () => null }));

describe("protected application routes", () => {
  beforeEach(() => {
    localStorage.clear();
    api.get.mockImplementation((path) => {
      if (path === "/auth/me") {
        return Promise.resolve({
          data: { id: 7, email: "employee@example.com", full_name: "Test Employee", role: "employee" },
        });
      }
      if (path === "/admin/sites") return Promise.resolve({ data: [] });
      if (path === "/admin/policy") {
        return Promise.resolve({ data: { require_face: false, require_location: false } });
      }
      if (path === "/attendance/records") return Promise.resolve({ data: [] });
      if (path === "/attendance/monthly") {
        const today = new Date().toISOString().slice(0, 10);
        return Promise.resolve({
          data: {
            today,
            month: today.slice(0, 7),
            timezone: "UTC",
            records: [],
            holidays: [],
            attendance_percentage: 0,
            absent_days: 0,
            late_days: 0,
            full_days: 0,
            half_days: 0,
            working_days_so_far: 0,
          },
        });
      }
      if (path === "/attendance/corrections") return Promise.resolve({ data: [] });
      throw new Error(`Unexpected API request: ${path}`);
    });
    api.post.mockResolvedValue({
      data: { access_token: "issued-access-token", refresh_token: "issued-refresh-token" },
    });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("redirects unauthenticated users from protected pages to sign-in", async () => {
    render(
      <MemoryRouter initialEntries={["/profile"]}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "Sign in to your workspace" })).toBeTruthy();
  });

  it("redirects employees away from management pages to attendance", async () => {
    localStorage.setItem("facetrack_token", "test-access-token");

    render(
      <MemoryRouter initialEntries={["/people"]}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "Attendance" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "People" })).toBeNull();
  });

  it("signs in through the API and persists the returned token pair", async () => {
    render(
      <MemoryRouter initialEntries={["/login"]}>
        <App />
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByLabelText("Work email"), {
      target: { value: "employee@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "employee-password" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByRole("heading", { name: "Attendance" })).toBeTruthy();
    await waitFor(() => {
      expect(localStorage.getItem("facetrack_token")).toBe("issued-access-token");
      expect(localStorage.getItem("facetrack_refresh")).toBe("issued-refresh-token");
    });
    expect(api.post).toHaveBeenCalledWith("/auth/login", {
      email: "employee@example.com",
      password: "employee-password",
    });
  });

  it("renders organization dashboard stats and approves pending corrections", async () => {
    const today = new Date().toISOString().slice(0, 10);
    localStorage.setItem("facetrack_token", "manager-access-token");
    api.get.mockImplementation((path) => {
      if (path === "/auth/me") {
        return Promise.resolve({
          data: { id: 8, email: "manager@example.com", full_name: "Test Manager", role: "manager" },
        });
      }
      if (path === "/admin/policy") {
        return Promise.resolve({ data: { require_face: true, require_location: false } });
      }
      if (path === "/attendance/dashboard") {
        return Promise.resolve({
          data: {
            today,
            timezone: "UTC",
            range_start: today,
            range_end: today,
            total_users: 14,
            employee_count: 12,
            student_count: 2,
            present_today: 9,
            absent_today: 1,
            late_today: 2,
            attendance_percentage: 82,
            department_stats: [],
            weekly_trend: [],
            monthly_trend: [],
            recent_records: [],
            pending_correction_count: 1,
            pending_corrections: [{
              id: 31,
              attendance_id: 44,
              full_name: "Team Member",
              reason: "Missed check-out",
              created_at: new Date().toISOString(),
              requested_check_out: new Date().toISOString(),
            }],
          },
        });
      }
      throw new Error(`Unexpected API request: ${path}`);
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByText("14")).toBeTruthy();
    expect(screen.getByText("82%")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith("/attendance/corrections/31/review", { approve: true });
    });
  });
});
