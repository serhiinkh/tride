from api.routers.projects.brief import router as brief_router
from api.routers.projects.changes import router as changes_router
from api.routers.projects.chats import router as chats_router
from api.routers.projects.connected_sources import (
    callback_router as connected_sources_callback_router,
)
from api.routers.projects.connected_sources import router as connected_sources_router
from api.routers.projects.crud import router as crud_router
from api.routers.projects.file_notes import router as file_notes_router
from api.routers.projects.files import router as files_router
from api.routers.projects.folders import router as folders_router
from api.routers.projects.jira import router as jira_router
from api.routers.projects.members import router as members_router
from api.routers.projects.suggested_updates import router as suggested_updates_router
from api.routers.projects.search import router as search_router

__all__ = [
    "brief_router",
    "changes_router",
    "chats_router",
    "connected_sources_callback_router",
    "connected_sources_router",
    "crud_router",
    "file_notes_router",
    "files_router",
    "folders_router",
    "jira_router",
    "members_router",
    "suggested_updates_router",
    "search_router",
]
