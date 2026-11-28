import { cookies } from "next/headers";

export const STUDENT_COOKIE = "vigbot_student_token";
export const ADMIN_COOKIE = "vigbot_admin_token";

export async function getCookieToken(cookieName: string): Promise<string | null> {
  try {
    const store = await cookies();
    return store.get(cookieName)?.value || null;
  } catch {
    return null;
  }
}

export async function getBearerHeaders(cookieName: string): Promise<Record<string, string>> {
  const token = await getCookieToken(cookieName);
  return token ? { Authorization: `Bearer ${token}` } : {};
}
