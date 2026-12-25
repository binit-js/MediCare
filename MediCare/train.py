import argparse
import collections
import json
import random
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from torch.utils.data import DataLoader

from src.charset import Charset, normalize_label
from src.config import CHECKPOINTS_DIR, DEFAULT_DATA_DIR, OUTPUTS_DIR, TrainConfig
from src.dataset import (
    RxHandDataset,
    create_train_val_split,
    ctc_collate_fn,
    load_cached_images,
)
from src.decode import greedy_decode_batch
from src.metrics import compute_detailed_report
from src.model import ModelEMA, build_model


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


@torch.no_grad()
def evaluate_loader(
    model: nn.Module,
    loader: DataLoader,
    charset: Charset,
    train_vocab: set,
) -> dict:
    model.eval()
    preds, targets = [], []
    for imgs, _, _, texts in loader:
        log_probs = model(imgs)
        preds.extend(greedy_decode_batch(log_probs, charset))
        targets.extend(texts)
    return compute_detailed_report(preds, targets, train_vocab=train_vocab)


def main() -> None:
    parser = argparse.ArgumentParser(description="Train ResCRNN+CTC on RxHandBD-ML")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--epochs", type=int, default=TrainConfig.epochs)
    parser.add_argument("--batch-size", type=int, default=TrainConfig.batch_size)
    parser.add_argument("--lr", type=float, default=TrainConfig.lr)
    parser.add_argument("--hidden-size", type=int, default=TrainConfig.hidden_size)
    parser.add_argument(
        "--arch",
        type=str,
        default="rescrnn",
        choices=["rescrnn", "serescrnn", "serescrnn_lstm", "hybrid64", "hybrid64_lstm"],
    )
    parser.add_argument("--img-height", type=int, default=TrainConfig.img_height)
    parser.add_argument("--img-width", type=int, default=TrainConfig.img_width)
    parser.add_argument("--val-ratio", type=float, default=TrainConfig.val_ratio)
    parser.add_argument(
        "--clean-casing",
        action="store_true",
        help="Normalize noisy minority-lowercase train labels to canonical majority casing",
    )
    parser.add_argument("--save-name", type=str, default="best_model.pt")
    parser.add_argument("--resume", type=Path, default=None, help="Resume training from last_*.pt checkpoint")
    parser.add_argument("--num-threads", type=int, default=TrainConfig.num_threads)
    parser.add_argument("--seed", type=int, default=TrainConfig.seed)
    args = parser.parse_args()

    cfg = TrainConfig(
        data_dir=args.data_dir,
        img_height=args.img_height,
        img_width=args.img_width,
        val_ratio=args.val_ratio,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        hidden_size=args.hidden_size,
        num_threads=args.num_threads,
        seed=args.seed,
    )

    set_seed(cfg.seed)
    torch.set_num_threads(cfg.num_threads)
    CHECKPOINTS_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

    full_train_df = pd.read_csv(cfg.data_dir / "Train_Label.csv")
    full_train_df["Text"] = full_train_df["Text"].astype(str).map(normalize_label)

    charset = Charset.from_texts(full_train_df["Text"].tolist())
    charset.save(CHECKPOINTS_DIR / "charset.json")

    train_df, val_df = create_train_val_split(
        full_train_df, val_ratio=cfg.val_ratio, seed=cfg.seed
    )
    if args.clean_casing:
        by_low = collections.defaultdict(collections.Counter)
        for t in train_df["Text"].tolist():
            by_low[t.lower()][t] += 1
        canon = {}
        for low, cnt in by_low.items():
            tot = sum(cnt.values())
            caps = [(w, c) for w, c in cnt.items() if w and w[0].isupper()]
            if caps:
                best_cap, cap_cnt = max(caps, key=lambda x: x[1])
                if cap_cnt >= 0.16 * tot and (cap_cnt >= 2 or tot <= 4):
                    canon[low] = best_cap
                    continue
            canon[low] = cnt.most_common(1)[0][0]
        changed = sum(1 for t in train_df["Text"] if canon.get(t.lower(), t) != t)
        train_df["Text"] = [canon.get(t.lower(), t) for t in train_df["Text"]]
        print(f"Cleaned minority casing on {changed} train samples", flush=True)

    train_vocab = set(train_df["Text"].tolist())
    full_train_vocab = sorted(set(full_train_df["Text"].tolist()))
    with open(CHECKPOINTS_DIR / "train_vocab.json", "w", encoding="utf-8") as f:
        json.dump(full_train_vocab, f, ensure_ascii=False, indent=2)
    word_freqs = full_train_df["Text"].value_counts().to_dict()
    with open(CHECKPOINTS_DIR / "train_word_freqs.json", "w", encoding="utf-8") as f:
        json.dump(word_freqs, f, ensure_ascii=False, indent=2)

    val_seen = sum(1 for t in val_df["Text"] if t in train_vocab)
    val_unseen = len(val_df) - val_seen
    print(
        f"Dataset split: train={len(train_df)}, val={len(val_df)} "
        f"(seen={val_seen}, unseen={val_unseen}), classes={charset.num_classes}",
        flush=True,
    )

    t0 = time.time()
    all_imgs = load_cached_images(
        full_train_df,
        cfg.data_dir / "Train_Set",
        cfg.img_height,
        cfg.img_width,
        cache_path=OUTPUTS_DIR / f"cache_train_{cfg.img_height}x{cfg.img_width}.npz",
    )
    img_map = {fname: all_imgs[i] for i, fname in enumerate(full_train_df["Images"].tolist())}
    train_imgs = np.stack([img_map[f] for f in train_df["Images"].tolist()], axis=0)
    val_imgs = np.stack([img_map[f] for f in val_df["Images"].tolist()], axis=0)
    print(f"Loaded & cached {len(all_imgs)} train images in {time.time() - t0:.1f}s", flush=True)

    train_ds = RxHandDataset(train_imgs, train_df["Text"].tolist(), charset, augment=True)
    val_ds = RxHandDataset(val_imgs, val_df["Text"].tolist(), charset, augment=False)

    train_loader = DataLoader(
        train_ds,
        batch_size=cfg.batch_size,
        shuffle=True,
        num_workers=0,
        collate_fn=ctc_collate_fn,
    )
    val_loader = DataLoader(
        val_ds,
        batch_size=cfg.batch_size,
        shuffle=False,
        num_workers=0,
        collate_fn=ctc_collate_fn,
    )

    model = build_model(
        arch=args.arch,
        num_classes=charset.num_classes,
        hidden_size=cfg.hidden_size,
        dropout=cfg.dropout,
    )
    ema = ModelEMA(model, decay=cfg.ema_decay)
    criterion = nn.CTCLoss(blank=Charset.BLANK_IDX, zero_infinity=True)
    optimizer = torch.optim.AdamW(
        model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay
    )
    scheduler = torch.optim.lr_scheduler.OneCycleLR(
        optimizer,
        max_lr=cfg.lr,
        epochs=cfg.epochs,
        steps_per_epoch=len(train_loader),
        pct_start=0.12,
        div_factor=10.0,
        final_div_factor=100.0,
    )

    best_val_cer = float("inf")
    history = []
    start_epoch = 1
    stem_name = Path(args.save_name).stem
    hist_path = OUTPUTS_DIR / f"history_{stem_name}.csv"

    if args.resume is not None and args.resume.exists():
        res_ckpt = torch.load(args.resume, map_location="cpu", weights_only=False)
        model.load_state_dict(res_ckpt.get("raw_state", res_ckpt["model_state"]))
        if "ema_state" in res_ckpt:
            ema.ema.load_state_dict(res_ckpt["ema_state"])
        resumed_epoch = int(res_ckpt["epoch"])
        start_epoch = resumed_epoch + 1
        # Advance OneCycleLR to the exact step corresponding to resumed_epoch
        total_done_steps = resumed_epoch * len(train_loader)
        for _ in range(total_done_steps):
            scheduler.step()
        best_ckpt_path = CHECKPOINTS_DIR / args.save_name
        if best_ckpt_path.exists():
            best_ckpt = torch.load(best_ckpt_path, map_location="cpu", weights_only=False)
            best_val_cer = float(best_ckpt.get("val_cer", float("inf")))
        if hist_path.exists():
            history = pd.read_csv(hist_path).to_dict("records")
        print(
            f"Resumed from {args.resume} (completed epoch {resumed_epoch}, "
            f"best_val_cer={best_val_cer*100:.2f}%, next_lr={optimizer.param_groups[0]['lr']:.6f})",
            flush=True,
        )

    train_start = time.time()

    for epoch in range(start_epoch, cfg.epochs + 1):
        ep_t0 = time.time()
        model.train()
        running_loss = 0.0
        steps = 0

        for imgs, targets, target_lengths, _ in train_loader:
            optimizer.zero_grad(set_to_none=True)
            log_probs = model(imgs)
            input_lengths = torch.full(
                (imgs.size(0),), log_probs.size(0), dtype=torch.long
            )
            loss = criterion(log_probs, targets, input_lengths, target_lengths)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            optimizer.step()
            scheduler.step()
            ema.update(model)

            running_loss += float(loss.item())
            steps += 1

        avg_loss = running_loss / max(1, steps)
        raw_report = evaluate_loader(model, val_loader, charset, train_vocab)
        ema_report = evaluate_loader(ema.ema, val_loader, charset, train_vocab)

        raw_cer = raw_report["all"]["cer"]
        ema_cer = ema_report["all"]["cer"]
        use_ema = ema_cer <= raw_cer
        chosen = ema_report if use_ema else raw_report
        chosen_cer = chosen["all"]["cer"]

        ep_time = time.time() - ep_t0
        seen_acc = chosen.get("seen_words", {}).get("word_acc", 0.0)
        unseen_acc = chosen.get("unseen_words", {}).get("word_acc", 0.0)
        unseen_cer = chosen.get("unseen_words", {}).get("cer", 0.0)

        print(
            f"Epoch {epoch:02d}/{cfg.epochs:02d} ({ep_time:.1f}s) | "
            f"loss={avg_loss:.4f} | "
            f"val_cer={chosen_cer*100:.2f}% ({'EMA' if use_ema else 'RAW'}) | "
            f"val_acc={chosen['all']['word_acc']*100:.2f}% "
            f"(ci={chosen['all']['word_acc_ci']*100:.2f}%) | "
            f"seen_acc={seen_acc*100:.1f}% | unseen_acc={unseen_acc*100:.1f}% "
            f"(unseen_cer={unseen_cer*100:.2f}%)",
            flush=True,
        )

        row = {
            "epoch": epoch,
            "time_s": round(ep_time, 1),
            "train_loss": round(avg_loss, 5),
            "lr": round(optimizer.param_groups[0]["lr"], 7),
            "raw_val_cer": round(raw_cer, 5),
            "ema_val_cer": round(ema_cer, 5),
            "best_source": "ema" if use_ema else "raw",
            "val_cer": round(chosen_cer, 5),
            "val_word_acc": round(chosen["all"]["word_acc"], 5),
            "val_word_acc_ci": round(chosen["all"]["word_acc_ci"], 5),
            "val_seen_acc": round(seen_acc, 5),
            "val_unseen_acc": round(unseen_acc, 5),
            "val_unseen_cer": round(unseen_cer, 5),
        }
        history.append(row)
        stem_name = Path(args.save_name).stem
        pd.DataFrame(history).to_csv(OUTPUTS_DIR / f"history_{stem_name}.csv", index=False)

        ckpt_payload = {
            "epoch": epoch,
            "model_state": (ema.ema if use_ema else model).state_dict(),
            "raw_state": model.state_dict(),
            "ema_state": ema.ema.state_dict(),
            "val_cer": chosen_cer,
            "val_word_acc": chosen["all"]["word_acc"],
            "config": {
                "arch": args.arch,
                "img_height": cfg.img_height,
                "img_width": cfg.img_width,
                "hidden_size": cfg.hidden_size,
                "dropout": cfg.dropout,
                "num_classes": charset.num_classes,
            },
        }
        torch.save(ckpt_payload, CHECKPOINTS_DIR / f"last_{args.save_name}")
        if chosen_cer < best_val_cer:
            best_val_cer = chosen_cer
            torch.save(ckpt_payload, CHECKPOINTS_DIR / args.save_name)
            print(f"  -> Saved new {args.save_name} (val_cer={best_val_cer*100:.2f}%)", flush=True)

    total_min = (time.time() - train_start) / 60.0
    print(f"Training complete in {total_min:.1f} min. Best val_cer={best_val_cer*100:.2f}%")


if __name__ == "__main__":
    main()
