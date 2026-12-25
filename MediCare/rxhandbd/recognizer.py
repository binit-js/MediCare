import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np
import torch
from PIL import Image

from .charset import Charset
from .config import (
    DEFAULT_ENSEMBLE_FILENAMES,
    DEFAULT_ENSEMBLE_WEIGHTS,
    resolve_checkpoints_dir,
    resolve_db_path,
)
from .decode import (
    CharNgramLM,
    beam_search_nbest,
    fuse_nbest_hypotheses,
    greedy_decode_batch,
    lexicon_match,
)
from .model import build_model
from .preprocess import ImageInput, load_pil_image, preprocess_multi_sizes


class PrescriptionRecognizer:
    """
    End-to-end multi-resolution 5-model ensemble inference wrapper for RxHandBD-ML
    handwritten medicine crops.
    """

    def __init__(
        self,
        checkpoint_paths: Optional[Sequence[Path]] = None,
        weights: Optional[Sequence[float]] = None,
        charset_path: Optional[Path] = None,
        vocab_path: Optional[Path] = None,
        lm_path: Optional[Path] = None,
        checkpoints_dir: Optional[Path] = None,
        domain_words: Optional[Sequence[str]] = None,
        db_path: Optional[Path] = None,
    ):
        ckpt_dir = resolve_checkpoints_dir(checkpoints_dir)
        resolved_charset = Path(charset_path) if charset_path is not None else (ckpt_dir / "charset.json")
        resolved_vocab = Path(vocab_path) if vocab_path is not None else (ckpt_dir / "train_vocab.json")
        resolved_lm = Path(lm_path) if lm_path is not None else (ckpt_dir / "lm_stats.json")

        self.checkpoints_dir = ckpt_dir
        self.charset = Charset.load(resolved_charset)

        if checkpoint_paths is None:
            default_ckpts = [ckpt_dir / name for name in DEFAULT_ENSEMBLE_FILENAMES]
            available = [p for p in default_ckpts if p.exists()]
            if not available:
                available = [ckpt_dir / "best_model.pt"]
            checkpoint_paths = available

        self.models = []
        self.model_sizes: List[Tuple[int, int]] = []
        self.checkpoint_paths: List[Path] = [Path(cp) for cp in checkpoint_paths]

        for cp in self.checkpoint_paths:
            ckpt = torch.load(cp, map_location="cpu", weights_only=False)
            mcfg = ckpt["config"]
            sz = (int(mcfg["img_height"]), int(mcfg["img_width"]))
            m = build_model(
                arch=mcfg.get("arch", "rescrnn"),
                num_classes=mcfg["num_classes"],
                hidden_size=mcfg["hidden_size"],
                dropout=mcfg["dropout"],
            )
            m.load_state_dict(ckpt["model_state"])
            m.eval()
            self.models.append(m)
            self.model_sizes.append(sz)

        self.unique_sizes: List[Tuple[int, int]] = list(dict.fromkeys(self.model_sizes))
        self.img_height, self.img_width = self.model_sizes[-1]
        if weights is not None and len(weights) == len(self.models):
            self.weights = list(weights)
        elif len(self.models) == len(DEFAULT_ENSEMBLE_WEIGHTS):
            self.weights = list(DEFAULT_ENSEMBLE_WEIGHTS)
        else:
            self.weights = [1.0 / len(self.models)] * len(self.models)

        self.model = self.models[-1]

        if len(self.models) > 1:
            # Avoid OpenMP thread oversubscription when running the 5 models concurrently on CPU.
            intra_threads = max(1, min(2, (os.cpu_count() or 4) // len(self.models)))
            torch.set_num_threads(intra_threads)
            self._pool: Optional[ThreadPoolExecutor] = ThreadPoolExecutor(
                max_workers=len(self.models)
            )
        else:
            self._pool = None

        self.lexicon: List[str] = []
        if resolved_vocab.exists():
            with open(resolved_vocab, "r", encoding="utf-8") as f:
                self.lexicon = json.load(f)
        self._lexicon_set: Set[str] = set(self.lexicon)

        self.lm: Optional[CharNgramLM] = None
        if resolved_lm.exists():
            self.lm = CharNgramLM.load(resolved_lm)

        self.domain_words_lower: Set[str] = set()
        extra_domain_words: List[str] = []
        if domain_words is not None:
            for w in domain_words:
                ws = str(w).strip()
                if ws:
                    self.domain_words_lower.add(ws.lower())
                    extra_domain_words.append(ws)
        else:
            resolved_db = resolve_db_path(db_path)
            if resolved_db.is_file():
                conn = sqlite3.connect(str(resolved_db))
                try:
                    for (b,) in conn.execute(
                        "SELECT DISTINCT brand_name FROM medicines WHERE brand_name IS NOT NULL"
                    ):
                        bs = str(b).strip()
                        if bs:
                            self.domain_words_lower.add(bs.lower())
                            extra_domain_words.append(bs)
                    for (g,) in conn.execute(
                        "SELECT DISTINCT generic_lower FROM medicines WHERE generic_lower IS NOT NULL"
                    ):
                        gs = str(g).strip()
                        if gs:
                            self.domain_words_lower.add(gs)
                finally:
                    conn.close()

        self.domain_lm: Optional[CharNgramLM] = (
            self.lm.with_extra_words(extra_domain_words)
            if (self.lm is not None and extra_domain_words)
            else self.lm
        )

    def close(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=False)
            self._pool = None

    def set_lexicon(self, words: Iterable[str], replace: bool = False) -> int:
        """Replace or extend the in-memory medicine lexicon used for optional fuzzy snapping."""
        cleaned = [str(w).strip() for w in words if str(w).strip()]
        if replace:
            self.lexicon = list(dict.fromkeys(cleaned))
        else:
            seen = set(self.lexicon)
            for w in cleaned:
                if w not in seen:
                    self.lexicon.append(w)
                    seen.add(w)
        self._lexicon_set = set(self.lexicon)
        return len(self.lexicon)

    def _run_single_model(
        self,
        idx: int,
        tensor: torch.Tensor,
        beam_width: int,
        top_k: int,
        need_greedy: bool,
    ) -> Tuple[List[Tuple[str, float]], str]:
        with torch.inference_mode():
            lp = self.models[idx](tensor)
            greedy = greedy_decode_batch(lp, self.charset)[0] if need_greedy else ""
            lp_np = lp[:, 0, :].cpu().numpy()
        hyps = beam_search_nbest(
            lp_np, self.charset, beam_width=beam_width, top_k=top_k, nbest=15
        )
        return hyps, greedy

    def _assemble_prediction(
        self,
        per_model_hyps: List[List[Tuple[str, float]]],
        greedy_best: str,
        beam_width: int,
        use_lexicon: bool,
        min_lexicon_score: float,
        image_label: str,
        return_details: bool,
    ) -> dict:
        del beam_width
        fused = fuse_nbest_hypotheses(per_model_hyps, weights=self.weights, temp=2.0)
        beam_top = fused[0][0] if fused else greedy_best

        active_lm = self.domain_lm if self.domain_lm is not None else self.lm
        if active_lm is not None:
            vocab_bonus = 0.5 if use_lexicon else 0.0
            domain_bonus = 1.5 if self.domain_words_lower else 0.0
            rescored = active_lm.rescore(
                fused,
                lm_weight=0.14,
                vocab_bonus=vocab_bonus,
                cap_bonus=1.5,
                domain_words_lower=self.domain_words_lower or None,
                domain_bonus=domain_bonus,
            )
        else:
            rescored = beam_top

        result = {
            "image": image_label,
            "prediction": rescored,
            "greedy": greedy_best,
            "beam": beam_top,
            "models_used": len(self.models),
        }
        if return_details:
            result["open_vocab"] = rescored
            result["top_candidates"] = [
                {"text": text, "score": round(float(score), 3)}
                for text, score in fused[:6]
            ]
        if use_lexicon and self.lexicon and min_lexicon_score < 100.0:
            if rescored.lower() in self.domain_words_lower and rescored not in self._lexicon_set:
                result["lexicon_match"] = rescored
                result["lexicon_score"] = 100.0
            else:
                snapped, score = lexicon_match(
                    rescored, self.lexicon, min_score=min_lexicon_score
                )
                result["lexicon_match"] = snapped
                result["lexicon_score"] = round(score, 2)
                result["prediction"] = snapped
        return result

    @torch.inference_mode()
    def predict_pil(
        self,
        pil_img: Image.Image,
        beam_width: int = 25,
        use_lexicon: bool = False,
        min_lexicon_score: float = 89.0,
        image_label: str = "<memory>",
        return_details: bool = False,
        precomputed_arrays: Optional[Dict[Tuple[int, int], np.ndarray]] = None,
    ) -> dict:
        arrays = (
            precomputed_arrays
            if precomputed_arrays is not None
            else preprocess_multi_sizes(pil_img, self.unique_sizes)
        )
        tensor_cache: Dict[Tuple[int, int], torch.Tensor] = {}
        for sz in self.unique_sizes:
            scaled = arrays[sz].astype(np.float32) * (1.0 / 127.5) - 1.0
            tensor_cache[sz] = torch.from_numpy(scaled).unsqueeze(0).unsqueeze(0)

        top_k = 10 if beam_width <= 20 else 12
        n_models = len(self.models)
        if self._pool is not None and n_models > 1:
            futures = [
                self._pool.submit(
                    self._run_single_model,
                    idx,
                    tensor_cache[sz],
                    beam_width,
                    top_k,
                    idx == n_models - 1,
                )
                for idx, sz in enumerate(self.model_sizes)
            ]
            results_m = [f.result() for f in futures]
            per_model_hyps = [r[0] for r in results_m]
            greedy_best = results_m[-1][1]
        else:
            per_model_hyps = []
            greedy_best = ""
            for idx, sz in enumerate(self.model_sizes):
                hyps, g = self._run_single_model(
                    idx, tensor_cache[sz], beam_width, top_k, idx == n_models - 1
                )
                per_model_hyps.append(hyps)
                if idx == n_models - 1:
                    greedy_best = g

        return self._assemble_prediction(
            per_model_hyps=per_model_hyps,
            greedy_best=greedy_best,
            beam_width=beam_width,
            use_lexicon=use_lexicon,
            min_lexicon_score=min_lexicon_score,
            image_label=image_label,
            return_details=return_details,
        )

    @torch.inference_mode()
    def predict_pil_batch(
        self,
        pil_images: Sequence[Image.Image],
        beam_width: int = 25,
        use_lexicon: bool = False,
        min_lexicon_score: float = 89.0,
        image_labels: Optional[Sequence[str]] = None,
        return_details: bool = False,
    ) -> List[dict]:
        """Run batched multi-resolution 5-model inference across multiple word crops."""
        n = len(pil_images)
        if n == 0:
            return []
        if n == 1:
            lbl = image_labels[0] if image_labels else "<memory>"
            return [
                self.predict_pil(
                    pil_images[0],
                    beam_width=beam_width,
                    use_lexicon=use_lexicon,
                    min_lexicon_score=min_lexicon_score,
                    image_label=lbl,
                    return_details=return_details,
                )
            ]

        batch_arrays: Dict[Tuple[int, int], List[np.ndarray]] = {sz: [] for sz in self.unique_sizes}
        for im in pil_images:
            multi = preprocess_multi_sizes(im, self.unique_sizes)
            for sz in self.unique_sizes:
                batch_arrays[sz].append(multi[sz])

        tensor_cache: Dict[Tuple[int, int], torch.Tensor] = {}
        for sz in self.unique_sizes:
            stacked = np.stack(batch_arrays[sz], axis=0).astype(np.float32) * (1.0 / 127.5) - 1.0
            tensor_cache[sz] = torch.from_numpy(stacked).unsqueeze(1)

        top_k = 10 if beam_width <= 20 else 12
        n_models = len(self.models)

        def _forward_batch(idx: int) -> Tuple[np.ndarray, List[str]]:
            with torch.inference_mode():
                lp = self.models[idx](tensor_cache[self.model_sizes[idx]])
                greedies = (
                    greedy_decode_batch(lp, self.charset)
                    if idx == n_models - 1
                    else []
                )
                return lp.cpu().numpy(), greedies

        if self._pool is not None and n_models > 1:
            futs = [self._pool.submit(_forward_batch, idx) for idx in range(n_models)]
            model_outs = [f.result() for f in futs]
        else:
            model_outs = [_forward_batch(idx) for idx in range(n_models)]

        lp_nps = [out[0] for out in model_outs]
        greedy_list = model_outs[-1][1]

        def _decode_sample(i: int) -> dict:
            per_model_hyps = [
                beam_search_nbest(
                    lp_nps[m_idx][:, i, :],
                    self.charset,
                    beam_width=beam_width,
                    top_k=top_k,
                    nbest=15,
                )
                for m_idx in range(n_models)
            ]
            lbl = image_labels[i] if image_labels and i < len(image_labels) else f"<crop_{i}>"
            return self._assemble_prediction(
                per_model_hyps=per_model_hyps,
                greedy_best=greedy_list[i] if i < len(greedy_list) else "",
                beam_width=beam_width,
                use_lexicon=use_lexicon,
                min_lexicon_score=min_lexicon_score,
                image_label=lbl,
                return_details=return_details,
            )

        if self._pool is not None:
            return list(self._pool.map(_decode_sample, range(n)))
        return [_decode_sample(i) for i in range(n)]

    @torch.inference_mode()
    def predict_image(
        self,
        image_source: ImageInput,
        beam_width: int = 25,
        use_lexicon: bool = False,
        min_lexicon_score: float = 89.0,
        image_label: str = "",
        return_details: bool = False,
    ) -> dict:
        im, label = load_pil_image(image_source, image_label=image_label)
        return self.predict_pil(
            im,
            beam_width=beam_width,
            use_lexicon=use_lexicon,
            min_lexicon_score=min_lexicon_score,
            image_label=label,
            return_details=return_details,
        )
