import React, { useEffect, useState } from "react";
import { GraduationCap, TrendingUp, BookOpen, AlertCircle, Loader2 } from "lucide-react";
import { getAcademicRecords } from "@/actions/academic";
import { useStudent } from "@/context/StudentContext";

export const GradesView = () => {
  const { studentData } = useStudent();
  const studentId = studentData?.profile?.id;
  const [records, setRecords] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!studentId) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    const fetchRecords = async () => {
      setLoading(true);
      setError(null);
      try {
        const res = await getAcademicRecords(studentId);
        if (!cancelled) {
          if (res.success) {
            setRecords((res.data as any[]) || []);
          } else {
            setError("Unable to load academic records right now.");
          }
        }
      } catch {
        if (!cancelled) setError("Unable to reach academic records service.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    fetchRecords();
    return () => { cancelled = true; };
  }, [studentId]);

  const latestCgpa = records.length > 0 ? records[records.length - 1].cgpa : 0.0;
  const totalCredits = records.length > 0 ? records[records.length - 1].credits_completed : 0;

  return (
    <div className="space-y-6 animate-in fade-in zoom-in-95 duration-300">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-bold tracking-tight">Academic Progress</h2>
          <p className="text-sm text-muted-foreground">Track your CGPA, credits, and semester results.</p>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="rounded-xl border border-border bg-card p-6 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-emerald-100 p-2 text-emerald-600">
              <GraduationCap className="h-5 w-5" />
            </div>
            <div>
              <p className="text-sm font-medium text-muted-foreground">Current CGPA</p>
              <h3 className="text-2xl font-bold">{latestCgpa.toFixed(2)}</h3>
            </div>
          </div>
        </div>
        <div className="rounded-xl border border-border bg-card p-6 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-blue-100 p-2 text-blue-600">
              <BookOpen className="h-5 w-5" />
            </div>
            <div>
              <p className="text-sm font-medium text-muted-foreground">Credits Completed</p>
              <h3 className="text-2xl font-bold">{totalCredits} / 160</h3>
            </div>
          </div>
        </div>
        <div className="rounded-xl border border-border bg-card p-6 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-violet-100 p-2 text-violet-600">
              <TrendingUp className="h-5 w-5" />
            </div>
            <div>
              <p className="text-sm font-medium text-muted-foreground">Academic Standing</p>
              <h3 className="text-xl font-bold text-emerald-600">Excellent</h3>
            </div>
          </div>
        </div>
      </div>

      {error && (
        <div role="alert" className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="rounded-xl border border-border bg-card shadow-sm overflow-hidden">
        <div className="border-b border-border bg-muted/30 px-6 py-4">
          <h3 className="font-semibold text-foreground">Semester Breakdown</h3>
        </div>
        <div className="p-0 overflow-x-auto">
          {loading ? (
            <div className="flex items-center justify-center py-10 text-muted-foreground gap-2 text-sm">
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>Loading semester grades…</span>
            </div>
          ) : (
            <table className="w-full min-w-[420px] text-left text-sm">
              <thead className="bg-muted/50 text-muted-foreground">
                <tr>
                  <th className="px-6 py-3 font-medium">Semester</th>
                  <th className="px-6 py-3 font-medium">Credits Earned</th>
                  <th className="px-6 py-3 font-medium">CGPA</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {records.length > 0 ? (
                  records.map((r) => (
                    <tr key={r.id ?? r.semester} className="hover:bg-muted/30 transition-colors">
                      <td className="px-6 py-4 font-medium">Semester {r.semester}</td>
                      <td className="px-6 py-4">{r.credits_completed}</td>
                      <td className="px-6 py-4 font-semibold">{Number(r.cgpa || 0).toFixed(2)}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={3} className="px-6 py-8 text-center text-muted-foreground">
                      No academic records found.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
};
