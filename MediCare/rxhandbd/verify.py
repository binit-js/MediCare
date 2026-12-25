"""
Medicine Verification Pipeline for RxHandBD-ML.

Combines:
1. Local Bangladesh Medicine Catalog (DGDA + MedEx SQLite database) for high-accuracy
   brand-to-generic resolution, dosage forms, strengths, manufacturers, and BDT pricing.
2. Free live official clinical APIs (NIH RxNorm / RxClass, openFDA Drug Label, and
   NIH PubChem fallback) for generic standardization, pharmacologic classes,
   indications, and safety warnings.
"""

from __future__ import annotations

import gzip
import http.client
import json
import math
import re
import sqlite3
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from rapidfuzz import fuzz, process

from .config import resolve_db_path

DEFAULT_BD_DB_PATH = resolve_db_path()

_FORM_WORDS = {
    "rx": "",
    "tab": "Tablet",
    "tabs": "Tablet",
    "tablet": "Tablet",
    "tablets": "Tablet",
    "cap": "Capsule",
    "caps": "Capsule",
    "capsule": "Capsule",
    "capsules": "Capsule",
    "syp": "Syrup",
    "syrup": "Syrup",
    "susp": "Suspension",
    "suspension": "Suspension",
    "inj": "Injection",
    "injection": "Injection",
    "drop": "Drops",
    "drops": "Drops",
    "drp": "Drops",
    "oint": "Ointment",
    "ointment": "Ointment",
    "crm": "Cream",
    "cream": "Cream",
    "gel": "Gel",
    "spray": "Spray",
    "inh": "Inhaler",
    "inhaler": "Inhaler",
    "supp": "Suppository",
    "suppository": "Suppository",
    "sol": "Solution",
    "soln": "Solution",
    "solution": "Solution",
    "powder": "Powder",
    "pdr": "Powder",
    "lotion": "Lotion",
    "inf": "Infusion",
    "infusion": "Infusion",
}

_BRAND_SUFFIXES = (
    "ds",
    "sr",
    "xr",
    "er",
    "cr",
    "mr",
    "dr",
    "dt",
    "md",
    "od",
    "bd",
    "plus",
    "max",
    "forte",
    "extra",
    "extend",
    "advance",
    "junior",
    "kid",
    "kids",
    "pediatric",
    "paediatric",
    "iv",
    "im",
)

_NON_DRUG_STOPWORDS = {
    "tab",
    "tablet",
    "cap",
    "capsule",
    "syp",
    "syrup",
    "inj",
    "injection",
    "drop",
    "drops",
    "daily",
    "once",
    "twice",
    "thrice",
    "morning",
    "night",
    "noon",
    "after",
    "before",
    "meal",
    "food",
    "days",
    "day",
    "week",
    "weeks",
    "month",
    "months",
    "continue",
    "follow",
    "review",
    "advice",
    "normal",
    "pulse",
    "temp",
    "fever",
    "cough",
    "pain",
    "headache",
    "palpitation",
    "diagnosis",
    "complaint",
    "complaints",
    "history",
    "examination",
    "male",
    "female",
    "years",
    "year",
    "patient",
    "name",
    "date",
    "age",
    "sex",
    "rx",
}

_STRENGTH_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|ug|g|gm|ml|l|iu|%|w/v|w/w|mg/ml|mg/5ml|mcg/puff)\b",
    re.IGNORECASE,
)
_BARE_TRAILING_NUM_RE = re.compile(r"\s+\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)?\s*$")
_DOSAGE_SCHED_RE = re.compile(r"\b\d+\s*\+\s*\d+\s*\+\s*\d+\b")


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _trim_clinical_text(text: str, max_len: int = 280) -> str:
    """Strip noisy FDA section prefixes and truncate cleanly on a sentence/word boundary."""
    if not text:
        return ""
    cleaned = _clean_whitespace(text)
    cleaned = re.sub(
        r"^(?:\d+(?:\.\d+)?\s*)?"
        r"(?:INDICATIONS AND USAGE|INDICATIONS|USES|WARNINGS AND PRECAUTIONS|"
        r"WARNINGS AND CAUTIONS|BOXED WARNING|WARNING|WARNINGS|CONTRAINDICATIONS)\s*:?\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    # Trim verbose FDA phrasing for cleaner readability
    cleaned = re.sub(
        r"^.*?is\s+(?:a|an)\s+[^.]{3,60}?\s+indicated\s+for\s+(?:the\s+)?(?:treatment|relief|management)\s+of\s+(?:patients\s+with\s+)?",
        "Used to treat ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"^.*?\bare\s+indicated\s+for\s+(?:the\s+)?(?:treatment|relief|management)\s+of\s+",
        "Used to treat ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"^\s*•\s*", "", cleaned)
    if len(cleaned) <= max_len:
        return cleaned
    snippet = cleaned[:max_len]
    # Prefer ending at a complete sentence if reasonably long
    last_dot = snippet.rfind(". ")
    if last_dot >= int(max_len * 0.55):
        return snippet[: last_dot + 1]
    last_space = snippet.rfind(" ")
    if last_space > 0:
        return snippet[:last_space].rstrip(",;:") + "..."
    return snippet + "..."


@dataclass
class ParsedQuery:
    raw: str
    cleaned: str
    base_no_suffix: str
    extracted_form: str
    extracted_strength: str
    is_stopword_or_noise: bool


def parse_medicine_query(raw_query: str) -> ParsedQuery:
    """Extract normalized medicine name, optional dosage form, and strength from OCR text."""
    raw = _clean_whitespace(raw_query)
    if not raw:
        return ParsedQuery("", "", "", "", "", True)

    working = _DOSAGE_SCHED_RE.sub(" ", raw)
    # Strip parenthetical synonyms like "Paracetamol (Acetaminophen)"
    working = _clean_whitespace(re.sub(r"\([^)]*\)", " ", working))

    # Extract and strip explicit strength tokens first (e.g., "500mg", "20 mg")
    strengths = _STRENGTH_RE.findall(working)
    extracted_strength = _clean_whitespace(" ".join(strengths))
    working = _STRENGTH_RE.sub(" ", working)
    working = _BARE_TRAILING_NUM_RE.sub("", working)
    working = _clean_whitespace(working)

    extracted_form = ""

    # Strip leading form tokens like "Tab.", "Cap", "Syp.", "Rx"
    tokens = working.split()
    while tokens:
        head_clean = tokens[0].strip(".:,-/()").lower()
        if head_clean in _FORM_WORDS:
            if not extracted_form and _FORM_WORDS[head_clean]:
                extracted_form = _FORM_WORDS[head_clean]
            tokens.pop(0)
        else:
            break

    # Strip trailing form tokens like "Napa Tab." or "Napa 500mg Tab."
    while tokens:
        tail_clean = tokens[-1].strip(".:,-/()").lower()
        if tail_clean in _FORM_WORDS and len(tokens) > 1:
            if not extracted_form and _FORM_WORDS[tail_clean]:
                extracted_form = _FORM_WORDS[tail_clean]
            tokens.pop()
        else:
            break

    # Also drop any remaining embedded form tokens if multiple words remain
    if len(tokens) > 1:
        kept: List[str] = []
        for tok in tokens:
            t_clean = tok.strip(".:,-/()").lower()
            if t_clean in _FORM_WORDS:
                if not extracted_form and _FORM_WORDS[t_clean]:
                    extracted_form = _FORM_WORDS[t_clean]
            else:
                kept.append(tok)
        if kept:
            tokens = kept

    working = _clean_whitespace(" ".join(tokens).strip(".,:;+-/()"))

    # Optional suffix-stripped base fallback (e.g. "HPR DS" -> "HPR", "Napa Extend" -> "Napa")
    base_tokens = working.split()
    while len(base_tokens) > 1 and base_tokens[-1].lower() in _BRAND_SUFFIXES:
        base_tokens.pop()
    base_no_suffix = " ".join(base_tokens)

    alpha_count = sum(1 for ch in working if ch.isalpha())
    low = working.lower()
    is_noise = alpha_count < 2 or low in _NON_DRUG_STOPWORDS
    return ParsedQuery(
        raw=raw,
        cleaned=working,
        base_no_suffix=base_no_suffix,
        extracted_form=extracted_form,
        extracted_strength=extracted_strength,
        is_stopword_or_noise=is_noise,
    )


class MedicineVerifier:
    """
    Thread-safe medicine verifier combining a local DGDA+MedEx Bangladesh catalog
    with cached live lookups against NIH RxNorm, openFDA, and PubChem.
    """

    def __init__(
        self,
        db_path: Optional[Path] = None,
        enable_remote_apis: bool = True,
        http_timeout: float = 1.2,
    ) -> None:
        self.db_path = Path(db_path) if db_path is not None else resolve_db_path()
        self.enable_remote_apis = enable_remote_apis
        self.http_timeout = float(http_timeout)
        self._cache_lock = threading.Lock()
        self._http_local = threading.local()
        self._api_pool = ThreadPoolExecutor(max_workers=6)
        self._rxnorm_cache: Dict[str, Optional[Dict[str, Any]]] = {}
        self._fda_cache: Dict[str, Optional[Dict[str, Any]]] = {}
        self._pubchem_cache: Dict[str, Optional[Dict[str, Any]]] = {}
        self._wiki_cache: Dict[str, str] = {}
        self._verify_cache: Dict[str, Dict[str, Any]] = {}

        # In-memory index of the local BD catalog
        self.brand_records: Dict[str, List[Dict[str, Any]]] = {}
        self.compact_brand_map: Dict[str, str] = {}
        self.brand_keys: List[str] = []
        self._brand_keys_by_len: Dict[int, List[str]] = {}
        self.generic_records: Dict[str, List[Dict[str, Any]]] = {}
        self.generic_keys: List[str] = []
        self._generic_keys_by_len: Dict[int, List[str]] = {}
        self.total_records: int = 0

        self._load_local_catalog()

    @staticmethod
    def _cache_put(cache: Dict[Any, Any], key: Any, value: Any, max_entries: int = 4096) -> None:
        if len(cache) >= max_entries and key not in cache:
            cache.pop(next(iter(cache)), None)
        cache[key] = value

    def _load_local_catalog(self) -> None:
        if not self.db_path.is_file():
            return
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            cur = conn.execute(
                "SELECT brand_name, brand_lower, brand_compact, generic_name, generic_lower, "
                "strength, dosage_form, manufacturer, price_info, drug_class, safety_note, source "
                "FROM medicines"
            )
            for row in cur:
                rec = {
                    "brand_name": row["brand_name"],
                    "generic_name": row["generic_name"] or "",
                    "strength": row["strength"] or "",
                    "dosage_form": row["dosage_form"] or "",
                    "manufacturer": row["manufacturer"] or "",
                    "price_info": row["price_info"] or "",
                    "drug_class": row["drug_class"] or "",
                    "safety_note": row["safety_note"] or "",
                    "source": row["source"] or "BD",
                }
                b_low = row["brand_lower"]
                b_cmp = row["brand_compact"]
                g_low = row["generic_lower"] or ""

                self.brand_records.setdefault(b_low, []).append(rec)
                if b_cmp and b_cmp not in self.compact_brand_map:
                    self.compact_brand_map[b_cmp] = b_low
                if g_low:
                    self.generic_records.setdefault(g_low, []).append(rec)
                self.total_records += 1

            self.brand_keys = list(self.brand_records.keys())
            for k in self.brand_keys:
                self._brand_keys_by_len.setdefault(len(k), []).append(k)
            self.generic_keys = list(self.generic_records.keys())
            for k in self.generic_keys:
                self._generic_keys_by_len.setdefault(len(k), []).append(k)
        finally:
            conn.close()

    def catalog_stats(self) -> Dict[str, Any]:
        return {
            "db_ready": self.total_records > 0,
            "total_products": self.total_records,
            "unique_brands": len(self.brand_keys),
            "unique_generics": len(self.generic_keys),
            "remote_apis_enabled": self.enable_remote_apis,
        }

    # --- Local Bangladesh Catalog Matching ---

    def _pick_best_variant(
        self,
        records: List[Dict[str, Any]],
        extracted_form: str,
        extracted_strength: str,
    ) -> Dict[str, Any]:
        if len(records) == 1:
            return records[0]

        ext_form_low = extracted_form.lower()
        ext_str_cmp = _compact(extracted_strength)

        def _score(rec: Dict[str, Any]) -> Tuple[int, int, int, int, int]:
            form_hit = 1 if (ext_form_low and ext_form_low in rec["dosage_form"].lower()) else 0
            str_hit = 1 if (ext_str_cmp and ext_str_cmp in _compact(rec["strength"])) else 0
            has_class = 1 if rec["drug_class"] else 0
            has_safety = 1 if rec["safety_note"] else 0
            has_price = 1 if rec["price_info"] else 0
            return (form_hit, str_hit, has_class, has_safety, has_price)

        return max(records, key=_score)

    def _match_local_catalog(
        self, parsed: ParsedQuery
    ) -> Optional[Dict[str, Any]]:
        if not self.brand_keys or not parsed.cleaned:
            return None

        queries_to_try = [parsed.cleaned]
        if parsed.base_no_suffix and parsed.base_no_suffix.lower() != parsed.cleaned.lower():
            queries_to_try.append(parsed.base_no_suffix)

        # 1. Exact brand match (exact lowercase or compact alphanumeric like T-Cef == Tcef)
        for idx, q in enumerate(queries_to_try):
            q_low = q.lower()
            q_cmp = _compact(q)
            penalty = 2.0 if idx > 0 else 0.0
            if q_low in self.brand_records:
                recs = self.brand_records[q_low]
                return {
                    "match_type": "brand_exact",
                    "confidence": round(100.0 - penalty, 1),
                    "matched_key": q_low,
                    "primary": self._pick_best_variant(
                        recs, parsed.extracted_form, parsed.extracted_strength
                    ),
                    "variants": recs,
                }
            if q_cmp and q_cmp in self.compact_brand_map:
                b_low = self.compact_brand_map[q_cmp]
                recs = self.brand_records[b_low]
                return {
                    "match_type": "brand_exact",
                    "confidence": round(98.5 - penalty, 1),
                    "matched_key": b_low,
                    "primary": self._pick_best_variant(
                        recs, parsed.extracted_form, parsed.extracted_strength
                    ),
                    "variants": recs,
                }

        # 2. Exact generic match in BD catalog
        for idx, q in enumerate(queries_to_try):
            q_low = q.lower()
            penalty = 2.0 if idx > 0 else 0.0
            if q_low in self.generic_records:
                recs = self.generic_records[q_low]
                return {
                    "match_type": "generic_exact",
                    "confidence": round(100.0 - penalty, 1),
                    "matched_key": q_low,
                    "primary": self._pick_best_variant(
                        recs, parsed.extracted_form, parsed.extracted_strength
                    ),
                    "variants": recs,
                }

        # 3. Fuzzy brand match (strict length-aware threshold to avoid false positives)
        q_main = parsed.cleaned.lower()
        q_len = len(q_main)
        min_score = 90.0 if q_len <= 4 else 84.0
        r = min_score / 100.0
        min_l = max(1, math.ceil(q_len * r / (2.0 - r)))
        max_l = math.floor(q_len * (2.0 - r) / r)
        brand_candidates: List[str] = []
        for l_bucket in range(min_l, max_l + 1):
            bucket = self._brand_keys_by_len.get(l_bucket)
            if bucket:
                brand_candidates.extend(bucket)
        best_brand = (
            process.extractOne(
                q_main, brand_candidates, scorer=fuzz.ratio, score_cutoff=min_score
            )
            if brand_candidates
            else None
        )
        if best_brand is not None:
            cand_key, score, _ = best_brand
            # Require stronger score if first letter differs (common handwriting mistake vs noise)
            eff_min = min_score if cand_key[0] == q_main[0] else max(min_score, 87.5)
            if score >= eff_min:
                recs = self.brand_records[cand_key]
                return {
                    "match_type": "brand_fuzzy",
                    "confidence": round(float(score), 1),
                    "matched_key": cand_key,
                    "primary": self._pick_best_variant(
                        recs, parsed.extracted_form, parsed.extracted_strength
                    ),
                    "variants": recs,
                }

        # 4. Fuzzy generic match (for longer generic names like "Paracetmol" -> "paracetamol")
        if q_len >= 6 and self.generic_keys:
            r_gen = 0.86
            g_min_l = max(1, math.ceil(q_len * r_gen / (2.0 - r_gen)))
            g_max_l = math.floor(q_len * (2.0 - r_gen) / r_gen)
            gen_candidates: List[str] = []
            for l_bucket in range(g_min_l, g_max_l + 1):
                bucket = self._generic_keys_by_len.get(l_bucket)
                if bucket:
                    gen_candidates.extend(bucket)
            best_gen = (
                process.extractOne(
                    q_main, gen_candidates, scorer=fuzz.ratio, score_cutoff=86.0
                )
                if gen_candidates
                else None
            )
            if best_gen is not None and best_gen[1] >= 86.0:
                cand_key, score, _ = best_gen
                recs = self.generic_records[cand_key]
                return {
                    "match_type": "generic_fuzzy",
                    "confidence": round(float(score), 1),
                    "matched_key": cand_key,
                    "primary": self._pick_best_variant(
                        recs, parsed.extracted_form, parsed.extracted_strength
                    ),
                    "variants": recs,
                }

        return None

    # --- Live Official Free APIs ---

    def _http_get_json(self, url: str) -> Optional[Dict[str, Any]]:
        parsed_url = urllib.parse.urlsplit(url)
        if parsed_url.scheme == "https" and parsed_url.netloc:
            conns: Dict[str, http.client.HTTPSConnection] = getattr(
                self._http_local, "conns", None
            )
            if conns is None:
                conns = {}
                self._http_local.conns = conns
            host = parsed_url.netloc
            path_q = parsed_url.path or "/"
            if parsed_url.query:
                path_q = f"{path_q}?{parsed_url.query}"
            headers = {
                "User-Agent": "RxHandBD-ML-Verifier/1.0",
                "Accept-Encoding": "gzip",
                "Connection": "keep-alive",
            }
            for attempt in range(2):
                conn = conns.get(host)
                if conn is None:
                    conn = http.client.HTTPSConnection(host, timeout=self.http_timeout)
                    conns[host] = conn
                try:
                    conn.request("GET", path_q, headers=headers)
                    resp = conn.getresponse()
                    raw = resp.read()
                    if resp.status == 200:
                        if resp.getheader("Content-Encoding", "").lower() == "gzip":
                            raw = gzip.decompress(raw)
                        return json.loads(raw.decode("utf-8"))
                    if 300 <= resp.status < 400 and resp.getheader("Location"):
                        break
                    return None
                except (http.client.HTTPException, OSError, TimeoutError):
                    try:
                        conn.close()
                    except Exception:
                        pass
                    conns.pop(host, None)
                    if attempt == 1:
                        return None
                except Exception:
                    return None

        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "RxHandBD-ML-Verifier/1.0",
                "Accept-Encoding": "gzip",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.http_timeout) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError:
            return None
        except Exception:
            return None

    @staticmethod
    def _split_ingredients(generic_name: str) -> List[str]:
        if not generic_name:
            return []
        parts = re.split(r"\s*[+/&,]\s*", generic_name)
        cleaned = []
        for p in parts:
            # Strip salt suffixes only as fallback later; keep clean ingredient
            item = _clean_whitespace(re.sub(r"\([^)]*\)", "", p))
            if item and len(item) >= 2:
                cleaned.append(item)
        return cleaned

    def _query_rxnorm(self, term: str, allow_fuzzy: bool = True) -> Optional[Dict[str, Any]]:
        term_clean = _clean_whitespace(term)
        if not term_clean or len(term_clean) < 3:
            return None
        cache_key = f"{term_clean.lower()}::{int(allow_fuzzy)}"
        with self._cache_lock:
            if cache_key in self._rxnorm_cache:
                return self._rxnorm_cache[cache_key]

        rxcui: Optional[str] = None
        matched_score: float = 0.0

        # 1. Exact RxNorm lookup
        q_enc = urllib.parse.quote(term_clean)
        exact_data = self._http_get_json(
            f"https://rxnav.nlm.nih.gov/REST/rxcui.json?name={q_enc}&search=1"
        )
        rxids = (exact_data or {}).get("idGroup", {}).get("rxnormId") or []
        if rxids:
            rxcui = str(rxids[0])
            matched_score = 100.0

        # 2. Approximate RxNorm lookup (validating similarity to prevent false matches)
        if not rxcui and allow_fuzzy:
            approx_data = self._http_get_json(
                f"https://rxnav.nlm.nih.gov/REST/approximateTerm.json?term={q_enc}&maxEntries=5"
            )
            cands = (approx_data or {}).get("approximateGroup", {}).get("candidate") or []
            if cands:
                top_cands = [c for c in cands[:3] if c.get("rxcui")]
                prop_futs = [
                    (
                        c,
                        str(c.get("rxcui")),
                        self._api_pool.submit(
                            self._http_get_json,
                            f"https://rxnav.nlm.nih.gov/REST/rxcui/{c.get('rxcui')}/properties.json",
                        ),
                    )
                    for c in top_cands
                ]
                # Pick first candidate whose properties name is genuinely close
                for cand, cand_id, pf in prop_futs:
                    props_data = pf.result()
                    props = (props_data or {}).get("properties") or {}
                    cand_name = str(props.get("name") or "")
                    if not cand_name:
                        continue
                    sim = float(fuzz.ratio(term_clean.lower(), cand_name.lower()))
                    # Allow international synonym mappings (e.g., paracetamol -> acetaminophen)
                    # only when RxNorm approximateTerm score is strong (>= 15) OR similarity >= 80
                    approx_val = float(cand.get("score") or 0.0)
                    if sim >= 80.0 or approx_val >= 20.0:
                        rxcui = cand_id
                        matched_score = round(max(sim, min(99.0, approx_val * 3.5)), 1)
                        result = self._enrich_rxcui_details(rxcui, props, matched_score)
                        with self._cache_lock:
                            self._rxnorm_cache[cache_key] = result
                        return result

        if not rxcui:
            with self._cache_lock:
                self._rxnorm_cache[cache_key] = None
            return None

        props_data = self._http_get_json(
            f"https://rxnav.nlm.nih.gov/REST/rxcui/{rxcui}/properties.json"
        )
        props = (props_data or {}).get("properties") or {}
        result = self._enrich_rxcui_details(rxcui, props, matched_score)
        with self._cache_lock:
            self._rxnorm_cache[cache_key] = result
        return result

    def _enrich_rxcui_details(
        self, rxcui: str, props: Dict[str, Any], match_score: float
    ) -> Dict[str, Any]:
        classes: List[str] = []
        seen_cls = set()

        # Prefer FDASPL (has_epc / has_moa) then ATC (excluding combination-only entries)
        spl_data = self._http_get_json(
            f"https://rxnav.nlm.nih.gov/REST/rxclass/class/byRxcui.json?rxcui={rxcui}&relaSource=FDASPL"
        )
        for item in (spl_data or {}).get("rxclassDrugInfoList", {}).get("rxclassDrugInfo", []):
            rela = str(item.get("rela") or "").lower()
            cname = str(item.get("rxclassMinConceptItem", {}).get("className") or "").strip()
            if cname and rela in ("has_epc", "has_moa", "") and cname.lower() not in seen_cls:
                seen_cls.add(cname.lower())
                classes.append(cname)

        if not classes:
            atc_data = self._http_get_json(
                f"https://rxnav.nlm.nih.gov/REST/rxclass/class/byRxcui.json?rxcui={rxcui}&relaSource=ATC"
            )
            for item in (atc_data or {}).get("rxclassDrugInfoList", {}).get("rxclassDrugInfo", []):
                cname = str(item.get("rxclassMinConceptItem", {}).get("className") or "").strip()
                if (
                    cname
                    and "combination" not in cname.lower()
                    and cname.lower() not in seen_cls
                ):
                    seen_cls.add(cname.lower())
                    classes.append(cname)

        return {
            "rxcui": rxcui,
            "name": str(props.get("name") or "").strip(),
            "synonym": str(props.get("synonym") or "").strip(),
            "tty": str(props.get("tty") or "").strip(),
            "classes": classes[:4],
            "match_score": match_score,
        }

    def _query_openfda(
        self, generic_name: str, prefer_form: str = ""
    ) -> Optional[Dict[str, Any]]:
        name_clean = _clean_whitespace(generic_name)
        if not name_clean or len(name_clean) < 3:
            return None
        prefer_oral = any(
            k in (prefer_form or "").lower()
            for k in ("tab", "cap", "syp", "syrup", "susp", "oral", "")
        ) and not any(
            k in (prefer_form or "").lower()
            for k in ("drop", "eye", "ophthalm", "oint", "cream", "gel", "ear", "nasal")
        )
        cache_key = f"{name_clean.lower()}::oral={int(prefer_oral)}"
        with self._cache_lock:
            if cache_key in self._fda_cache:
                return self._fda_cache[cache_key]

        # Escape quotes for Lucene search
        safe_term = name_clean.replace('"', "")
        queries: List[str] = []
        if prefer_oral:
            queries.append(f'openfda.generic_name:"{safe_term}"+AND+openfda.route:"ORAL"')
        queries.extend(
            [
                f'openfda.generic_name:"{safe_term}"',
                f'openfda.substance_name:"{safe_term}"',
            ]
        )
        fda_result: Optional[Dict[str, Any]] = None
        for q in queries:
            url = (
                "https://api.fda.gov/drug/label.json?search="
                + urllib.parse.quote(q, safe="+")
                + "&limit=2"
            )
            data = self._http_get_json(url)
            results = (data or {}).get("results") or []
            if not results:
                continue

            def _label_rank(r: Dict[str, Any]) -> Tuple[int, int, int]:
                op = r.get("openfda") or {}
                gens = op.get("generic_name") or []
                routes = [str(x).upper() for x in (op.get("route") or [])]
                single_ing = 1 if (len(gens) == 1 and name_clean.lower() in gens[0].lower()) else 0
                route_hit = (
                    1
                    if (prefer_oral and "ORAL" in routes)
                    or (not prefer_oral and "ORAL" not in routes)
                    else 0
                )
                has_ind = 1 if (r.get("indications_and_usage") or r.get("purpose")) else 0
                return (single_ing, route_hit, has_ind)

            chosen = max(results, key=_label_rank)

            openfda = chosen.get("openfda") or {}
            ind_list = chosen.get("indications_and_usage") or chosen.get("purpose") or []
            warn_list = (
                chosen.get("boxed_warning")
                or chosen.get("warnings_and_cautions")
                or chosen.get("warnings")
                or []
            )
            contra_list = chosen.get("contraindications") or []
            epc = openfda.get("pharm_class_epc") or []
            moa = openfda.get("pharm_class_moa") or []
            set_id = (chosen.get("set_id") or "").strip()

            fda_result = {
                "indications": _trim_clinical_text(ind_list[0] if ind_list else ""),
                "warnings": _trim_clinical_text(warn_list[0] if warn_list else ""),
                "contraindications": _trim_clinical_text(contra_list[0] if contra_list else "", 200),
                "pharm_class": [re.sub(r"\s*\[[^\]]+\]$", "", c).strip() for c in (epc or moa)[:3]],
                "set_id": set_id,
            }
            break

        with self._cache_lock:
            self._fda_cache[cache_key] = fda_result
        return fda_result

    def _query_pubchem(self, term: str) -> Optional[Dict[str, Any]]:
        name_clean = _clean_whitespace(term)
        if not name_clean or len(name_clean) < 3:
            return None
        cache_key = name_clean.lower()
        with self._cache_lock:
            if cache_key in self._pubchem_cache:
                return self._pubchem_cache[cache_key]

        q_enc = urllib.parse.quote(name_clean)
        data = self._http_get_json(
            f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{q_enc}"
            "/property/Title,MolecularFormula,MolecularWeight/JSON"
        )
        props = ((data or {}).get("PropertyTable") or {}).get("Properties") or []
        out: Optional[Dict[str, Any]] = None
        if props:
            p = props[0]
            out = {
                "cid": p.get("CID"),
                "title": p.get("Title") or name_clean,
                "formula": p.get("MolecularFormula") or "",
                "weight": p.get("MolecularWeight") or "",
            }
        with self._cache_lock:
            self._pubchem_cache[cache_key] = out
        return out

    def _query_wikipedia_summary(self, term: str) -> str:
        name_clean = _clean_whitespace(term)
        if not name_clean or len(name_clean) < 3:
            return ""
        cache_key = name_clean.lower()
        with self._cache_lock:
            if cache_key in self._wiki_cache:
                return self._wiki_cache[cache_key]

        slug = urllib.parse.quote(name_clean.replace(" ", "_"))
        data = self._http_get_json(f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}")
        summary = ""
        if isinstance(data, dict) and data.get("type") != "disambiguation":
            extract = _clean_whitespace(str(data.get("extract") or ""))
            # Only keep clearly medical/drug summaries
            if extract and any(
                w in extract.lower()
                for w in ("medication", "drug", "treat", "used to", "inhibitor", "antibiotic", "relieve", "pain", "antagonist", "agonist")
            ):
                summary = _trim_clinical_text(extract, max_len=260)

        with self._cache_lock:
            self._wiki_cache[cache_key] = summary
        return summary

    # --- Public Verification API ---

    def verify(
        self,
        query: str,
        alt_candidates: Optional[Sequence[str]] = None,
        use_remote_apis: Optional[bool] = None,
        include_wikipedia: bool = True,
    ) -> Dict[str, Any]:
        """
        Verify an extracted medicine string (brand or generic).
        Returns a clean, structured dictionary ready for API/UI consumption.
        """
        raw = _clean_whitespace(query)
        remote_enabled = self.enable_remote_apis if use_remote_apis is None else bool(use_remote_apis)

        # Build deduplicated cache key
        alt_tuple = tuple(_clean_whitespace(a) for a in (alt_candidates or []) if _clean_whitespace(a))[:4]
        cache_key = f"{raw.lower()}::{alt_tuple}::{int(remote_enabled)}::{int(include_wikipedia)}"
        with self._cache_lock:
            cached = self._verify_cache.get(cache_key)
            if cached is not None:
                return cached

        parsed = parse_medicine_query(raw)
        if parsed.is_stopword_or_noise:
            res = self._build_unverified_result(parsed, status="not_applicable")
            with self._cache_lock:
                self._verify_cache[cache_key] = res
            return res

        # Step 1: Local Bangladesh catalog lookup (primary query, then high-confidence beam alts)
        local_match = self._match_local_catalog(parsed)
        matched_from_alt: Optional[str] = None

        if local_match is None and alt_tuple:
            for alt in alt_tuple:
                alt_parsed = parse_medicine_query(alt)
                if alt_parsed.is_stopword_or_noise:
                    continue
                alt_hit = self._match_local_catalog(alt_parsed)
                if alt_hit and alt_hit["match_type"] in ("brand_exact", "generic_exact"):
                    # Only accept beam alt if it's closely similar to the primary OCR prediction
                    sim_to_raw = float(fuzz.ratio(parsed.cleaned.lower(), alt_parsed.cleaned.lower()))
                    if sim_to_raw >= 75.0:
                        local_match = alt_hit
                        local_match["confidence"] = round(min(alt_hit["confidence"], sim_to_raw + 5.0), 1)
                        matched_from_alt = alt_parsed.cleaned
                        break

        # Step 2: Determine generic term(s) to verify against official clinical APIs
        rxnorm_info: Optional[Dict[str, Any]] = None
        fda_info: Optional[Dict[str, Any]] = None
        pubchem_info: Optional[Dict[str, Any]] = None
        wiki_uses: str = ""
        sources: List[str] = []

        if local_match is not None:
            primary = local_match["primary"]
            sources.append(f"BD Catalog ({primary['source']})")
            raw_generic = primary.get("generic_name") or ""
            ingredients = self._split_ingredients(raw_generic)
            lookup_term = ingredients[0] if ingredients else ""
        else:
            ingredients = []
            lookup_term = parsed.cleaned

        if remote_enabled and lookup_term:
            prefer_form = parsed.extracted_form or (
                (local_match or {}).get("primary", {}).get("dosage_form", "")
            )
            if local_match is not None:
                # Query RxNorm, openFDA, and optional Wikipedia in a single parallel batch
                fut_rx = self._api_pool.submit(self._query_rxnorm, lookup_term, False)
                fut_fda = self._api_pool.submit(self._query_openfda, lookup_term, prefer_form)
                fut_wiki = (
                    self._api_pool.submit(self._query_wikipedia_summary, lookup_term)
                    if include_wikipedia
                    else None
                )
                rxnorm_info = fut_rx.result()
                fda_info = fut_fda.result()
                if fut_wiki is not None and not (fda_info or {}).get("indications"):
                    wiki_uses = fut_wiki.result()
            else:
                fut_rx = self._api_pool.submit(self._query_rxnorm, lookup_term, True)
                fut_pub = self._api_pool.submit(self._query_pubchem, lookup_term)
                rxnorm_info = fut_rx.result()
                if rxnorm_info is not None:
                    fda_term = rxnorm_info.get("name") or lookup_term
                    fda_info = self._query_openfda(fda_term, prefer_form=prefer_form)
                else:
                    pubchem_info = fut_pub.result()

        if rxnorm_info:
            sources.append("NIH RxNorm")
        if fda_info:
            sources.append("openFDA")
        if pubchem_info:
            sources.append("NIH PubChem")
        if wiki_uses:
            sources.append("Wikipedia")

        result = self._assemble_result(
            parsed=parsed,
            local_match=local_match,
            matched_from_alt=matched_from_alt,
            ingredients=ingredients,
            rxnorm_info=rxnorm_info,
            fda_info=fda_info,
            pubchem_info=pubchem_info,
            wiki_uses=wiki_uses,
            sources=sources,
        )
        with self._cache_lock:
            self._cache_put(self._verify_cache, cache_key, result)
        return result

    def verify_many(
        self,
        queries: Sequence[str],
        use_remote_apis: Optional[bool] = None,
        max_workers: int = 10,
        include_wikipedia: bool = True,
    ) -> List[Dict[str, Any]]:
        """Verify multiple medicine names concurrently (used in Full Prescription mode)."""
        if not queries:
            return []
        workers = max(1, min(max_workers, len(queries)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(
                pool.map(
                    lambda q: self.verify(
                        q,
                        use_remote_apis=use_remote_apis,
                        include_wikipedia=include_wikipedia,
                    ),
                    queries,
                )
            )

    def _build_unverified_result(self, parsed: ParsedQuery, status: str) -> Dict[str, Any]:
        return {
            "query": parsed.raw,
            "cleaned_query": parsed.cleaned,
            "extracted_form": parsed.extracted_form,
            "extracted_strength": parsed.extracted_strength,
            "status": status,
            "confidence": 0.0,
            "matched_via_alt": None,
            "brand": None,
            "generic": None,
            "clinical": {
                "indications": "",
                "warnings": "",
                "contraindications": "",
                "safety_note": "",
                "sources": [],
            },
            "links": {},
        }

    def _assemble_result(
        self,
        parsed: ParsedQuery,
        local_match: Optional[Dict[str, Any]],
        matched_from_alt: Optional[str],
        ingredients: List[str],
        rxnorm_info: Optional[Dict[str, Any]],
        fda_info: Optional[Dict[str, Any]],
        pubchem_info: Optional[Dict[str, Any]],
        wiki_uses: str,
        sources: List[str],
    ) -> Dict[str, Any]:
        if local_match is None and rxnorm_info is None and fda_info is None and pubchem_info is None:
            return self._build_unverified_result(parsed, status="unverified")

        brand_block: Optional[Dict[str, Any]] = None
        generic_name = ""
        drug_classes: List[str] = []
        safety_note = ""
        confidence = 0.0
        status = "verified"

        if local_match is not None:
            p = local_match["primary"]
            variants_raw = local_match["variants"]
            confidence = local_match["confidence"]
            if local_match["match_type"].endswith("_fuzzy") or matched_from_alt:
                status = "fuzzy_match"

            # Deduplicate variant summaries cleanly (top 5 distinct form+strength pairs)
            seen_v = set()
            variants: List[Dict[str, str]] = []
            for v in variants_raw:
                v_key = (v["dosage_form"].lower(), v["strength"].lower())
                if v_key in seen_v:
                    continue
                seen_v.add(v_key)
                variants.append(
                    {
                        "dosage_form": v["dosage_form"],
                        "strength": v["strength"],
                        "price": v["price_info"],
                        "manufacturer": v["manufacturer"],
                    }
                )
                if len(variants) >= 6:
                    break

            if not local_match["match_type"].startswith("generic_"):
                brand_block = {
                    "name": p["brand_name"],
                    "dosage_form": p["dosage_form"],
                    "strength": p["strength"],
                    "manufacturer": p["manufacturer"],
                    "price": p["price_info"],
                    "variants_count": len(seen_v),
                    "variants": variants,
                }
            generic_name = p["generic_name"]
            if p["drug_class"]:
                drug_classes.append(p["drug_class"])
            safety_note = p["safety_note"]
        else:
            if rxnorm_info:
                confidence = rxnorm_info.get("match_score", 90.0)
                generic_name = rxnorm_info.get("name") or parsed.cleaned
                if confidence < 95.0:
                    status = "fuzzy_match"
            elif pubchem_info:
                confidence = 90.0
                generic_name = pubchem_info.get("title") or parsed.cleaned

        # Merge drug classes from RxNorm & openFDA cleanly without duplicates (including singular/plural)
        seen_cls = {c.lower().rstrip("s") for c in drug_classes}
        for c in (rxnorm_info or {}).get("classes", []) + (fda_info or {}).get("pharm_class", []):
            norm_c = (c or "").lower().rstrip("s")
            if c and norm_c not in seen_cls:
                seen_cls.add(norm_c)
                drug_classes.append(c)

        rxcui = (rxnorm_info or {}).get("rxcui", "")
        normalized_name = (rxnorm_info or {}).get("name") or generic_name
        clean_ingredients = ingredients or ([generic_name] if generic_name else [])

        links: Dict[str, str] = {}
        if brand_block:
            links["medex"] = (
                f"https://medex.com.bd/search?search={urllib.parse.quote(brand_block['name'])}"
            )
        if normalized_name:
            links["dailymed"] = (
                f"https://dailymed.nlm.nih.gov/dailymed/search.cfm?query={urllib.parse.quote(normalized_name)}"
            )
        if rxcui:
            links["rxnorm"] = f"https://rxnav.nlm.nih.gov/REST/rxcui/{rxcui}/properties.json"
        if (pubchem_info or {}).get("cid"):
            links["pubchem"] = f"https://pubchem.ncbi.nlm.nih.gov/compound/{pubchem_info['cid']}"

        return {
            "query": parsed.raw,
            "cleaned_query": parsed.cleaned,
            "extracted_form": parsed.extracted_form,
            "extracted_strength": parsed.extracted_strength,
            "status": status,
            "confidence": confidence,
            "matched_via_alt": matched_from_alt,
            "brand": brand_block,
            "generic": {
                "name": generic_name,
                "normalized_name": normalized_name,
                "rxcui": rxcui,
                "drug_class": drug_classes[:4],
                "ingredients": clean_ingredients,
                "pubchem_cid": (pubchem_info or {}).get("cid"),
                "formula": (pubchem_info or {}).get("formula", ""),
            },
            "clinical": {
                "indications": (fda_info or {}).get("indications", "") or wiki_uses,
                "warnings": (fda_info or {}).get("warnings", ""),
                "contraindications": (fda_info or {}).get("contraindications", ""),
                "safety_note": safety_note,
                "sources": sources,
            },
            "links": links,
        }
