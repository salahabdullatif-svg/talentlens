"""Gap analysis and talent-pool intelligence (Section 3.8). Computed locally, no AI."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response

from .. import audit
from ..jobs import exports, insights
from ..state import EngineState
from .deps import engine

router = APIRouter()


@router.get("/insights/heatmap")
def heatmap_overview(pool_id: str | None = None, state: EngineState = Depends(engine)) -> dict:
    return {"items": insights.heatmap_overview(state.db, pool_id)}


@router.get("/jobs/{job_id}/heatmap")
def heatmap(job_id: str, pool_id: str | None = None, state: EngineState = Depends(engine)) -> dict:
    return insights.gap_heatmap(state.db, job_id, pool_id)


@router.get("/jobs/{job_id}/recommendations")
def recommendations(
    job_id: str, pool_id: str | None = None, state: EngineState = Depends(engine)
) -> dict[str, Any]:
    blind = state.settings().blind_mode
    return insights.recommendations(state.db, job_id, blind=blind, pool_id=pool_id)


@router.get("/insights/pool")
def pool(pool_id: str | None = None, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return insights.pool_analytics(state.db, pool_id, lang=state.settings().language)


@router.get("/insights/skills-trend")
def trend(days: int = insights.TREND_DAYS, state: EngineState = Depends(engine)) -> dict:
    days = max(30, min(days, 730))
    return insights.skills_trend(state.db, days=days, lang=state.settings().language)


@router.get("/insights/report.xlsx")
def report(pool_id: str | None = None, state: EngineState = Depends(engine)) -> Response:
    language = state.settings().language
    data = exports.insights_xlsx(
        insights.heatmap_overview(state.db, pool_id),
        insights.pool_analytics(state.db, pool_id, lang=language),
        insights.skills_trend(state.db, lang=language),
        language,
    )
    audit.record(state.db, "insights.exported", entity_type="pool", entity_id=pool_id or "all")
    return Response(data, media_type=exports.XLSX,
                    headers={"Content-Disposition": 'attachment; filename="talent-insights.xlsx"'})  # fmt: skip
