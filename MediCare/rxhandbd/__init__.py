"""
RxHandBD-ML Engine: Drop-in handwritten prescription OCR and medicine verification engine.
"""

from .config import EngineConfig
from .engine import RxEngine
from .recognizer import PrescriptionRecognizer
from .verify import MedicineVerifier

__version__ = "2.0.0"

__all__ = [
    "__version__",
    "RxEngine",
    "EngineConfig",
    "PrescriptionRecognizer",
    "MedicineVerifier",
]
