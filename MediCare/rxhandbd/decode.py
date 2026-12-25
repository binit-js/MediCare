import heapq
import json
import math
from collections import Counter
from pathlib import Path
from typing import AbstractSet, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
from rapidfuzz import fuzz, process

from .charset import Charset


def greedy_decode_batch(log_probs: torch.Tensor, charset: Charset) -> List[str]:
    """Greedy CTC decoding for log_probs of shape (T, B, C)."""
    preds = log_probs.argmax(dim=2).cpu().numpy()
    _, B = preds.shape
    T = preds.shape[0]
    results = []
    for b in range(B):
        seq = []
        prev = Charset.BLANK_IDX
        for t in range(T):
            idx = int(preds[t, b])
            if idx != Charset.BLANK_IDX and idx != prev:
                seq.append(idx)
            prev = idx
        results.append(charset.decode_indices(seq))
    return results


def beam_search_nbest(
    log_probs_single: np.ndarray,
    charset: Charset,
    beam_width: int = 25,
    top_k: int = 12,
    nbest: int = 12,
) -> List[Tuple[str, float]]:
    """CTC Prefix Beam Search returning top-N (text, acoustic_log_prob) hypotheses."""
    T, C = log_probs_single.shape
    exp = math.exp
    log1p = math.log1p
    neg_inf = -math.inf
    blank = Charset.BLANK_IDX
    beam: Dict[Tuple[int, ...], Tuple[float, float]] = {(): (0.0, neg_inf)}
    k = top_k if top_k < C else C

    f_maxs = log_probs_single.max(axis=1)
    cutoffs = f_maxs - 7.5
    p_blanks = log_probs_single[:, blank]
    has_chars = (log_probs_single[:, 1:] >= cutoffs[:, None]).any(axis=1)

    for t in range(T):
        p_blank_frame = float(p_blanks[t])
        if not has_chars[t]:
            new_beam: Dict[Tuple[int, ...], Tuple[float, float]] = {}
            for prefix, (p_b, p_nb) in beam.items():
                if p_nb == neg_inf:
                    p_tot = p_b
                elif p_b == neg_inf:
                    p_tot = p_nb
                elif p_b > p_nb:
                    p_tot = p_b + log1p(exp(p_nb - p_b))
                else:
                    p_tot = p_nb + log1p(exp(p_b - p_nb))
                new_beam[prefix] = (p_tot + p_blank_frame, neg_inf)
            beam = new_beam
            continue

        frame = log_probs_single[t]
        cutoff = float(cutoffs[t])
        top_indices = np.argpartition(frame, -k)[-k:]
        top_vals = frame[top_indices]
        mask = (top_indices != blank) & (top_vals >= cutoff)
        chars = list(zip(top_indices[mask].tolist(), top_vals[mask].tolist()))

        next_beam: Dict[Tuple[int, ...], List[float]] = {}
        for prefix, (p_b, p_nb) in beam.items():
            if p_nb == neg_inf:
                p_tot = p_b
            elif p_b == neg_inf:
                p_tot = p_nb
            elif p_b > p_nb:
                p_tot = p_b + log1p(exp(p_nb - p_b))
            else:
                p_tot = p_nb + log1p(exp(p_b - p_nb))

            cur = next_beam.get(prefix)
            cand_b = p_tot + p_blank_frame
            if cur is None:
                next_beam[prefix] = [cand_b, neg_inf]
            else:
                ob = cur[0]
                if ob == neg_inf:
                    cur[0] = cand_b
                elif ob > cand_b:
                    cur[0] = ob + log1p(exp(cand_b - ob))
                else:
                    cur[0] = cand_b + log1p(exp(ob - cand_b))

            last_c = prefix[-1] if prefix else -1
            for c, p_c in chars:
                if last_c == c:
                    if p_nb != neg_inf:
                        cand_r = p_nb + p_c
                        cur_p = next_beam[prefix]
                        onb = cur_p[1]
                        if onb == neg_inf:
                            cur_p[1] = cand_r
                        elif onb > cand_r:
                            cur_p[1] = onb + log1p(exp(cand_r - onb))
                        else:
                            cur_p[1] = cand_r + log1p(exp(onb - cand_r))
                    if p_b != neg_inf:
                        new_prefix = prefix + (c,)
                        cand_n = p_b + p_c
                        cur_n = next_beam.get(new_prefix)
                        if cur_n is None:
                            next_beam[new_prefix] = [neg_inf, cand_n]
                        else:
                            onb = cur_n[1]
                            if onb == neg_inf:
                                cur_n[1] = cand_n
                            elif onb > cand_n:
                                cur_n[1] = onb + log1p(exp(cand_n - onb))
                            else:
                                cur_n[1] = cand_n + log1p(exp(onb - cand_n))
                else:
                    new_prefix = prefix + (c,)
                    cand_n = p_tot + p_c
                    cur_n = next_beam.get(new_prefix)
                    if cur_n is None:
                        next_beam[new_prefix] = [neg_inf, cand_n]
                    else:
                        onb = cur_n[1]
                        if onb == neg_inf:
                            cur_n[1] = cand_n
                        elif onb > cand_n:
                            cur_n[1] = onb + log1p(exp(cand_n - onb))
                        else:
                            cur_n[1] = cand_n + log1p(exp(onb - cand_n))

        scored = []
        for prefix, (nb_b, nb_nb) in next_beam.items():
            if nb_nb == neg_inf:
                tot = nb_b
            elif nb_b == neg_inf:
                tot = nb_nb
            elif nb_b > nb_nb:
                tot = nb_b + log1p(exp(nb_nb - nb_b))
            else:
                tot = nb_nb + log1p(exp(nb_b - nb_nb))
            scored.append((tot, prefix, nb_b, nb_nb))
        if len(scored) > beam_width:
            scored = heapq.nlargest(beam_width, scored, key=lambda item: item[0])
        beam = {prefix: (nb_b, nb_nb) for _, prefix, nb_b, nb_nb in scored}

    hyps = []
    for prefix, (p_b, p_nb) in beam.items():
        if p_nb == neg_inf:
            tot = p_b
        elif p_b == neg_inf:
            tot = p_nb
        elif p_b > p_nb:
            tot = p_b + log1p(exp(p_nb - p_b))
        else:
            tot = p_nb + log1p(exp(p_b - p_nb))
        hyps.append((charset.decode_indices(list(prefix)), tot))
    hyps.sort(key=lambda item: item[1], reverse=True)
    return hyps[:nbest]


def beam_search_decode(
    log_probs_single: np.ndarray,
    charset: Charset,
    beam_width: int = 10,
    top_k: int = 12,
) -> str:
    """CTC Prefix Beam Search for a single sample of shape (T, C) in log-prob space."""
    return beam_search_nbest(
        log_probs_single, charset, beam_width=beam_width, top_k=top_k, nbest=1
    )[0][0]


class CharNgramLM:
    """Lightweight character 4-gram language model trained strictly on training words."""

    def __init__(self, words: Sequence[str], freq_map: Optional[Dict[str, int]] = None):
        self.freq_map: Dict[str, int] = dict(freq_map) if freq_map is not None else Counter(words)
        self.ngrams: Dict[Tuple[str, str], int] = Counter()
        self.ctx_counts: Dict[str, int] = Counter()
        for w in set(words):
            s = "^^^" + w + "$"
            for i in range(3, len(s)):
                ctx = s[i - 3 : i]
                self.ngrams[(ctx, s[i])] += 1
                self.ctx_counts[ctx] += 1

    def with_extra_words(self, extra_words: Sequence[str]) -> "CharNgramLM":
        """Return an enriched copy adding character n-grams from domain words without altering freq_map."""
        obj = CharNgramLM.__new__(CharNgramLM)
        obj.freq_map = dict(self.freq_map)
        obj.ngrams = Counter(self.ngrams)
        obj.ctx_counts = Counter(self.ctx_counts)
        existing_words = set(self.freq_map.keys())
        for w in set(extra_words):
            w_clean = str(w).strip()
            if not w_clean or w_clean in existing_words:
                continue
            s = "^^^" + w_clean + "$"
            for i in range(3, len(s)):
                ctx = s[i - 3 : i]
                obj.ngrams[(ctx, s[i])] += 1
                obj.ctx_counts[ctx] += 1
        return obj

    def score_word(self, word: str) -> float:
        if not word:
            return -50.0
        s = "^^^" + word + "$"
        tot = 0.0
        ngrams = self.ngrams
        ctx_counts = self.ctx_counts
        log = math.log
        for i in range(3, len(s)):
            ctx = s[i - 3 : i]
            tot += log((ngrams.get((ctx, s[i]), 0) + 0.1) / (ctx_counts.get(ctx, 0) + 7.0))
        return tot

    def rescore(
        self,
        hyps: List[Tuple[str, float]],
        lm_weight: float = 0.14,
        vocab_bonus: float = 0.0,
        freq_weight: float = 0.3,
        cap_bonus: float = 1.5,
        domain_words_lower: Optional[AbstractSet[str]] = None,
        domain_bonus: float = 0.0,
    ) -> str:
        if not hyps:
            return ""
        best_text = hyps[0][0]
        best_score = -math.inf
        for text, logp in hyps:
            s = logp + lm_weight * self.score_word(text)
            if cap_bonus > 0.0 and text and text[0].isupper():
                s += cap_bonus
            if domain_bonus > 0.0 and domain_words_lower is not None and text.lower() in domain_words_lower:
                s += domain_bonus
            if vocab_bonus > 0.0 and text in self.freq_map:
                s += vocab_bonus + freq_weight * math.log1p(self.freq_map[text])
            if s > best_score:
                best_score = s
                best_text = text
        return best_text

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "freq_map": self.freq_map,
            "ngrams": [[ctx, ch, cnt] for (ctx, ch), cnt in self.ngrams.items()],
            "ctx_counts": self.ctx_counts,
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)

    @classmethod
    def load(cls, path: Path) -> "CharNgramLM":
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        obj = cls.__new__(cls)
        obj.freq_map = {str(k): int(v) for k, v in payload["freq_map"].items()}
        obj.ngrams = {(str(ctx), str(ch)): int(cnt) for ctx, ch, cnt in payload["ngrams"]}
        obj.ctx_counts = {str(k): int(v) for k, v in payload["ctx_counts"].items()}
        return obj


def fuse_nbest_hypotheses(
    per_model_hyps: List[List[Tuple[str, float]]],
    weights: Optional[Sequence[float]] = None,
    miss_penalty: float = 4.0,
    temp: float = 2.0,
) -> List[Tuple[str, float]]:
    """
    Alignment-invariant N-best hypothesis fusion across multiple CTC models.
    Normalizes each model's log-probabilities via temperature-scaled softmax
    before weighted probability mixing to eliminate scale/sequence-length bias.
    """
    del miss_penalty
    if not per_model_hyps:
        return []
    if len(per_model_hyps) == 1:
        return per_model_hyps[0]

    if weights is None:
        weights = [1.0 / len(per_model_hyps)] * len(per_model_hyps)

    norm_dicts: List[Dict[str, float]] = []
    all_cands = set()
    inv_temp = 1.0 / max(1e-6, float(temp))
    exp = math.exp
    for h in per_model_hyps:
        if not h:
            norm_dicts.append({})
            continue
        d = dict(h)
        mx = max(d.values())
        exps = {k: exp((v - mx) * inv_temp) for k, v in d.items()}
        z = sum(exps.values()) or 1.0
        norm_dicts.append({k: v / z for k, v in exps.items()})
        all_cands.update(d.keys())

    if not all_cands:
        return []

    log = math.log
    fused = [
        (
            cand,
            log(max(sum(w * nd.get(cand, 0.0) for w, nd in zip(weights, norm_dicts)), 1e-12)),
        )
        for cand in all_cands
    ]
    fused.sort(key=lambda item: item[1], reverse=True)
    return fused


def beam_search_decode_batch(
    log_probs: torch.Tensor,
    charset: Charset,
    beam_width: int = 10,
    top_k: int = 12,
) -> List[str]:
    arr = log_probs.detach().cpu().numpy()
    return [
        beam_search_decode(arr[:, b, :], charset, beam_width=beam_width, top_k=top_k)
        for b in range(arr.shape[1])
    ]


def lexicon_match(
    prediction: str,
    lexicon: Sequence[str],
    min_score: float = 82.0,
) -> Tuple[str, float]:
    """
    Optional fuzzy lexicon snap using RapidFuzz ratio; returns original
    prediction if no candidate meets min_score.
    """
    if not prediction or not lexicon:
        return prediction, 0.0
    if prediction in lexicon:
        return prediction, 100.0
    match = process.extractOne(prediction, lexicon, scorer=fuzz.ratio)
    if match is not None and match[1] >= min_score:
        return match[0], float(match[1])
    return prediction, float(match[1]) if match is not None else 0.0
