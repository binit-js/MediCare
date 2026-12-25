import argparse
import csv
import json
import mimetypes
import os
import sys
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List

from PIL import Image

from rxhandbd import EngineConfig, RxEngine
from rxhandbd.auth import AuthAndContactStore
from rxhandbd.directory import (
    CITY_PRESETS,
    EMERGENCY_HOTLINES,
    detect_ip_location,
    find_nearby_places,
    geocode_place,
    reverse_geocode,
    search_bd_medicines,
    search_lab_tests,
)
from rxhandbd.preprocess import decode_base64_image
from rxhandbd.vault import VaultStore
from rxhandbd.vitals import VitalsStore
from src.config import CHECKPOINTS_DIR, DEFAULT_DATA_DIR, OUTPUTS_DIR, PROJECT_ROOT

WEB_DIR = PROJECT_ROOT / "web"
TEST_SET_DIR = DEFAULT_DATA_DIR / "Test_Set"
TEST_PREDS_CSV = OUTPUTS_DIR / "test_predictions.csv"
BD_DB_PATH = PROJECT_ROOT / "data" / "bd_medicines.sqlite"
PATIENT_DB_PATH = (
    Path("/tmp") / "patient_tools.sqlite"
    if os.environ.get("VERCEL")
    else PROJECT_ROOT / "data" / "patient_tools.sqlite"
)

MAX_BODY_BYTES = 16 * 1024 * 1024  # 16 MB


class InferenceService:
    """Web UI service wrapper around RxEngine."""

    def __init__(self) -> None:
        self.engine = RxEngine(
            EngineConfig(
                checkpoints_dir=CHECKPOINTS_DIR,
                db_path=BD_DB_PATH,
            )
        )
        self.recognizer = self.engine.recognizer
        self.verifier = self.engine.verifier
        self.vitals = VitalsStore(db_path=PATIENT_DB_PATH)
        self.vault = VaultStore(db_path=PATIENT_DB_PATH)
        self.auth = AuthAndContactStore(db_path=PATIENT_DB_PATH)
        self.load_seconds = self.engine.load_seconds
        self.samples: List[Dict[str, Any]] = self._load_samples()

    def _load_samples(self) -> List[Dict[str, Any]]:
        if not TEST_SET_DIR.exists():
            return []

        gt_map: Dict[str, Dict[str, Any]] = {}
        if TEST_PREDS_CSV.exists():
            with open(TEST_PREDS_CSV, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    img_name = row.get("Images", "").strip()
                    if img_name:
                        gt_map[img_name] = {
                            "ground_truth": row.get("GroundTruth", "").strip(),
                            "seen_in_train": row.get("SeenInTrain", "").strip().lower() == "true",
                        }

        samples: List[Dict[str, Any]] = []
        for p in sorted(TEST_SET_DIR.glob("*.jpg")):
            meta = gt_map.get(p.name, {})
            samples.append(
                {
                    "name": p.name,
                    "ground_truth": meta.get("ground_truth", ""),
                    "seen_in_train": meta.get("seen_in_train"),
                }
            )
        return samples

    def get_info(self) -> Dict[str, Any]:
        info = self.engine.info()
        info["sample_count"] = len(self.samples)
        info["samples"] = self.samples[:60]
        return info

    def predict(
        self,
        pil_img: Image.Image,
        image_label: str,
        beam_width: int = 25,
        use_lexicon: bool = False,
        min_lexicon_score: float = 89.0,
        ground_truth: str = "",
        verify_medicine: bool = True,
        use_remote_apis: bool = True,
    ) -> Dict[str, Any]:
        res = self.engine.read_word(
            pil_img,
            beam_width=beam_width,
            use_lexicon=use_lexicon,
            min_lexicon_score=min_lexicon_score,
            verify=verify_medicine,
            use_remote_apis=use_remote_apis,
            normalize_lighting=True,
            include_preprocessed_image=True,
            ground_truth=ground_truth,
            image_label=image_label,
        )
        if "warning" in res:
            res["warning"] = (
                "Full-page photo detected: RxHandBD-ML reads one handwritten medicine word per crop. "
                "Drag a box on the image preview to select a single word."
            )
        return res

    def read_prescription_with_gemini(
        self,
        pil_img: Image.Image,
        image_label: str,
        api_key: str = "",
        gemini_model: str = "gemini-3.5-flash",
        verify_medicines: bool = True,
        use_remote_apis: bool = True,
    ) -> Dict[str, Any]:
        return self.engine.read_prescription(
            pil_img,
            api_key=api_key,
            gemini_model=gemini_model,
            verify_medicines=verify_medicines,
            use_remote_apis=use_remote_apis,
            image_label=image_label,
        )

    def search_medicines_with_gemini_google(
        self,
        medicines: List[str],
        api_key: str = "",
        gemini_model: str = "gemini-3.5-flash",
    ) -> Dict[str, Any]:
        return self.engine.explain_medicines(
            medicines,
            api_key=api_key,
            gemini_model=gemini_model,
        )


def _parse_int(raw: Any, default: int, name: str) -> int:
    if raw is None or str(raw).strip() == "":
        return default
    if isinstance(raw, bool):
        raise ValueError(f"Parameter '{name}' must be an integer")
    try:
        return int(raw)
    except (ValueError, TypeError):
        raise ValueError(f"Parameter '{name}' must be an integer")


def _parse_float(raw: Any, default: float, name: str) -> float:
    if raw is None or str(raw).strip() == "":
        return default
    if isinstance(raw, bool):
        raise ValueError(f"Parameter '{name}' must be a number")
    try:
        val = float(raw)
    except (ValueError, TypeError):
        raise ValueError(f"Parameter '{name}' must be a number")
    import math
    if not math.isfinite(val):
        raise ValueError(f"Parameter '{name}' must be finite")
    return val


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that ignores normal browser keep-alive disconnects."""

    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def make_handler(service: InferenceService):
    class RequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def handle_one_request(self) -> None:
            try:
                super().handle_one_request()
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                self.close_connection = True

        def log_message(self, format: str, *args: Any) -> None:
            print(f"[{self.address_string()}] {format % args}")

        def _send_json(self, status: int, data: Any) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                self.close_connection = True

        def _send_bytes(self, status: int, content_type: str, data: bytes) -> None:
            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                self.close_connection = True

        def _serve_static(self, rel_path: str) -> None:
            clean = rel_path.lstrip("/") or "index.html"
            target = (WEB_DIR / clean).resolve()
            web_root = WEB_DIR.resolve()
            if web_root not in target.parents and target != web_root:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden path"})
                return
            if not target.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "File not found"})
                return
            ctype, _ = mimetypes.guess_type(str(target))
            if not ctype:
                ctype = "application/octet-stream"
            if ctype.startswith("text/") or ctype == "application/javascript":
                ctype = f"{ctype}; charset=utf-8"
            self._send_bytes(HTTPStatus.OK, ctype, target.read_bytes())

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path == "/" or path == "/index.html" or path == "/dark" or path == "/dark.html":
                self._serve_static("index.html")
                return

            if path == "/mobile" or path == "/mobile.html":
                self._serve_static("mobile.html")
                return

            if path.startswith("/static/"):
                self._serve_static(path[len("/static/") :])
                return

            if path == "/api/info":
                self._send_json(HTTPStatus.OK, service.get_info())
                return

            if path == "/api/samples":
                qs = urllib.parse.parse_qs(parsed.query)
                q = (qs.get("q", [""])[0] or "").strip().lower()
                try:
                    limit = min(200, max(1, _parse_int(qs.get("limit", ["60"])[0], 60, "limit")))
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                items = service.samples
                if q:
                    items = [
                        s
                        for s in items
                        if q in s["name"].lower()
                        or q in (s.get("ground_truth") or "").lower()
                    ]
                self._send_json(HTTPStatus.OK, {"samples": items[:limit], "total": len(items)})
                return

            if path == "/api/sample":
                qs = urllib.parse.parse_qs(parsed.query)
                name = Path(qs.get("name", [""])[0]).name
                if not name:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing sample name"})
                    return
                sample_path = (TEST_SET_DIR / name).resolve()
                if (
                    not TEST_SET_DIR.exists()
                    or sample_path.parent != TEST_SET_DIR.resolve()
                    or not sample_path.is_file()
                ):
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Sample not found"})
                    return
                self._send_bytes(HTTPStatus.OK, "image/jpeg", sample_path.read_bytes())
                return

            if path == "/api/verify_medicine":
                qs = urllib.parse.parse_qs(parsed.query)
                query = (qs.get("q", [""])[0] or "").strip()
                if not query:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing query parameter 'q'"})
                    return
                remote = (qs.get("remote", ["1"])[0] or "1").strip().lower() not in ("0", "false", "no")
                res = service.verifier.verify(query, use_remote_apis=remote)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/vitals":
                qs = urllib.parse.parse_qs(parsed.query)
                metric = (qs.get("metric", [""])[0] or "").strip() or None
                profile_id = (qs.get("profile_id", [""])[0] or self.headers.get("X-Profile-Id") or "default")
                try:
                    limit = _parse_int(qs.get("limit", ["100"])[0], 100, "limit")
                    entries = service.vitals.list_entries(
                        profile_id=profile_id, metric_type=metric, limit=limit
                    )
                    self._send_json(HTTPStatus.OK, {"entries": entries})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/directory/overview":
                qs = urllib.parse.parse_qs(parsed.query)
                q = (qs.get("q", [""])[0] or "").strip()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "hotlines": EMERGENCY_HOTLINES,
                        "cities": CITY_PRESETS,
                        "lab_tests": search_lab_tests(q),
                    },
                )
                return

            if path == "/api/directory/medicines":
                qs = urllib.parse.parse_qs(parsed.query)
                q = (qs.get("q", [""])[0] or "").strip()
                try:
                    limit = _parse_int(qs.get("limit", ["25"])[0], 25, "limit")
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                items = search_bd_medicines(q, db_path=BD_DB_PATH, limit=limit)
                self._send_json(HTTPStatus.OK, {"query": q, "results": items})
                return

            if path == "/api/directory/nearby":
                qs = urllib.parse.parse_qs(parsed.query)
                try:
                    lat = float(qs.get("lat", [""])[0])
                    lon = float(qs.get("lon", [""])[0])
                    kind = (qs.get("kind", ["pharmacy"])[0] or "pharmacy").strip()
                    radius = _parse_int(qs.get("radius", ["3000"])[0], 3000, "radius")
                    res = find_nearby_places(lat, lon, kind=kind, radius_m=radius, limit=15)
                    self._send_json(HTTPStatus.OK, res)
                except (ValueError, TypeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/directory/locate":
                self._send_json(HTTPStatus.OK, detect_ip_location())
                return

            if path == "/api/directory/geocode":
                qs = urllib.parse.parse_qs(parsed.query)
                q = (qs.get("q", [""])[0] or "").strip()
                try:
                    self._send_json(HTTPStatus.OK, geocode_place(q))
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/directory/reverse":
                qs = urllib.parse.parse_qs(parsed.query)
                try:
                    lat = float(qs.get("lat", [""])[0])
                    lon = float(qs.get("lon", [""])[0])
                    self._send_json(HTTPStatus.OK, reverse_geocode(lat, lon))
                except (ValueError, TypeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/vault/profile":
                qs = urllib.parse.parse_qs(parsed.query)
                profile_id = (qs.get("profile_id", [""])[0] or self.headers.get("X-Profile-Id") or "default")
                self._send_json(HTTPStatus.OK, {"profile": service.vault.get_profile(profile_id)})
                return

            if path == "/api/vault/records":
                qs = urllib.parse.parse_qs(parsed.query)
                profile_id = (qs.get("profile_id", [""])[0] or self.headers.get("X-Profile-Id") or "default")
                rtype = (qs.get("type", [""])[0] or "").strip() or None
                try:
                    limit = _parse_int(qs.get("limit", ["100"])[0], 100, "limit")
                    recs = service.vault.list_records(
                        profile_id=profile_id, record_type=rtype, limit=limit
                    )
                    self._send_json(HTTPStatus.OK, {"records": recs})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/auth/me":
                auth_header = self.headers.get("Authorization", "")
                token = auth_header[7:].strip() if auth_header.startswith("Bearer ") else ""
                user = service.auth.get_user_by_token(token)
                if user is None:
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"authenticated": False, "user": None})
                    return
                self._send_json(HTTPStatus.OK, {"authenticated": True, "user": user})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_DELETE(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path not in ("/api/vitals", "/api/vault/records"):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                return
            qs = urllib.parse.parse_qs(parsed.query)
            raw_id = (qs.get("id", [""])[0] or "").strip()
            profile_id = (qs.get("profile_id", [""])[0] or self.headers.get("X-Profile-Id") or "default")
            try:
                entry_id = int(raw_id)
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Valid integer 'id' is required"})
                return
            if parsed.path == "/api/vitals":
                deleted = service.vitals.delete_entry(entry_id, profile_id=profile_id)
            else:
                deleted = service.vault.delete_record(entry_id, profile_id=profile_id)
            if not deleted:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Entry not found"})
                return
            self._send_json(HTTPStatus.OK, {"deleted": True, "id": entry_id})

        def _extract_image(self, payload: Dict[str, Any]) -> tuple[Image.Image, str]:
            if payload.get("sample_name"):
                name = Path(str(payload["sample_name"])).name
                sample_path = (TEST_SET_DIR / name).resolve()
                if (
                    not TEST_SET_DIR.exists()
                    or sample_path.parent != TEST_SET_DIR.resolve()
                    or not sample_path.is_file()
                ):
                    raise FileNotFoundError("Sample not found")
                with Image.open(sample_path) as im:
                    im.load()
                    return im.copy(), name
            if payload.get("image_base64"):
                pil_img = decode_base64_image(str(payload["image_base64"]))
                label = str(payload.get("filename") or "<uploaded>")
                return pil_img, label
            raise KeyError("Provide either image_base64 or sample_name")

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path not in (
                "/api/predict",
                "/api/read_prescription",
                "/api/verify_medicine",
                "/api/gemini_medicine_search",
                "/api/vitals",
                "/api/vault/profile",
                "/api/vault/records",
                "/api/auth/register",
                "/api/auth/login",
                "/api/auth/logout",
                "/api/contact",
            ):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                return

            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
                return

            if length <= 0 or length > MAX_BODY_BYTES:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Request body must be between 1 and {MAX_BODY_BYTES} bytes"},
                )
                return

            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
                if not isinstance(payload, dict):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "JSON body must be an object"})
                    return
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid JSON: {exc}"})
                return

            if parsed.path == "/api/verify_medicine":
                query = str(payload.get("query") or payload.get("name") or "").strip()
                if not query:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Provide 'query' medicine name"})
                    return
                alts = payload.get("alt_candidates") or []
                if not isinstance(alts, list):
                    alts = []
                use_remote = bool(payload.get("use_remote_apis", True))
                res = service.verifier.verify(
                    query,
                    alt_candidates=[str(a) for a in alts],
                    use_remote_apis=use_remote,
                )
                self._send_json(HTTPStatus.OK, res)
                return

            if parsed.path == "/api/gemini_medicine_search":
                meds = payload.get("medicines")
                if not isinstance(meds, list):
                    single = str(payload.get("medicine") or payload.get("query") or "").strip()
                    meds = [single] if single else []
                try:
                    res = service.search_medicines_with_gemini_google(
                        medicines=[str(m) for m in meds],
                        api_key=str(payload.get("api_key") or ""),
                        gemini_model=str(payload.get("gemini_model") or "gemini-3.5-flash"),
                    )
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:
                    self._send_json(
                        HTTPStatus.INTERNAL_SERVER_ERROR,
                        {"error": f"Gemini Google Search failed: {exc}"},
                    )
                return

            if parsed.path == "/api/vitals":
                profile_id = str(payload.get("profile_id") or self.headers.get("X-Profile-Id") or "default")
                try:
                    entry = service.vitals.add_entry(
                        profile_id=profile_id,
                        metric_type=str(payload.get("metric_type") or ""),
                        value1=payload.get("value1"),
                        value2=payload.get("value2"),
                        pulse=payload.get("pulse"),
                        unit=str(payload.get("unit") or ""),
                        context=str(payload.get("context") or ""),
                        notes=str(payload.get("notes") or ""),
                        recorded_at=str(payload.get("recorded_at") or ""),
                    )
                    self._send_json(HTTPStatus.OK, {"entry": entry})
                except (ValueError, TypeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if parsed.path == "/api/vault/profile":
                profile_id = str(payload.get("profile_id") or self.headers.get("X-Profile-Id") or "default")
                try:
                    prof = service.vault.save_profile(
                        profile_id=profile_id,
                        full_name=payload.get("full_name"),
                        age_or_dob=payload.get("age_or_dob"),
                        blood_group=payload.get("blood_group"),
                        allergies=payload.get("allergies"),
                        chronic_conditions=payload.get("chronic_conditions"),
                        current_medications=payload.get("current_medications"),
                        emergency_contact_name=payload.get("emergency_contact_name"),
                        emergency_contact_phone=payload.get("emergency_contact_phone"),
                        notes=payload.get("notes"),
                    )
                    self._send_json(HTTPStatus.OK, {"profile": prof})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if parsed.path == "/api/vault/records":
                profile_id = str(payload.get("profile_id") or self.headers.get("X-Profile-Id") or "default")
                try:
                    rec = service.vault.add_record(
                        profile_id=profile_id,
                        record_type=str(payload.get("record_type") or "other"),
                        title=str(payload.get("title") or ""),
                        facility_or_doctor=str(payload.get("facility_or_doctor") or ""),
                        record_date=str(payload.get("record_date") or ""),
                        summary=str(payload.get("summary") or ""),
                        details=payload.get("details") if isinstance(payload.get("details"), dict) else None,
                    )
                    self._send_json(HTTPStatus.OK, {"record": rec})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if parsed.path == "/api/auth/register":
                try:
                    res = service.auth.register(
                        full_name=str(payload.get("full_name") or ""),
                        email=str(payload.get("email") or ""),
                        password=str(payload.get("password") or ""),
                        role=str(payload.get("role") or "patient"),
                    )
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if parsed.path == "/api/auth/login":
                try:
                    res = service.auth.login(
                        email=str(payload.get("email") or ""),
                        password=str(payload.get("password") or ""),
                    )
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": str(exc)})
                return

            if parsed.path == "/api/auth/logout":
                auth_header = self.headers.get("Authorization", "")
                token = auth_header[7:].strip() if auth_header.startswith("Bearer ") else str(payload.get("token") or "")
                service.auth.logout(token)
                self._send_json(HTTPStatus.OK, {"logged_out": True})
                return

            if parsed.path == "/api/contact":
                try:
                    saved = service.auth.save_contact_message(
                        name=str(payload.get("name") or ""),
                        email=str(payload.get("email") or ""),
                        topic=str(payload.get("topic") or "general"),
                        message=str(payload.get("message") or ""),
                    )
                    self._send_json(HTTPStatus.OK, {"saved": True, "inquiry": saved})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            try:
                pil_img, label = self._extract_image(payload)
            except FileNotFoundError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                return
            except KeyError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": exc.args[0]})
                return
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid image: {exc}"})
                return

            if parsed.path == "/api/read_prescription":
                try:
                    result = service.read_prescription_with_gemini(
                        pil_img=pil_img,
                        image_label=label,
                        api_key=str(payload.get("api_key") or ""),
                        gemini_model=str(payload.get("gemini_model") or "gemini-3.5-flash"),
                        verify_medicines=bool(payload.get("verify_medicines", True)),
                        use_remote_apis=bool(payload.get("use_remote_apis", True)),
                    )
                    self._send_json(HTTPStatus.OK, result)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:
                    self._send_json(
                        HTTPStatus.INTERNAL_SERVER_ERROR,
                        {"error": f"Full prescription reading failed: {exc}"},
                    )
                return

            try:
                beam_width = _parse_int(payload.get("beam_width"), 25, "beam_width")
                use_lexicon = bool(payload.get("use_lexicon", False))
                min_lexicon_score = _parse_float(
                    payload.get("min_lexicon_score"), 89.0, "min_lexicon_score"
                )
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            ground_truth = str(payload.get("ground_truth") or "")
            verify_medicine = bool(payload.get("verify_medicine", True))
            use_remote_apis = bool(payload.get("use_remote_apis", True))

            try:
                result = service.predict(
                    pil_img=pil_img,
                    image_label=label,
                    beam_width=beam_width,
                    use_lexicon=use_lexicon,
                    min_lexicon_score=min_lexicon_score,
                    ground_truth=ground_truth,
                    verify_medicine=verify_medicine,
                    use_remote_apis=use_remote_apis,
                )
                self._send_json(HTTPStatus.OK, result)
            except Exception as exc:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Prediction failed: {exc}"},
                )

    return RequestHandler


_SERVICE: Any = None


def _get_service() -> InferenceService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = InferenceService()
    return _SERVICE


class handler(BaseHTTPRequestHandler):
    """Top-level HTTP handler export for serverless runtimes (e.g., Vercel Python)."""

    protocol_version = "HTTP/1.1"

    def _delegate(self, method: str) -> None:
        cls = make_handler(_get_service())
        self.__class__ = cls
        getattr(self, method)()

    def do_GET(self) -> None:
        self._delegate("do_GET")

    def do_POST(self) -> None:
        self._delegate("do_POST")

    def do_DELETE(self) -> None:
        self._delegate("do_DELETE")

    def do_OPTIONS(self) -> None:
        self._delegate("do_OPTIONS")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="RxHandBD-ML Interactive Prescription Recognition Web UI"
    )
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "7860")))
    args = parser.parse_args()

    print("Loading 5-model RxHandBD-ML ensemble...")
    service = _get_service()
    print(
        f"Loaded {len(service.recognizer.models)} models in {service.load_seconds}s "
        f"(lexicon={len(service.recognizer.lexicon)} words, samples={len(service.samples)}, "
        f"bd_catalog={service.verifier.total_records} products)."
    )

    server = QuietThreadingHTTPServer((args.host, args.port), make_handler(service))
    url = f"http://{args.host}:{args.port}"
    print(f"RxHandBD-ML Frontend running at {url}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.server_close()


if __name__ == "__main__":
    main()
