from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class GenerationMode(str, Enum):
    TEXT_TO_3D = "text-to-3d"
    IMAGE_TO_3D = "image-to-3d"


class JobStatus(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
    CANCELLED = "cancelled"


class CreateJobRequest(BaseModel):
    mode: GenerationMode
    prompt: str = Field(default="", max_length=700)
    quality: Literal["draft", "standard", "high"] = "standard"
    style: Literal["realistic", "stylized", "low-poly"] = "stylized"
    image_base64: str | None = Field(default=None, max_length=14_000_000)

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str) -> str:
        value = value.strip()
        if len(value) > 700:
            raise ValueError("prompt must be at most 700 characters")
        return value


class JobAsset(BaseModel):
    glb_url: str


class GenerationJob(BaseModel):
    id: str
    created_at: datetime
    updated_at: datetime
    mode: GenerationMode
    prompt: str
    quality: Literal["draft", "standard", "high"]
    style: Literal["realistic", "stylized", "low-poly"]
    status: JobStatus
    progress: int = Field(ge=0, le=100)
    asset: JobAsset | None = None
    error: str | None = None
    error_code: str | None = None
