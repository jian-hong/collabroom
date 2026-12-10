"""Pydantic request and response schemas for collabroom REST endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class CreateRoomRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    display_name: str = Field(min_length=1, max_length=40)


class JoinRoomRequest(BaseModel):
    invite_code: str = Field(min_length=4, max_length=16)
    display_name: str = Field(min_length=1, max_length=40)


class UpdateLifecycleRequest(BaseModel):
    lifecycle: Literal["open", "locked", "archived"]


class UpdateScratchpadRequest(BaseModel):
    content: str = Field(default="", max_length=200_000)


class SendPromptRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    ask_ai: bool = False
