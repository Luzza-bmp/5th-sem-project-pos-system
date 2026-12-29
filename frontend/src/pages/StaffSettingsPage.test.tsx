import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { StaffSettingsPage } from "./StaffSettingsPage";

const mockApiFetch = vi.fn();
const mockRefreshSession = vi.fn();

const defaultActiveStore: {
  store_id: string;
  store_name: string;
  role: "owner" | "manager" | "cashier";
  currency_code: string;
  theme_color: string;
  permissions: string[];
} = {
  store_id: "store-1",
  store_name: "Test Store",
  role: "owner",
  currency_code: "NPR",
  theme_color: "#D81B60",
  permissions: ["staff:manage", "staff:invite", "reports:read"],
};

let mockActiveStore = { ...defaultActiveStore };

const mockUser = {
  id: "user-owner",
  email: "owner@shop.np",
  full_name: "Store Owner",
};

vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    user: mockUser,
    activeStore: mockActiveStore,
    refreshSession: mockRefreshSession,
  }),
}));

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => mockApiFetch(...args),
  };
});

function renderStaffSettings() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <StaffSettingsPage />
    </QueryClientProvider>
  );
}

const sampleMembers = [
  {
    id: "member-owner",
    user_id: "user-owner",
    email: "owner@shop.np",
    full_name: "Store Owner",
    role: "owner" as const,
    is_active: true,
    permissions: ["product:read", "product:write", "staff:manage"],
    custom_permissions: [],
    salary_amount: "0.00",
    salary_cycle: "monthly",
    created_at: "2026-12-01T00:00:00Z",
  },
  {
    id: "member-mgr",
    user_id: "user-mgr",
    email: "manager@shop.np",
    full_name: "Store Manager",
    role: "manager" as const,
    is_active: true,
    permissions: [
      "product:read",
      "product:write",
      "pos:checkout",
      "orders:manage",
      "payment:verify",
      "ai:propose",
      "ai:approve",
      "reports:read",
      "parties:read",
      "parties:write",
      "accounting:read",
      "accounting:write",
      "audit:read",
    ],
    custom_permissions: [],
    salary_amount: "25000.00",
    salary_cycle: "monthly",
    created_at: "2026-12-02T00:00:00Z",
  },
];

describe("StaffSettingsPage", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
    mockRefreshSession.mockReset();
    mockActiveStore = { ...defaultActiveStore };
  });

  afterEach(() => {
    cleanup();
  });

  it("changes member role in Edit Staff modal, resets base permissions, and submits only custom overrides", async () => {
    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/stores/store-1/members" && !options?.method) {
        return Promise.resolve(sampleMembers);
      }
      if (path === "/stores/store-1/members/member-mgr" && options?.method === "PATCH") {
        return Promise.resolve({
          ...sampleMembers[1],
          role: "cashier",
          custom_permissions: ["product:write"],
        });
      }
      return Promise.resolve([]);
    });

    renderStaffSettings();

    const editButtons = await screen.findAllByRole("button", { name: /Edit Staff/i });
    fireEvent.click(editButtons[1]);

    expect(screen.getByText("Edit Store Manager")).toBeInTheDocument();

    const roleSelect = screen.getByLabelText("Role") as HTMLSelectElement;
    expect(roleSelect.value).toBe("manager");
    expect(roleSelect.disabled).toBe(false);

    // Managers already have all configurable permissions; raw keys and checkboxes are hidden
    expect(screen.getByText("Managers already include all store permissions.")).toBeInTheDocument();
    expect(screen.queryByText("product:write")).not.toBeInTheDocument();

    // Demote manager -> cashier
    fireEvent.change(roleSelect, { target: { value: "cashier" } });
    expect(roleSelect.value).toBe("cashier");

    const toggleButton = screen.getByRole("button", { name: /Extra Permissions/i });
    expect(toggleButton).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("Standard Cashier permissions")).toBeInTheDocument();

    // Expand grouped permissions
    fireEvent.click(toggleButton);
    expect(toggleButton).toHaveAttribute("aria-expanded", "true");

    const posCheckoutCheckbox = screen.getByLabelText(/POS Checkout/i) as HTMLInputElement;
    expect(posCheckoutCheckbox.checked).toBe(true);
    expect(posCheckoutCheckbox.disabled).toBe(true);

    const manageProductsCheckbox = screen.getByLabelText(/Manage Products/i) as HTMLInputElement;
    expect(manageProductsCheckbox.checked).toBe(false);
    expect(manageProductsCheckbox.disabled).toBe(false);

    // Grant product:write as a custom override
    fireEvent.click(manageProductsCheckbox);
    expect(manageProductsCheckbox.checked).toBe(true);
    expect(screen.getByText("Standard Cashier permissions + 1 extra")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/members/member-mgr",
        expect.objectContaining({
          method: "PATCH",
        })
      );
    });

    const patchCall = mockApiFetch.mock.calls.find(
      ([path, opts]) =>
        path === "/stores/store-1/members/member-mgr" && (opts as RequestInit)?.method === "PATCH"
    );
    const body = JSON.parse((patchCall?.[1] as RequestInit).body as string);
    expect(body.role).toBe("cashier");
    expect(body.custom_permissions).toEqual(["product:write"]);
  });

  it("disables Role dropdown for the sole active owner", async () => {
    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/stores/store-1/members" && !options?.method) {
        return Promise.resolve(sampleMembers);
      }
      return Promise.resolve([]);
    });

    renderStaffSettings();

    const editButtons = await screen.findAllByRole("button", { name: /Edit Staff/i });
    fireEvent.click(editButtons[0]);

    expect(screen.getByText("Edit Store Owner")).toBeInTheDocument();
    const roleSelect = screen.getByLabelText("Role") as HTMLSelectElement;
    expect(roleSelect.value).toBe("owner");
    expect(roleSelect.disabled).toBe(true);
    expect(screen.getByText("At least one active owner is required.")).toBeInTheDocument();
    expect(screen.getByText("Owners already include all store permissions.")).toBeInTheDocument();
  });

  it("shows existing extra permission count for cashier and displays checked items when expanded", async () => {
    const cashierWithExtras = {
      id: "member-cashier",
      user_id: "user-cashier",
      email: "cashier@shop.np",
      full_name: "Store Cashier",
      role: "cashier" as const,
      is_active: true,
      permissions: [
        "product:read",
        "pos:checkout",
        "payment:verify",
        "reports:read",
        "parties:read",
        "product:write",
        "orders:manage",
      ],
      custom_permissions: ["product:write", "orders:manage"],
      salary_amount: "15000.00",
      salary_cycle: "monthly",
      created_at: "2026-12-03T00:00:00Z",
    };

    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/stores/store-1/members" && !options?.method) {
        return Promise.resolve([...sampleMembers, cashierWithExtras]);
      }
      return Promise.resolve([]);
    });

    renderStaffSettings();

    const editButtons = await screen.findAllByRole("button", { name: /Edit Staff/i });
    fireEvent.click(editButtons[2]);

    expect(screen.getByText("Edit Store Cashier")).toBeInTheDocument();
    const toggleButton = screen.getByRole("button", { name: /Extra Permissions/i });
    expect(toggleButton).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("Standard Cashier permissions + 2 extra")).toBeInTheDocument();

    fireEvent.click(toggleButton);
    expect(toggleButton).toHaveAttribute("aria-expanded", "true");

    expect((screen.getByLabelText(/Manage Products/i) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText(/Manage Orders/i) as HTMLInputElement).checked).toBe(true);
  });

  it("confirms before disabling, enables directly, and confirms permanent removal", async () => {
    const disabledMgr = { ...sampleMembers[1], is_active: false };
    let currentMembers = [...sampleMembers];

    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/stores/store-1/members" && !options?.method) {
        return Promise.resolve(currentMembers);
      }
      if (path === "/stores/store-1/members/member-mgr" && options?.method === "PATCH") {
        const body = JSON.parse(options.body as string);
        currentMembers = [sampleMembers[0], body.is_active ? sampleMembers[1] : disabledMgr];
        return Promise.resolve(body.is_active ? sampleMembers[1] : disabledMgr);
      }
      if (path === "/stores/store-1/members/member-mgr" && options?.method === "DELETE") {
        currentMembers = [sampleMembers[0]];
        return Promise.resolve(undefined);
      }
      return Promise.resolve([]);
    });

    renderStaffSettings();

    // Disable requires confirmation
    const disableBtn = await screen.findByRole("button", { name: "Disable" });
    fireEvent.click(disableBtn);
    expect(screen.getByText("Disable Staff Member?")).toBeInTheDocument();

    // Cancel does not call PATCH
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText("Disable Staff Member?")).not.toBeInTheDocument();
    expect(mockApiFetch).not.toHaveBeenCalledWith(
      "/stores/store-1/members/member-mgr",
      expect.objectContaining({ method: "PATCH" })
    );

    // Confirm Disable calls PATCH with is_active: false
    fireEvent.click(screen.getByRole("button", { name: "Disable" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm Disable" }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/members/member-mgr",
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ role: "manager", is_active: false }),
        })
      );
    });

    // Enable button appears and runs directly without confirmation
    const enableBtn = await screen.findByRole("button", { name: "Enable" });
    fireEvent.click(enableBtn);
    expect(screen.queryByText("Disable Staff Member?")).not.toBeInTheDocument();

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/members/member-mgr",
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ role: "manager", is_active: true }),
        })
      );
    });

    // Remove opens confirmation modal and sends DELETE
    const removeBtn = await screen.findByRole("button", { name: "Remove" });
    fireEvent.click(removeBtn);
    expect(screen.getByText("Permanently Remove Staff Member?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Permanently Remove" }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/stores/store-1/members/member-mgr",
        expect.objectContaining({ method: "DELETE" })
      );
    });
  });

  it("hides Disable and Remove buttons for all owner rows even with multiple owners", async () => {
    const secondOwner = {
      ...sampleMembers[0],
      id: "member-owner-2",
      user_id: "user-owner-2",
      email: "owner2@shop.np",
      full_name: "Second Owner",
    };

    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/stores/store-1/members" && !options?.method) {
        return Promise.resolve([sampleMembers[0], secondOwner]);
      }
      return Promise.resolve([]);
    });

    renderStaffSettings();

    await screen.findByText("Second Owner");
    expect(screen.queryByRole("button", { name: "Disable" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enable" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
  });

  it("renders Edit Staff save errors inside the modal rather than behind the backdrop (BUG-26)", async () => {
    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/stores/store-1/members" && !options?.method) {
        return Promise.resolve(sampleMembers);
      }
      if (path === "/stores/store-1/members/member-mgr" && options?.method === "PATCH") {
        return Promise.reject(new Error("Role update rejected"));
      }
      return Promise.resolve({});
    });

    renderStaffSettings();

    await screen.findByText("Store Manager");
    const editButtons = screen.getAllByRole("button", { name: /Edit Staff/i });
    fireEvent.click(editButtons[1]);

    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    const errBanner = await screen.findByText("Role update rejected");
    expect(errBanner.closest(".modal-card")).not.toBeNull();
  });

  it("hides Salary column for non-owners without staff:manage even when salary fields are null", async () => {
    mockActiveStore = {
      ...defaultActiveStore,
      role: "cashier",
      permissions: ["reports:read"],
    };

    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/stores/store-1/members" && !options?.method) {
        return Promise.resolve([
          { ...sampleMembers[0], salary_amount: null, salary_cycle: null },
          { ...sampleMembers[1], salary_amount: null, salary_cycle: null },
        ]);
      }
      return Promise.resolve([]);
    });

    renderStaffSettings();

    await screen.findByText("Store Manager");
    expect(screen.queryByRole("columnheader", { name: "Salary" })).not.toBeInTheDocument();
    expect(screen.queryByText(/0\.00 \/ monthly/)).not.toBeInTheDocument();
  });

  it("resets invite tokens, modals, and errors on storeId change and enforces min=0 on salary input", async () => {
    mockApiFetch.mockImplementation((path: string, options?: RequestInit) => {
      if (path.endsWith("/members") && !options?.method) {
        return Promise.resolve(sampleMembers);
      }
      if (path === "/stores/store-1/invites" && options?.method === "POST") {
        return Promise.resolve({ invite_token: "tok-store-1-secret" });
      }
      return Promise.resolve({});
    });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    const { rerender } = render(
      <QueryClientProvider client={queryClient}>
        <StaffSettingsPage />
      </QueryClientProvider>
    );

    await screen.findByText("Store Manager");
    fireEvent.change(screen.getByPlaceholderText("Staff email address"), {
      target: { value: "new@shop.np" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Generate Invite Token/i }));
    await screen.findByText("tok-store-1-secret");

    // Open Edit Staff modal and verify salary min="0"
    const editButtons = screen.getAllByRole("button", { name: /Edit Staff/i });
    fireEvent.click(editButtons[1]);
    const salaryInput = screen.getByPlaceholderText("Salary Amount") as HTMLInputElement;
    expect(salaryInput.min).toBe("0");

    // Switch store -> createdToken and modal must reset
    mockActiveStore = { ...defaultActiveStore, store_id: "store-2", store_name: "Store 2" };
    rerender(
      <QueryClientProvider client={queryClient}>
        <StaffSettingsPage />
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(screen.queryByText("tok-store-1-secret")).not.toBeInTheDocument();
      expect(screen.queryByPlaceholderText("Salary Amount")).not.toBeInTheDocument();
    });
  });
});
