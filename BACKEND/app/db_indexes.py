"""
Shared secondary performance index definitions (BACKEND/app/db_indexes.py).
Single source of truth used by Alembic migration 0002, Postgres db_init, and SQLite auxiliary init.
"""

from typing import List, Set, Tuple

# Format: (index_name, table_name, columns)
PERFORMANCE_INDEXES: List[Tuple[str, str, Tuple[str, ...]]] = [
    ("idx_students_user_id", "students", ("user_id",)),
    ("idx_students_roll_no", "students", ("roll_no",)),
    ("idx_students_student_id", "students", ("student_id",)),
    ("idx_attendance_student_id", "attendance", ("student_id",)),
    ("idx_marks_student_id", "marks", ("student_id",)),
    ("idx_fees_student_id", "fees", ("student_id",)),
    ("idx_exams_student_date", "exams", ("student_id", "exam_date")),
    ("idx_timetable_student", "timetable", ("student_id",)),
    ("idx_library_lended_student_status", "library_lended_books", ("student_id", "status")),
    ("idx_conversations_student_updated", "conversations", ("student_id", "updated_at")),
    ("idx_messages_conv_created", "messages", ("conversation_id", "created_at")),
    ("idx_msg_feedback_conv_created", "message_feedback", ("conversation_id", "created_at")),
    ("idx_msg_feedback_student", "message_feedback", ("student_id",)),
    ("idx_service_requests_student_created", "service_requests", ("student_id", "created_at")),
    ("idx_bookings_student_date", "bookings", ("student_id", "date")),
    ("idx_hostel_requests_student_created", "hostel_requests", ("student_id", "created_at")),
    ("idx_lost_and_found_student_date", "lost_and_found", ("student_id", "date_posted")),
    ("idx_lost_and_found_status", "lost_and_found", ("status", "date_posted")),
    ("idx_event_reg_student", "event_registrations", ("student_id", "status")),
    ("idx_marketplace_student_created", "marketplace_listings", ("student_id", "created_at")),
    ("idx_remediations_status_created", "learned_query_remediations", ("status", "created_at")),
    ("idx_analytics_daily_stat_date", "analytics_daily", ("stat_date", "intent_category")),
    ("idx_crisis_student_status", "crisis_escalations", ("student_id", "status")),
    ("idx_gemini_usage_created", "gemini_usage_log", ("created_at",)),
]


def ensure_indexes_for_tables(cursor_or_conn, existing_tables: Set[str]) -> None:
    """Creates missing performance indexes for whichever tables already exist in the target DB."""
    for idx_name, table_name, cols in PERFORMANCE_INDEXES:
        if table_name not in existing_tables:
            continue
        col_list = ", ".join(cols)
        try:
            cursor_or_conn.execute(f"CREATE INDEX IF NOT EXISTS {idx_name} ON {table_name} ({col_list})")
        except Exception:
            # Skip safely if a partial legacy schema differs in an optional column
            pass
