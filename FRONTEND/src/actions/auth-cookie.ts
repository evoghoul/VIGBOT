"use server";

import { cookies } from "next/headers";
import { ADMIN_COOKIE, STUDENT_COOKIE } from "../lib/server-auth";

export async function setStudentSessionCookie(token: string) {
  if (!token) return;
  const store = await cookies();
  store.set(STUDENT_COOKIE, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge: 60 * 60 * 24,
  });
}

export async function clearSessionCookies() {
  const store = await cookies();
  store.delete(STUDENT_COOKIE);
  store.delete(ADMIN_COOKIE);
}
