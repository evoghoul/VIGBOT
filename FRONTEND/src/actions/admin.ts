"use server";

import { cookies } from "next/headers";
import { getDb } from "../lib/db-provider";
import { mockGrievances, mockClubApps, mockBookings, mockLostAndFound } from "../data/adminMockData";
import { getBackendUrl } from "../lib/backend-url";
import { ADMIN_COOKIE, getBearerHeaders, getCookieToken } from "../lib/server-auth";

const BACKEND_BASE_URL = getBackendUrl();

async function requireAdminAuthHeaders(): Promise<{ ok: true; headers: Record<string, string> } | { ok: false }> {
  const token = await getCookieToken(ADMIN_COOKIE);
  if (!token) {
    return { ok: false };
  }
  return {
    ok: true,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
  };
}

export async function adminLogin(username: string, passwordHash: string) {
  try {
    const res = await fetch(`${BACKEND_BASE_URL}/admin/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password: passwordHash }),
      signal: AbortSignal.timeout(4000),
    });
    const data = await res.json().catch(() => null);
    if (res.ok && data?.success && data?.token) {
      const store = await cookies();
      store.set(ADMIN_COOKIE, data.token, {
        httpOnly: true,
        sameSite: "lax",
        secure: process.env.NODE_ENV === "production",
        path: "/",
        maxAge: 60 * 60 * 8,
      });
      return { success: true, admin: data.admin };
    }
    if (res.status === 401 || res.status === 429) {
      return { success: false, error: data?.detail || "Invalid administrative credentials." };
    }
  } catch (backendError) {
    console.warn("Backend admin login failed, attempting local fallback:", backendError);
  }

  // Local demo fallback strictly disabled in production
  if (process.env.NODE_ENV === "production") {
    return { success: false, error: "Authentication service unavailable." };
  }

  try {
    const db = getDb();
    if (!db) {
      if (username.trim() === "admin" && passwordHash === "admin123") {
        return {
          success: true,
          admin: { id: "ADM001", username: "admin", name: "Default Nodal Officer", role: "Admin" },
        };
      }
      return { success: false, error: "Invalid credentials" };
    }
    const stmt = db.prepare(`SELECT id, username, name, role, password_hash FROM admins WHERE username = ?`);
    const admin = stmt.get(username.trim()) as any;
    db.close();

    if (admin && admin.password_hash === passwordHash) {
      const { password_hash: _, ...safeAdmin } = admin;
      return { success: true, admin: safeAdmin };
    }
    return { success: false, error: "Invalid credentials" };
  } catch (error) {
    console.error("Admin login error:", error);
    return { success: false, error: "Authentication failed." };
  }
}

export async function adminLogout() {
  const store = await cookies();
  store.delete(ADMIN_COOKIE);
  return { success: true };
}

export async function fetchAllTickets() {
  const auth = await requireAdminAuthHeaders();
  if (!auth.ok) {
    if (process.env.NODE_ENV === "production") {
      return { success: false, unauthorized: true };
    }
  } else {
    try {
      const res = await fetch(`${BACKEND_BASE_URL}/admin/overview`, {
        cache: "no-store",
        headers: auth.headers,
        signal: AbortSignal.timeout(3500),
      });
      if (res.status === 401 || res.status === 403) {
        return { success: false, unauthorized: true };
      }
      if (res.ok) {
        const data = await res.json();
        if (data.success) {
          return {
            success: true,
            grievances: data.grievances || [],
            clubApps: data.clubApps || [],
            bookings: data.bookings || [],
            lostAndFound: data.lostAndFound || [],
            serviceRequests: data.serviceRequests || [],
            hostelRequests: data.hostelRequests || [],
          };
        }
      }
    } catch (backendError) {
      console.warn("Backend fetch failed for overview:", backendError);
    }
  }

  if (process.env.NODE_ENV === "production") {
    return { success: false, error: "Backend unreachable" };
  }

  try {
    const db = getDb();
    if (!db) {
      return {
        success: true,
        grievances: mockGrievances,
        clubApps: mockClubApps,
        bookings: mockBookings,
        lostAndFound: mockLostAndFound,
        serviceRequests: [],
        hostelRequests: [],
      };
    }

    const grievances = db.prepare(`SELECT tracking_id as id, student_id, description, status, timestamp, withdrawal_reason FROM studentlife_grievance ORDER BY timestamp DESC`).all();
    const clubApps = db.prepare(`SELECT id, student_id, club_id, student_name, status, timestamp, withdrawal_reason FROM studentlife_club_application ORDER BY timestamp DESC`).all();
    const bookings = db.prepare(`SELECT id, facility_id, student_id, date, start_time, end_time, purpose, status FROM bookings ORDER BY date DESC`).all();
    const lostAndFound = db.prepare(`SELECT id, student_id, type, title, description, date_posted, status FROM lost_and_found ORDER BY date_posted DESC`).all();
    let serviceRequests: any[] = [];
    try {
      serviceRequests = db.prepare(`SELECT service_request_id as id, request_no, student_id, category, title, description, status, created_at, sla_due_date, assigned_office FROM service_requests ORDER BY created_at DESC`).all();
    } catch (_) {}
    let hostelRequests: any[] = [];
    try {
      hostelRequests = db.prepare(`SELECT id, student_id, type, details, status, created_at FROM hostel_requests ORDER BY created_at DESC`).all();
    } catch (_) {}

    db.close();
    return { success: true, grievances, clubApps, bookings, lostAndFound, serviceRequests, hostelRequests };
  } catch {
    return {
      success: true,
      grievances: mockGrievances,
      clubApps: mockClubApps,
      bookings: mockBookings,
      lostAndFound: mockLostAndFound,
      serviceRequests: [],
      hostelRequests: [],
    };
  }
}

export async function updateTicketStatus(
  ticketId: string | number,
  type: "club" | "grievance" | "booking" | "lost_found" | "service_request" | "hostel",
  newStatus: string
) {
  const auth = await requireAdminAuthHeaders();
  if (!auth.ok) {
    return { success: false, error: "Administrator session required." };
  }

  try {
    const endpoint =
      type === "service_request"
        ? `${BACKEND_BASE_URL}/admin/service-requests/${ticketId}`
        : `${BACKEND_BASE_URL}/admin/tickets/${type}/${ticketId}`;

    const res = await fetch(endpoint, {
      method: "PATCH",
      headers: auth.headers,
      body: JSON.stringify({ status: newStatus }),
      signal: AbortSignal.timeout(3500),
    });
    if (res.ok) {
      const data = await res.json();
      if (data.success) return { success: true };
    }
    if (res.status === 401 || res.status === 403) {
      return { success: false, error: "Unauthorized" };
    }
  } catch (backendError) {
    console.warn("Backend status update failed:", backendError);
  }

  if (process.env.NODE_ENV === "production") {
    return { success: false, error: "Failed to update ticket status." };
  }

  try {
    const db = getDb();
    if (!db) return { success: false, error: "Database unavailable." };
    let stmt;
    if (type === "grievance") {
      stmt = db.prepare(`UPDATE studentlife_grievance SET status = ? WHERE tracking_id = ?`);
    } else if (type === "club") {
      stmt = db.prepare(`UPDATE studentlife_club_application SET status = ? WHERE id = ?`);
    } else if (type === "booking") {
      stmt = db.prepare(`UPDATE bookings SET status = ? WHERE id = ?`);
    } else if (type === "lost_found") {
      stmt = db.prepare(`UPDATE lost_and_found SET status = ? WHERE id = ?`);
    } else if (type === "service_request") {
      stmt = db.prepare(`UPDATE service_requests SET status = ? WHERE service_request_id = ? OR request_no = ?`);
      const result = stmt.run(newStatus.toUpperCase(), ticketId, ticketId);
      db.close();
      return { success: result.changes > 0 };
    }
    if (stmt) {
      const result = stmt.run(newStatus, ticketId);
      db.close();
      return { success: result.changes > 0 };
    }
    db.close();
    return { success: false, error: "Invalid ticket type." };
  } catch {
    return { success: false, error: "Failed to update ticket" };
  }
}

export async function deleteTicket(
  ticketId: string | number,
  type: "club" | "grievance" | "booking" | "lost_found" | "service_request" | "hostel"
) {
  const auth = await requireAdminAuthHeaders();
  if (!auth.ok) {
    return { success: false, error: "Administrator session required." };
  }

  try {
    const endpoint =
      type === "service_request"
        ? `${BACKEND_BASE_URL}/admin/service-requests/${ticketId}`
        : `${BACKEND_BASE_URL}/admin/tickets/${type}/${ticketId}`;

    const res = await fetch(endpoint, {
      method: "DELETE",
      headers: auth.headers,
      signal: AbortSignal.timeout(3500),
    });
    if (res.ok) {
      const data = await res.json();
      if (data.success) return { success: true };
    }
    if (res.status === 401 || res.status === 403) {
      return { success: false, error: "Unauthorized" };
    }
  } catch (backendError) {
    console.warn("Backend ticket deletion failed:", backendError);
  }

  return { success: false, error: "Failed to delete ticket" };
}

export async function fetchCognitiveRemediations() {
  const headers = await getBearerHeaders(ADMIN_COOKIE);
  if (headers.Authorization) {
    try {
      const res = await fetch(`${BACKEND_BASE_URL}/admin/remediations`, { cache: "no-store", headers });
      if (res.ok) {
        const data = await res.json();
        if (data.success) {
          return {
            success: true,
            summary: data.summary,
            remediations: data.remediations || [],
            recentFeedback: data.recent_feedback || [],
          };
        }
      }
    } catch (error) {
      console.warn("fetchCognitiveRemediations failed:", error);
    }
  }
  return {
    success: false,
    summary: { total_audited: 0, active_rules: 0, policy_protected: 0, inactive_rules: 0, raw_feedback_count: 0 },
    remediations: [],
    recentFeedback: [],
  };
}

export async function updateRemediationStatus(remediationId: string, status: string) {
  const auth = await requireAdminAuthHeaders();
  if (!auth.ok) return { success: false, error: "Administrator session required." };
  try {
    const res = await fetch(`${BACKEND_BASE_URL}/admin/remediations/${remediationId}/status`, {
      method: "PATCH",
      headers: auth.headers,
      body: JSON.stringify({ status }),
    });
    if (res.ok) return await res.json();
  } catch (error) {
    console.warn("updateRemediationStatus failed:", error);
  }
  return { success: false, error: "Network error updating remediation status." };
}

export async function deleteRemediationRule(remediationId: string) {
  const auth = await requireAdminAuthHeaders();
  if (!auth.ok) return { success: false, error: "Administrator session required." };
  try {
    const res = await fetch(`${BACKEND_BASE_URL}/admin/remediations/${remediationId}`, {
      method: "DELETE",
      headers: auth.headers,
    });
    if (res.ok) return await res.json();
  } catch (error) {
    console.warn("deleteRemediationRule failed:", error);
  }
  return { success: false, error: "Network error deleting remediation rule." };
}

export async function provideNodalRemediationData(remediationId: string, officialInformation: string) {
  const auth = await requireAdminAuthHeaders();
  if (!auth.ok) return { success: false, error: "Administrator session required." };
  try {
    const res = await fetch(`${BACKEND_BASE_URL}/admin/remediations/${remediationId}/provide-data`, {
      method: "POST",
      headers: auth.headers,
      body: JSON.stringify({ official_information: officialInformation }),
    });
    if (res.ok) return await res.json();
    const errData = await res.json().catch(() => ({}));
    return { success: false, error: errData.error || "Failed to submit official data." };
  } catch (error) {
    console.warn("provideNodalRemediationData failed:", error);
    return { success: false, error: "Network error submitting official information." };
  }
}

export async function fetchGeminiStatus() {
  const headers = await getBearerHeaders(ADMIN_COOKIE);
  if (headers.Authorization) {
    try {
      const res = await fetch(`${BACKEND_BASE_URL}/admin/gemini/status`, { cache: "no-store", headers });
      if (res.ok) {
        const data = await res.json();
        if (data.success) return data;
      }
    } catch (error) {
      console.warn("fetchGeminiStatus failed:", error);
    }
  }
  return {
    success: false,
    enable_gemini: false,
    masked_api_key: "",
    has_key: false,
    active_model: "gemini-2.5-flash",
    available_models: ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash", "gemini-1.5-flash"],
    quota: {
      daily_requests_used: 0,
      daily_requests_limit: 1500,
      daily_requests_remaining: 1500,
      minute_requests_used: 0,
      minute_requests_limit: 15,
      minute_requests_remaining: 15,
      total_requests_all_time: 0,
      recent_calls: [],
    },
  };
}

export async function updateGeminiConfig(config: { apiKey?: string; enableGemini?: boolean; model?: string }) {
  const auth = await requireAdminAuthHeaders();
  if (!auth.ok) return { success: false, error: "Administrator session required." };
  try {
    const res = await fetch(`${BACKEND_BASE_URL}/admin/gemini/config`, {
      method: "POST",
      headers: auth.headers,
      body: JSON.stringify({
        api_key: config.apiKey,
        enable_gemini: config.enableGemini,
        model: config.model,
      }),
    });
    return await res.json();
  } catch {
    return { success: false, error: "Failed to update Gemini config." };
  }
}

export async function pingGeminiConnection() {
  const auth = await requireAdminAuthHeaders();
  if (!auth.ok) return { success: false, error: "Administrator session required." };
  try {
    const res = await fetch(`${BACKEND_BASE_URL}/admin/gemini/ping`, {
      method: "POST",
      headers: auth.headers,
    });
    return await res.json();
  } catch {
    return { success: false, error: "Ping failed." };
  }
}
