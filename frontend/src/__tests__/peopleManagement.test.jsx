import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import api from "../api";
import { People } from "../App";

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

  beforeEach(() => {
    department = { id: 4, name: "Operations", manager_id: null };
    api.get.mockImplementation((path) => {
      if (path === "/admin/users/directory") {
        return Promise.resolve({ data: { items: [], total: 0, offset: 0, limit: 20 } });
      }
      if (path === "/admin/departments") {
        return Promise.resolve({ data: department ? [department] : [] });
      }
      if (path === "/admin/users/managers") return Promise.resolve({ data: [] });
      throw new Error(`Unexpected API request: ${path}`);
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
});
