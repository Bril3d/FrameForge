from fastapi import APIRouter

from app.api.analyses import analyses_router, project_analyses_router
from app.api.assets import assets_router, project_assets_router
from app.api.builds import builds_router, generation_builds_router, project_builds_router
from app.api.evaluations import evaluations_router
from app.api.generations import generations_router, project_generations_router
from app.api.health import router as health_router
from app.api.jobs import jobs_router, project_jobs_router
from app.api.projects import auth_router, projects_router
from app.api.workflows import project_workflows_router, workflows_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(projects_router)
api_router.include_router(assets_router)
api_router.include_router(project_assets_router)
api_router.include_router(analyses_router)
api_router.include_router(project_analyses_router)
api_router.include_router(generations_router)
api_router.include_router(project_generations_router)
api_router.include_router(builds_router)
api_router.include_router(project_builds_router)
api_router.include_router(generation_builds_router)
api_router.include_router(workflows_router)
api_router.include_router(project_workflows_router)
api_router.include_router(jobs_router)
api_router.include_router(project_jobs_router)
api_router.include_router(evaluations_router)
