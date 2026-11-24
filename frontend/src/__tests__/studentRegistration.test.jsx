import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";

import api from "../api";
import StudentRegistration from "../StudentRegistration";

vi.mock("../api", () => ({
  default: {
    post: vi.fn(),
  },
}));

describe("student registration", () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
    localStorage.clear();
  });

  it("verifies the invitation and submits a pending application without signing in", async () => {
    api.post.mockImplementation((path) => {
      if (path === "/auth/invitations/validate") {
        return Promise.resolve({
          data: {
            email: "student@example.com",
            role: "student",
            student_number: "STU-120",
            organization_name: "Example College",
            department_name: "Science",
          },
        });
      }
      if (path === "/auth/student-registration/course-options") {
        return Promise.resolve({ data: ["Applied Science", "Biology"] });
      }
      return Promise.resolve({ data: { status: "pending" } });
    });

    render(
      <MemoryRouter initialEntries={["/student-register"]}>
        <StudentRegistration />
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByLabelText("Invitation token"), {
      target: { value: "student-invitation-token-123456789" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Verify invitation" }));

    expect(await screen.findByDisplayValue("student@example.com")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Full name"), {
      target: { value: "Taylor Student" },
    });
    fireEvent.change(screen.getByLabelText("Phone number"), {
      target: { value: "555-0120" },
    });
    fireEvent.change(screen.getByLabelText("Course"), {
      target: { value: "Applied Science" },
    });
    fireEvent.change(screen.getByLabelText("Class / Division"), {
      target: { value: "A" },
    });
    fireEvent.change(screen.getByLabelText("Academic year"), {
      target: { value: "2025-2026" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "student-account-password" },
    });
    fireEvent.change(screen.getByLabelText("Confirm password"), {
      target: { value: "student-account-password" },
    });
    fireEvent.click(screen.getByRole("button", { name: /submit application/i }));

    expect(await screen.findByRole("heading", { name: "Application received" })).toBeTruthy();
    await waitFor(() => {
      expect(api.post).toHaveBeenLastCalledWith("/auth/student-registration", {
        invitation_token: "student-invitation-token-123456789",
        email: "student@example.com",
        student_number: "STU-120",
        full_name: "Taylor Student",
        phone_number: "555-0120",
        course: "Applied Science",
        class_division: "A",
        academic_year: "2025-2026",
        password: "student-account-password",
      });
    });
    expect(localStorage.getItem("facetrack_token")).toBeNull();
  });

  it("does not submit when password confirmation does not match", async () => {
    api.post.mockResolvedValue({
      data: {
        email: "student@example.com",
        role: "student",
        student_number: "STU-120",
        organization_name: "Example College",
        department_name: null,
      },
    });

    render(
      <MemoryRouter initialEntries={["/student-register"]}>
        <StudentRegistration />
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByLabelText("Invitation token"), {
      target: { value: "student-invitation-token-123456789" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Verify invitation" }));
    await screen.findByDisplayValue("student@example.com");
    fireEvent.change(screen.getByLabelText("Full name"), {
      target: { value: "Taylor Student" },
    });
    fireEvent.change(screen.getByLabelText("Phone number"), {
      target: { value: "555-0120" },
    });
    fireEvent.change(screen.getByLabelText("Course"), { target: { value: "Science" } });
    fireEvent.change(screen.getByLabelText("Class / Division"), { target: { value: "A" } });
    fireEvent.change(screen.getByLabelText("Academic year"), { target: { value: "2025-2026" } });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "student-account-password" },
    });
    fireEvent.change(screen.getByLabelText("Confirm password"), {
      target: { value: "different-account-password" },
    });
    fireEvent.click(screen.getByRole("button", { name: /submit application/i }));

    expect((await screen.findByRole("alert")).textContent).toContain("Passwords do not match.");
    expect(api.post).toHaveBeenCalledTimes(1);
  });

  it("searches live course suggestions and lets the student select a result", async () => {
    api.post.mockImplementation((path) => {
      if (path === "/auth/invitations/validate") {
        return Promise.resolve({
          data: {
            email: "student@example.com",
            role: "student",
            student_number: "STU-120",
            organization_name: "Example College",
            department_name: "Science",
          },
        });
      }
      if (path === "/auth/student-registration/course-options") {
        return Promise.resolve({ data: ["Biology"] });
      }
      return Promise.resolve({ data: { status: "pending" } });
    });

    render(
      <MemoryRouter initialEntries={["/student-register"]}>
        <StudentRegistration />
      </MemoryRouter>,
    );
    fireEvent.change(screen.getByLabelText("Invitation token"), {
      target: { value: "student-invitation-token-123456789" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Verify invitation" }));
    await screen.findByDisplayValue("student@example.com");
    const course = screen.getByRole("combobox", { name: "Course" });
    fireEvent.change(course, { target: { value: "bio" } });

    fireEvent.click(await screen.findByRole("option", { name: "Biology" }));

    expect(course.value).toBe("Biology");
    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith(
        "/auth/student-registration/course-options",
        { invitation_token: "student-invitation-token-123456789" },
        { params: { search: "bio" } },
      );
    });
  });

  it("highlights full course names, counts matches, and reports empty searches", async () => {
    api.post.mockImplementation((path, _payload, config) => {
      if (path === "/auth/invitations/validate") {
        return Promise.resolve({
          data: {
            email: "student@example.com",
            role: "student",
            student_number: "STU-120",
            organization_name: "Example College",
            department_name: "Science",
          },
        });
      }
      if (path === "/auth/student-registration/course-options") {
        return Promise.resolve({
          data: config.params.search.toLocaleLowerCase() === "accounting"
            ? ["B.Com Accounting and Finance"]
            : [],
        });
      }
      return Promise.resolve({ data: { status: "pending" } });
    });

    render(
      <MemoryRouter initialEntries={["/student-register"]}>
        <StudentRegistration />
      </MemoryRouter>,
    );
    fireEvent.change(screen.getByLabelText("Invitation token"), {
      target: { value: "student-invitation-token-123456789" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Verify invitation" }));
    await screen.findByDisplayValue("student@example.com");

    const course = screen.getByRole("combobox", { name: "Course" });
    fireEvent.change(course, { target: { value: "  accounting  " } });
    const result = await screen.findByRole("option", { name: "B.Com Accounting and Finance" });
    expect(screen.getByText("1 matching course")).toBeTruthy();
    expect(result.textContent).toBe("B.Com Accounting and Finance");
    expect(result.querySelector("mark")?.textContent).toBe("Accounting");

    fireEvent.click(screen.getByRole("button", { name: "Clear course search" }));
    expect(course.value).toBe("");
    fireEvent.change(course, { target: { value: "Random text that does not exist" } });
    expect(await screen.findByText(/No matching courses found/)).toBeTruthy();
  });

  it("rejects invitations that are not for student registration", async () => {
    api.post.mockResolvedValue({
      data: {
        email: "admin@example.com",
        role: "admin",
        organization_name: "Example College",
        student_number: null,
      },
    });

    render(
      <MemoryRouter initialEntries={["/student-register"]}>
        <StudentRegistration />
      </MemoryRouter>,
    );
    fireEvent.change(screen.getByLabelText("Invitation token"), {
      target: { value: "admin-invitation-token-123456789" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Verify invitation" }));

    expect((await screen.findByRole("alert")).textContent).toContain(
      "This invitation is not for a student account.",
    );
    expect(screen.queryByLabelText("Full name")).toBeNull();
  });
});
