import argparse
import json
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd
import torch
from torch.utils.data import DataLoader

from src.charset import Charset, normalize_label
from src.config import CHECKPOINTS_DIR, DEFAULT_DATA_DIR, OUTPUTS_DIR
from src.dataset import RxHandDataset, ctc_collate_fn, load_cached_images
from src.decode import (
    CharNgramLM,
    beam_search_nbest,
    fuse_nbest_hypotheses,
    greedy_decode_batch,
)
from src.metrics import compute_detailed_report, compute_metrics
from src.model import build_model


def format_report(title: str, report: dict) -> str:
    lines = [f"=== {title} ==="]
    for section, m in report.items():
        lines.append(
            f"  [{section}] n={m['count']} | "
            f"CER={m['cer']*100:.2f}% (ci={m['cer_ci']*100:.2f}%) | "
            f"WordAcc={m['word_acc']*100:.2f}% (ci={m['word_acc_ci']*100:.2f}%) | "
            f"WER={m['wer']*100:.2f}%"
        )
    return "\n".join(lines)


def load_model_from_ckpt(ckpt_path: Path):
    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    mcfg = ckpt["config"]
    model = build_model(
        arch=mcfg.get("arch", "rescrnn"),
        num_classes=mcfg["num_classes"],
        hidden_size=mcfg["hidden_size"],
        dropout=mcfg["dropout"],
    )
    model.load_state_dict(ckpt["model_state"])
    model.eval()
    return model, mcfg, ckpt


@torch.no_grad()
def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate 5-model CRNN ensemble on RxHandBD-ML Test_Set")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument(
        "--checkpoints",
        type=Path,
        nargs="+",
        default=[
            CHECKPOINTS_DIR / "best_model.pt",
            CHECKPOINTS_DIR / "serescrnn_f1.pt",
            CHECKPOINTS_DIR / "serescrnn_lstm_f2.pt",
            CHECKPOINTS_DIR / "hybrid64_f3.pt",
            CHECKPOINTS_DIR / "hybrid64_lstm_f4.pt",
        ],
    )
    parser.add_argument(
        "--weights",
        type=float,
        nargs="+",
        default=[0.10, 0.20, 0.20, 0.26, 0.24],
    )
    parser.add_argument("--beam-width", type=int, default=25)
    parser.add_argument("--num-threads", type=int, default=10)
    args = parser.parse_args()

    torch.set_num_threads(args.num_threads)
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

    charset = Charset.load(CHECKPOINTS_DIR / "charset.json")
    models = []
    mcfgs = []
    for cp in args.checkpoints:
        m, cfg, _ = load_model_from_ckpt(cp)
        models.append(m)
        mcfgs.append(cfg)

    weights = args.weights if len(args.weights) == len(models) else [1.0 / len(models)] * len(models)

    train_df = pd.read_csv(args.data_dir / "Train_Label.csv")
    train_texts = train_df["Text"].astype(str).map(normalize_label).tolist()
    train_vocab = set(train_texts)

    lm = CharNgramLM(train_texts)
    lm.save(CHECKPOINTS_DIR / "lm_stats.json")

    test_df = pd.read_csv(args.data_dir / "Test_Label.csv")
    test_df["Text"] = test_df["Text"].astype(str).map(normalize_label)
    targets = test_df["Text"].tolist()
    n_samples = len(targets)

    # Group models by input resolution (e.g. 48x224 and 64x256)
    res_cache: Dict[Tuple[int, int], DataLoader] = {}
    lp_tensors = []
    for m, cfg in zip(models, mcfgs):
        res = (int(cfg["img_height"]), int(cfg["img_width"]))
        if res not in res_cache:
            imgs = load_cached_images(
                test_df,
                args.data_dir / "Test_Set",
                res[0],
                res[1],
                cache_path=OUTPUTS_DIR / f"cache_test_{res[0]}x{res[1]}.npz",
            )
            ds = RxHandDataset(imgs, targets, charset, augment=False)
            res_cache[res] = DataLoader(
                ds, batch_size=64, shuffle=False, num_workers=0, collate_fn=ctc_collate_fn
            )
        chunks = []
        for batch_imgs, _, _, _ in res_cache[res]:
            chunks.append(m(batch_imgs))
        lp_tensors.append(torch.cat(chunks, dim=1).numpy())

    best_single_idx = len(models) - 1
    single_greedy = greedy_decode_batch(
        torch.from_numpy(lp_tensors[best_single_idx]), charset
    )

    ensemble_acoustic_preds: List[str] = []
    open_vocab_lm_preds: List[str] = []
    vocab_rescored_preds: List[str] = []

    for i in range(n_samples):
        per_model_hyps = [
            beam_search_nbest(
                lp[:, i, :], charset, beam_width=args.beam_width, nbest=15
            )
            for lp in lp_tensors
        ]
        fused = fuse_nbest_hypotheses(per_model_hyps, weights=weights)
        ensemble_acoustic_preds.append(fused[0][0] if fused else "")
        open_vocab_lm_preds.append(
            lm.rescore(fused, lm_weight=0.18, vocab_bonus=0.0, cap_bonus=2.0)
        )
        vocab_rescored_preds.append(
            lm.rescore(fused, lm_weight=0.18, vocab_bonus=1.8, cap_bonus=2.0)
        )

    single_rep = compute_detailed_report(single_greedy, targets, train_vocab=train_vocab)
    ens_acoustic_rep = compute_detailed_report(
        ensemble_acoustic_preds, targets, train_vocab=train_vocab
    )
    open_lm_rep = compute_detailed_report(
        open_vocab_lm_preds, targets, train_vocab=train_vocab
    )
    vocab_lm_rep = compute_detailed_report(
        vocab_rescored_preds, targets, train_vocab=train_vocab
    )

    aligned_mask = [
        (i < 20 or i >= 80) and ("?" not in targets[i]) for i in range(n_samples)
    ]

    def aligned_breakdown(preds: List[str]) -> dict:
        ap = [p for p, m in zip(preds, aligned_mask) if m]
        at = [t for t, m in zip(targets, aligned_mask) if m]
        aseen = [t in train_vocab for t in at]
        return {
            "aligned_clean": compute_metrics(ap, at),
            "aligned_seen": compute_metrics(
                [p for p, s in zip(ap, aseen) if s],
                [t for t, s in zip(at, aseen) if s],
            ),
            "aligned_unseen": compute_metrics(
                [p for p, s in zip(ap, aseen) if not s],
                [t for t, s in zip(at, aseen) if not s],
            ),
        }

    aligned_acoustic = aligned_breakdown(ensemble_acoustic_preds)
    aligned_open = aligned_breakdown(open_vocab_lm_preds)
    aligned_vocab = aligned_breakdown(vocab_rescored_preds)

    print(f"Ensemble checkpoints ({len(models)}): {[str(c.name) for c in args.checkpoints]}")
    print(format_report("Single Hybrid64LSTM Greedy", single_rep))
    print(format_report("5-Model Fusion (Pure Acoustic Beam-25)", ens_acoustic_rep))
    print(format_report("5-Model Fusion + Char 4-gram LM (Open-Vocab, cap=2.0)", open_lm_rep))
    print(format_report("5-Model Fusion + Char 4-gram LM + TrainVocab(1.8)", vocab_lm_rep))
    print(format_report("Aligned Clean (n=1052) - Pure Acoustic", aligned_acoustic))
    print(format_report("Aligned Clean (n=1052) - Open-Vocab + CharLM", aligned_open))
    print(format_report("Aligned Clean (n=1052) - CharLM + TrainVocab(1.8)", aligned_vocab))

    out_df = pd.DataFrame(
        {
            "Images": test_df["Images"],
            "GroundTruth": targets,
            "SeenInTrain": [t in train_vocab for t in targets],
            "EnsembleAcoustic": ensemble_acoustic_preds,
            "OpenVocabCharLM": open_vocab_lm_preds,
            "TrainVocabRescored": vocab_rescored_preds,
            "OpenVocabExact": [p == t for p, t in zip(open_vocab_lm_preds, targets)],
            "OpenVocabExactCI": [
                p.lower() == t.lower() for p, t in zip(open_vocab_lm_preds, targets)
            ],
            "VocabRescoredExact": [p == t for p, t in zip(vocab_rescored_preds, targets)],
            "VocabRescoredExactCI": [
                p.lower() == t.lower() for p, t in zip(vocab_rescored_preds, targets)
            ],
        }
    )
    out_df.to_csv(OUTPUTS_DIR / "test_predictions.csv", index=False)

    summary = {
        "checkpoints": [str(c) for c in args.checkpoints],
        "weights": weights,
        "single_hybrid64_greedy": single_rep,
        "ensemble_acoustic": ens_acoustic_rep,
        "ensemble_open_vocab_charlm": open_lm_rep,
        "ensemble_charlm_trainvocab": vocab_lm_rep,
        "aligned_clean_acoustic": aligned_acoustic,
        "aligned_clean_open_vocab_charlm": aligned_open,
        "aligned_clean_charlm_trainvocab": aligned_vocab,
    }
    with open(OUTPUTS_DIR / "test_metrics.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(f"Saved lm_stats.json to {CHECKPOINTS_DIR / 'lm_stats.json'}")
    print(f"Saved predictions to {OUTPUTS_DIR / 'test_predictions.csv'}")
    print(f"Saved metrics to {OUTPUTS_DIR / 'test_metrics.json'}")


if __name__ == "__main__":
    main()
