from api.routers.projects.chats import router as chats_router
from api.routers.projects.crud import router as crud_router
from api.routers.projects.files import router as files_router
from api.routers.projects.folders import router as folders_router
from api.routers.projects.members import router as members_router
from api.routers.projects.proposals import router as proposals_router
from api.routers.projects.search import router as search_router

__all__ = [
    "chats_router",
    "crud_router",
    "files_router",
    "folders_router",
    "members_router",
    "proposals_router",
    "search_router",
]
