import argparse
import json
from pathlib import Path
from typing import List

from rxhandbd.config import DEFAULT_ENSEMBLE_FILENAMES, DEFAULT_ENSEMBLE_WEIGHTS
from rxhandbd.recognizer import PrescriptionRecognizer
from src.config import CHECKPOINTS_DIR

DEFAULT_ENSEMBLE_CKPTS = [CHECKPOINTS_DIR / name for name in DEFAULT_ENSEMBLE_FILENAMES]

__all__ = [
    "DEFAULT_ENSEMBLE_CKPTS",
    "DEFAULT_ENSEMBLE_WEIGHTS",
    "PrescriptionRecognizer",
]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Predict medicine text using the 5-model multi-resolution CRNN ensemble"
    )
    parser.add_argument("inputs", nargs="+", help="Image file(s) or directory")
    parser.add_argument(
        "--checkpoints",
        type=Path,
        nargs="+",
        default=None,
        help="Optional explicit checkpoint list (defaults to 5-model ensemble)",
    )
    parser.add_argument("--beam-width", type=int, default=25)
    parser.add_argument(
        "--lexicon",
        action="store_true",
        help="Enable training-lexicon rescoring & fuzzy snap for known medicine names",
    )
    args = parser.parse_args()

    recognizer = PrescriptionRecognizer(
        checkpoint_paths=args.checkpoints,
        checkpoints_dir=CHECKPOINTS_DIR,
    )

    files: List[Path] = []
    for p_str in args.inputs:
        p = Path(p_str)
        if p.is_dir():
            for ext in ("*.jpg", "*.jpeg", "*.png", "*.bmp"):
                files.extend(sorted(p.glob(ext)))
        else:
            files.append(p)

    for fp in files:
        res = recognizer.predict_image(
            str(fp), beam_width=args.beam_width, use_lexicon=args.lexicon
        )
        print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
