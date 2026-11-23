import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import api from "../api";
import { Attendance } from "../App";

vi.mock("../api", () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
    delete: vi.fn(),
  },
}));

describe("attendance verification", () => {
  let geolocation;

  beforeEach(() => {
    const today = new Date().toISOString().slice(0, 10);
    const attendanceRecord = {
      id: 21,
      user_id: 7,
      work_date: today,
      checked_in_at: new Date().toISOString(),
      checked_out_at: null,
      day_status: "incomplete",
      late_minutes: 0,
      worked_minutes: 0,
      early_departure_minutes: 0,
    };
    const monthly = {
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
    };
    let recordsRequestCount = 0;
    api.get.mockImplementation((path) => {
      if (path === "/admin/sites") {
        return Promise.resolve({ data: [{ id: 4, name: "Main office", radius_meters: 100, is_active: true }] });
      }
      if (path === "/auth/me") return Promise.resolve({ data: { face_enrolled: false } });
      if (path === "/admin/policy") {
        return Promise.resolve({ data: { require_face: false, require_location: true } });
      }
      if (path === "/attendance/records") {
        recordsRequestCount += 1;
        return Promise.resolve({ data: recordsRequestCount > 1 ? [attendanceRecord] : [] });
      }
      if (path === "/attendance/monthly") return Promise.resolve({ data: monthly });
      if (path === "/attendance/corrections") return Promise.resolve({ data: [] });
      if (path === "/attendance/my-dashboard") {
        return Promise.resolve({
          data: {
            today,
            timezone: "UTC",
            range_start: today,
            range_end: today,
            attendance_days: 0,
            expected_workdays: 0,
            absent_days: 0,
            full_days: 0,
            half_days: 0,
            incomplete_days: 0,
            late_days: 0,
            worked_hours: 0,
            attendance_percentage: 0,
            trend: [],
            records: [],
          },
        });
      }
      throw new Error(`Unexpected API request: ${path}`);
    });
    api.post.mockResolvedValue({ data: attendanceRecord });
    api.delete.mockResolvedValue({ data: null });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
    Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: undefined });
  });

  function renderAttendance() {
    geolocation = { getCurrentPosition: vi.fn() };
    Object.defineProperty(navigator, "geolocation", {
      configurable: true,
      value: geolocation,
    });
    render(<Attendance user={{ role: "employee" }} />);
  }

  it("requests GPS only after attendance is explicitly submitted", async () => {
    geolocation = {
      getCurrentPosition: vi.fn((onSuccess) => onSuccess({
        coords: { latitude: 47.6, longitude: -122.3, accuracy: 18 },
      })),
    };
    Object.defineProperty(navigator, "geolocation", { configurable: true, value: geolocation });
    render(<Attendance user={{ role: "employee" }} />);

    const submit = await screen.findByRole("button", { name: /verify & check in/i });
    await waitFor(() => expect(submit.disabled).toBe(false));
    expect(geolocation.getCurrentPosition).not.toHaveBeenCalled();
    fireEvent.click(submit);

    await screen.findByText("Check-in verified and recorded.");
    expect(geolocation.getCurrentPosition).toHaveBeenCalledTimes(1);
    const formData = api.post.mock.calls[0][1];
    expect(api.post.mock.calls[0][0]).toBe("/attendance/check-in");
    expect(formData.get("latitude")).toBe("47.6");
    expect(formData.get("longitude")).toBe("-122.3");
    expect(formData.get("accuracy_meters")).toBe("18");
  });

  it("checks out through the API and refreshes attendance history and calendar", async () => {
    const today = new Date().toISOString().slice(0, 10);
    let record = {
      id: 21,
      user_id: 7,
      work_date: today,
      checked_in_at: new Date(Date.now() - 60 * 60 * 1000).toISOString(),
      checked_out_at: null,
      day_status: "incomplete",
      late_minutes: 0,
      worked_minutes: null,
      early_departure_minutes: 0,
    };
    const monthly = {
      today,
      month: today.slice(0, 7),
      timezone: "UTC",
      records: [record],
      holidays: [],
      attendance_percentage: 0,
      absent_days: 0,
      late_days: 0,
      full_days: 0,
      half_days: 0,
      working_days_so_far: 0,
    };
    const getDefault = api.get.getMockImplementation();
    api.get.mockImplementation((path, config) => {
      if (path === "/attendance/records") return Promise.resolve({ data: [record] });
      if (path === "/attendance/monthly") return Promise.resolve({ data: monthly });
      return getDefault(path, config);
    });
    api.post.mockImplementation((path) => {
      if (path !== "/attendance/check-out") throw new Error(`Unexpected API request: ${path}`);
      record = {
        ...record,
        checked_out_at: new Date().toISOString(),
        day_status: "half_day",
        worked_minutes: 60,
      };
      monthly.records = [record];
      return Promise.resolve({ data: record });
    });
    geolocation = {
      getCurrentPosition: vi.fn((onSuccess) => onSuccess({
        coords: { latitude: 47.6, longitude: -122.3, accuracy: 18 },
      })),
    };
    Object.defineProperty(navigator, "geolocation", { configurable: true, value: geolocation });
    const { container } = render(<Attendance user={{ role: "employee" }} />);

    const submit = await screen.findByRole("button", { name: /verify & check out/i });
    expect(geolocation.getCurrentPosition).not.toHaveBeenCalled();
    fireEvent.click(submit);

    await screen.findByText("Check-out verified and recorded.");
    expect(api.post).toHaveBeenCalledWith("/attendance/check-out", expect.any(FormData));
    expect(geolocation.getCurrentPosition).toHaveBeenCalledTimes(1);
    expect(await screen.findByRole("heading", { name: "Attendance complete" })).toBeTruthy();
    expect(container.querySelector(".calendar-day.calendar-half_day")).toBeTruthy();
    expect(screen.getByText(/1\.0 hours · half day/i)).toBeTruthy();
  });

  it("does not submit attendance when location permission is denied", async () => {
    renderAttendance();
    geolocation.getCurrentPosition.mockImplementation((_onSuccess, onError) => onError({ code: 1 }));

    const submit = await screen.findByRole("button", { name: /verify & check in/i });
    await waitFor(() => expect(submit.disabled).toBe(false));
    fireEvent.click(submit);

    await screen.findByText(/Location access was denied/i);
    expect(api.post).not.toHaveBeenCalled();
    await waitFor(() => expect(geolocation.getCurrentPosition).toHaveBeenCalledTimes(1));
  });

  it("explains when GPS acquisition times out", async () => {
    renderAttendance();
    geolocation.getCurrentPosition.mockImplementation((_onSuccess, onError) => onError({ code: 3 }));

    fireEvent.click(await screen.findByRole("button", { name: /verify & check in/i }));

    await screen.findByText(/location request timed out/i);
    expect(api.post).not.toHaveBeenCalled();
  });

  it("explains camera permission denial and requires consent before enrollment", async () => {
    const today = new Date().toISOString().slice(0, 10);
    api.get.mockImplementation((path) => {
      if (path === "/admin/sites") return Promise.resolve({ data: [] });
      if (path === "/auth/me") return Promise.resolve({ data: { face_enrolled: false } });
      if (path === "/admin/policy") {
        return Promise.resolve({ data: { require_face: true, require_location: false } });
      }
      if (path === "/attendance/records" || path === "/attendance/corrections") {
        return Promise.resolve({ data: [] });
      }
      if (path === "/attendance/monthly") {
        return Promise.resolve({
          data: {
            today,
            month: today.slice(0, 7),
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
      throw new Error(`Unexpected API request: ${path}`);
    });
    const getUserMedia = vi.fn().mockRejectedValue({ name: "NotAllowedError" });
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia },
    });
    render(<Attendance user={{ role: "employee" }} />);

    const consent = await screen.findByRole("checkbox");
    const enroll = await screen.findByRole("button", { name: /enroll face profile/i });
    expect(enroll.disabled).toBe(true);
    expect(screen.getByText(/cannot prevent every spoofing attempt/i)).toBeTruthy();

    fireEvent.click(await screen.findByRole("button", { name: /enable camera/i }));
    await screen.findByText(/camera access was denied/i);
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    expect(consent.checked).toBe(false);
    expect(enroll.disabled).toBe(true);
  });

  it("loads real personal dashboard data and applies a server-side date range", async () => {
    const today = new Date().toISOString().slice(0, 10);
    const getDefault = api.get.getMockImplementation();
    api.get.mockImplementation((path, config) => {
      if (path === "/attendance/my-dashboard") {
        return Promise.resolve({
          data: {
            today,
            timezone: "UTC",
            range_start: "2026-01-01",
            range_end: today,
            attendance_days: 4,
            expected_workdays: 5,
            absent_days: 1,
            full_days: 3,
            half_days: 1,
            incomplete_days: 0,
            late_days: 2,
            worked_hours: 31.5,
            attendance_percentage: 70,
            trend: [],
            records: [],
          },
        });
      }
      return getDefault(path, config);
    });

    render(<Attendance user={{ role: "student" }} />);
    expect(await screen.findByText("70%")).toBeTruthy();
    expect(screen.getByText("31.5")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-02-01" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-02-28" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply date range" }));

    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith("/attendance/my-dashboard", {
        params: { start_date: "2026-02-01", end_date: "2026-02-28" },
      });
    });
  });
});
