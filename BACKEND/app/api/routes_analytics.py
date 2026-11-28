from fastapi import APIRouter, Query
from typing import List
from app.models.schemas import DailyAnalyticsItem
from app.database import DataRepository

router = APIRouter(prefix="/analytics", tags=["Query Pattern Analytics (Step 10)"])

@router.get("/daily", response_model=List[DailyAnalyticsItem])
def get_daily_analytics(
    limit: int = Query(default=90, ge=1, le=365),
    offset: int = Query(default=0, ge=0),
):
    """
    Returns aggregated daily query patterns by topic and intent.
    Strict privacy rule: Contains ZERO student names, roll numbers, or raw messages.
    """
    summary = DataRepository.get_analytics_summary(limit=limit, offset=offset)
    return [DailyAnalyticsItem(**item) for item in summary]
