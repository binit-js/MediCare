import argparse
import email.parser
import email.policy
import json
import sys
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .config import EngineConfig
from .engine import RxEngine

MAX_BODY_BYTES = 16 * 1024 * 1024


def _parse_bool(val: Any, default: bool) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default


def _parse_multipart(content_type: str, body: bytes) -> Tuple[Optional[bytes], str, Dict[str, str]]:
    """Parse multipart/form-data without deprecated stdlib cgi."""
    raw_msg = (
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1") + body
    )
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(raw_msg)
    if not msg.is_multipart():
        raise ValueError("Invalid multipart/form-data body")

    file_bytes: Optional[bytes] = None
    filename = "<uploaded>"
    fields: Dict[str, str] = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        part_filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if part_filename is not None or name in ("file", "image"):
            file_bytes = payload
            if part_filename:
                filename = part_filename
        else:
            fields[name] = payload.decode("utf-8", errors="replace")
    return file_bytes, filename, fields


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that ignores normal browser keep-alive disconnects."""

    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def make_engine_handler(engine: RxEngine):
    class EngineRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def handle_one_request(self) -> None:
            try:
                super().handle_one_request()
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                self.close_connection = True

        def log_message(self, format: str, *args: Any) -> None:
            print(f"[{self.address_string()}] {format % args}")

        def _send_cors_headers(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

        def _send_json(self, status: int, data: Any) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self._send_cors_headers()
                self.end_headers()
                self.wfile.write(body)
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                self.close_connection = True

        def do_OPTIONS(self) -> None:
            try:
                self.send_response(HTTPStatus.NO_CONTENT)
                self._send_cors_headers()
                self.send_header("Content-Length", "0")
                self.end_headers()
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                self.close_connection = True

        def _read_body(self) -> bytes:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise ValueError("Invalid Content-Length header")
            if length <= 0 or length > MAX_BODY_BYTES:
                raise ValueError(f"Request body must be between 1 and {MAX_BODY_BYTES} bytes")
            return self.rfile.read(length)

        def _read_json_or_multipart(self) -> Tuple[Any, Dict[str, Any]]:
            ctype = self.headers.get("Content-Type", "")
            raw = self._read_body()
            if ctype.lower().startswith("multipart/form-data"):
                file_bytes, filename, fields = _parse_multipart(ctype, raw)
                if not file_bytes:
                    raise ValueError("Multipart upload missing 'file' or 'image' field")
                fields.setdefault("filename", filename)
                return file_bytes, fields
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception as exc:
                raise ValueError(f"Invalid JSON: {exc}")
            if not isinstance(payload, dict):
                raise ValueError("JSON body must be an object")
            img_b64 = payload.get("image_base64")
            if not img_b64:
                raise ValueError("Provide 'image_base64' in JSON or upload multipart 'file'")
            return str(img_b64), payload

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in ("/health", "/v1/health"):
                info = engine.info()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "ocr_loaded": info["ocr_loaded"],
                        "verifier_loaded": info["verifier_loaded"],
                        "models_used": info["models_used"],
                    },
                )
                return

            if parsed.path in ("/v1/info", "/info"):
                self._send_json(HTTPStatus.OK, engine.info())
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/v1/read-word":
                try:
                    image_src, params = self._read_json_or_multipart()
                    res = engine.read_word(
                        image_src,
                        beam_width=int(params.get("beam_width") or qs.get("beam_width", [25])[0]),
                        use_lexicon=_parse_bool(
                            params.get("use_lexicon") or qs.get("use_lexicon", [None])[0],
                            engine.config.use_lexicon,
                        ),
                        min_lexicon_score=float(
                            params.get("min_lexicon_score")
                            or qs.get("min_lexicon_score", [engine.config.min_lexicon_score])[0]
                        ),
                        verify=_parse_bool(
                            params.get("verify") or qs.get("verify", [None])[0],
                            True,
                        ),
                        use_remote_apis=_parse_bool(
                            params.get("use_remote_apis") or qs.get("use_remote_apis", [None])[0],
                            engine.config.enable_remote_apis,
                        ),
                        normalize_lighting=_parse_bool(
                            params.get("normalize_lighting"), True
                        ),
                        include_preprocessed_image=_parse_bool(
                            params.get("include_preprocessed_image"), False
                        ),
                        image_label=str(params.get("filename") or ""),
                    )
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/v1/read-prescription":
                try:
                    image_src, params = self._read_json_or_multipart()
                    res = engine.read_prescription(
                        image_src,
                        api_key=str(params.get("api_key") or ""),
                        gemini_model=str(params.get("gemini_model") or engine.config.gemini_model),
                        verify_medicines=_parse_bool(params.get("verify_medicines"), True),
                        use_remote_apis=_parse_bool(
                            params.get("use_remote_apis"), engine.config.enable_remote_apis
                        ),
                        image_label=str(params.get("filename") or ""),
                    )
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            # JSON-only endpoints below
            try:
                payload = json.loads(self._read_body().decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("JSON body must be an object")
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid JSON: {exc}"})
                return

            if path == "/v1/verify-medicine":
                query = str(payload.get("query") or payload.get("name") or "").strip()
                if not query:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Provide 'query' medicine name"})
                    return
                alts = payload.get("alt_candidates") or []
                res = engine.verify_medicine(
                    query,
                    alt_candidates=[str(a) for a in alts] if isinstance(alts, list) else None,
                    use_remote_apis=_parse_bool(
                        payload.get("use_remote_apis"), engine.config.enable_remote_apis
                    ),
                )
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/v1/verify-medicines":
                queries = payload.get("queries")
                if not isinstance(queries, list) or not queries:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Provide non-empty 'queries' list"})
                    return
                res = engine.verify_medicines(
                    [str(q) for q in queries],
                    use_remote_apis=_parse_bool(
                        payload.get("use_remote_apis"), engine.config.enable_remote_apis
                    ),
                )
                self._send_json(HTTPStatus.OK, {"results": res})
                return

            if path == "/v1/explain-medicines":
                meds = payload.get("medicines")
                if not isinstance(meds, list):
                    single = str(payload.get("medicine") or payload.get("query") or "").strip()
                    meds = [single] if single else []
                try:
                    res = engine.explain_medicines(
                        [str(m) for m in meds],
                        api_key=str(payload.get("api_key") or ""),
                        gemini_model=str(payload.get("gemini_model") or engine.config.gemini_model),
                    )
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/v1/lexicon":
                words = payload.get("words")
                if not isinstance(words, list):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Provide 'words' list"})
                    return
                count = engine.set_lexicon(
                    [str(w) for w in words], replace=_parse_bool(payload.get("replace"), False)
                )
                self._send_json(HTTPStatus.OK, {"lexicon_size": count})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    return EngineRequestHandler


def create_server(
    engine: Optional[RxEngine] = None,
    host: str = "127.0.0.1",
    port: int = 8000,
) -> ThreadingHTTPServer:
    eng = engine if engine is not None else RxEngine()
    return QuietThreadingHTTPServer((host, port), make_engine_handler(eng))


def main(argv: Optional[list] = None) -> None:
    parser = argparse.ArgumentParser(description="RxHandBD-ML Headless Engine REST API Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--checkpoints-dir", type=Path, default=None)
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--no-ocr", action="store_true", help="Run medicine verifier only")
    parser.add_argument("--no-verifier", action="store_true", help="Run OCR only without SQLite/FDA verifier")
    parser.add_argument("--no-remote", action="store_true", help="Disable live NIH/FDA/PubChem lookups")
    args = parser.parse_args(argv)

    cfg = EngineConfig(
        checkpoints_dir=args.checkpoints_dir,
        db_path=args.db_path,
        enable_remote_apis=not args.no_remote,
    )
    print("Initializing RxHandBD-ML Engine...")
    engine = RxEngine(cfg, load_ocr=not args.no_ocr, load_verifier=not args.no_verifier)
    info = engine.info()
    print(
        f"Engine ready in {info['load_seconds']}s "
        f"(models={info['models_used']}, lexicon={info['lexicon_size']}, "
        f"catalog={info['verifier']['total_records'] if info['verifier'] else 0})."
    )
    server = create_server(engine, host=args.host, port=args.port)
    print(f"RxHandBD Engine API listening at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down RxHandBD Engine API...")
        server.server_close()


if __name__ == "__main__":
    main()
