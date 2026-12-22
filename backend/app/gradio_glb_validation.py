import re
from pathlib import Path


GLB_MAGIC = b"glTF"
GLB_HEADER_BYTES = 12
SAFE_JOB_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def validate_glb(path: Path) -> bool:
    try:
        if not path.is_file():
            return False
        if path.stat().st_size < GLB_HEADER_BYTES:
            return False
        with path.open("rb") as source:
            return source.read(4) == GLB_MAGIC
    except OSError:
        return False


def remove_invalid_glb(path: Path) -> None:
    for candidate in (path, path.with_suffix(".glb.part")):
        try:
            if candidate.exists() or candidate.is_symlink():
                candidate.unlink()
        except OSError:
            pass


def remove_job_cache(cache_dir: Path, job_id: str) -> None:
    """Remove only cache files owned by one job, never leaving cache_dir."""
    if not job_id or not SAFE_JOB_ID.fullmatch(job_id):
        return
    try:
        root = cache_dir.resolve()
        if not root.is_dir():
            return
    except OSError:
        return

    candidates = [root / f"{job_id}.glb", root / f"{job_id}.glb.part"]
    try:
        candidates.extend(root.glob(f"{job_id}.*.part"))
    except OSError:
        pass

    for candidate in candidates:
        try:
            if candidate.parent.resolve() != root:
                continue
            if candidate.is_file() or candidate.is_symlink():
                candidate.unlink()
        except OSError:
            pass


def atomically_copy_validated_glb(source: Path, target: Path) -> Path:
    part = target.with_suffix(".glb.part")
    remove_invalid_glb(part)
    remove_invalid_glb(target)

    if not source.is_file() or source.stat().st_size <= 0:
        raise ValueError("GLB source is empty or missing")

    import shutil

    try:
        shutil.copyfile(source, part)
        if part.stat().st_size <= 0 or not validate_glb(part):
            raise ValueError("Downloaded file is not a valid glTF binary")

        part.replace(target)
        if not validate_glb(target):
            remove_invalid_glb(target)
            raise ValueError("Cached GLB failed final validation")
        return target
    finally:
        try:
            if part.exists() or part.is_symlink():
                part.unlink()
        except OSError:
            pass
