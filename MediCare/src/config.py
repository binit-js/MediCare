import os
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = Path(os.environ.get("RXHANDBD_DATA_DIR", PROJECT_ROOT / "data" / "RxHandBD-ML"))
CHECKPOINTS_DIR = PROJECT_ROOT / "checkpoints"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"


@dataclass
class TrainConfig:
    data_dir: Path = DEFAULT_DATA_DIR
    img_height: int = 48
    img_width: int = 224
    batch_size: int = 48
    epochs: int = 28
    lr: float = 1.5e-3
    weight_decay: float = 1e-4
    val_ratio: float = 0.08
    seed: int = 42
    hidden_size: int = 160
    dropout: float = 0.25
    ema_decay: float = 0.995
    num_threads: int = 10
