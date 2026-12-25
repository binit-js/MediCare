import base64
import io
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields, replace
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PIL import Image
from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from .config import EngineConfig
from .gemini import read_prescription_with_gemini, search_medicines_with_gemini
from .preprocess import (
    ImageInput,
    load_pil_image,
    looks_like_multiline_page,
    normalize_camera_lighting,
    preprocess_multi_sizes,
    segment_prescription_lines,
    to_rgb,
)
from .recognizer import PrescriptionRecognizer
from .verify import MedicineVerifier
from .win_ocr import run_windows_ocr


class RxEngine:
    """
    Unified, thread-safe RxHandBD-ML engine for embedding handwritten medicine OCR,
    Bangladesh DGDA/MedEx + NIH/FDA medicine verification, and optional Gemini
    full-prescription reading into any Python or REST-backed project.
    """

    def __init__(
        self,
        config: Optional[EngineConfig] = None,
        *,
        load_ocr: bool = True,
        load_verifier: bool = True,
        **overrides: Any,
    ) -> None:
        base_cfg = config if config is not None else EngineConfig()
        if overrides:
            valid_fields = {f.name for f in fields(EngineConfig)}
            unknown = set(overrides) - valid_fields
            if unknown:
                raise TypeError(f"Unknown EngineConfig option(s): {', '.join(sorted(unknown))}")
            base_cfg = replace(base_cfg, **overrides)

        self.config = base_cfg
        self._lock = threading.Lock()
        self._rx_pool = ThreadPoolExecutor(max_workers=8)
        t0 = time.perf_counter()

        self.verifier: Optional[MedicineVerifier] = None
        if load_verifier:
            self.verifier = MedicineVerifier(
                db_path=base_cfg.resolved_db_path(),
                enable_remote_apis=base_cfg.enable_remote_apis,
                http_timeout=base_cfg.http_timeout,
            )

        domain_words: Optional[List[str]] = None
        if self.verifier is not None and self.verifier.brand_records:
            domain_words = [
                recs[0]["brand_name"]
                for recs in self.verifier.brand_records.values()
                if recs
            ] + list(self.verifier.generic_keys)

        self.recognizer: Optional[PrescriptionRecognizer] = None
        if load_ocr:
            self.recognizer = PrescriptionRecognizer(
                checkpoint_paths=base_cfg.checkpoint_paths,
                weights=base_cfg.weights,
                charset_path=base_cfg.charset_path,
                vocab_path=base_cfg.vocab_path,
                lm_path=base_cfg.lm_path,
                checkpoints_dir=base_cfg.resolved_checkpoints_dir(),
                domain_words=domain_words,
                db_path=base_cfg.resolved_db_path(),
            )
            if base_cfg.custom_lexicon:
                self.recognizer.set_lexicon(base_cfg.custom_lexicon, replace=False)

        self.load_seconds = round(time.perf_counter() - t0, 2)

    def _require_ocr(self) -> PrescriptionRecognizer:
        if self.recognizer is None:
            raise RuntimeError("OCR models are not loaded (RxEngine initialized with load_ocr=False).")
        return self.recognizer

    def _require_verifier(self) -> MedicineVerifier:
        if self.verifier is None:
            raise RuntimeError(
                "MedicineVerifier is not loaded (RxEngine initialized with load_verifier=False)."
            )
        return self.verifier

    def info(self) -> Dict[str, Any]:
        rec = self.recognizer
        ver = self.verifier
        return {
            "ocr_loaded": rec is not None,
            "verifier_loaded": ver is not None,
            "models_used": len(rec.models) if rec else 0,
            "model_sizes": (
                [{"height": h, "width": w} for h, w in rec.model_sizes] if rec else []
            ),
            "weights": list(rec.weights) if rec else [],
            "lexicon_size": len(rec.lexicon) if rec else 0,
            "has_lm": (rec.lm is not None) if rec else False,
            "checkpoints_dir": str(rec.checkpoints_dir) if rec else None,
            "load_seconds": self.load_seconds,
            "has_gemini_env_key": bool(
                self.config.gemini_api_key.strip()
                or os.environ.get("GEMINI_API_KEY")
                or os.environ.get("GOOGLE_API_KEY")
            ),
            "verifier": ver.catalog_stats() if ver else None,
        }

    def set_lexicon(self, words: Iterable[str], *, replace: bool = False) -> int:
        """Replace or extend the OCR lexicon with project-specific medicine names."""
        rec = self._require_ocr()
        with self._lock:
            return rec.set_lexicon(words, replace=replace)

    def read_word(
        self,
        image: ImageInput,
        *,
        beam_width: Optional[int] = None,
        use_lexicon: Optional[bool] = None,
        min_lexicon_score: Optional[float] = None,
        verify: bool = True,
        use_remote_apis: Optional[bool] = None,
        normalize_lighting: bool = True,
        include_preprocessed_image: bool = False,
        ground_truth: str = "",
        image_label: str = "",
    ) -> Dict[str, Any]:
        """Recognize a single cropped handwritten medicine word/phrase and optionally verify it."""
        rec = self._require_ocr()
        bw = max(
            1,
            min(60, int(self.config.beam_width if beam_width is None else beam_width)),
        )
        lex_flag = self.config.use_lexicon if use_lexicon is None else bool(use_lexicon)
        min_score = max(
            50.0,
            min(
                100.0,
                float(
                    self.config.min_lexicon_score
                    if min_lexicon_score is None
                    else min_lexicon_score
                ),
            ),
        )
        remote = (
            self.config.enable_remote_apis
            if use_remote_apis is None
            else bool(use_remote_apis)
        )

        pil_img, label = load_pil_image(image, image_label=image_label)
        pil_img = to_rgb(pil_img)

        is_full_page = looks_like_multiline_page(pil_img)
        if normalize_lighting:
            model_img, lighting_normalized = normalize_camera_lighting(pil_img)
        else:
            model_img, lighting_normalized = pil_img, False

        with self._lock:
            t0 = time.perf_counter()
            prep_arrays = preprocess_multi_sizes(model_img, rec.unique_sizes)
            res = rec.predict_pil(
                model_img,
                beam_width=bw,
                use_lexicon=lex_flag,
                min_lexicon_score=min_score,
                image_label=label,
                return_details=True,
                precomputed_arrays=prep_arrays,
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        res["elapsed_ms"] = elapsed_ms
        res["input_size"] = {"width": pil_img.width, "height": pil_img.height}
        res["preprocessed_size"] = {"width": rec.img_width, "height": rec.img_height}
        res["in_lexicon"] = res["prediction"] in rec._lexicon_set
        res["lighting_normalized"] = lighting_normalized

        if include_preprocessed_image:
            prep_arr = prep_arrays[(rec.img_height, rec.img_width)]
            prep_img = Image.fromarray(prep_arr, mode="L")
            buf = io.BytesIO()
            prep_img.save(buf, format="PNG")
            prep_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            res["preprocessed_image"] = f"data:image/png;base64,{prep_b64}"

        if is_full_page:
            res["warning"] = (
                "Full-page photo detected: RxHandBD-ML reads one handwritten medicine word per crop. "
                "Crop a single word or use read_prescription() for full pages."
            )

        gt = ground_truth.strip()
        if gt:
            pred = res["prediction"]
            dist = Levenshtein.distance(pred, gt)
            dist_ci = Levenshtein.distance(pred.lower(), gt.lower())
            res["check"] = {
                "ground_truth": gt,
                "exact_match": pred == gt,
                "case_insensitive_match": pred.lower() == gt.lower(),
                "edit_distance": dist,
                "edit_distance_ci": dist_ci,
                "cer": round(dist / max(1, len(gt)), 4),
                "similarity": round(float(fuzz.ratio(pred, gt)), 2),
                "gt_in_lexicon": gt in rec.lexicon,
            }

        if verify and self.verifier is not None:
            alt_cands = [
                str(c.get("text") or "").strip()
                for c in (res.get("top_candidates") or [])[:4]
                if c.get("text")
            ]
            res["verification"] = self.verifier.verify(
                res.get("prediction", ""),
                alt_candidates=alt_cands,
                use_remote_apis=remote,
            )

        return res

    def read_words(
        self,
        images: Sequence[ImageInput],
        **kwargs: Any,
    ) -> List[Dict[str, Any]]:
        """Run read_word() across a sequence of cropped images."""
        return [self.read_word(img, **kwargs) for img in images]

    def verify_medicine(
        self,
        query: str,
        *,
        alt_candidates: Optional[Sequence[str]] = None,
        use_remote_apis: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Verify a single medicine name against local BD catalog + NIH/FDA APIs."""
        ver = self._require_verifier()
        remote = (
            self.config.enable_remote_apis
            if use_remote_apis is None
            else bool(use_remote_apis)
        )
        return ver.verify(
            query,
            alt_candidates=list(alt_candidates) if alt_candidates else None,
            use_remote_apis=remote,
        )

    def verify_medicines(
        self,
        queries: Sequence[str],
        *,
        use_remote_apis: Optional[bool] = None,
    ) -> List[Dict[str, Any]]:
        """Verify multiple medicine names concurrently."""
        ver = self._require_verifier()
        remote = (
            self.config.enable_remote_apis
            if use_remote_apis is None
            else bool(use_remote_apis)
        )
        return ver.verify_many(list(queries), use_remote_apis=remote)

    def read_prescription_local(
        self,
        image: ImageInput,
        *,
        beam_width: int = 15,
        verify_medicines: bool = True,
        use_remote_apis: Optional[bool] = None,
        image_label: str = "",
    ) -> Dict[str, Any]:
        """
        Analyze any full prescription image locally by combining Windows OCR (printed + general
        prescription text, dosages, patient details) with the 5-model RxHandBD-ML handwriting
        ensemble, then verifying detected medicines and attaching clinical uses.
        """
        rec = self._require_ocr()
        pil_img, label = load_pil_image(image, image_label=image_label)
        remote = (
            self.config.enable_remote_apis
            if use_remote_apis is None
            else bool(use_remote_apis)
        )

        t0 = time.perf_counter()
        rgb = to_rgb(pil_img)
        norm_img, _ = normalize_camera_lighting(rgb)
        is_multiline = looks_like_multiline_page(rgb)

        # 1 & 2. Run Windows built-in OCR and line/word segmentation concurrently
        fut_win = self._rx_pool.submit(run_windows_ocr, norm_img)
        lines_crops = segment_prescription_lines(norm_img, already_normalized=True)
        win_ocr = fut_win.result()
        win_lines_raw = [
            str(ln.get("text") or "").strip()
            for ln in (win_ocr.get("lines") or [])
            if str(ln.get("text") or "").strip()
        ]
        stopwords = {
            "rx", "tab", "tabs", "tablet", "tablets", "cap", "caps", "capsule", "capsules",
            "syp", "syrup", "susp", "suspension", "inj", "injection", "drop", "drops", "oint",
            "ointment", "gel", "cream", "spray", "inhaler", "date", "name", "age", "sex",
            "male", "female", "years", "yrs", "year", "dr", "doctor", "mbbs", "md", "ms",
            "patient", "address", "phone", "mobile", "tel", "email", "clinic", "hospital",
            "medical", "center", "centre", "care", "health", "city", "road", "street", "lane",
            "daily", "once", "twice", "thrice", "morning", "night", "noon", "evening", "bedtime",
            "after", "before", "meal", "meals", "food", "breakfast", "lunch", "dinner", "water",
            "days", "day", "week", "weeks", "month", "months", "continue", "advice", "diagnosis",
            "complaints", "signature", "follow", "visit", "review", "sig", "take", "use", "for",
            "and", "with", "the", "per", "oral", "mg", "mcg", "ml", "gm", "qty", "no", "id",
        }

        ml_lines: List[str] = []
        ml_word_records: List[List[Dict[str, Any]]] = []
        unclear_parts: List[str] = []
        total_words = 0

        # If Windows OCR already found rich multi-line text, still run RxHandBD-ML on up to 12
        # body lines so cursive Rx names are caught.
        crops_to_run = lines_crops
        if len(win_lines_raw) >= 3 and len(lines_crops) > 4:
            # Skip top printed letterhead lines if page has many lines
            start_idx = min(len(lines_crops) // 4, 3)
            crops_to_run = lines_crops[start_idx : start_idx + 12]

        flat_crops: List[Image.Image] = []
        line_spans: List[Tuple[int, int]] = []
        for crops in crops_to_run:
            start_i = len(flat_crops)
            flat_crops.extend(crops)
            line_spans.append((start_i, len(flat_crops)))

        with self._lock:
            batch_preds = rec.predict_pil_batch(
                flat_crops,
                beam_width=beam_width,
                use_lexicon=True,
                min_lexicon_score=87.0,
                return_details=True,
            )

        total_words = len(batch_preds)
        for s_i, e_i in line_spans:
            line_tokens: List[str] = []
            line_recs: List[Dict[str, Any]] = []
            for pred_res in batch_preds[s_i:e_i]:
                txt = str(pred_res.get("prediction") or "").strip()
                open_txt = str(pred_res.get("open_vocab") or "").strip()
                if not txt:
                    continue
                line_tokens.append(txt)
                top_cands = [
                    str(c.get("text") or "").strip()
                    for c in (pred_res.get("top_candidates") or [])[:4]
                    if c.get("text")
                ]
                if open_txt and open_txt not in top_cands:
                    top_cands.append(open_txt)
                lex_score = float(pred_res.get("lexicon_score") or 0.0)
                lex_matched = (
                    (bool(pred_res.get("lexicon_match")) and lex_score >= 87.0)
                    or (txt in rec._lexicon_set)
                    or (txt.lower() in rec.domain_words_lower)
                    or (bool(open_txt) and open_txt.lower() in rec.domain_words_lower)
                )
                line_recs.append(
                    {
                        "text": txt,
                        "open_text": open_txt,
                        "alts": top_cands,
                        "lexicon_matched": lex_matched,
                        "from_ml": True,
                    }
                )
            if line_tokens:
                ml_lines.append(" ".join(line_tokens))
                ml_word_records.append(line_recs)

        use_win_primary = len(win_lines_raw) >= 2 or (is_multiline and len(win_lines_raw) >= 1)
        if use_win_primary:
            recognized_lines = win_lines_raw
            model_label = "MediCare Hybrid OCR (Windows OCR + RxHandBD-ML)"
        else:
            recognized_lines = ml_lines if ml_lines else win_lines_raw
            model_label = "RxHandBD-ML 5-Model Ensemble (Local)"

        raw_transcription = "\n".join(recognized_lines)

        # Extract basic patient/visit fields & advice from lines
        patient_info: Dict[str, str] = {}
        advice: List[str] = []
        for ln in recognized_lines:
            low = ln.lower()
            if not patient_info.get("name"):
                m_pat = re.search(r"(?:patient|name)\s*[:\-]\s*([A-Za-z.\s]{2,40})", ln, re.I)
                if m_pat:
                    patient_info["name"] = re.split(r"\b(?:age|sex|date)\b", m_pat.group(1), flags=re.I)[0].strip(" :,-")
            if not patient_info.get("age_sex"):
                m_age = re.search(r"age\s*[:\-]\s*([0-9]{1,3}\s*(?:yrs?|years?|m|f)?(?:\s*[/,]\s*[mf])?)", ln, re.I)
                if m_age:
                    patient_info["age_sex"] = m_age.group(1).strip()
            if not patient_info.get("date"):
                m_dt = re.search(r"date\s*[:\-]\s*([0-9]{1,2}[/\-.][0-9]{1,2}[/\-.][0-9]{2,4})", ln, re.I)
                if m_dt:
                    patient_info["date"] = m_dt.group(1).strip()
            if not patient_info.get("clinic_or_hospital") and any(
                k in low for k in ("clinic", "hospital", "medical", "centre", "center")
            ) and not any(k in low for k in ("tab.", "cap.", "syp.", "mg")):
                patient_info["clinic_or_hospital"] = ln.strip()
            if any(low.startswith(p) for p in ("advice", "drink ", "rest ", "avoid ", "follow up", "review ")):
                advice.append(ln.strip())

        # Build candidate lines + tokens for medicine verification
        med_line_hints = ("tab", "cap", "syp", "susp", "inj", "drop", "oint", "gel", "cream", "spray", "mg", "mcg", "ml", "1+0+1", "1-0-1", "0+0+1", "1+1+1", "od", "bd", "tds")
        non_med_line_prefixes = ("patient", "name:", "age:", "date:", "phone", "tel", "mobile", "address", "email", "dr.", "dr ", "mbbs", "clinic", "hospital")

        medications: List[Dict[str, Any]] = []
        seen_brands = set()

        def _accept_med(v_res: Dict[str, Any], cand_query: str, line_context: str, strict_fuzzy: bool) -> bool:
            status = v_res.get("status")
            conf = float(v_res.get("confidence") or 0.0)
            brand = v_res.get("brand") or {}
            generic = v_res.get("generic") or {}
            if status not in ("verified", "fuzzy_match"):
                return False
            if strict_fuzzy and status == "fuzzy_match" and conf < 92.0:
                return False
            if not strict_fuzzy and conf < 84.0 and not brand:
                return False

            clin = v_res.get("clinical") or {}
            med_name = brand.get("name") or generic.get("name") or cand_query
            dedup_key = med_name.lower()
            if dedup_key in seen_brands:
                return False
            seen_brands.add(dedup_key)

            strength_form = " ".join(
                p for p in (brand.get("strength") or "", brand.get("dosage_form") or "") if p
            )
            drug_classes = generic.get("drug_class") or []
            used_for = clin.get("indications") or ""
            if not used_for and drug_classes:
                used_for = f"Drug class: {', '.join(drug_classes)}."
            if not used_for and clin.get("safety_note"):
                used_for = clin["safety_note"]
            if not used_for and generic.get("name"):
                used_for = f"Active ingredient: {generic['name']}. Check MedEx / DailyMed links below for full clinical indications."

            medications.append(
                {
                    "name": med_name,
                    "strength_or_form": strength_form,
                    "dosage_or_frequency": line_context if line_context != med_name else "",
                    "duration": "",
                    "instructions": "",
                    "generic_name": generic.get("name") or "",
                    "used_for": used_for,
                    "verification": v_res,
                }
            )
            return True

        if verify_medicines and self.verifier is not None:
            # Collect candidate groups in priority order, then verify concurrently
            candidate_groups: List[Tuple[List[str], List[str], str, bool]] = []
            for line_str in win_lines_raw:
                low_line = line_str.lower().strip()
                if any(low_line.startswith(pref) for pref in non_med_line_prefixes):
                    continue
                is_med_line = any(h in low_line for h in med_line_hints)
                raw_tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9+\-]*", line_str)
                for idx, tok in enumerate(raw_tokens):
                    if len(tok) < 3 or tok.lower() in stopwords or tok.isdigit():
                        continue
                    cand_queries = [tok]
                    if idx + 1 < len(raw_tokens):
                        nxt = raw_tokens[idx + 1]
                        if any(ch.isdigit() for ch in nxt) or nxt.lower() in ("ds", "sr", "xr", "plus", "extra", "max", "lc"):
                            cand_queries.insert(0, f"{tok} {nxt}")
                    candidate_groups.append((cand_queries, [], line_str, not is_med_line))

            for line_str, word_recs in zip(ml_lines, ml_word_records):
                for wr in word_recs:
                    token = wr["text"]
                    cleaned_tok = "".join(ch for ch in token if ch.isalnum() or ch in "-+")
                    if len(cleaned_tok) < 3 or cleaned_tok.lower() in stopwords or cleaned_tok.isdigit():
                        continue
                    if use_win_primary and not wr["lexicon_matched"]:
                        continue
                    cands = [cleaned_tok]
                    if wr.get("open_text"):
                        ot = "".join(ch for ch in wr["open_text"] if ch.isalnum() or ch in "-+")
                        if ot and ot.lower() != cleaned_tok.lower() and len(ot) >= 3:
                            cands.append(ot)
                    candidate_groups.append((cands, wr["alts"], line_str, use_win_primary))

            # Deduplicate unique (query, alts) verification calls and run concurrently
            unique_tasks: Dict[Tuple[str, Tuple[str, ...]], Any] = {}
            for queries, alts, _, _ in candidate_groups:
                alt_tup = tuple(alts[:4])
                for cq in queries:
                    key = (cq.lower(), alt_tup)
                    if key not in unique_tasks:
                        unique_tasks[key] = self._rx_pool.submit(
                            self.verifier.verify,
                            cq,
                            alt_candidates=alts,
                            use_remote_apis=remote,
                        )

            for queries, alts, line_str, strict_fuzzy in candidate_groups:
                alt_tup = tuple(alts[:4])
                for cq in queries:
                    v_res = unique_tasks[(cq.lower(), alt_tup)].result()
                    if _accept_med(v_res, cq, line_str, strict_fuzzy):
                        break

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return {
            "mode": "local_full_prescription",
            "model": model_label,
            "image": label,
            "elapsed_ms": elapsed_ms,
            "line_count": len(recognized_lines),
            "word_count": total_words,
            "data": {
                "raw_transcription": raw_transcription,
                "patient_info": patient_info,
                "clinical_notes": {},
                "medications": medications,
                "advice": advice,
                "unclear_parts": unclear_parts,
            },
        }

    def read_prescription(
        self,
        image: ImageInput,
        *,
        api_key: str = "",
        gemini_model: Optional[str] = None,
        verify_medicines: bool = True,
        use_remote_apis: Optional[bool] = None,
        image_label: str = "",
    ) -> Dict[str, Any]:
        """
        Transcribe an entire prescription photo via Gemini Vision if an API key is configured,
        or automatically run the local 5-model RxHandBD-ML full-prescription analyzer.
        """
        pil_img, label = load_pil_image(image, image_label=image_label)
        resolved_key = (
            api_key.strip()
            or self.config.gemini_api_key.strip()
            or os.environ.get("GEMINI_API_KEY", "").strip()
            or os.environ.get("GOOGLE_API_KEY", "").strip()
        )
        remote = (
            self.config.enable_remote_apis
            if use_remote_apis is None
            else bool(use_remote_apis)
        )
        if not resolved_key:
            return self.read_prescription_local(
                pil_img,
                verify_medicines=verify_medicines,
                use_remote_apis=remote,
                image_label=label,
            )

        model = gemini_model or self.config.gemini_model
        lexicon = self.recognizer.lexicon if self.recognizer is not None else None
        try:
            return read_prescription_with_gemini(
                pil_img=pil_img,
                image_label=label,
                api_key=resolved_key,
                gemini_model=model,
                lexicon=lexicon,
                verifier=self.verifier,
                verify_medicines=verify_medicines,
                use_remote_apis=remote,
            )
        except Exception as exc:
            if self.recognizer is None:
                raise
            local_res = self.read_prescription_local(
                pil_img,
                verify_medicines=verify_medicines,
                use_remote_apis=remote,
                image_label=label,
            )
            local_res["cloud_fallback_note"] = (
                f"Cloud vision fell back to local RxHandBD-ML 5-Model Ensemble ({exc})."
            )
            return local_res

    def explain_medicines(
        self,
        medicines: Sequence[str],
        *,
        api_key: str = "",
        gemini_model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Verify and summarize medicines in plain language using Gemini + clinical DB grounding."""
        resolved_key = api_key or self.config.gemini_api_key
        model = gemini_model or self.config.gemini_model
        return search_medicines_with_gemini(
            medicines=medicines,
            api_key=resolved_key,
            gemini_model=model,
            verifier=self.verifier,
        )
