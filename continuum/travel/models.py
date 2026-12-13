from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Role = Literal["calendar", "messenger", "researcher", "browser"]

ROLE_TOOLS: dict[str, list[str]] = {
    "calendar": ["calendar_free_days", "post", "ask_agent", "ask_user", "finish"],
    "messenger": ["message_contact", "wait_reply", "post", "ask_agent", "ask_user", "finish"],
    "researcher": ["web_search", "post", "ask_agent", "ask_user", "finish"],
    "browser": ["browse", "web_search", "post", "ask_agent", "ask_user", "finish"],
}

ROLE_ICON = {"calendar": "📅", "messenger": "💬", "researcher": "🔎", "browser": "🚗", "coordinator": "🔗"}


class JobSpec(BaseModel):
    id: str = Field(description="short snake_case id, unique in the plan, e.g. calendar, friend, car")
    role: Role
    goal: str = Field(description="what this agent must achieve, self-contained")
    needs: list[str] = Field(default_factory=list, description="board keys this agent waits for before starting")
    provides: list[str] = Field(default_factory=list, description="board keys this agent must post")


class Derived(BaseModel):
    key: str
    op: Literal["intersect_days"] = "intersect_days"
    inputs: list[str]


class PlanOut(BaseModel):
    request_type: str = Field(description="snake_case family of request, stable across similar requests")
    ack: str = Field(description="one short line to the owner describing the plan")
    jobs: list[JobSpec] = Field(default_factory=list)
    derived: list[Derived] = Field(default_factory=list)


class FrontOut(BaseModel):
    intent: Literal["new_request", "answer", "remember", "status", "chitchat"]
    answer: str | None = None
    memory_key: str | None = Field(None, description="for remember: short snake_case key")
    memory_text: str | None = Field(None, description="for remember: the preference in one sentence")
    reply: str | None = Field(None, description="for chitchat only")


ToolName = Literal[
    "calendar_free_days", "web_search", "browse", "message_contact", "wait_reply",
    "post", "ask_agent", "ask_user", "finish",
]


class Step(BaseModel):
    thought: str = Field(description="at most 2 sentences")
    tool: ToolName
    args: dict[str, Any] = Field(default_factory=dict)


class AgentReply(BaseModel):
    answer: str


class Report(BaseModel):
    text: str = Field(description="the final chat reply to the owner, plain text, <= 900 chars")


class Lesson(BaseModel):
    playbook: list[str] = Field(description="the full updated playbook for this request type, <= 8 short lines")
    changes: list[str] = Field(description="what changed vs the previous playbook and the trace evidence for it")
