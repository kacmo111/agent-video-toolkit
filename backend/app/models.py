from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, computed_field, field_validator, model_validator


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

    @field_validator("mode", mode="before")
    @classmethod
    def normalize_mode(cls, value: object) -> object:
        if isinstance(value, str):
            aliases = {
                "text": GenerationMode.TEXT_TO_3D.value,
                "text-to-3d": GenerationMode.TEXT_TO_3D.value,
                "image": GenerationMode.IMAGE_TO_3D.value,
                "image-to-3d": GenerationMode.IMAGE_TO_3D.value,
            }
            normalized = value.strip().lower()
            if normalized in aliases:
                return aliases[normalized]
        return value

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str) -> str:
        value = value.strip()
        if len(value) > 700:
            raise ValueError("prompt must be at most 700 characters")
        return value

    @model_validator(mode="after")
    def validate_mode_payload(self) -> "CreateJobRequest":
        if self.mode == GenerationMode.TEXT_TO_3D and not self.prompt:
            raise ValueError("prompt is required for text-to-3d")
        return self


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
    modelUrl: str | None = None

    @computed_field
    @property
    def createdAt(self) -> int:
        return int(self.created_at.timestamp() * 1000)

    @computed_field
    @property
    def updatedAt(self) -> int:
        return int(self.updated_at.timestamp() * 1000)
