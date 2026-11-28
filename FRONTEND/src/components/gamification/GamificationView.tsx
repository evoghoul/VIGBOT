"use client";

import { useState, useEffect } from "react";
import { Trophy, Medal, Star, Loader2, AlertCircle } from "lucide-react";
import { getGamificationData } from "@/actions/gamification";
import { useStudent } from "@/context/StudentContext";

export function GamificationView() {
  const { studentData } = useStudent();
  const studentId = studentData?.profile?.id;
  const [data, setData] = useState<{ points: number; badges: any[] }>({ points: 0, badges: [] });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!studentId) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    getGamificationData(studentId)
      .then((res) => {
        if (!cancelled && res) setData(res);
      })
      .catch(() => {
        if (!cancelled) setError("Unable to load rewards data right now.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [studentId]);

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold tracking-tight">Gamification & Rewards</h2>
        <p className="text-muted-foreground">Your campus activity points and badges.</p>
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
          <span>Loading points and badges…</span>
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-xl border bg-card text-card-foreground shadow-sm p-6 flex flex-col items-center justify-center space-y-2">
            <Trophy className="h-12 w-12 text-yellow-500" />
            <h3 className="text-xl font-semibold">Total Points</h3>
            <p className="text-4xl font-bold text-primary">{data.points}</p>
          </div>

          <div className="rounded-xl border bg-card text-card-foreground shadow-sm p-6">
            <h3 className="text-lg font-semibold mb-4 flex items-center gap-2">
              <Medal className="h-5 w-5 text-indigo-500" />
              Earned Badges
            </h3>
            <div className="flex flex-wrap gap-2">
              {data.badges.length > 0 ? (
                data.badges.map((badge, idx) => (
                  <div key={idx} className="flex items-center gap-2 bg-indigo-50 text-indigo-700 px-3 py-1.5 rounded-full text-sm font-medium" title={badge.description}>
                    <Star className="h-4 w-4" />
                    {typeof badge === "string" ? badge : badge.name}
                  </div>
                ))
              ) : (
                <p className="text-sm text-muted-foreground">No badges earned yet.</p>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
