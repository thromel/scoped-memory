"""API routes, one module per area."""

from . import chat, memories, prompts, scope, settings, study

ROUTERS = [chat.router, memories.router, settings.router, prompts.router, study.router, scope.router]
