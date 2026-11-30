"""API routes, one module per area."""

from . import admin, chat, memories, prompts, settings, study

ROUTERS = [chat.router, memories.router, settings.router, prompts.router, study.router, admin.router]
