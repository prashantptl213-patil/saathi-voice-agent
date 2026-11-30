"""Shared database handles.

Always go through the module (`storage.db.add_note(...)`) instead of importing the objects, so tests can swap
them with a temp database in one place.
"""
from backend.core.config import settings
from backend.storage.conversations import ConversationStore
from backend.storage.store import Store

db = Store(settings.db_path)                                      # notes, reminders, lists, memory, push
chats = ConversationStore(settings.db_path, settings.timezone)   # conversations and messages
