"""Initial baseline schema matching current runtime SQLite & Postgres tables.

Revision ID: 20261128_0001
Revises:
Create Date: 2026-11-28
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20261128_0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BASELINE_MANAGED_TABLES = [
    "gemini_usage_log",
    "system_settings",
    "learned_query_remediations",
    "fresher_faqs",
    "campus_locations",
    "faculty",
    "message_feedback",
    "analytics_daily",
    "crisis_escalations",
    "studentlife_club_application",
    "studentlife_club",
    "policies",
    "circulars",
    "broadcast_alerts",
    "campus_polls",
    "wellness_resources",
    "alumni_mentors",
    "transportation_routes",
    "library_resources",
    "marketplace_listings",
    "hostel_requests",
    "event_registrations",
    "bookings",
    "facilities",
    "lost_and_found",
    "calendar_events",
    "service_requests",
    "messages",
    "conversations",
    "fees",
    "marks",
    "attendance",
    "students",
]


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    serial_pk = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    ts_type = "TIMESTAMP" if is_pg else "TEXT"

    statements = [
        """CREATE TABLE IF NOT EXISTS students (
            student_id TEXT, user_id TEXT, roll_no TEXT, username TEXT, password_hash TEXT,
            full_name TEXT, gender TEXT, email TEXT, programme_code TEXT, programme_name TEXT,
            department_code TEXT, batch_label TEXT, section_code TEXT, current_year_of_study INTEGER,
            cgpa REAL, backlog_count INTEGER, overall_attendance_pct REAL, fee_outstanding REAL,
            mentor_name TEXT, status TEXT, semester INTEGER, class_teacher_name TEXT,
            class_teacher_phone TEXT, class_teacher_email TEXT, class_teacher_cabin TEXT,
            counsellor_name TEXT, counsellor_phone TEXT, counsellor_email TEXT, counsellor_cabin TEXT,
            mentor_phone TEXT, mentor_email TEXT, mentor_cabin TEXT, hod_name TEXT, hod_phone TEXT,
            hod_email TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS attendance (
            student_id TEXT, course_code TEXT, course_title TEXT, faculty_name TEXT,
            classes_held INTEGER, classes_attended INTEGER, current_pct REAL,
            required_pct REAL, classes_needed INTEGER, risk_level TEXT, deadline TEXT,
            recovery_possible INTEGER
        )""",
        """CREATE TABLE IF NOT EXISTS marks (
            student_id TEXT, course_code TEXT, course_title TEXT, assessment_name TEXT,
            max_marks INTEGER, obtained_marks INTEGER, percentage REAL, status TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS fees (
            student_id TEXT, academic_year TEXT, total_demand REAL, paid_amount REAL,
            outstanding_balance REAL, due_date TEXT, status TEXT,
            next_installment_amount REAL, next_installment_date TEXT, penalty_warning TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS conversations (
            conversation_id TEXT, student_id TEXT, title TEXT, status TEXT,
            context_data TEXT, created_at TEXT, updated_at TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS messages (
            message_id TEXT, conversation_id TEXT, sender_role TEXT, content TEXT,
            category TEXT, source_agent TEXT, citations TEXT, is_distress INTEGER,
            created_at TEXT, structured_card TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS service_requests (
            service_request_id TEXT, request_no TEXT, student_id TEXT, category TEXT,
            title TEXT, description TEXT, priority TEXT, status TEXT,
            assigned_office TEXT, sla_due_date TEXT, created_at TEXT, updated_at TEXT
        )""",
        f"CREATE TABLE IF NOT EXISTS calendar_events (id {serial_pk}, student_id TEXT, title TEXT, description TEXT, start_time TEXT, end_time TEXT, type TEXT, location TEXT)",
        f"CREATE TABLE IF NOT EXISTS lost_and_found (id {serial_pk}, student_id TEXT, type TEXT, title TEXT, description TEXT, tags TEXT, contact_info TEXT, status TEXT, date_posted TEXT, image_url TEXT)",
        f"CREATE TABLE IF NOT EXISTS facilities (id {serial_pk}, name TEXT, type TEXT, description TEXT, capacity INTEGER, image_url TEXT)",
        f"CREATE TABLE IF NOT EXISTS bookings (id {serial_pk}, facility_id INTEGER, student_id TEXT, date TEXT, start_time TEXT, end_time TEXT, purpose TEXT, status TEXT)",
        f"CREATE TABLE IF NOT EXISTS event_registrations (id {serial_pk}, student_id TEXT, event_name TEXT, qr_code TEXT, status TEXT)",
        f"CREATE TABLE IF NOT EXISTS hostel_requests (id {serial_pk}, student_id TEXT, type TEXT, details TEXT, status TEXT, created_at {ts_type})",
        f"CREATE TABLE IF NOT EXISTS marketplace_listings (id {serial_pk}, student_id TEXT, title TEXT, category TEXT, price REAL, status TEXT, created_at {ts_type})",
        f"CREATE TABLE IF NOT EXISTS library_resources (id {serial_pk}, title TEXT, course_code TEXT, type TEXT, link TEXT)",
        f"CREATE TABLE IF NOT EXISTS transportation_routes (id {serial_pk}, route_name TEXT, driver_name TEXT, current_location TEXT, eta_minutes INTEGER)",
        f"CREATE TABLE IF NOT EXISTS alumni_mentors (id {serial_pk}, name TEXT, company TEXT, role TEXT, available_for_chat INTEGER)",
        f"CREATE TABLE IF NOT EXISTS wellness_resources (id {serial_pk}, title TEXT, category TEXT, description TEXT)",
        f"CREATE TABLE IF NOT EXISTS campus_polls (id {serial_pk}, question TEXT, options_json TEXT, is_active INTEGER)",
        f"CREATE TABLE IF NOT EXISTS broadcast_alerts (id {serial_pk}, message TEXT, type TEXT, is_active BOOLEAN, timestamp {ts_type})",
        "CREATE TABLE IF NOT EXISTS circulars (circular_no TEXT, title TEXT, issued_date TEXT, effective_date TEXT, summary TEXT, issued_by TEXT)",
        "CREATE TABLE IF NOT EXISTS policies (policy_id TEXT, title TEXT, clause_no TEXT, effective_date TEXT, summary TEXT, authority TEXT)",
        "CREATE TABLE IF NOT EXISTS studentlife_club (club_id TEXT PRIMARY KEY, name TEXT, category TEXT, description TEXT, theme_color TEXT)",
        f"CREATE TABLE IF NOT EXISTS studentlife_club_application (id {serial_pk}, club_id TEXT, student_name TEXT, status TEXT, timestamp {ts_type}, withdrawal_reason TEXT, student_id TEXT)",
        """CREATE TABLE IF NOT EXISTS crisis_escalations (
            crisis_escalation_id TEXT PRIMARY KEY, student_id TEXT, student_name TEXT,
            roll_no TEXT, detected_at TEXT, detected_by TEXT, trigger_snippet TEXT,
            escalated_to TEXT, channel_used TEXT, status TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS analytics_daily (
            stat_date TEXT, intent_category TEXT, topic TEXT, language_code TEXT DEFAULT 'en',
            query_count INTEGER DEFAULT 1, successful_answers INTEGER DEFAULT 1,
            escalated_count INTEGER DEFAULT 0, distress_count INTEGER DEFAULT 0
        )""",
        """CREATE TABLE IF NOT EXISTS message_feedback (
            feedback_id TEXT PRIMARY KEY, message_id TEXT, conversation_id TEXT,
            student_id TEXT, rating TEXT, comment TEXT, created_at TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS faculty (
            faculty_id TEXT PRIMARY KEY, employee_no TEXT UNIQUE, name TEXT NOT NULL,
            designation TEXT NOT NULL, department TEXT NOT NULL, email TEXT NOT NULL,
            phone TEXT NOT NULL, cabin TEXT NOT NULL, role TEXT NOT NULL, office_hours TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS campus_locations (
            location_id TEXT PRIMARY KEY, room_number TEXT NOT NULL, block TEXT NOT NULL,
            floor TEXT NOT NULL, description TEXT, latitude REAL, longitude REAL,
            features TEXT, type TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS fresher_faqs (
            faq_id TEXT PRIMARY KEY, topic TEXT NOT NULL, question TEXT NOT NULL,
            answer TEXT NOT NULL, keywords TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS learned_query_remediations (
            remediation_id TEXT PRIMARY KEY, feedback_id TEXT, conversation_id TEXT,
            user_query TEXT NOT NULL, bot_output TEXT, student_comment TEXT,
            mismatch_detected BOOLEAN DEFAULT TRUE, mismatch_reason TEXT,
            intended_intent TEXT NOT NULL, remediation_type TEXT NOT NULL,
            trigger_patterns TEXT NOT NULL, target_entity TEXT, routing_action TEXT NOT NULL,
            remediation_payload TEXT, status TEXT DEFAULT 'ACTIVE', created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS system_settings (
            key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS gemini_usage_log (
            id TEXT PRIMARY KEY, endpoint TEXT NOT NULL, model TEXT NOT NULL,
            prompt_tokens INT DEFAULT 0, candidate_tokens INT DEFAULT 0,
            status_code INT NOT NULL, latency_ms INT DEFAULT 0, created_at TEXT NOT NULL
        )""",
    ]
    for stmt in statements:
        op.execute(sa.text(stmt))


def downgrade() -> None:
    for tbl in _BASELINE_MANAGED_TABLES:
        op.execute(sa.text(f"DROP TABLE IF EXISTS {tbl}"))
