# HUMAN_TODO — Action Items Requiring Human Judgment or Credentials

Items collected during automated hardening of VIGBOT on branch `fix/vigbot-hardening`.
No secret values are printed below.

---

## CRITICAL (Security & Credentials)

1. **Rotate Leaked Neon Postgres Credentials & Clean Git History**
   - **Where found:** Git commit `09754f96` (`archive/neon_and_skill_configs/root.env.local`, later deleted in commit `e32e7b8` but still present in Git history).
   - **What leaked:** Both `DATABASE_URL` and `DATABASE_URL_UNPOOLED` Postgres connection strings with embedded password.
   - **Action needed:**
     1. In the Neon Console, rotate/reset the database role password for this project immediately and update `.env`, Render (`DATABASE_URL`), and Vercel env vars.
     2. Optionally purge `archive/neon_and_skill_configs/root.env.local` from Git history using `git filter-repo` (coordinate with collaborators first).

2. **Set Production Environment Variables on Render & Vercel**
   - Generate a cryptographically random `SECRET_KEY` (>= 32 bytes, e.g. `python -c "import secrets; print(secrets.token_urlsafe(48))"`).
   - Set `ENVIRONMENT=production` on Render backend so production security enforcement (strong `SECRET_KEY`, disabled demo `student123`/`admin123`, disabled `/docs` & `/openapi.json`, disabled auto-seeding) is active.
   - Configure strong hashed admin credentials (`ADMIN_USERNAME` / `ADMIN_PASSWORD_HASH`) in Render env / database instead of default `admin`/`admin123`.
   - Restrict `FRONTEND_ORIGINS` strictly to your exact Vercel domain(s) (e.g., `["https://your-app.vercel.app"]`).

---

## SAFETY-CRITICAL (Distress & Helplines)

3. **Verify Campus Counselor, Helpline Numbers & Placeholder Contacts**
   - **Where found:**
     - `BACKEND/app/tools/distress_tool.py` (contains placeholder-looking campus contact `+91-98765-43210`, unverified Vandrevala string `+91-9999-666-555`, National Tele-MANAS `14416`, and `Room 102, Student Activity Building`).
     - `FRONTEND/src/components/distress/DistressSupportOverlay.tsx` (lists `Dr. Ananya Roy`, `Health Block Room 104`, Kiran hotline `tel:18005990019`, and mentor contacts).
     - `BACKEND/app/agent/universal_nlu.py` (lists `Student Counseling Center: Room C-402, Admin Block (Mon-Sat 09:00 AM - 05:00 PM)`).
   - **Action needed:** Confirm the real VFSTR Vadlamudi 24/7 Campus Wellness Center phone number, resolve the 3-way location conflict (`Room 102 Student Activity Building` vs `Health Block Room 104` vs `Room C-402 Admin Block`), verify Student Counselor name/hours, and confirm official helpline numbers (`14416` / `1800-599-0019` / Vandrevala) before next deployment.

---

## INSTITUTIONAL FACTS TO VERIFY

4. **Resolve Hardcoded Lost ID Card Fee & Office Location Discrepancy**
   - `BACKEND/app/tools/services_tool.py` states ID card replacement costs **Rs. 150** at Admin Block Ground Floor Room G-04.
   - `BACKEND/app/agent/universal_nlu.py` states Duplicate ID Card fee is **₹200** at **Admin Office Room 104** (1 working day SLA).
   - `administrative_procedures` in `database/vigbot.db` and `BACKEND/app/agent/feedback_remediator.py` state replacement costs **₹100** at **H-Block Ground Floor Administrative Office (Room H-G04)** with Hostel Warden + Chief Warden signatures (3 working days SLA).
   - Confirm the official VFSTR current fee, processing SLA, and counter location (leaving live strings untouched until confirmed so existing workflows are preserved).

5. **Verify Academic Calendar, Mess, Shuttle & Condonation Fee Dates/Amounts**
   - Review dates/fees in `database/vigbot.db` (`library_operating_hours`, `hostels`, `hostel_bus_schedules`, `administrative_procedures`, `policies`, `circulars`) and `BACKEND/app/agent/universal_nlu.py` (currently lists July 2026 – Jan 2027 dates and Rs. 500/course, Rs. 2,000 cap at PNB Vadlamudi).
