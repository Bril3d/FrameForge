from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID

from app.domain.analyses import VisionAnalysisBundle
from app.domain.design_spec import DesignSpec

GENERATION_PROMPT_VERSION = "phase6-v1"
GENERATOR_VERSION = "frameforge-renderer-1.0.0"


class DesignSpecGenerationError(Exception):
    """Typed generation failure raised by DesignSpec providers."""

    def __init__(self, message: str, *, error_code: str = "generation_failed") -> None:
        super().__init__(message)
        self.error_code = error_code


@dataclass(frozen=True)
class GenerationContext:
    """Bounded multimodal and Vision inputs supplied to a DesignSpec provider."""

    project_id: UUID
    project_name: str
    asset_id: UUID
    asset_mime_type: str
    image_bytes: bytes
    vision_bundle: VisionAnalysisBundle
    refinement_prompt: str | None = None
    previous_spec: dict[str, object] | None = None


@dataclass(frozen=True)
class GenerationProviderResult:
    """Validated DesignSpec plus provenance, repair trace, and usage metadata."""

    spec: DesignSpec
    provider_name: str
    model_version: str
    prompt_version: str
    repair_iterations: int
    clarification_notes: list[str] = field(default_factory=list)
    token_usage: dict[str, int] = field(default_factory=dict)
    latency_ms: int = 0


class DesignSpecGeneratorPort(Protocol):
    """Port implemented by Gemini and deterministic test DesignSpec providers."""

    async def generate_design_spec(self, context: GenerationContext) -> GenerationProviderResult:
        """Infer a strictly validated DesignSpec from a screenshot and Vision observations."""
        ...
