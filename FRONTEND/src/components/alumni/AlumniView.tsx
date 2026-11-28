"use client";

import { useState, useEffect } from "react";
import { Users, Briefcase, Building, MessageCircle, Loader2, AlertCircle, CheckCircle2 } from "lucide-react";
import { getAlumniMentors } from "@/actions/alumni";

export function AlumniView() {
  const [mentors, setMentors] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [requestedIds, setRequestedIds] = useState<Record<string | number, boolean>>({});

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    getAlumniMentors()
      .then((rows) => {
        if (!cancelled) setMentors(Array.isArray(rows) ? rows : []);
      })
      .catch(() => {
        if (!cancelled) setError("Unable to load alumni mentors right now.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold tracking-tight">Alumni Mentorship Network</h2>
        <p className="text-muted-foreground">Connect with graduates for career guidance.</p>
      </div>

      {error && (
        <div role="alert" className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-12 text-muted-foreground gap-2 text-sm">
          <Loader2 className="h-4 w-4 animate-spin" />
          <span>Loading alumni mentors…</span>
        </div>
      ) : mentors.length === 0 ? (
        <div className="rounded-xl border border-dashed border-border bg-muted/30 p-10 text-center text-sm text-muted-foreground">
          No alumni mentors available right now. Check back soon.
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {mentors.map((mentor) => {
            const isRequested = Boolean(requestedIds[mentor.id]);
            return (
              <div key={mentor.id} className="rounded-xl border bg-card text-card-foreground shadow-sm p-6 flex flex-col items-center text-center space-y-4">
                <div className="h-16 w-16 rounded-full bg-slate-100 flex items-center justify-center">
                  <Users className="h-8 w-8 text-slate-400" />
                </div>
                <div>
                  <h3 className="font-semibold text-lg">{mentor.name}</h3>
                  <div className="flex items-center justify-center gap-1 text-sm text-muted-foreground mt-1">
                    <Briefcase className="h-4 w-4" />
                    <span>{mentor.role}</span>
                  </div>
                  <div className="flex items-center justify-center gap-1 text-sm text-muted-foreground">
                    <Building className="h-4 w-4" />
                    <span>{mentor.company}</span>
                  </div>
                </div>
                <button
                  type="button"
                  disabled={!mentor.available_for_chat || isRequested}
                  onClick={() => setRequestedIds((prev) => ({ ...prev, [mentor.id]: true }))}
                  className={`w-full flex items-center justify-center gap-2 py-2 rounded-lg text-sm font-medium transition-colors ${
                    isRequested
                      ? "bg-emerald-50 text-emerald-700 border border-emerald-200 cursor-default"
                      : mentor.available_for_chat
                      ? "bg-primary text-primary-foreground hover:bg-primary/90 cursor-pointer"
                      : "bg-muted text-muted-foreground cursor-not-allowed"
                  }`}
                >
                  {isRequested ? (
                    <><CheckCircle2 className="h-4 w-4" /> Request Sent</>
                  ) : (
                    <><MessageCircle className="h-4 w-4" /> {mentor.available_for_chat ? "Request Chat" : "Currently Unavailable"}</>
                  )}
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
