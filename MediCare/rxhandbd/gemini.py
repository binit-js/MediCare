import base64
import io
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from PIL import Image

from .decode import lexicon_match
from .preprocess import to_rgb
from .verify import MedicineVerifier

_MODEL_FALLBACK_CACHE: Dict[str, str] = {}
_MODELS_LIST_CACHE: Optional[List[str]] = None


def _format_http_error(err: urllib.error.HTTPError) -> str:
    err_body = err.read().decode("utf-8", errors="replace")
    try:
        msg = json.loads(err_body).get("error", {}).get("message", err_body)
    except Exception:
        msg = err_body or str(err)
    return f"Gemini API error ({err.code}): {msg}"


def resolve_gemini_key(api_key: str = "") -> str:
    resolved_key = (
        api_key.strip()
        or os.environ.get("GEMINI_API_KEY", "").strip()
        or os.environ.get("GOOGLE_API_KEY", "").strip()
    )
    if not resolved_key:
        raise ValueError(
            "Gemini API key is required. Pass api_key or set GEMINI_API_KEY / GOOGLE_API_KEY."
        )
    return resolved_key


def _list_gemini_generate_models(api_key: str) -> List[str]:
    req = urllib.request.Request(
        "https://generativelanguage.googleapis.com/v1beta/models",
        headers={"x-goog-api-key": api_key},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raise RuntimeError(_format_http_error(err))

    excluded = (
        "tts",
        "image",
        "audio",
        "robotics",
        "computer",
        "embedding",
        "live",
        "aqa",
        "veo",
        "imagen",
    )
    out: List[str] = []
    for m in data.get("models", []):
        methods = m.get("supportedGenerationMethods") or []
        name = str(m.get("name") or "").split("/", 1)[-1]
        low = name.lower()
        if (
            "generateContent" in methods
            and "gemini" in low
            and not any(bad in low for bad in excluded)
        ):
            out.append(name)
    return out


def _pick_best_gemini_model(candidates: List[str], failed_models: Sequence[str]) -> Optional[str]:
    preferred = [
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-flash-latest",
        "gemini-flash-lite-latest",
        "gemini-3.8-flash",
        "gemini-3.7-flash",
        "gemini-3.6-flash",
        "gemini-3-flash-preview",
        "gemini-pro-latest",
    ]
    failed_set = set(failed_models)
    avail = [c for c in candidates if c not in failed_set]
    for p in preferred:
        if p in avail:
            return p
    flash = [c for c in avail if "flash" in c.lower()]
    return (flash or avail or [None])[0]


def _call_gemini_generate(api_key: str, model_id: str, body_bytes: bytes) -> Dict[str, Any]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(model_id)}:generateContent"
    req = urllib.request.Request(
        url,
        data=body_bytes,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _extract_gemini_text_and_json(api_resp: Dict[str, Any]) -> Tuple[str, Any, Dict[str, Any]]:
    cand = (api_resp.get("candidates") or [{}])[0]
    parts = cand.get("content", {}).get("parts", [])
    raw_text = "".join(
        str(p.get("text") or "") for p in parts if not p.get("thought")
    ).strip()
    clean = raw_text
    if clean.startswith("```"):
        clean = clean.strip("`")
        if clean.lower().startswith("json"):
            clean = clean[4:].strip()
    parsed: Any = None
    try:
        parsed = json.loads(clean)
    except Exception:
        start_idx = clean.find("{")
        end_idx = clean.rfind("}")
        if start_idx != -1 and end_idx > start_idx:
            try:
                parsed = json.loads(clean[start_idx : end_idx + 1])
            except Exception:
                parsed = None
        if parsed is None:
            m = re.search(r'"raw_transcription"\s*:\s*"((?:\\.|[^"\\])*)', clean)
            if m:
                try:
                    salvaged_txt = json.loads('"' + m.group(1) + '"')
                except Exception:
                    salvaged_txt = m.group(1).replace("\\n", "\n").replace('\\"', '"')
                parsed = {"raw_transcription": salvaged_txt}
    grounding = cand.get("groundingMetadata") or {}
    return raw_text, parsed, grounding


def _run_gemini_with_fallback(
    resolved_key: str,
    gemini_model: str,
    build_body_fn: Callable[[bool, bool], bytes],
    initial_json_mime: bool = True,
) -> Tuple[Dict[str, Any], str, float]:
    requested_model = (gemini_model or "gemini-3.5-flash").strip()
    model_used = _MODEL_FALLBACK_CACHE.get(requested_model, requested_model)
    t0 = time.perf_counter()

    def _invoke_with_retry(
        target_model: str,
        use_json_mime: bool = initial_json_mime,
        use_thinking_cfg: bool = True,
        attempt: int = 0,
    ) -> Dict[str, Any]:
        try:
            return _call_gemini_generate(
                resolved_key, target_model, build_body_fn(use_json_mime, use_thinking_cfg)
            )
        except TimeoutError:
            raise RuntimeError(
                f"Gemini API timed out after 180s on '{target_model}'. "
                "Try selecting 'gemini-3.5-flash' or 'gemini-3.5-flash-lite'."
            )
        except urllib.error.HTTPError as err:
            formatted = _format_http_error(err)
            if err.code == 400:
                if use_thinking_cfg:
                    return _invoke_with_retry(
                        target_model,
                        use_json_mime=use_json_mime,
                        use_thinking_cfg=False,
                        attempt=attempt,
                    )
                if use_json_mime:
                    return _invoke_with_retry(
                        target_model,
                        use_json_mime=False,
                        use_thinking_cfg=False,
                        attempt=attempt,
                    )
            if err.code in (429, 500, 503) and attempt == 0:
                time.sleep(1.5)
                return _invoke_with_retry(
                    target_model,
                    use_json_mime=use_json_mime,
                    use_thinking_cfg=use_thinking_cfg,
                    attempt=1,
                )
            raise RuntimeError(f"{err.code}::{formatted}")

    tried_models = [model_used]
    try:
        api_resp = _invoke_with_retry(model_used, use_json_mime=initial_json_mime)
    except RuntimeError as exc:
        msg = str(exc)
        retryable_codes = ("400::", "404::", "429::", "500::", "503::")
        if msg.startswith(retryable_codes):
            global _MODELS_LIST_CACHE
            if _MODELS_LIST_CACHE is not None:
                candidates = _MODELS_LIST_CACHE
            else:
                try:
                    candidates = _list_gemini_generate_models(resolved_key)
                    _MODELS_LIST_CACHE = candidates
                except Exception:
                    candidates = [
                        "gemini-3.5-flash",
                        "gemini-3.5-flash-lite",
                        "gemini-flash-latest",
                        "gemini-flash-lite-latest",
                        "gemini-3.8-flash",
                    ]

            api_resp = None
            last_err = msg.split("::", 1)[-1]
            for _ in range(3):
                fallback = _pick_best_gemini_model(candidates, tried_models)
                if not fallback:
                    break
                tried_models.append(fallback)
                model_used = fallback
                try:
                    api_resp = _invoke_with_retry(model_used, use_json_mime=initial_json_mime)
                    if msg.startswith("404::"):
                        _MODEL_FALLBACK_CACHE[requested_model] = model_used
                    break
                except RuntimeError as exc2:
                    m2 = str(exc2)
                    last_err = m2.split("::", 1)[-1]
                    if not m2.startswith(retryable_codes):
                        raise RuntimeError(last_err)
            if api_resp is None:
                raise RuntimeError(last_err)
        else:
            raise RuntimeError(msg.split("::", 1)[-1])

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return api_resp, model_used, elapsed_ms


def read_prescription_with_gemini(
    pil_img: Image.Image,
    image_label: str = "<memory>",
    api_key: str = "",
    gemini_model: str = "gemini-3.5-flash",
    lexicon: Optional[Sequence[str]] = None,
    verifier: Optional[MedicineVerifier] = None,
    verify_medicines: bool = True,
    use_remote_apis: bool = True,
) -> Dict[str, Any]:
    """Read a full multi-line prescription photo with Gemini Vision and verify extracted meds."""
    resolved_key = resolve_gemini_key(api_key)

    pil_img = to_rgb(pil_img)
    max_dim = 1024
    if max(pil_img.size) > max_dim:
        scale = max_dim / max(pil_img.size)
        pil_img = pil_img.resize(
            (int(pil_img.width * scale), int(pil_img.height * scale)),
            resample=Image.Resampling.LANCZOS,
        )

    buf = io.BytesIO()
    pil_img.save(buf, format="JPEG", quality=80)
    img_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    prompt = (
        "You are reading a medical prescription image. Carefully transcribe EVERY handwritten and printed "
        "clinical/medication detail that is actually visible in the image (keep clinic header boilerplate brief). "
        "Do not invent or guess missing words—if a word or number is unclear, list it in unclear_parts.\n"
        "Return valid JSON with this exact structure:\n"
        "{\n"
        '  "raw_transcription": "faithful line-by-line transcription of what is written",\n'
        '  "patient_info": {\n'
        '    "name": "",\n'
        '    "age_sex": "",\n'
        '    "date": "",\n'
        '    "id_number": "",\n'
        '    "clinic_or_hospital": ""\n'
        "  },\n"
        '  "clinical_notes": {\n'
        '    "complaints": "",\n'
        '    "diagnosis_or_impression": "",\n'
        '    "vitals_or_exam": ""\n'
        "  },\n"
        '  "medications": [\n'
        '    {"name": "", "strength_or_form": "", "dosage_or_frequency": "", "duration": "", "instructions": "", "generic_name": "", "used_for": ""}\n'
        "  ],\n"
        '  "advice": [""],\n'
        '  "unclear_parts": [""]\n'
        "}\n"
        "For each medication, also fill generic_name (active ingredient if known) and used_for "
        "(1-2 short sentences in VERY SIMPLE everyday words a patient can easily understand, avoiding medical jargon, "
        'e.g. "Reduces stomach acid, heartburn, and gas" or "Relieves fever and body pain").'
    )

    def _build_body(use_json_mime: bool, use_thinking_cfg: bool = True) -> bytes:
        gen_cfg: Dict[str, Any] = {
            "temperature": 0.1,
            "maxOutputTokens": 2560,
        }
        if use_thinking_cfg:
            gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
        if use_json_mime:
            gen_cfg["responseMimeType"] = "application/json"
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inlineData": {"mimeType": "image/jpeg", "data": img_b64}},
                    ]
                }
            ],
            "generationConfig": gen_cfg,
        }
        return json.dumps(payload).encode("utf-8")

    api_resp, model_used, elapsed_ms = _run_gemini_with_fallback(
        resolved_key, gemini_model, _build_body, initial_json_mime=True
    )
    raw_text, parsed_json, _ = _extract_gemini_text_and_json(api_resp)
    parsed = parsed_json if isinstance(parsed_json, dict) else {"raw_transcription": raw_text}

    meds = parsed.get("medications")
    if isinstance(meds, list):
        med_queries: List[str] = []
        med_indices: List[int] = []
        for idx, m in enumerate(meds):
            if isinstance(m, dict) and m.get("name"):
                name = str(m["name"]).strip()
                if lexicon:
                    snapped, score = lexicon_match(name, lexicon, min_score=80.0)
                    m["rxhand_vocab_match"] = snapped if score >= 80.0 else None
                    m["rxhand_vocab_score"] = round(score, 1)
                if verify_medicines and verifier is not None:
                    strength_or_form = str(m.get("strength_or_form") or "").strip()
                    combined = f"{name} {strength_or_form}".strip() if strength_or_form else name
                    med_queries.append(combined)
                    med_indices.append(idx)

        if verify_medicines and verifier is not None and med_queries:
            verifications = verifier.verify_many(
                med_queries, use_remote_apis=use_remote_apis, include_wikipedia=False
            )
            fallback_indices: List[int] = []
            fallback_generics: List[str] = []
            for idx, ver in zip(med_indices, verifications):
                meds[idx]["verification"] = ver
                if ver.get("status") == "unverified":
                    gen_hint = str(meds[idx].get("generic_name") or "").strip()
                    if gen_hint and len(gen_hint) >= 3:
                        fallback_indices.append(idx)
                        fallback_generics.append(gen_hint)
            if fallback_generics:
                cleaned_fallbacks = [
                    g.split("+")[0].split("/")[0].strip() for g in fallback_generics
                ]
                gen_vers = verifier.verify_many(
                    cleaned_fallbacks, use_remote_apis=use_remote_apis, include_wikipedia=False
                )
                for idx, gver in zip(fallback_indices, gen_vers):
                    if gver.get("status") in ("verified", "fuzzy_match"):
                        meds[idx]["verification"] = gver

    return {
        "mode": "gemini_full_prescription",
        "image": image_label,
        "model": model_used,
        "elapsed_ms": elapsed_ms,
        "input_size": {"width": pil_img.width, "height": pil_img.height},
        "data": parsed,
    }


def search_medicines_with_gemini(
    medicines: Sequence[str],
    api_key: str = "",
    gemini_model: str = "gemini-3.5-flash",
    verifier: Optional[MedicineVerifier] = None,
) -> Dict[str, Any]:
    """
    Verify extracted medicine names and explain what each medicine is used for in plain language.
    Uses Gemini Google Search grounding when available, with automatic fallback to local
    BD catalog + NIH RxNorm/openFDA/PubChem grounded Gemini synthesis.
    """
    resolved_key = resolve_gemini_key(api_key)
    clean_meds = [str(m).strip() for m in medicines if str(m).strip()][:12]
    if not clean_meds:
        raise ValueError("Provide at least one medicine name to search.")

    schema_instructions = (
        "Respond ONLY with valid JSON matching this exact structure (no extra prose):\n"
        "{\n"
        '  "results": [\n'
        "    {\n"
        '      "query": "exact input string",\n'
        '      "is_valid_medicine": true,\n'
        '      "confirmed_name": "verified brand or generic name",\n'
        '      "generic_name": "active pharmaceutical ingredient(s)",\n'
        '      "drug_class": "therapeutic class",\n'
        '      "used_for": "1-2 short sentences in VERY SIMPLE everyday words a patient can easily understand (no heavy medical jargon).",\n'
        '      "key_warnings": "1 concise sentence of key safety warnings or precautions."\n'
        "    }\n"
        "  ]\n"
        "}"
    )

    med_list_str = "\n".join(f"- {m}" for m in clean_meds)
    search_prompt = (
        "Search Google (including Bangladesh drug references like MedEx/DGDA and clinical sources "
        "like Drugs.com/NIH) for each medicine name below extracted from a medical prescription.\n"
        "For each item, verify whether it is a real medicine brand or generic name (correcting any "
        "obvious 1-2 letter OCR spelling error if clear) and explain clearly in plain English what it is used for.\n\n"
        f"Extracted medicines:\n{med_list_str}\n\n{schema_instructions}"
    )

    requested_model = (gemini_model or "gemini-3.5-flash").strip()
    model_used = _MODEL_FALLBACK_CACHE.get(requested_model, requested_model)
    t0 = time.perf_counter()
    api_resp: Optional[Dict[str, Any]] = None
    search_mode = "google_search"

    try:
        search_body = json.dumps(
            {
                "contents": [{"parts": [{"text": search_prompt}]}],
                "tools": [{"google_search": {}}],
                "generationConfig": {"temperature": 0.1, "maxOutputTokens": 2048},
            }
        ).encode("utf-8")
        api_resp = _call_gemini_generate(resolved_key, model_used, search_body)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    except Exception:
        api_resp = None

    verifications: List[Dict[str, Any]] = []
    if api_resp is None:
        search_mode = "clinical_db_gemini"
        if verifier is not None:
            verifications = verifier.verify_many(clean_meds, include_wikipedia=False)

        context_lines = []
        for idx, m in enumerate(clean_meds):
            v = verifications[idx] if idx < len(verifications) else {}
            b = v.get("brand") or {}
            g = v.get("generic") or {}
            clin = v.get("clinical") or {}
            if v.get("status") in ("verified", "fuzzy_match"):
                fact = (
                    f"- {m} => Catalog/API Match: brand={b.get('name') or 'N/A'}, "
                    f"generic={g.get('name') or 'Unknown'}, "
                    f"class={', '.join(g.get('drug_class') or []) or 'N/A'}, "
                    f"indications={clin.get('indications') or 'N/A'}, "
                    f"warnings={clin.get('warnings') or clin.get('safety_note') or 'N/A'}"
                )
            else:
                fact = f"- {m} => No local catalog/FDA match; identify from medical knowledge if real."
            context_lines.append(fact)

        grounded_prompt = (
            "You are a helpful pharmacist explaining medicines to a patient. Using the verified database facts below "
            "(BD DGDA/MedEx, NIH RxNorm, openFDA, PubChem) and pharmacology knowledge, explain what each medicine "
            "is used for in VERY SIMPLE, everyday words (avoid technical medical jargon; keep it 1-2 short sentences).\n\n"
            "Extracted medicines & verified database facts:\n"
            + "\n".join(context_lines)
            + "\n\n"
            + schema_instructions
        )

        def _build_plain_body(use_json_mime: bool, use_thinking_cfg: bool = True) -> bytes:
            gen_cfg: Dict[str, Any] = {"temperature": 0.1, "maxOutputTokens": 2048}
            if use_thinking_cfg:
                gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
            if use_json_mime:
                gen_cfg["responseMimeType"] = "application/json"
            return json.dumps(
                {
                    "contents": [{"parts": [{"text": grounded_prompt}]}],
                    "generationConfig": gen_cfg,
                }
            ).encode("utf-8")

        api_resp, model_used, elapsed_ms = _run_gemini_with_fallback(
            resolved_key, model_used, _build_plain_body, initial_json_mime=True
        )

    raw_text, parsed_json, grounding = _extract_gemini_text_and_json(api_resp)

    items: List[Dict[str, Any]] = []
    if isinstance(parsed_json, dict) and isinstance(parsed_json.get("results"), list):
        items = [r for r in parsed_json["results"] if isinstance(r, dict)]
    elif isinstance(parsed_json, list):
        items = [r for r in parsed_json if isinstance(r, dict)]
    elif raw_text:
        items = [
            {
                "query": clean_meds[0],
                "is_valid_medicine": True,
                "confirmed_name": clean_meds[0],
                "generic_name": "",
                "drug_class": "",
                "used_for": raw_text,
                "key_warnings": "",
            }
        ]

    web_sources: List[Dict[str, str]] = []
    seen_urls = set()
    for chunk in grounding.get("groundingChunks") or []:
        web = chunk.get("web") or {}
        uri = str(web.get("uri") or "").strip()
        title = str(web.get("title") or uri).strip()
        if uri and uri not in seen_urls:
            seen_urls.add(uri)
            web_sources.append({"title": title, "url": uri})
        if len(web_sources) >= 6:
            break

    if not web_sources and verifications:
        for v in verifications:
            links = v.get("links") or {}
            bname = (
                (v.get("brand") or {}).get("name")
                or (v.get("generic") or {}).get("name")
                or v.get("query")
            )
            for label, key_name in [
                ("MedEx BD", "medex"),
                ("DailyMed", "dailymed"),
                ("PubChem", "pubchem"),
            ]:
                uri = links.get(key_name)
                if uri and uri not in seen_urls:
                    seen_urls.add(uri)
                    web_sources.append({"title": f"{label}: {bname}", "url": uri})
                if len(web_sources) >= 6:
                    break
            if len(web_sources) >= 6:
                break

    search_queries = [
        str(q).strip() for q in (grounding.get("webSearchQueries") or []) if str(q).strip()
    ]

    return {
        "mode": "gemini_google_search",
        "search_mode": search_mode,
        "model": model_used,
        "elapsed_ms": elapsed_ms,
        "results": items,
        "web_sources": web_sources,
        "search_queries": search_queries,
    }
