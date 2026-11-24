import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import api from "../api";
import { Attendance } from "../App";
import { attachCameraStream, captureCameraFrame } from "../cameraCapture";

vi.mock("../cameraCapture", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    attachCameraStream: vi.fn(async (video, stream) => {
      Object.defineProperties(video, {
        readyState: { configurable: true, value: 2 },
        videoWidth: { configurable: true, value: 1280 },
        videoHeight: { configurable: true, value: 720 },
        paused: { configurable: true, value: false },
        ended: { configurable: true, value: false },
        srcObject: { configurable: true, writable: true, value: stream },
      });
    }),
    captureCameraFrame: vi.fn(async () => new Blob(["captured jpeg"], { type: "image/jpeg" })),
  };
});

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
    vi.spyOn(console, "info").mockImplementation(() => {});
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
    api.post.mockResolvedValue({
      data: { ...attendanceRecord, face_verified: true, location_verified: true },
    });
    api.delete.mockResolvedValue({ data: null });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
    vi.restoreAllMocks();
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

    await screen.findByText("Attendance marked successfully.");
    expect(geolocation.getCurrentPosition).toHaveBeenCalledTimes(1);
    const formData = api.post.mock.calls[0][1];
    expect(api.post.mock.calls[0][0]).toBe("/attendance/check-in");
    expect(formData.get("latitude")).toBe("47.6");
    expect(formData.get("longitude")).toBe("-122.3");
    expect(formData.get("accuracy_meters")).toBe("18");
  });

  it("submits a separate pending manual attendance exception request", async () => {
    const today = new Date().toISOString().slice(0, 10);
    const getDefault = api.get.getMockImplementation();
    let correctionRows = [];
    api.get.mockImplementation((path, config) => {
      if (path === "/attendance/corrections") {
        return Promise.resolve({ data: correctionRows });
      }
      if (path === "/attendance/monthly") {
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
      return getDefault(path, config);
    });
    api.post.mockImplementation((path, payload) => {
      if (path === "/attendance/manual-exceptions") {
        correctionRows = [{
          id: 33,
          request_type: "manual_exception",
          requested_work_date: today,
          requested_site_name: "Main office",
          status: "pending",
          reason: payload.reason,
        }];
        return Promise.resolve({ data: { id: 33, request_type: "manual_exception", status: "pending" } });
      }
      return Promise.resolve({ data: {} });
    });
    render(<Attendance user={{ role: "employee" }} />);
    const manualPanel = screen.getByRole("heading", { name: "Request manual attendance review" }).closest("section");

    fireEvent.change(await screen.findByLabelText("Attendance date (organization local)"), {
      target: { value: today },
    });
    fireEvent.change(within(manualPanel).getByLabelText("Attendance location"), { target: { value: "4" } });
    fireEvent.change(within(manualPanel).getByLabelText("Claimed check-in time (organization local)"), {
      target: { value: `${today}T09:00` },
    });
    fireEvent.change(within(manualPanel).getByPlaceholderText("Explain why camera verification was unavailable."), {
      target: { value: "Camera could not be used for check-in" },
    });
    fireEvent.click(within(manualPanel).getByRole("button", { name: "Submit manual review request" }));

    await screen.findByText(/Attendance remains unrecorded until an authorized reviewer approves it/);
    expect(api.post).toHaveBeenCalledWith("/attendance/manual-exceptions", {
      requested_work_date: today,
      requested_site_id: 4,
      requested_check_in: `${today}T09:00`,
      reason: "Camera could not be used for check-in",
    });
    expect(screen.getByText("Manual exception · " + today)).toBeTruthy();
  });

  it("confirms manual exception approvals and labels the created record unverified", async () => {
    const today = new Date().toISOString().slice(0, 10);
    const getDefault = api.get.getMockImplementation();
    api.get.mockImplementation((path, config) => {
      if (path === "/attendance/corrections") {
        return Promise.resolve({
          data: [{
            id: 33,
            request_type: "manual_exception",
            requested_work_date: today,
            requested_site_name: "Main office",
            requested_check_in: `${today}T09:00:00Z`,
            status: "pending",
            reason: "Camera could not be used for check-in",
          }],
        });
      }
      return getDefault(path, config);
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    api.post.mockResolvedValue({
      data: { id: 33, request_type: "manual_exception", attendance_id: 45, status: "approved" },
    });
    render(<Attendance user={{ role: "admin" }} />);

    await screen.findByText(`Manual exception · ${today}`);
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));

    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("without face or location verification"));
    expect(api.post).toHaveBeenCalledWith("/attendance/corrections/33/review", { approve: true });
    expect(await screen.findByText(/Attendance record #45 was created without face or location verification/)).toBeTruthy();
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
      return Promise.resolve({
        data: { ...record, face_verified: true, check_out_location_verified: true },
      });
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

    await screen.findByText("Attendance marked successfully.");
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

  it("displays the message from a structured face verification error", async () => {
    renderAttendance();
    geolocation.getCurrentPosition.mockImplementation((onSuccess) => onSuccess({
      coords: { latitude: 47.6, longitude: -122.3, accuracy: 18 },
    }));
    api.post.mockRejectedValueOnce({
      response: {
        data: {
          detail: {
            code: "FACE_MISMATCH",
            message: "Face verification did not match the enrolled profile.",
          },
        },
      },
    });

    fireEvent.click(await screen.findByRole("button", { name: /verify & check in/i }));

    expect(await screen.findByText("Face verification did not match the enrolled profile.")).toBeTruthy();
  });

  it("verifies captured frames before requesting GPS, then submits a one-time proof", async () => {
    const today = new Date().toISOString().slice(0, 10);
    const getDefault = api.get.getMockImplementation();
    api.get.mockImplementation((path, config) => {
      if (path === "/auth/me") return Promise.resolve({ data: { face_enrolled: true } });
      if (path === "/admin/policy") {
        return Promise.resolve({ data: { require_face: true, require_location: true } });
      }
      return getDefault(path, config);
    });

    const track = { readyState: "live", stop: vi.fn(), onended: null };
    const stream = {
      active: true,
      getVideoTracks: () => [track],
      getTracks: () => [track],
    };
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia: vi.fn().mockResolvedValue(stream) },
    });
    let resolveFaceVerification;
    api.post.mockImplementation((path) => {
      if (path === "/attendance/liveness/challenge") {
        return Promise.resolve({
          status: 200,
          data: {
            challenge_id: "challenge-once",
            actions: [
              { action: "blink", prompt: "Blink naturally" },
              { action: "turn_head", prompt: "Turn slightly" },
            ],
          },
        });
      }
      if (path === "/attendance/verify-face") {
        return new Promise((resolve) => { resolveFaceVerification = resolve; });
      }
      if (path === "/attendance/check-in") {
        return Promise.resolve({
          status: 201,
          data: { face_verified: true, location_verified: true },
        });
      }
      throw new Error(`Unexpected API request: ${path}`);
    });
    geolocation = {
      getCurrentPosition: vi.fn((onSuccess) => onSuccess({
        coords: { latitude: 47.6, longitude: -122.3, accuracy: 18 },
      })),
    };
    Object.defineProperty(navigator, "geolocation", {
      configurable: true,
      value: geolocation,
    });
    const nativeSetTimeout = window.setTimeout.bind(window);
    vi.spyOn(window, "setTimeout").mockImplementation((callback, timeout, ...args) => {
      if (timeout === 100 || timeout === 150 || timeout === 350) {
        queueMicrotask(() => callback(...args));
        return 1;
      }
      return nativeSetTimeout(callback, timeout, ...args);
    });

    render(<Attendance user={{ role: "employee" }} />);
    fireEvent.click(await screen.findByRole("button", { name: /enable camera/i }));
    await screen.findByText("Camera is ready.");
    expect(screen.getByText(/look directly at the camera and keep both eyes open/i)).toBeTruthy();
    const submit = await screen.findByRole("button", { name: /verify & check in/i });
    await waitFor(() => expect(submit.disabled).toBe(false));

    fireEvent.click(submit);
    await waitFor(() => expect(api.post).toHaveBeenCalledWith(
      "/attendance/verify-face",
      expect.any(FormData),
    ));
    expect(geolocation.getCurrentPosition).not.toHaveBeenCalled();
    const verificationForm = api.post.mock.calls.find(([path]) => path === "/attendance/verify-face")[1];
    expect(verificationForm.get("operation")).toBe("check_in");
    const capturedFrames = verificationForm.getAll("frames");
    expect(capturedFrames).toHaveLength(24);
    capturedFrames.forEach((frame) => {
      expect(frame.type).toBe("image/jpeg");
      expect(frame.size).toBeGreaterThan(0);
    });
    expect(captureCameraFrame).toHaveBeenCalledTimes(24);
    expect(attachCameraStream).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveFaceVerification({
        status: 200,
        data: {
          face_verified: true,
          liveness_verified: true,
          verification_token: "signed-one-time-proof",
          diagnostics: {
            frames_decoded: 24,
            frames_with_face: 24,
            frames_with_both_eyes: 24,
            face_detection_confidence: 0.95,
            face_quality_passed: true,
            left_eye_landmarks_found: true,
            right_eye_landmarks_found: true,
            ear_baseline: 0.6,
            ear_minimum: 0.1,
            blink_detected: true,
            head_turn_detected: true,
            face_landmark_detector: "MediaPipe Face Mesh",
          },
        },
      });
    });
    await waitFor(() => expect(geolocation.getCurrentPosition).toHaveBeenCalledTimes(1));
    await screen.findByText("Attendance marked successfully.");
    expect(screen.getByText("Frames decoded").nextElementSibling.textContent).toBe("24");
    expect(screen.getByText("Face detector confidence").nextElementSibling.textContent).toBe("0.950");
    expect(screen.getByText("Blink challenge").nextElementSibling.textContent).toBe("Passed");
    const attendanceRequest = api.post.mock.calls.find(([path]) => path === "/attendance/check-in");
    expect(attendanceRequest).toBeTruthy();
    expect(attendanceRequest[1].get("face_verification_token")).toBe("signed-one-time-proof");
    expect(attendanceRequest[1].get("latitude")).toBe("47.6");
    expect(attendanceRequest[1].getAll("frames")).toHaveLength(0);
  });

  it("reports detected face when the backend rejects only the blink challenge", async () => {
    const getDefault = api.get.getMockImplementation();
    api.get.mockImplementation((path, config) => {
      if (path === "/auth/me") return Promise.resolve({ data: { face_enrolled: true } });
      if (path === "/admin/policy") {
        return Promise.resolve({ data: { require_face: true, require_location: true } });
      }
      return getDefault(path, config);
    });
    const track = { readyState: "live", stop: vi.fn(), onended: null };
    const stream = {
      active: true,
      getVideoTracks: () => [track],
      getTracks: () => [track],
    };
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia: vi.fn().mockResolvedValue(stream) },
    });
    api.post.mockImplementation((path) => {
      if (path === "/attendance/liveness/challenge") {
        return Promise.resolve({
          status: 200,
          data: {
            challenge_id: "challenge-blink-failure",
            actions: [
              { action: "blink", prompt: "Keep eyes open, then blink" },
              { action: "turn_head", prompt: "Turn and return" },
            ],
          },
        });
      }
      if (path === "/attendance/verify-face") {
        return Promise.reject({
          response: {
            status: 403,
            data: {
              detail: {
                code: "BLINK_CHALLENGE_FAILED",
                message: "Blink challenge was not detected.",
                diagnostics: {
                  frames_received: 24,
                  frames_decoded: 24,
                  frames_with_face: 24,
                  frames_with_both_eyes: 24,
                  face_detection_status: "passed",
                  blink_detected: false,
                  ear_baseline: 0.3,
                  ear_minimum: 0.05,
                },
              },
            },
          },
        });
      }
      throw new Error(`Unexpected API request: ${path}`);
    });
    geolocation = { getCurrentPosition: vi.fn() };
    Object.defineProperty(navigator, "geolocation", {
      configurable: true,
      value: geolocation,
    });
    const nativeSetTimeout = window.setTimeout.bind(window);
    vi.spyOn(window, "setTimeout").mockImplementation((callback, timeout, ...args) => {
      if ([100, 150, 350].includes(timeout)) {
        queueMicrotask(() => callback(...args));
        return 1;
      }
      return nativeSetTimeout(callback, timeout, ...args);
    });

    render(<Attendance user={{ role: "employee" }} />);
    fireEvent.click(await screen.findByRole("button", { name: /enable camera/i }));
    await screen.findByText("Camera is ready.");
    fireEvent.click(await screen.findByRole("button", { name: /verify & check in/i }));

    expect(await screen.findByText("Blink challenge was not detected.")).toBeTruthy();
    expect(screen.getByText("Face detected successfully.")).toBeTruthy();
    expect(screen.getByText("Liveness failed")).toBeTruthy();
    expect(screen.getByText("Verification inconclusive")).toBeTruthy();
    expect(screen.getByText("Face API response").nextElementSibling.textContent).toBe("HTTP 403");
    expect(geolocation.getCurrentPosition).not.toHaveBeenCalled();
    expect(api.post.mock.calls.find(([path]) => path === "/attendance/verify-face")[1].getAll("frames")).toHaveLength(24);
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
    expect(screen.getByText("Enroll first")).toBeTruthy();
    expect(screen.getByText(/cannot prevent every spoofing attempt/i)).toBeTruthy();

    fireEvent.click(await screen.findByRole("button", { name: /enable camera/i }));
    await screen.findByText(/camera access was denied/i);
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    expect(consent.checked).toBe(false);
    expect(enroll.disabled).toBe(true);
  });

  it("shows enrollment success only after the backend confirms the saved profile", async () => {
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
            today: "2026-03-01",
            month: "2026-03",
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
      if (path === "/attendance/my-dashboard") {
        return Promise.resolve({
          data: {
            today: "2026-03-01",
            timezone: "UTC",
            range_start: "2026-03-01",
            range_end: "2026-03-01",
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
    const track = { readyState: "live", stop: vi.fn(), onended: null };
    const stream = {
      active: true,
      getVideoTracks: () => [track],
      getTracks: () => [track],
    };
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia: vi.fn().mockResolvedValue(stream) },
    });
    let resolveEnrollment;
    api.post.mockImplementation((path) => {
      if (path === "/attendance/liveness/challenge") {
        return Promise.resolve({
          status: 200,
          data: {
            challenge_id: "enrollment-challenge",
            actions: [
              { action: "blink", prompt: "Keep eyes open, then blink" },
              { action: "turn_head", prompt: "Turn slightly, then face the camera" },
            ],
          },
        });
      }
      if (path === "/attendance/enroll") {
        return new Promise((resolve) => { resolveEnrollment = resolve; });
      }
      throw new Error(`Unexpected API request: ${path}`);
    });
    const nativeSetTimeout = window.setTimeout.bind(window);
    vi.spyOn(window, "setTimeout").mockImplementation((callback, timeout, ...args) => {
      if ([100, 150, 350].includes(timeout)) {
        queueMicrotask(() => callback(...args));
        return 1;
      }
      return nativeSetTimeout(callback, timeout, ...args);
    });

    render(<Attendance user={{ role: "employee" }} />);
    fireEvent.click(await screen.findByRole("button", { name: /enable camera/i }));
    await screen.findByText("Camera is ready.");
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: /enroll face profile/i }));

    await waitFor(() => expect(api.post).toHaveBeenCalledWith(
      "/attendance/enroll",
      expect.any(FormData),
    ));
    expect(screen.queryByText("Face profile enrolled successfully.")).toBeNull();
    const enrollmentForm = api.post.mock.calls.find(([path]) => path === "/attendance/enroll")[1];
    expect(enrollmentForm.getAll("frames")).toHaveLength(24);

    await act(async () => {
      resolveEnrollment({
        status: 200,
        data: {
          face_enrolled: true,
          diagnostics: {
            frames_decoded: 24,
            frames_with_face: 24,
            frames_with_both_eyes: 24,
            face_detection_status: "passed",
            face_landmark_model_status: "ready",
            retinaface_model_status: "ready",
            anti_spoof_model_status: "ready",
            face_quality_passed: true,
          },
        },
      });
    });
    expect(await screen.findByText("Face profile enrolled successfully.")).toBeTruthy();
    expect(screen.getByText("FACE PROFILE ENROLLED · Encrypted template")).toBeTruthy();
    expect(screen.getByText("Frames with one detected face").nextElementSibling.textContent).toBe("24");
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
