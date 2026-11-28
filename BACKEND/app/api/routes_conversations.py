from fastapi import APIRouter, HTTPException, Depends, Query, status, BackgroundTasks
from typing import List
import os
import json
import logging
import datetime

logger = logging.getLogger(__name__)

from app.models.schemas import (
    ConversationCreate,
    ConversationResponse,
    ConversationDetailResponse,
    MessageCreate,
    MessageResponse,
    MessageFeedbackCreate,
    MessageFeedbackResponse
)
from app.database import DataRepository, DatabaseSession
from app.security import get_current_student
from app.agent.orchestrator import VIGBOTOrchestrator

router = APIRouter(prefix="/conversations", tags=["Conversations & Helpdesk Chat"])

@router.post("", response_model=ConversationResponse)
def create_conversation(
    req: ConversationCreate,
    current_student: dict = Depends(get_current_student)
):
    session = DatabaseSession(student_id=current_student["student_id"], user_id=current_student["user_id"])
    new_conv = DataRepository.create_conversation(session, req.title)
    return ConversationResponse(**new_conv)

@router.get("", response_model=List[ConversationResponse])
def list_my_conversations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_student: dict = Depends(get_current_student),
):
    session = DatabaseSession(student_id=current_student["student_id"], user_id=current_student["user_id"])
    convs = DataRepository.list_conversations(session, limit=limit, offset=offset)
    return [ConversationResponse(**c) for c in convs]

@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: str,
    current_student: dict = Depends(get_current_student)
):
    session = DatabaseSession(student_id=current_student["student_id"], user_id=current_student["user_id"])
    conv = DataRepository.get_conversation(session, conversation_id)
    if not conv:
        # Row-level check: Return 404/403 if it does not belong to the student
        raise HTTPException(status_code=404, detail="Conversation not found or access denied.")

    messages = DataRepository.get_conversation_messages(session, conversation_id)
    return ConversationDetailResponse(
        **conv,
        messages=[MessageResponse(**m) for m in messages]
    )

@router.post("/{conversation_id}/messages", response_model=MessageResponse)
def send_message(
    conversation_id: str,
    msg: MessageCreate,
    current_student: dict = Depends(get_current_student)
):
    session = DatabaseSession(student_id=current_student["student_id"], user_id=current_student["user_id"])
    session._resolved_id = current_student["student_id"]
    conv = DataRepository.get_conversation(session, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found or access denied.")

    try:
        agent_response = VIGBOTOrchestrator.process_message(
            session=session,
            conversation_id=conversation_id,
            user_message=msg.content,
            language=msg.language or "en",
            selected_model=msg.selected_model or "8B",
            verified_conv=conv
        )
    except Exception as exc:
        logger.exception("VIGBOT message processing failed for conversation %s", conversation_id)
        # Return a graceful fallback response instead of a 500 crash
        import uuid, datetime
        fallback_response = {
            "message_id": f"msg-err-{uuid.uuid4().hex[:8]}",
            "conversation_id": conversation_id,
            "sender_role": "VIGBOT",
            "content": (
                "I'm sorry, I ran into a temporary issue processing your request. "
                "Please try again in a moment. If the problem persists, try refreshing the page."
            ),
            "category": "GENERAL",
            "source_agent": "VIGBOT (Error Recovery)",
            "citations": [],
            "structured_card": None,
            "is_distress": False,
            "suggested_follow_ups": [],
            "llm_provider": "fallback",
            "model_used": "error-recovery",
            "used_fallback": True,
            "routed_by": "rules",
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat()
        }
        return MessageResponse(**fallback_response)
    return MessageResponse(**agent_response)

@router.post("/{conversation_id}/messages/{message_id}/feedback", response_model=MessageFeedbackResponse)
def submit_message_feedback(
    conversation_id: str,
    message_id: str,
    fb: MessageFeedbackCreate,
    background_tasks: BackgroundTasks,
    current_student: dict = Depends(get_current_student)
):
    session = DatabaseSession(student_id=current_student["student_id"], user_id=current_student["user_id"])

    # Enforce strict RLAC ownership on conversation before recording or auditing feedback
    conv = DataRepository.get_conversation(session, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # 1. Record feedback in database
    feedback_record = DataRepository.record_message_feedback(
        session=session,
        conversation_id=conversation_id,
        message_id=message_id,
        rating=fb.rating,
        comment=fb.comment
    )

    saved_for_training = False

    # Extract conversation messages and target turn
    history = []
    try:
        history = DataRepository.get_conversation_messages(session, conversation_id)
    except Exception as e:
        logger.warning(f"Could not fetch conversation messages: {e}")

    assistant_response = ""
    student_query = ""
    verified_turn = False

    if history:
        # Always trust verified persisted conversation turns rather than client-supplied history
        verified_turn = True
        target_idx = -1
        for idx, m in enumerate(history):
            if m.get("message_id") == message_id:
                target_idx = idx
                break
        if target_idx != -1:
            assistant_response = history[target_idx].get("content", "")
            # Find closest preceding student query
            for m in reversed(history[:target_idx]):
                if m.get("sender_role") == "STUDENT":
                    student_query = m.get("content", "")
                    break
        else:
            assistant_response = history[-1].get("content", "")
            for m in reversed(history):
                if m.get("sender_role") == "STUDENT":
                    student_query = m.get("content", "")
                    break
    elif fb.messages:
        # Unpersisted / synthetic client messages: never auto-activate any derived rule
        verified_turn = False
        for m in reversed(fb.messages[-10:]):
            if m.get("role") in ("user", "student") and not student_query:
                student_query = str(m.get("content", ""))[:1000]
            if m.get("role") in ("assistant", "bot") and not assistant_response:
                assistant_response = str(m.get("content", ""))[:2000]
        if not assistant_response and fb.response_text:
            assistant_response = fb.response_text[:2000]

    known_names = [current_student.get("full_name")] if current_student.get("full_name") else None

    # 2. When rating is "down" (disliked): Trigger Gemini Background Auditor for Intent-Output Mismatch
    if fb.rating.lower() in ["down", "thumbs_down", "thumbsdown", "-1", "negative"]:
        from app.agent.feedback_remediator import FeedbackRemediationService
        fb_id = (feedback_record.get("feedback_id") if feedback_record else None) or f"fb-{message_id}"

        background_tasks.add_task(
            FeedbackRemediationService.evaluate_and_remediate,
            feedback_id=fb_id,
            conversation_id=conversation_id,
            user_query=student_query or "helpdesk inquiry",
            bot_output=assistant_response or "helpdesk response",
            student_comment=fb.comment,
            history=history,
            verified_turn=verified_turn,
            known_names=known_names
        )
        logger.info("Scheduled background feedback audit for message_id=%s", message_id)

        return MessageFeedbackResponse(
            status="success",
            saved_for_training=False,
            rating=fb.rating,
            message="Feedback recorded. Cognitive auditor initiated in background."
        )

    # 3. When rating is "up" (thumbs up), store ONLY this specific conversation turn to train the local AI model
    if fb.rating.lower() in ["up", "thumbs_up", "thumbsup", "1", "positive"]:
        try:
            from app.agent.feedback_remediator import FeedbackRemediationService

            system_content = (
                "You are VIGBOT, a university helpdesk AI assistant grounded in official university records."
            )

            prompt_msgs = [{"role": "system", "content": system_content}]
            assistant_response = ""

            if history:
                target_idx = -1
                for idx, m in enumerate(history):
                    if m.get("message_id") == message_id:
                        target_idx = idx
                        break

                if target_idx != -1:
                    for m in history[:target_idx]:
                        role = "user" if m.get("sender_role") == "STUDENT" else "assistant"
                        prompt_msgs.append({"role": role, "content": m.get("content", "")})
                    assistant_response = history[target_idx].get("content", "")
                else:
                    for m in history[:-1]:
                        role = "user" if m.get("sender_role") == "STUDENT" else "assistant"
                        prompt_msgs.append({"role": role, "content": m.get("content", "")})
                    if history:
                        assistant_response = history[-1].get("content", "")
            elif fb.messages:
                for m in fb.messages[-10:]:
                    prompt_msgs.append({"role": str(m.get("role", "user")), "content": str(m.get("content", ""))[:1500]})
                if fb.messages and fb.messages[-1].get("role") == "assistant":
                    assistant_response = str(fb.messages[-1].get("content", ""))[:2000]
                elif fb.response_text:
                    assistant_response = fb.response_text[:2000]

            if assistant_response:
                import hashlib

                if not prompt_msgs or prompt_msgs[-1].get("role") != "assistant":
                    prompt_msgs.append({"role": "assistant", "content": assistant_response})

                raw_sid = current_student.get("student_id") or "anonymous"
                anonymized_sid = "stu_" + hashlib.sha256(raw_sid.encode()).hexdigest()[:10]

                scrubbed_msgs = []
                for m in prompt_msgs:
                    role = m.get("role", "user")
                    txt = FeedbackRemediationService.redact_pii_for_audit(
                        m.get("content", ""), known_names=known_names
                    )
                    scrubbed_msgs.append({"role": role, "content": txt})
                scrubbed_response = FeedbackRemediationService.redact_pii_for_audit(
                    assistant_response, known_names=known_names
                )

                quarantine_entry = {
                    "messages": scrubbed_msgs,
                    "model_response": scrubbed_response,
                    "rating": "thumbs_up",
                    "anonymized_id": anonymized_sid,
                    "status": "pending_curation",
                    "pii_scrubbed": True,
                    "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()
                }

                quarantine_file = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "feedback_quarantine.jsonl"))
                with open(quarantine_file, "a", encoding="utf-8") as f:
                    f.write(json.dumps(quarantine_entry, ensure_ascii=False) + "\n")
                saved_for_training = True
                logger.info("Appended approved thumbs_up conversation turn %s to feedback_quarantine.jsonl (PII scrubbed)", message_id)
        except Exception as err:
            logger.error("Failed to append to feedback_quarantine.jsonl: %s", err)

    if saved_for_training:
        return MessageFeedbackResponse(
            status="success",
            saved_for_training=True,
            rating=fb.rating,
            message="Conversation turn quarantined and queued for active-learning review."
        )
    else:
        return MessageFeedbackResponse(
            status="success",
            saved_for_training=False,
            rating=fb.rating,
            message="Feedback recorded. Thank you for helping improve VIGBOT."
        )

