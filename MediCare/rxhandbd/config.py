import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent

DEFAULT_ENSEMBLE_FILENAMES = (
    "best_model.pt",
    "serescrnn_f1.pt",
    "serescrnn_lstm_f2.pt",
    "hybrid64_f3.pt",
    "hybrid64_lstm_f4.pt",
)
DEFAULT_ENSEMBLE_WEIGHTS = (0.10, 0.20, 0.20, 0.26, 0.24)


def _first_existing_dir(candidates: Sequence[Optional[Path]]) -> Optional[Path]:
    for cand in candidates:
        if cand is not None and cand.is_dir():
            return cand
    return None


def _first_existing_file(candidates: Sequence[Optional[Path]]) -> Optional[Path]:
    for cand in candidates:
        if cand is not None and cand.is_file():
            return cand
    return None


def resolve_checkpoints_dir(explicit: Optional[Path] = None) -> Path:
    """Locate the checkpoints directory across explicit args, env vars, package assets, or repo root."""
    env_ckpt = os.environ.get("RXHANDBD_CHECKPOINTS_DIR", "").strip()
    env_home = os.environ.get("RXHANDBD_HOME", "").strip()
    candidates = [
        Path(explicit) if explicit else None,
        Path(env_ckpt) if env_ckpt else None,
        Path(env_home) / "checkpoints" if env_home else None,
        PACKAGE_DIR / "assets" / "checkpoints",
        REPO_ROOT / "checkpoints",
        Path.cwd() / "checkpoints",
    ]
    found = _first_existing_dir(candidates)
    return found if found is not None else (REPO_ROOT / "checkpoints")


def resolve_db_path(explicit: Optional[Path] = None) -> Path:
    """Locate bd_medicines.sqlite across explicit args, env vars, package assets, or repo root."""
    env_db = os.environ.get("RXHANDBD_DB_PATH", "").strip()
    env_home = os.environ.get("RXHANDBD_HOME", "").strip()
    candidates = [
        Path(explicit) if explicit else None,
        Path(env_db) if env_db else None,
        Path(env_home) / "data" / "bd_medicines.sqlite" if env_home else None,
        PACKAGE_DIR / "assets" / "bd_medicines.sqlite",
        REPO_ROOT / "data" / "bd_medicines.sqlite",
        Path.cwd() / "data" / "bd_medicines.sqlite",
    ]
    found = _first_existing_file(candidates)
    return found if found is not None else (REPO_ROOT / "data" / "bd_medicines.sqlite")


@dataclass
class EngineConfig:
    """Configuration for RxEngine OCR, medicine verification, and optional Gemini reading."""

    checkpoints_dir: Optional[Path] = None
    checkpoint_paths: Optional[Sequence[Path]] = None
    weights: Optional[Sequence[float]] = None
    charset_path: Optional[Path] = None
    vocab_path: Optional[Path] = None
    lm_path: Optional[Path] = None
    db_path: Optional[Path] = None
    enable_remote_apis: bool = True
    http_timeout: float = 1.2
    beam_width: int = 20
    use_lexicon: bool = False
    min_lexicon_score: float = 89.0
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash"
    custom_lexicon: Optional[Sequence[str]] = None

    def resolved_checkpoints_dir(self) -> Path:
        return resolve_checkpoints_dir(self.checkpoints_dir)

    def resolved_db_path(self) -> Path:
        return resolve_db_path(self.db_path)
