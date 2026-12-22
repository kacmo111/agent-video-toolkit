import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    allowed_origins: tuple[str, ...]
    sample_glb_path: Path
    external_3d_api_url: str
    external_3d_api_key: str


def get_settings() -> Settings:
    raw_origins = os.getenv(
        "ALLOWED_ORIGINS",
        "http://127.0.0.1:4173,http://localhost:5173",
    )
    origins = tuple(
        origin.strip().rstrip("/")
        for origin in raw_origins.split(",")
        if origin.strip()
    )

    project_root = Path(__file__).resolve().parent.parent.parent
    default_sample = project_root / "meshy-replica" / "public" / "samples" / "demo.glb"
    sample_glb_path = Path(
        os.getenv("SAMPLE_GLB_PATH", str(default_sample))
    ).expanduser().resolve()

    return Settings(
        allowed_origins=origins,
        sample_glb_path=sample_glb_path,
        external_3d_api_url=os.getenv("EXTERNAL_3D_API_URL", "").strip(),
        external_3d_api_key=os.getenv("EXTERNAL_3D_API_KEY", "").strip(),
    )
