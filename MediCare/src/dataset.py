import collections
import random
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import torch
import torch.nn.functional as F
from torch.utils.data import Dataset
from torchvision.transforms import InterpolationMode, RandomPerspective
from torchvision.transforms import functional as TF

from src.charset import Charset, normalize_label
from src.preprocess import load_and_preprocess


def create_train_val_split(
    df: pd.DataFrame,
    val_ratio: float = 0.08,
    seed: int = 42,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Create a hybrid validation split containing both unseen words (~50% of val)
    and seen words (~50% of val), while keeping rare characters in train.
    """
    rng = random.Random(seed)
    texts = [normalize_label(t) for t in df["Text"].tolist()]
    char_counts = collections.Counter("".join(texts))
    rare_chars = {c for c, cnt in char_counts.items() if cnt <= 3}

    word_to_indices: Dict[str, List[int]] = collections.defaultdict(list)
    for idx, text in enumerate(texts):
        word_to_indices[text].append(idx)

    total_val_target = max(100, int(round(len(df) * val_ratio)))
    unseen_val_target = total_val_target // 2

    # Eligible words for unseen holdout: no rare characters, 1..6 samples
    eligible_unseen_words = [
        w
        for w, idxs in word_to_indices.items()
        if len(idxs) <= 6 and not any(c in rare_chars for c in w)
    ]
    rng.shuffle(eligible_unseen_words)

    val_indices = set()
    held_out_words = set()
    for w in eligible_unseen_words:
        if len(val_indices) >= unseen_val_target:
            break
        val_indices.update(word_to_indices[w])
        held_out_words.add(w)

    # Remaining val slots from words with >= 2 samples so at least 1 remains in train
    seen_candidates = []
    for w, idxs in word_to_indices.items():
        if w in held_out_words or len(idxs) < 2:
            continue
        idxs_copy = list(idxs)
        rng.shuffle(idxs_copy)
        # Keep at least one instance (and any rare-char safety) in train
        seen_candidates.extend(idxs_copy[1:])

    rng.shuffle(seen_candidates)
    needed_seen = max(0, total_val_target - len(val_indices))
    val_indices.update(seen_candidates[:needed_seen])

    all_indices = list(range(len(df)))
    train_indices = [i for i in all_indices if i not in val_indices]
    val_list = sorted(val_indices)

    return df.iloc[train_indices].reset_index(drop=True), df.iloc[val_list].reset_index(drop=True)


def load_cached_images(
    df: pd.DataFrame,
    img_dir: Path,
    img_height: int,
    img_width: int,
    cache_path: Optional[Path] = None,
) -> np.ndarray:
    """Load preprocessed uint8 (N, H, W) images, using an npz cache when available."""
    filenames = df["Images"].tolist()
    if cache_path is not None and cache_path.exists():
        data = np.load(cache_path, allow_pickle=False)
        if (
            data["images"].shape == (len(filenames), img_height, img_width)
            and list(data["filenames"]) == filenames
        ):
            return data["images"]

    arr = np.empty((len(filenames), img_height, img_width), dtype=np.uint8)
    for i, fname in enumerate(filenames):
        arr[i] = load_and_preprocess(str(img_dir / fname), out_size=(img_height, img_width))

    if cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(cache_path, images=arr, filenames=np.array(filenames))
    return arr


def augment_handwriting(x: torch.Tensor) -> torch.Tensor:
    """
    Apply realistic handwriting augmentations to a (1, H, W) float tensor in [0, 1],
    where ink=1.0 and background=0.0.
    """
    # 1. Mild affine warp (rotation, translation, scale, shear/slant)
    if random.random() < 0.85:
        angle = random.uniform(-3.5, 3.5)
        tx = random.uniform(-0.035, 0.035) * x.shape[2]
        ty = random.uniform(-0.04, 0.04) * x.shape[1]
        scale = random.uniform(0.90, 1.06)
        shear = [random.uniform(-10.0, 10.0), 0.0]
        x = TF.affine(
            x,
            angle=angle,
            translate=[tx, ty],
            scale=scale,
            shear=shear,
            interpolation=InterpolationMode.BILINEAR,
            fill=0.0,
        )

    # 1b. Mild non-linear perspective distortion (handwriting curve/cramping)
    if random.random() < 0.40:
        x = RandomPerspective(distortion_scale=0.10, p=1.0, fill=0.0)(x)

    # 2. Random stroke thickness (morphological dilation or mild erosion)
    r = random.random()
    if r < 0.30:
        dilated = F.max_pool2d(x.unsqueeze(0), kernel_size=3, stride=1, padding=1).squeeze(0)
        alpha = random.uniform(0.4, 0.85)
        x = (1.0 - alpha) * x + alpha * dilated
    elif r < 0.45:
        eroded = -F.max_pool2d(-x.unsqueeze(0), kernel_size=3, stride=1, padding=1).squeeze(0)
        alpha = random.uniform(0.3, 0.6)
        x = (1.0 - alpha) * x + alpha * eroded

    # 3. Mild contrast/intensity jitter and tiny noise
    if random.random() < 0.5:
        gain = random.uniform(0.82, 1.12)
        x = torch.clamp(x * gain, 0.0, 1.0)
    if random.random() < 0.3:
        noise = torch.randn_like(x) * random.uniform(0.01, 0.035)
        x = torch.clamp(x + noise, 0.0, 1.0)

    # 4. Small random ink dropout patches to encourage contextual reading
    if random.random() < 0.25:
        _, h, w = x.shape
        for _ in range(random.randint(1, 2)):
            rh = random.randint(4, 9)
            rw = random.randint(4, 10)
            y0 = random.randint(0, max(0, h - rh))
            x0 = random.randint(0, max(0, w - rw))
            x[:, y0 : y0 + rh, x0 : x0 + rw] = 0.0

    return x


class RxHandDataset(Dataset):
    def __init__(
        self,
        images: np.ndarray,
        texts: List[str],
        charset: Charset,
        augment: bool = False,
    ):
        self.images = images
        self.texts = [normalize_label(t) for t in texts]
        self.charset = charset
        self.augment = augment
        self.encoded = [torch.tensor(charset.encode(t), dtype=torch.long) for t in self.texts]

    def __len__(self) -> int:
        return len(self.images)

    def __getitem__(self, idx: int):
        img = torch.from_numpy(self.images[idx].copy()).float().unsqueeze(0) / 255.0
        if self.augment:
            img = augment_handwriting(img)
        # Normalize to [-1, 1]
        img = (img - 0.5) / 0.5
        target = self.encoded[idx]
        return img, target, len(target), self.texts[idx]


def ctc_collate_fn(batch):
    imgs, targets, lengths, texts = zip(*batch)
    imgs_tensor = torch.stack(imgs, dim=0)
    targets_cat = torch.cat(targets, dim=0)
    lengths_tensor = torch.tensor(lengths, dtype=torch.long)
    return imgs_tensor, targets_cat, lengths_tensor, list(texts)
