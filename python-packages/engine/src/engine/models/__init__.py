"""ORM models for Tride.

Importing from `engine.models` (or `engine.models.<aggregate>`) registers
each table on `Base.metadata`. Alembic's env.py imports this package so every
model participates in autogeneration.
"""

from engine.models.access_group import AccessGroup, AccessGroupMember, GroupConnection
from engine.models.app_setting import AppSetting
from engine.models.base import Base
from engine.models.ticket_source import TicketSource
from engine.models.ticket_text import TicketChunk, TicketText
from engine.models.card import Card, CardConnection, CardReader
from engine.models.chat_stop_request import ChatStopRequest
from engine.models.chat import Chat
from engine.models.chat_message import ChatMessage, ChatMessageRole
from engine.models.chunk import Chunk
from engine.models.connected_account import ConnectedAccount
from engine.models.connected_source import ConnectedSource, ConnectedSourceItem
from engine.models.document_metadata import DocumentMetadata
from engine.models.embedding_state import (
    ChunkVector,
    EmbeddingSet,
    EmbeddingState,
    TicketChunkVector,
)
from engine.models.file import File
from engine.models.file_access import FileAccess
from engine.models.file_note import FileNote
from engine.models.folder import Folder
from engine.models.job import Job
from engine.models.model_usage import ModelUsage
from engine.models.oauth import (
    OAuthAccessToken,
    OAuthAuthorizationCode,
    OAuthAuthorizationRequest,
    OAuthClient,
    OAuthRefreshToken,
)
from engine.models.suggested_update import SuggestedUpdate, SuggestedUpdateStatus
from engine.models.project import Project
from engine.models.project_brief import ProjectBrief
from engine.models.project_change import ProjectChange
from engine.models.project_member import ProjectMember, ProjectRole
from engine.models.saved_model_choice import SavedModelChoice
from engine.models.store import Store
from engine.models.store_file import StoreFile, StoreFileStatus
from engine.models.user import User
from engine.models.user_identity import UserIdentity

__all__ = [
    "SavedModelChoice",
    "TicketChunk",
    "TicketSource",
    "TicketText",
    "AccessGroup",
    "AccessGroupMember",
    "GroupConnection",
    "AppSetting",
    "Base",
    "Card",
    "CardConnection",
    "CardReader",
    "Chat",
    "ChatStopRequest",
    "ChatMessage",
    "ChatMessageRole",
    "Chunk",
    "ConnectedAccount",
    "ConnectedSource",
    "ConnectedSourceItem",
    "DocumentMetadata",
    "ChunkVector",
    "EmbeddingSet",
    "EmbeddingState",
    "TicketChunkVector",
    "File",
    "FileAccess",
    "FileNote",
    "Folder",
    "Job",
    "ModelUsage",
    "OAuthAccessToken",
    "OAuthAuthorizationCode",
    "OAuthAuthorizationRequest",
    "OAuthClient",
    "OAuthRefreshToken",
    "SuggestedUpdate",
    "SuggestedUpdateStatus",
    "Project",
    "ProjectBrief",
    "ProjectChange",
    "ProjectMember",
    "ProjectRole",
    "Store",
    "StoreFile",
    "StoreFileStatus",
    "User",
    "UserIdentity",
]
