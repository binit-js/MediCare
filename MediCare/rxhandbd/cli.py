import argparse
import json
from pathlib import Path
from typing import List, Optional

from .config import EngineConfig
from .engine import RxEngine
from .server import main as server_main


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        prog="rxhandbd",
        description="RxHandBD-ML Prescription Handwriting OCR & Medicine Verification Engine",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_pred = sub.add_parser("predict", help="Predict cropped medicine word image(s)")
    p_pred.add_argument("inputs", nargs="+", help="Image file(s) or directory")
    p_pred.add_argument("--checkpoints-dir", type=Path, default=None)
    p_pred.add_argument("--db-path", type=Path, default=None)
    p_pred.add_argument("--beam-width", type=int, default=25)
    p_pred.add_argument("--lexicon", action="store_true")
    p_pred.add_argument("--no-verify", action="store_true")
    p_pred.add_argument("--no-remote", action="store_true")

    p_ver = sub.add_parser("verify", help="Verify medicine name(s)")
    p_ver.add_argument("queries", nargs="+", help="Medicine brand or generic name(s)")
    p_ver.add_argument("--db-path", type=Path, default=None)
    p_ver.add_argument("--no-remote", action="store_true")

    p_info = sub.add_parser("info", help="Print engine asset & model metadata")
    p_info.add_argument("--checkpoints-dir", type=Path, default=None)
    p_info.add_argument("--db-path", type=Path, default=None)

    p_srv = sub.add_parser("serve", help="Start the headless REST API server")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8000)
    p_srv.add_argument("--checkpoints-dir", type=Path, default=None)
    p_srv.add_argument("--db-path", type=Path, default=None)
    p_srv.add_argument("--no-ocr", action="store_true")
    p_srv.add_argument("--no-verifier", action="store_true")
    p_srv.add_argument("--no-remote", action="store_true")

    args = parser.parse_args(argv)

    if args.command == "serve":
        srv_args = ["--host", args.host, "--port", str(args.port)]
        if args.checkpoints_dir:
            srv_args.extend(["--checkpoints-dir", str(args.checkpoints_dir)])
        if args.db_path:
            srv_args.extend(["--db-path", str(args.db_path)])
        if args.no_ocr:
            srv_args.append("--no-ocr")
        if args.no_verifier:
            srv_args.append("--no-verifier")
        if args.no_remote:
            srv_args.append("--no-remote")
        server_main(srv_args)
        return

    if args.command == "verify":
        engine = RxEngine(
            EngineConfig(db_path=args.db_path, enable_remote_apis=not args.no_remote),
            load_ocr=False,
            load_verifier=True,
        )
        for q in args.queries:
            print(json.dumps(engine.verify_medicine(q), ensure_ascii=False))
        return

    if args.command == "info":
        engine = RxEngine(
            EngineConfig(checkpoints_dir=args.checkpoints_dir, db_path=args.db_path)
        )
        print(json.dumps(engine.info(), ensure_ascii=False, indent=2))
        return

    if args.command == "predict":
        engine = RxEngine(
            EngineConfig(
                checkpoints_dir=args.checkpoints_dir,
                db_path=args.db_path,
                enable_remote_apis=not args.no_remote,
            ),
            load_ocr=True,
            load_verifier=not args.no_verify,
        )
        files: List[Path] = []
        for p_str in args.inputs:
            p = Path(p_str)
            if p.is_dir():
                for ext in ("*.jpg", "*.jpeg", "*.png", "*.bmp"):
                    files.extend(sorted(p.glob(ext)))
            else:
                files.append(p)
        for fp in files:
            res = engine.read_word(
                fp,
                beam_width=args.beam_width,
                use_lexicon=args.lexicon,
                verify=not args.no_verify,
                use_remote_apis=not args.no_remote,
            )
            print(json.dumps(res, ensure_ascii=False))
