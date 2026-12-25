from typing import Dict, List, Optional, Set

from rapidfuzz.distance import Levenshtein


def compute_metrics(preds: List[str], targets: List[str]) -> Dict[str, float]:
    """Compute exact CER, WER, case-sensitive Word Accuracy, and case-insensitive Word Accuracy."""
    if not targets:
        return {
            "count": 0,
            "cer": 0.0,
            "cer_ci": 0.0,
            "word_acc": 0.0,
            "word_acc_ci": 0.0,
            "wer": 1.0,
        }

    total_chars = 0
    total_char_edits = 0
    total_char_edits_ci = 0
    exact_matches = 0
    ci_matches = 0

    for pred, tgt in zip(preds, targets):
        total_chars += max(1, len(tgt))
        total_char_edits += Levenshtein.distance(pred, tgt)
        total_char_edits_ci += Levenshtein.distance(pred.lower(), tgt.lower())
        if pred == tgt:
            exact_matches += 1
        if pred.lower() == tgt.lower():
            ci_matches += 1

    n = len(targets)
    word_acc = exact_matches / n
    word_acc_ci = ci_matches / n
    return {
        "count": n,
        "cer": total_char_edits / total_chars,
        "cer_ci": total_char_edits_ci / total_chars,
        "word_acc": word_acc,
        "word_acc_ci": word_acc_ci,
        "wer": 1.0 - word_acc,
    }


def compute_detailed_report(
    preds: List[str],
    targets: List[str],
    train_vocab: Optional[Set[str]] = None,
) -> Dict[str, Dict[str, float]]:
    report: Dict[str, Dict[str, float]] = {
        "all": compute_metrics(preds, targets),
    }

    clean_pairs = [(p, t) for p, t in zip(preds, targets) if "?" not in t]
    if clean_pairs:
        cp, ct = zip(*clean_pairs)
        report["clean_no_qmark"] = compute_metrics(list(cp), list(ct))

    if train_vocab is not None:
        seen_pairs = [(p, t) for p, t in clean_pairs if t in train_vocab]
        unseen_pairs = [(p, t) for p, t in clean_pairs if t not in train_vocab]
        if seen_pairs:
            sp, st = zip(*seen_pairs)
            report["seen_words"] = compute_metrics(list(sp), list(st))
        if unseen_pairs:
            up, ut = zip(*unseen_pairs)
            report["unseen_words"] = compute_metrics(list(up), list(ut))

    return report
