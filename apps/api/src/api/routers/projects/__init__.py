from api.routers.projects.crud import router as crud_router
from api.routers.projects.files import router as files_router
from api.routers.projects.members import router as members_router
from api.routers.projects.search import router as search_router

__all__ = ["crud_router", "files_router", "members_router", "search_router"]
