from fastapi import APIRouter, Depends

from app.api.v1.endpoints import evaluations, pools, resumes, search
from app.core.auth import get_current_user

api_router = APIRouter(dependencies=[Depends(get_current_user)])

api_router.include_router(pools.router, prefix="/pools", tags=["Talent Pools"])
api_router.include_router(resumes.router, prefix="/pools", tags=["Resumes & Ingestion"])
api_router.include_router(resumes.router, prefix="/resumes", tags=["Resumes"])
api_router.include_router(search.router, prefix="/pools", tags=["Semantic Search"])
api_router.include_router(evaluations.router, prefix="/pools", tags=["Comparative Evaluations"])
