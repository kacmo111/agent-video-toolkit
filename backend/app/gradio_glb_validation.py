from pathlib import Path


GLB_MAGIC = b"glTF"


def validate_glb(path: Path) -> bool:
    try:
        if not path.is_file():
            return False
        if path.stat().st_size < 12:
            return False
        with path.open("rb") as source:
            return source.read(4) == GLB_MAGIC
    except OSError:
        return False


def remove_invalid_glb(path: Path) -> None:
    for candidate in (path, path.with_suffix(".glb.part")):
        try:
            if candidate.exists():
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

    shutil.copyfile(source, part)
    if not validate_glb(part):
        remove_invalid_glb(part)
        raise ValueError("Downloaded file is not a valid glTF binary")

    part.replace(target)
    if not validate_glb(target):
        remove_invalid_glb(target)
        raise ValueError("Cached GLB failed final validation")
    return target
