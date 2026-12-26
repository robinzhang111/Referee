from fastapi import APIRouter

from app.api import analysis, clips, matches, media, referees, reviews, system, tags
from app.api import reports
from app.api import stats
from app.api import agent_eval


router = APIRouter(prefix="/api")
router.include_router(system.router)
router.include_router(matches.router)
router.include_router(media.router)
router.include_router(analysis.router)
router.include_router(clips.router)
router.include_router(reviews.router)
router.include_router(referees.router)
router.include_router(tags.router)
router.include_router(stats.router)
router.include_router(reports.router)
router.include_router(agent_eval.router)
