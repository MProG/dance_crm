from fastapi import APIRouter

from dance_crm.config import get_settings
from dance_crm.schemas import MetaResponse
from dance_crm.security import CurrentUser

router = APIRouter(prefix="/api/v1", tags=["meta"])


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/meta", response_model=MetaResponse)
async def meta(current_user: CurrentUser) -> MetaResponse:
    settings = get_settings()
    return MetaResponse(
        currency=settings.currency,
        timezone=settings.app_timezone,
        duration_options_minutes=[60, 120],
        client_statuses=["active", "inactive"],
        absence_reasons=[None, "valid", "invalid"],
    )
