"""Gestion du stockage compatible environnement local et serverless (Vercel /tmp)."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(tempfile.gettempdir()) / "plateforme_sante_data"


def is_serverless() -> bool:
    """Retourne True sur Vercel / AWS Lambda ou si le dossier data du projet est en lecture seule."""
    if os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        return True
    try:
        return not os.access(PROJECT_ROOT / "data", os.W_OK)
    except OSError:
        return True


def writable_path(source_path: Path, seed_from_source: bool = True) -> Path:
    """Retourne `source_path` en local, ou une copie éphémère dans `/tmp` sur Vercel."""
    if not is_serverless():
        return source_path
    try:
        rel = source_path.resolve().relative_to(PROJECT_ROOT)
    except ValueError:
        rel = Path(source_path.name)
    target = TMP_ROOT / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if seed_from_source and not target.exists() and source_path.exists():
        shutil.copy2(source_path, target)
    return target


def writable_dir(source_dir: Path, seed_files: tuple[str, ...] = ()) -> Path:
    """Retourne `source_dir` en local, ou un dossier éphémère initialisé dans `/tmp` sur Vercel."""
    if not is_serverless():
        return source_dir
    try:
        rel = source_dir.resolve().relative_to(PROJECT_ROOT)
    except ValueError:
        rel = Path(source_dir.name)
    target = TMP_ROOT / rel
    target.mkdir(parents=True, exist_ok=True)
    for fname in seed_files:
        src = source_dir / fname
        dst = target / fname
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)
    return target
