import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import api from "../api";
import { People } from "../App";
import { normalizeDepartmentSearch } from "../departmentSearch";

vi.mock("../api", () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
  },
}));

describe("department management UI", () => {
  let department;
  let studentApplications;

  beforeEach(() => {
    department = { id: 4, name: "Operations", manager_id: null };
    studentApplications = [];
    api.get.mockImplementation((path) => {
      if (path === "/admin/users/directory") {
        return Promise.resolve({ data: { items: [], total: 0, offset: 0, limit: 20 } });
      }
      if (path === "/admin/departments") {
        return Promise.resolve({ data: department ? [department] : [] });
      }
      if (path === "/admin/users/managers") return Promise.resolve({ data: [] });
      if (path === "/admin/student-registrations") return Promise.resolve({ data: studentApplications });
      if (path === "/admin/invitations") return Promise.resolve({ data: [] });
      throw new Error(`Unexpected API request: ${path}`);
    });
    api.post.mockImplementation((path) => {
      if (path.includes("/student-registrations/")) {
        studentApplications = [];
        return Promise.resolve({ data: {} });
      }
      return Promise.resolve({ data: {} });
    });
    api.patch.mockImplementation((_path, payload) => {
      department = { ...department, ...payload };
      return Promise.resolve({ data: department });
    });
    api.delete.mockImplementation(() => {
      department = null;
      return Promise.resolve({ data: null });
    });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("renames and deletes a department through protected admin APIs", async () => {
    render(<People actor={{ role: "admin" }} />);

    fireEvent.click(await screen.findByRole("button", { name: "Rename Operations" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Department name Operations" }), {
      target: { value: "Operations West" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save name" }));

    await waitFor(() => {
      expect(api.patch).toHaveBeenCalledWith("/admin/departments/4", { name: "Operations West" });
    });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Operations West" }));

    await waitFor(() => {
      expect(api.delete).toHaveBeenCalledWith("/admin/departments/4");
    });
    expect(confirm).toHaveBeenCalled();
  });

  it("reviews pending student registrations and refreshes the queue", async () => {
    studentApplications = [{
      id: 9,
      full_name: "Taylor Student",
      email: "student@example.com",
      student_number: "STU-009",
      department_name: "Science",
      phone_number: "555-0109",
      course: "Biology",
      class_division: "B",
      academic_year: "2025-2026",
      submitted_at: "2026-03-01T10:00:00Z",
      status: "pending",
    }];
    render(<People actor={{ role: "admin" }} />);

    expect(await screen.findByText("Taylor Student")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Review note for Taylor Student"), {
      target: { value: "Verified student details." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith(
        "/admin/student-registrations/9/review",
        { approve: true, reason: "Verified student details." },
      );
    });
    expect(await screen.findByText("No pending student applications")).toBeTruthy();
  });

  it("filters and renders the loaded department list using normalized substring matching", async () => {
    const realDepartmentNames = [
      "B.Com Accounting and Finance",
      "B.Com Banking and Insurance",
      "B.Com Financial Markets",
      "B.Com – Bachelor of Commerce",
      "B.Sc CS – Bachelor of Science in Computer Science",
      "B.Sc Data Science",
      "B.Sc IT – Bachelor of Science in Information Technology",
      "BA Economics",
      "BA Geography",
      "BA Hindi",
      "BA History",
      "BA Mass Communication",
      "BA Philosophy",
      "BA Political Science",
      "BA Psychology",
      "BA Public Administration",
      "BA – Bachelor of Arts",
      "BAF – Bachelor of Accounting and Finance",
      "BBA Digital Marketing",
      "BBA Finance",
      "BBA – Bachelor of Business Administration",
      "BBI – Bachelor of Banking and Insurance",
      "BCA – Bachelor of Computer Applications",
      "BMS – Bachelor of Management Studies",
    ];
    const loadedDepartments = realDepartmentNames.map((name, index) => ({
      id: index + 1,
      name,
      manager_id: null,
    }));
    api.get.mockImplementation((path) => {
      if (path === "/admin/users/directory") {
        return Promise.resolve({ data: { items: [], total: 0, offset: 0, limit: 20 } });
      }
      if (path === "/admin/departments") return Promise.resolve({ data: loadedDepartments });
      if (path === "/admin/users/managers") return Promise.resolve({ data: [] });
      if (path === "/admin/student-registrations") return Promise.resolve({ data: [] });
      if (path === "/admin/invitations") return Promise.resolve({ data: [] });
      throw new Error(`Unexpected API request: ${path}`);
    });

    render(<People actor={{ role: "admin" }} />);
    const search = await screen.findByRole("textbox", { name: "Search departments" });
    const normalize = normalizeDepartmentSearch;
    fireEvent.change(search, { target: { value: "B.Com" } });
    expect(await screen.findByText("4 matching departments")).toBeTruthy();
    for (const department of loadedDepartments.slice(0, 4)) {
      expect(screen.getByLabelText(`Manager for ${department.name}`)).toBeTruthy();
    }
    expect(screen.queryByLabelText("Manager for B.Sc Data Science")).toBeNull();

    fireEvent.change(search, { target: { value: "BCom" } });
    expect(await screen.findByText("4 matching departments")).toBeTruthy();
    fireEvent.change(search, { target: { value: "Acc" } });
    expect(await screen.findByText("2 matching departments")).toBeTruthy();
    expect(screen.getByLabelText("Manager for B.Com Accounting and Finance")).toBeTruthy();
    expect(screen.getByLabelText("Manager for BAF – Bachelor of Accounting and Finance")).toBeTruthy();
    fireEvent.change(search, { target: { value: "Data" } });
    expect(await screen.findByText("1 matching department")).toBeTruthy();
    expect(screen.getByLabelText("Manager for B.Sc Data Science")).toBeTruthy();
    fireEvent.change(search, { target: { value: "Science" } });
    expect(await screen.findByText("4 matching departments")).toBeTruthy();
    fireEvent.change(search, { target: { value: "IT" } });
    const expectedITMatches = loadedDepartments.filter((item) => normalize(item.name).includes("it"));
    expect(await screen.findByText(`${expectedITMatches.length} matching departments`)).toBeTruthy();
    expect(screen.getByLabelText("Manager for B.Sc IT – Bachelor of Science in Information Technology")).toBeTruthy();
    for (const result of screen.getAllByLabelText(/^Manager for/)) {
      expect(normalize(result.getAttribute("aria-label").replace("Manager for ", ""))).toContain("it");
    }
    fireEvent.change(search, { target: { value: "Finance" } });
    expect(await screen.findByText("3 matching departments")).toBeTruthy();

    fireEvent.change(search, { target: { value: "A" } });
    const expectedAMatches = loadedDepartments.filter((item) => normalize(item.name).includes("a"));
    expect(await screen.findByText(`${expectedAMatches.length} matching departments`)).toBeTruthy();
    for (const result of screen.getAllByLabelText(/^Manager for/)) {
      expect(normalize(result.getAttribute("aria-label").replace("Manager for ", ""))).toContain("a");
    }

    fireEvent.change(search, { target: { value: "Random text that does not exist" } });
    expect(await screen.findByText("No matching departments found")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Clear department search" }));
    expect(search.value).toBe("");

    fireEvent.change(search, { target: { value: "B.Com" } });
    fireEvent.click(await screen.findByRole("button", { name: "Filter by B.Com Accounting and Finance" }));
    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith(
        "/admin/users/directory",
        expect.objectContaining({ params: expect.objectContaining({ department_id: 1 }) }),
      );
    });
  });

  it("confirms student deactivation with the student name and ID", async () => {
    const student = {
      id: 42,
      full_name: "Taylor Student",
      email: "taylor@example.com",
      role: "student",
      student_number: "STU-042",
      department_id: 4,
      department_name: "Operations",
      is_active: true,
      registration_status: "approved",
    };
    api.get.mockImplementation((path) => {
      if (path === "/admin/users/directory") {
        return Promise.resolve({ data: { items: [student], total: 1, offset: 0, limit: 20 } });
      }
      if (path === "/admin/departments") return Promise.resolve({ data: [department] });
      if (path === "/admin/users/managers") return Promise.resolve({ data: [] });
      if (path === "/admin/student-registrations") return Promise.resolve({ data: [] });
      if (path === "/admin/invitations") return Promise.resolve({ data: [] });
      throw new Error(`Unexpected API request: ${path}`);
    });
    api.delete.mockResolvedValue({ data: null });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<People actor={{ role: "admin" }} />);

    fireEvent.click(await screen.findByRole("button", { name: "Delete student Taylor Student (STU-042)" }));

    await waitFor(() => {
      expect(api.delete).toHaveBeenCalledWith("/admin/students/42");
    });
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining("Taylor Student"));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining("STU-042"));
  });

  it("creates an admin invitation with its configured expiry and copies the one-time token", async () => {
    let invitationList = [];
    api.get.mockImplementation((path) => {
      if (path === "/admin/users/directory") {
        return Promise.resolve({ data: { items: [], total: 0, offset: 0, limit: 20 } });
      }
      if (path === "/admin/departments") return Promise.resolve({ data: [department] });
      if (path === "/admin/users/managers") return Promise.resolve({ data: [] });
      if (path === "/admin/student-registrations") return Promise.resolve({ data: [] });
      if (path === "/admin/invitations") return Promise.resolve({ data: invitationList });
      throw new Error(`Unexpected API request: ${path}`);
    });
    api.post.mockImplementation((path, payload) => {
      if (path === "/admin/invitations") {
        invitationList = [{
          id: 8,
          email: payload.email,
          role: payload.role,
          student_number: payload.student_number,
          department_name: "Operations",
          created_at: "2026-01-01T00:00:00Z",
          expires_at: "2026-01-06T00:00:00Z",
          status: "active",
        }];
        return Promise.resolve({
          data: {
            id: 8,
            invitation_token: "one-time-student-invitation-token",
            expires_at: "2026-01-06T00:00:00Z",
          },
        });
      }
      return Promise.resolve({ data: {} });
    });
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });

    render(<People actor={{ role: "admin" }} />);
    fireEvent.change(await screen.findByLabelText("Work email"), {
      target: { value: "invite.student@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "student" } });
    fireEvent.change(screen.getByLabelText("Student ID"), { target: { value: "STU-008" } });
    fireEvent.change(screen.getByLabelText(/Expires in days/), { target: { value: "5" } });
    fireEvent.submit(screen.getByLabelText("Work email").closest("form"));

    expect(await screen.findByText("one-time-student-invitation-token")).toBeTruthy();
    expect(await screen.findByText("invite.student@example.com")).toBeTruthy();
    expect(api.post).toHaveBeenCalledWith("/admin/invitations", {
      email: "invite.student@example.com",
      role: "student",
      department_id: null,
      employee_number: null,
      student_number: "STU-008",
      expires_in_days: 5,
    });
    fireEvent.click(screen.getByRole("button", { name: "Copy token" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("one-time-student-invitation-token"));
    expect(screen.getByRole("button", { name: "Copied" })).toBeTruthy();
  });

  it("does not show student deletion controls to managers", async () => {
    const student = {
      id: 42,
      full_name: "Taylor Student",
      email: "taylor@example.com",
      role: "student",
      student_number: "STU-042",
      department_id: 4,
      department_name: "Operations",
      is_active: true,
      registration_status: "approved",
    };
    api.get.mockImplementation((path) => {
      if (path === "/admin/users/directory") {
        return Promise.resolve({ data: { items: [student], total: 1, offset: 0, limit: 20 } });
      }
      if (path === "/admin/departments") return Promise.resolve({ data: [department] });
      throw new Error(`Unexpected API request: ${path}`);
    });
    render(<People actor={{ role: "manager" }} />);

    expect(await screen.findByText("Taylor Student")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Delete student/ })).toBeNull();
  });
});
