/**
 * API Client for connecting Frontend to VIGBOT FastAPI Backend.
 * Uses NEXT_PUBLIC_BACKEND_URL or defaults to the deployed VIGBOT API.
 */

import { getBackendUrl } from "./backend-url";
import { setStudentSessionCookie, clearSessionCookies } from "@/actions/auth-cookie";

const ACTIVE_BACKEND_BASE_URL = "/api/v1";
// Bypass Vercel's 10s Serverless timeout by calling Render directly from the client.
const BACKEND_BASE_URL = getBackendUrl();

export interface BackendTokenResponse {
  access_token: string;
  refresh_token?: string;
  token_type: string;
  expires_in: number;
  student_id: string;
  roll_no: string;
  full_name: string;
  programme_code: string;
}

export interface ProfileResponse {
  roll_no: string;
  cgpa?: number;
  fee_outstanding?: number;
  overall_attendance_pct?: number;
}

export interface DashboardResponse {
  profile?: ProfileResponse;
  timetable?: Array<{
    day_of_week: string;
    time_slot?: string;
    course_title: string;
    course_code: string;
    room_no: string;
    faculty_name: string;
    slot_type?: string;
  }>;
}

export interface BackendMessageResponse {
  message_id: string;
  conversation_id: string;
  sender_role: string;
  content: string;
  category?: string;
  source_agent?: string;
  citations: Array<{
    title: string;
    clause: string;
    effective_date: string;
    summary?: string;
  }>;
  structured_card?: unknown;
  is_distress: boolean;
  suggested_follow_ups?: string[];
  llm_provider?: string;
  model_used?: string;
  used_fallback?: boolean;
  routed_by?: "rules" | "classifier" | "gemini" | "classifier_pipeline_test" | string | null;
  redirect_path?: string;
  action?: {
    type: string;
    label: string;
    target: string;
    route?: string;
  };
  created_at: string;
}

class VigbotApiClient {
  private token: string | null = null;
  private activeConversationId: string | null = null;
  private wakeListeners: Set<(waking: boolean) => void> = new Set();
  private waking = false;

  constructor() {
    if (typeof window !== "undefined") {
      this.token = (localStorage.getItem("vigbot_token") || localStorage.getItem("agent65_token"));
      this.activeConversationId = (localStorage.getItem("vigbot_conv_id") || localStorage.getItem("agent65_conv_id"));
    }
  }

  subscribeServerWake(listener: (waking: boolean) => void): () => void {
    this.wakeListeners.add(listener);
    listener(this.waking);
    return () => {
      this.wakeListeners.delete(listener);
    };
  }

  private setServerWaking(state: boolean) {
    if (this.waking === state) return;
    this.waking = state;
    this.wakeListeners.forEach((cb) => {
      try {
        cb(state);
      } catch {
        // ignore listener errors
      }
    });
  }

  private async fetchWithRetry(
    url: string,
    init: RequestInit = {},
    opts: { retries?: number; initialTimeoutMs?: number; retryTimeoutMs?: number } = {}
  ): Promise<Response> {
    const retries = opts.retries ?? 2;
    const initialTimeoutMs = opts.initialTimeoutMs ?? 8000;
    const retryTimeoutMs = opts.retryTimeoutMs ?? 25000;
    let lastError: unknown = null;

    for (let attempt = 0; attempt <= retries; attempt++) {
      const timeoutMs = attempt === 0 ? initialTimeoutMs : retryTimeoutMs;
      const slowWakeTimer =
        attempt === 0 && typeof window !== "undefined"
          ? window.setTimeout(() => this.setServerWaking(true), 3000)
          : undefined;
      try {
        const resp = await fetch(url, {
          ...init,
          signal: init.signal ?? AbortSignal.timeout(timeoutMs),
        });
        if (slowWakeTimer) clearTimeout(slowWakeTimer);
        if (resp.status >= 502 && resp.status <= 504 && attempt < retries) {
          this.setServerWaking(true);
          await new Promise((r) => setTimeout(r, 700 * (attempt + 1)));
          continue;
        }
        this.setServerWaking(false);
        return resp;
      } catch (err) {
        if (slowWakeTimer) clearTimeout(slowWakeTimer);
        lastError = err;
        if (attempt < retries) {
          this.setServerWaking(true);
          await new Promise((r) => setTimeout(r, 800 * (attempt + 1)));
          continue;
        }
      }
    }
    this.setServerWaking(false);
    throw lastError instanceof Error ? lastError : new Error("Request failed");
  }

  async warmUp(): Promise<boolean> {
    try {
      const resp = await this.fetchWithRetry(
        `${BACKEND_BASE_URL}/health`,
        { method: "GET" },
        { retries: 1, initialTimeoutMs: 6000, retryTimeoutMs: 25000 }
      );
      return resp.ok;
    } catch {
      return false;
    }
  }

  setToken(token: string, refreshToken?: string) {
    this.token = token;
    if (typeof window !== "undefined") {
      localStorage.setItem("vigbot_token", token);
      if (refreshToken) {
        localStorage.setItem("vigbot_refresh_token", refreshToken);
      }
    }
    setStudentSessionCookie(token).catch(() => {});
  }

  getToken(): string | null {
    if (!this.token && typeof window !== "undefined") {
      this.token = (localStorage.getItem("vigbot_token") || localStorage.getItem("agent65_token"));
    }
    return this.token;
  }

  async login(username: string, password: string): Promise<BackendTokenResponse | null> {
    try {
      const resp = await this.fetchWithRetry(
        `${BACKEND_BASE_URL}/auth/login`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username, password }),
        },
        { retries: 2, initialTimeoutMs: 10000, retryTimeoutMs: 25000 }
      );
      if (!resp.ok) {
        const errJson = await resp.json().catch(() => null);
        const detail = errJson?.detail || "Invalid credentials.";
        throw new Error(detail);
      }
      const data: BackendTokenResponse = await resp.json();
      this.setToken(data.access_token, data.refresh_token);
      // Reset active conversation ID so the new student gets their own conversation
      this.activeConversationId = null;
      if (typeof window !== "undefined") {
        localStorage.removeItem("vigbot_conv_id");
        localStorage.removeItem("agent65_conv_id");
        localStorage.setItem("vigbot_active_student", data.roll_no || username.toUpperCase().trim());
      }
      return data;
    } catch (e: unknown) {
      if (e instanceof Error && e.message && !e.message.includes("fetch") && !e.message.includes("timeout") && e.name !== "TimeoutError" && e.name !== "AbortError") {
        throw e;
      }
      console.warn("Backend unavailable during login, falling back to local mode:", e);
      return null;
    }
  }

  async refreshAccessToken(): Promise<string | null> {
    if (typeof window === "undefined") return null;
    const refreshToken = localStorage.getItem("vigbot_refresh_token");
    if (!refreshToken) return null;
    try {
      const resp = await this.fetchWithRetry(
        `${BACKEND_BASE_URL}/auth/refresh`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: refreshToken }),
        },
        { retries: 1, initialTimeoutMs: 6000, retryTimeoutMs: 15000 }
      );
      if (!resp.ok) {
        this.clearLocalSession();
        return null;
      }
      const data: BackendTokenResponse = await resp.json();
      this.setToken(data.access_token, data.refresh_token);
      return data.access_token;
    } catch {
      return null;
    }
  }

  private clearLocalSession() {
    this.token = null;
    this.activeConversationId = null;
    if (typeof window !== "undefined") {
      localStorage.removeItem("vigbot_token");
      localStorage.removeItem("agent65_token");
      localStorage.removeItem("vigbot_refresh_token");
      localStorage.removeItem("vigbot_conv_id");
      localStorage.removeItem("agent65_conv_id");
      localStorage.removeItem("vigbot_active_student");
      localStorage.removeItem("agent65_active_student");
    }
  }

  logout() {
    const token = this.getToken();
    const refreshToken = typeof window !== "undefined" ? localStorage.getItem("vigbot_refresh_token") : null;
    if (token || refreshToken) {
      fetch(`${BACKEND_BASE_URL}/auth/logout`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: refreshToken ? JSON.stringify({ refresh_token: refreshToken }) : undefined,
      }).catch(() => {});
    }
    this.clearLocalSession();
    clearSessionCookies().catch(() => {});
  }

  async ensureAuthenticated(): Promise<string | null> {
    const token = this.getToken();
    if (token) return token;
    return await this.refreshAccessToken();
  }

  async getProfile(): Promise<ProfileResponse | null> {
    let token = await this.ensureAuthenticated();
    if (!token) return null;
    try {
      let resp = await this.fetchWithRetry(
        `${BACKEND_BASE_URL}/me`,
        { headers: { Authorization: `Bearer ${token}` } },
        { retries: 1, initialTimeoutMs: 7000, retryTimeoutMs: 25000 }
      );
      if (resp.status === 401) {
        this.token = null;
        token = await this.refreshAccessToken();
        if (token) {
          resp = await this.fetchWithRetry(
            `${BACKEND_BASE_URL}/me`,
            { headers: { Authorization: `Bearer ${token}` } },
            { retries: 1, initialTimeoutMs: 7000, retryTimeoutMs: 20000 }
          );
        }
      }
      if (!resp.ok) return null;
      return await resp.json();
    } catch {
      return null;
    }
  }

  async getDashboard(): Promise<DashboardResponse | null> {
    let token = await this.ensureAuthenticated();
    if (!token) return null;
    try {
      let resp = await this.fetchWithRetry(
        `${BACKEND_BASE_URL}/student/dashboard`,
        { headers: { Authorization: `Bearer ${token}` } },
        { retries: 2, initialTimeoutMs: 8000, retryTimeoutMs: 25000 }
      );
      if (resp.status === 401) {
        this.token = null;
        token = await this.refreshAccessToken();
        if (token) {
          resp = await this.fetchWithRetry(
            `${BACKEND_BASE_URL}/student/dashboard`,
            { headers: { Authorization: `Bearer ${token}` } },
            { retries: 1, initialTimeoutMs: 8000, retryTimeoutMs: 25000 }
          );
        }
      }
      if (!resp.ok) return null;
      return await resp.json();
    } catch {
      return null;
    }
  }

  async getOrCreateConversation(forceNew: boolean = false): Promise<string> {
    if (!forceNew && this.activeConversationId) return this.activeConversationId;
    if (!forceNew && typeof window !== "undefined") {
      const stored = localStorage.getItem("vigbot_conv_id") || localStorage.getItem("agent65_conv_id");
      if (stored) {
        this.activeConversationId = stored;
        return stored;
      }
    }

    const token = await this.ensureAuthenticated();
    if (token) {
      try {
        const resp = await this.fetchWithRetry(
          `${BACKEND_BASE_URL}/conversations`,
          {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              Authorization: `Bearer ${token}`
            },
            body: JSON.stringify({ title: "Helpdesk Session" }),
          },
          { retries: 2, initialTimeoutMs: 8000, retryTimeoutMs: 25000 }
        );
        if (resp.ok) {
          const conv = await resp.json();
          this.activeConversationId = conv.conversation_id;
          if (typeof window !== "undefined") {
            localStorage.setItem("vigbot_conv_id", conv.conversation_id);
          }
          return conv.conversation_id;
        }
      } catch (e) {
        console.warn("Could not create conversation on backend:", e);
      }
    }
    return "local-conversation-session";
  }

  async sendMessage(
    content: string,
    language: string = "en",
    selectedModel: "3B" | "8B" = "8B"
  ): Promise<BackendMessageResponse | null> {
    let token = await this.ensureAuthenticated();
    let convId = await this.getOrCreateConversation();

    if (!token || convId === "local-conversation-session") {
      return null;
    }

    try {
      let resp = await this.fetchWithRetry(
        `${BACKEND_BASE_URL}/conversations/${convId}/messages`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`
          },
          body: JSON.stringify({ content, language, selected_model: selectedModel }),
        },
        { retries: 1, initialTimeoutMs: 12000, retryTimeoutMs: 30000 }
      );

      // Self-healing: if conversation expired/reset on backend (404) or access token expired (401 -> refresh)
      if (resp.status === 404 || resp.status === 401) {
        console.info("[VIGBOT] Stale conversation or expired access token, attempting refresh...");
        this.activeConversationId = null;
        if (typeof window !== "undefined") {
          localStorage.removeItem("vigbot_conv_id");
          localStorage.removeItem("agent65_conv_id");
        }
        if (resp.status === 401) {
          token = await this.refreshAccessToken();
          if (!token) return null;
        }
        convId = await this.getOrCreateConversation(true);
        if (convId === "local-conversation-session") return null;

        resp = await this.fetchWithRetry(
          `${BACKEND_BASE_URL}/conversations/${convId}/messages`,
          {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              Authorization: `Bearer ${token}`
            },
            body: JSON.stringify({ content, language, selected_model: selectedModel }),
          },
          { retries: 1, initialTimeoutMs: 12000, retryTimeoutMs: 30000 }
        );
      }

      if (!resp.ok) {
        const errorBody = await resp.text().catch(() => "");
        console.error(`[VIGBOT] Backend returned HTTP ${resp.status}`, errorBody);
        return null;
      }
      return await resp.json();
    } catch (e) {
      console.warn("[VIGBOT] Backend call failed:", e);
      return null;
    }
  }

  async createServiceRequest(category: string, title: string, description: string): Promise<unknown | null> {
    let token = await this.ensureAuthenticated();
    if (!token) return null;
    try {
      let resp = await fetch(`${BACKEND_BASE_URL}/service-requests`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`
        },
        body: JSON.stringify({ category, title, description }),
      });
      if (resp.status === 401) {
        this.token = null;
        token = await this.refreshAccessToken();
        if (token) {
          resp = await fetch(`${BACKEND_BASE_URL}/service-requests`, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              Authorization: `Bearer ${token}`
            },
            body: JSON.stringify({ category, title, description }),
          });
        }
      }
      if (resp.ok) return await resp.json();
    } catch (e) {
      console.warn("Could not post service request to backend:", e);
    }
    return null;
  }

  async sendFeedback(
    conversationId: string | null | undefined,
    messageId: string | null | undefined,
    rating: "up" | "down",
    comment?: string,
    messagesContext?: Array<{ role: string; content: string }>,
    responseText?: string
  ): Promise<{ status: string; saved_for_training: boolean; rating: string; message: string } | null> {
    const token = await this.ensureAuthenticated();
    if (!token) return null;
    try {
      const convId = conversationId || this.activeConversationId || "local-conversation-session";
      const msgId = messageId || `msg-${Date.now()}`;
      const resp = await fetch(
        `${BACKEND_BASE_URL}/conversations/${convId}/messages/${msgId}/feedback`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`
          },
          body: JSON.stringify({
            rating,
            comment,
            messages: messagesContext,
            response_text: responseText,
          }),
        }
      );
      if (resp.ok) {
        return await resp.json();
      }
    } catch (e) {
      console.warn("[VIGBOT] Feedback submission failed:", e);
    }
    return null;
  }
}

export const apiClient = new VigbotApiClient();
