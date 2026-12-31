"""Joyful flagship command-line interface for JIF."""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
import os
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from jif.pipeline import JifPipeline, PipelineResult
from jif.stores.local_folder import LocalReactionStore

ENV_KEYS: tuple[str, ...] = (
    "JEV_API_KEY",
    "OPENROUTER_API_KEY",
    "KLIPY_API_KEY",
    "GIPHY_API_KEY",
)

AUDIENCE_PROFILES: tuple[str, ...] = (
    "work_slack",
    "friends_discord",
    "public_x",
)


def _optional_import(module_name: str, attr_name: str) -> Any | None:
    """Safely import an optional symbol without failing when Epic 6/7 modules are absent."""
    try:
        module = importlib.import_module(module_name)
    except Exception:
        return None
    return getattr(module, attr_name, None)


def _build_stores(
    *,
    local_dir: str | None = None,
    wikimedia: bool = False,
    offline: bool = False,
) -> list[Any]:
    stores: list[Any] = []
    if local_dir:
        local_store = LocalReactionStore(db_path=":memory:", store_id="local")
        local_path = Path(local_dir)
        if local_path.exists():
            local_store.ingest_folder(local_path)
        stores.append(local_store)
    if wikimedia and not offline:
        wiki_cls = _optional_import("jif.stores.wikimedia", "WikimediaStore")
        if wiki_cls is not None:
            stores.append(wiki_cls())
    return stores


def _clip_to_dict(
    clip: Any,
    *,
    why: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "clip_id": getattr(clip, "clip_id", ""),
        "store_id": getattr(clip, "store_id", ""),
        "title": getattr(clip, "title", ""),
        "url_or_path": getattr(clip, "url_or_path", ""),
        "tags": list(getattr(clip, "tags", ())),
        "description": getattr(clip, "description", ""),
        "attribution": getattr(clip, "attribution", None),
    }
    if why is not None:
        data["why"] = why
    return data


def _format_why_lines(why: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    if not why:
        return lines
    score = why.get("score")
    mode = why.get("scoring_mode") or why.get("mode")
    reason = why.get("explanation") or why.get("reason")
    header_parts: list[str] = ["Why this?"]
    if score is not None:
        header_parts.append(f"score={score}")
    if mode:
        header_parts.append(f"mode={mode}")
    lines.append("  " + " | ".join(header_parts))
    if reason:
        lines.append(f"    {reason}")
    rubric = why.get("rubric")
    if isinstance(rubric, dict) and rubric:
        rubric_str = ", ".join(f"{k}={v}" for k, v in rubric.items())
        lines.append(f"    rubric: {rubric_str}")
    return lines


def _print_pipeline_result(
    result: PipelineResult,
    *,
    show_why: bool = False,
    stage: str | None = None,
) -> None:
    if stage:
        print(f"[stage: {stage}]")
    print(f"Found {len(result.results)} clip(s) (mode: {result.scoring_mode})")
    for idx, clip in enumerate(result.results, start=1):
        title = getattr(clip, "title", "") or getattr(clip, "clip_id", "")
        store_id = getattr(clip, "store_id", "")
        location = getattr(clip, "url_or_path", "")
        print(f"{idx}. {title} [{store_id}]")
        if location:
            print(f"   {location}")
        attribution = getattr(clip, "attribution", None)
        if attribution:
            print(f"   license/attribution: {attribution}")
        if show_why:
            clip_id = getattr(clip, "clip_id", "")
            why = result.why_by_clip.get(clip_id, {})
            for line in _format_why_lines(why):
                print(line)
    for tab_name, clips in result.native_tab_results.items():
        if clips:
            print(f"\nNative tab [{tab_name}]: {len(clips)} clip(s)")
            for clip in clips:
                title = getattr(clip, "title", "") or getattr(clip, "clip_id", "")
                print(f"  - {title} ({getattr(clip, 'url_or_path', '')})")


def _cmd_search(args: argparse.Namespace) -> int:
    stores = _build_stores(
        local_dir=args.local_dir,
        wikimedia=args.wikimedia,
        offline=args.offline,
    )
    pipeline = JifPipeline(stores=stores)
    privacy = "offline" if args.offline else "cloud_allowed"
    turn: dict[str, Any] = {
        "query": args.query,
        "privacy": privacy,
        "max_results": args.limit,
    }
    if args.audience:
        taste_cls = _optional_import("jif.taste", "TasteProfileStore")
        if taste_cls is None:
            taste_cls = _optional_import("jif.profile", "TasteProfileStore")
        if taste_cls is not None:
            try:
                _ = taste_cls()
            except Exception:
                pass
        turn["audience"] = args.audience

    if args.progressive:
        stages: list[dict[str, Any]] = []
        last_result: PipelineResult | None = None
        for stage_name, result in pipeline.run_progressive(turn):
            last_result = result
            if args.json:
                stages.append(
                    {
                        "stage": stage_name,
                        "scoring_mode": result.scoring_mode,
                        "results": [
                            _clip_to_dict(
                                clip,
                                why=result.why_by_clip.get(getattr(clip, "clip_id", ""))
                                if args.why
                                else None,
                            )
                            for clip in result.results
                        ],
                    }
                )
            else:
                _print_pipeline_result(result, show_why=args.why, stage=stage_name)
        if args.json:
            print(json.dumps({"stages": stages}, indent=2))
        return 0 if last_result is not None else 1

    result = pipeline.run(turn)
    if args.json:
        payload = {
            "query": args.query,
            "scoring_mode": result.scoring_mode,
            "results": [
                _clip_to_dict(
                    clip,
                    why=result.why_by_clip.get(getattr(clip, "clip_id", ""))
                    if args.why
                    else None,
                )
                for clip in result.results
            ],
            "native_tab_results": {
                tab: [_clip_to_dict(clip) for clip in clips]
                for tab, clips in result.native_tab_results.items()
            },
        }
        print(json.dumps(payload, indent=2))
    else:
        _print_pipeline_result(result, show_why=args.why)
    return 0


def _cmd_overlay(args: argparse.Namespace) -> int:
    launch_overlay = _optional_import("jif.ui.overlay_win", "launch_overlay")
    if launch_overlay is None:
        print("Overlay module (jif.ui.overlay_win) is not available.", file=sys.stderr)
        return 1
    kwargs: dict[str, Any] = {
        "demo": args.demo,
        "hotkey": args.hotkey,
        "register_hotkey": not args.no_hotkey,
    }
    if args.fixture_dir:
        kwargs["fixture_dir"] = Path(args.fixture_dir)
    if args.local_dir:
        kwargs["local_dir"] = Path(args.local_dir)
    try:
        rc = launch_overlay(**kwargs)
        return int(rc) if isinstance(rc, int) else 0
    except TypeError:
        launch_overlay(demo=args.demo)
        return 0


def _cmd_index(args: argparse.Namespace) -> int:
    folder = Path(args.folder)
    if not folder.exists():
        print(f"Folder not found: {folder}", file=sys.stderr)
        return 1
    db_path = Path(args.db) if args.db else folder / ".jif_index.db"
    store = LocalReactionStore(db_path=db_path)
    try:
        stats = store.ingest_folder(
            folder,
            recursive=args.recursive,
            prune=args.prune,
        )
    except TypeError:
        stats = store.ingest_folder(folder)

    print(f"Indexed {folder} -> {db_path}: {stats}")

    if args.vision:
        preindexer_cls = _optional_import("jif.vision.preindex", "VisualPreIndexer")
        if preindexer_cls is None:
            print(
                "Vision pre-indexing is unavailable "
                "(optional module jif.vision.preindex not installed)."
            )
        else:
            vision_db = db_path.with_suffix(".vision.db")
            indexer = preindexer_cls(vision_db)
            try:
                vstats = indexer.preindex_folder(
                    folder,
                    store=store,
                    recursive=args.recursive,
                )
            finally:
                indexer.close()
            print(f"Vision pre-indexing complete: {vstats}")
    return 0


def _cmd_save(args: argparse.Namespace) -> int:
    stash_cls = _optional_import("jif.stash", "ReactionStash")
    if stash_cls is None:
        stash_cls = _optional_import("jif.stores.stash", "ReactionStash")
    if stash_cls is None:
        print(
            "Personal stash is unavailable "
            "(optional ReactionStash module not installed)."
        )
        return 0

    stash_dir = Path(args.stash_dir) if args.stash_dir else Path.home() / ".jif" / "stash"
    stash = stash_cls(stash_dir)
    tags = [t.strip() for t in (args.tags or "").split(",") if t.strip()]
    note = args.note or ""
    if args.path_or_url.startswith(("http://", "https://")):
        saved = stash.save_from_url(
            args.path_or_url,
            title=args.title,
            tags=tags,
            note=note,
            offline=args.offline,
        )
    else:
        saved = stash.save_from_file(
            args.path_or_url,
            title=args.title,
            tags=tags,
            note=note,
        )
    print(f"Saved reaction to stash: {saved}")
    return 0


def _cmd_tray(args: argparse.Namespace) -> int:
    tray_cls = _optional_import("jif.ui.tray_win", "JifTrayDaemon")
    if tray_cls is None:
        print(
            "System tray daemon is unavailable "
            "(optional module jif.ui.tray_win not installed)."
        )
        return 0

    tray_cfg_cls = _optional_import("jif.ui.tray_win", "TrayConfig")
    if tray_cfg_cls is not None:
        cfg = tray_cfg_cls(
            hotkey=args.hotkey,
            default_audience=args.audience or "default",
        )
        daemon = tray_cls(config=cfg)
    else:
        daemon = tray_cls()
    if hasattr(daemon, "start"):
        daemon.start()
    return 0


def _cmd_profile(args: argparse.Namespace) -> int:
    taste_cls = _optional_import("jif.taste", "TasteProfileStore")
    if taste_cls is None:
        taste_cls = _optional_import("jif.profile", "TasteProfileStore")
    if taste_cls is None:
        print(
            "Audience taste profiles are unavailable "
            "(optional TasteProfileStore module not installed)."
        )
        return 0

    store = taste_cls(db_path=args.db) if args.db else taste_cls()
    try:
        action = args.action
        if action == "list":
            profiles = (
                store.list_profiles()
                if hasattr(store, "list_profiles")
                else list(AUDIENCE_PROFILES)
            )
            for name in profiles:
                print(f"- {name}")
        elif action == "show":
            audience = args.audience or AUDIENCE_PROFILES[0]
            data = (
                store.summarize_profile(audience)
                if hasattr(store, "summarize_profile")
                else {}
            )
            print(json.dumps({audience: data}, indent=2))
        elif action == "reset":
            audience = args.audience or AUDIENCE_PROFILES[0]
            if hasattr(store, "reset_profile"):
                store.reset_profile(audience)
            print(f"Reset taste profile: {audience}")
    finally:
        if hasattr(store, "close"):
            store.close()
    return 0


def _cmd_bench(args: argparse.Namespace) -> int:
    run_main = _optional_import("eval.run_first_proof", "main")
    if run_main is None:
        print(
            "Benchmark harness is unavailable "
            "(optional module eval.run_first_proof not installed)."
        )
        return 0

    argv: list[str] = []
    if args.offline:
        argv.append("--offline")
    if args.limit is not None:
        argv.extend(["--limit-queries", str(args.limit)])
    if args.output_dir:
        argv.extend(["--json-out", str(Path(args.output_dir) / "first_proof_latest.json")])
    rc = run_main(argv)
    return int(rc) if isinstance(rc, int) else 0


def _check_sqlite_fts5() -> bool:
    try:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE VIRTUAL TABLE _fts5_probe USING fts5(content)")
            return True
        finally:
            conn.close()
    except Exception:
        return False


def _collect_doctor_report() -> dict[str, Any]:
    try:
        import PIL

        pillow_version: str | None = getattr(PIL, "__version__", "unknown")
        pillow_ok = True
    except Exception:
        pillow_version = None
        pillow_ok = False

    smartscript_version: str | None = None
    smartscript_abilities: list[str] = []
    try:
        smartscript_version = importlib.metadata.version("smartscript-depot")
    except Exception:
        smartscript_version = None
    try:
        ss_mod = importlib.import_module("smartscript_depot")
        abilities = getattr(ss_mod, "ABILITIES", None)
        if isinstance(abilities, (list, tuple, set)):
            smartscript_abilities = sorted(str(a) for a in abilities)
    except Exception:
        pass

    env_presence: dict[str, bool] = {key: bool(os.environ.get(key)) for key in ENV_KEYS}

    hotkey_mgr_cls = _optional_import("jif.ui.hotkey_win", "GlobalHotkeyManager")
    win32_hotkey_available = sys.platform == "win32" and hotkey_mgr_cls is not None

    return {
        "python": {
            "version": sys.version.split()[0],
            "ok": sys.version_info >= (3, 11),
        },
        "pillow": {
            "ok": pillow_ok,
            "version": pillow_version,
        },
        "sqlite_fts5": {
            "ok": _check_sqlite_fts5(),
        },
        "smartscript_depot": {
            "ok": smartscript_version is not None,
            "version": smartscript_version,
            "abilities": smartscript_abilities,
        },
        "env_keys_present": env_presence,
        "win32_hotkey": {
            "platform": sys.platform,
            "available": win32_hotkey_available,
        },
    }


def _cmd_doctor(args: argparse.Namespace) -> int:
    report = _collect_doctor_report()
    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    print("JIF Doctor")
    print(f"  Python: {report['python']['version']} ({'ok' if report['python']['ok'] else 'warn'})")
    print(
        f"  Pillow: {report['pillow']['version'] or 'missing'} "
        f"({'ok' if report['pillow']['ok'] else 'missing'})"
    )
    print(f"  SQLite FTS5: {'ok' if report['sqlite_fts5']['ok'] else 'unavailable'}")
    ss = report["smartscript_depot"]
    print(f"  smartscript-depot: {ss['version'] or 'not found'}")
    if ss["abilities"]:
        print(f"    abilities: {', '.join(ss['abilities'])}")
    print("  Environment keys (presence only):")
    for key, present in report["env_keys_present"].items():
        print(f"    {key}: {'set' if present else 'not set'}")
    hk = report["win32_hotkey"]
    print(
        f"  Win32 hotkey: {'available' if hk['available'] else 'unavailable'} "
        f"(platform: {hk['platform']})"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jif",
        description="JIF — Modality-true semantic reaction GIF finder.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="Search reaction GIFs.")
    p_search.add_argument("query", help="Semantic reaction query.")
    p_search.add_argument("--offline", action="store_true", help="Stay completely offline.")
    p_search.add_argument("--json", action="store_true", help="Emit JSON output.")
    p_search.add_argument("--why", action="store_true", help="Show 'Why this?' breakdown.")
    p_search.add_argument("--local-dir", help="Local folder of GIF/WebP clips to search.")
    p_search.add_argument("--wikimedia", action="store_true", help="Include Wikimedia store.")
    p_search.add_argument("--audience", choices=AUDIENCE_PROFILES, help="Audience taste profile.")
    p_search.add_argument("--limit", type=int, default=10, help="Maximum number of results.")
    p_search.add_argument("--progressive", action="store_true", help="Stream recall then ranked.")
    p_search.set_defaults(func=_cmd_search)

    p_overlay = sub.add_parser("overlay", help="Launch the dark-mode overlay palette.")
    p_overlay.add_argument("--demo", action="store_true", help="Launch with generated demo GIFs.")
    p_overlay.add_argument("--fixture-dir", help="Directory containing fixture clips.")
    p_overlay.add_argument("--hotkey", default="Ctrl+Alt+G", help="Global hotkey chord.")
    p_overlay.add_argument("--no-hotkey", action="store_true", help="Skip hotkey registration.")
    p_overlay.add_argument("--local-dir", help="Local folder of GIF/WebP clips.")
    p_overlay.set_defaults(func=_cmd_overlay)

    p_index = sub.add_parser("index", help="Index a local folder of reaction clips.")
    p_index.add_argument("folder", help="Folder containing .gif/.webp files.")
    p_index.add_argument("--db", help="Path to SQLite index database.")
    p_index.add_argument("--recursive", action="store_true", help="Recurse into subdirectories.")
    p_index.add_argument("--prune", action="store_true", help="Prune removed files from index.")
    p_index.add_argument("--vision", action="store_true", help="Run visual pre-indexing.")
    p_index.add_argument("--offline", action="store_true", help="Stay completely offline.")
    p_index.set_defaults(func=_cmd_index)

    p_save = sub.add_parser("save", help="Save a reaction GIF into your personal stash.")
    p_save.add_argument("path_or_url", help="Local file path or URL.")
    p_save.add_argument("--stash-dir", help="Custom stash directory.")
    p_save.add_argument("--title", help="Clip title.")
    p_save.add_argument("--tags", help="Comma-separated tags.")
    p_save.add_argument("--note", help="Personal note.")
    p_save.add_argument("--offline", action="store_true", help="Disallow network fetch.")
    p_save.set_defaults(func=_cmd_save)

    p_tray = sub.add_parser("tray", help="Launch the system tray daemon.")
    p_tray.add_argument("--hotkey", default="Ctrl+Alt+G", help="Global hotkey chord.")
    p_tray.add_argument("--audience", choices=AUDIENCE_PROFILES, help="Default audience profile.")
    p_tray.add_argument("--demo", action="store_true", help="Run tray in demo mode.")
    p_tray.set_defaults(func=_cmd_tray)

    p_profile = sub.add_parser("profile", help="Inspect or reset local audience taste profiles.")
    p_profile.add_argument("action", choices=("list", "show", "reset"), help="Profile action.")
    p_profile.add_argument("--audience", choices=AUDIENCE_PROFILES, help="Target audience profile.")
    p_profile.add_argument("--db", help="Path to taste profile database.")
    p_profile.set_defaults(func=_cmd_profile)

    p_bench = sub.add_parser("bench", help="Run the first-proof benchmark harness.")
    p_bench.add_argument("--offline", action="store_true", help="Run in offline mode.")
    p_bench.add_argument("--output-dir", help="Directory for benchmark outputs.")
    p_bench.add_argument("--limit", type=int, help="Limit number of benchmark queries.")
    p_bench.set_defaults(func=_cmd_bench)

    p_doctor = sub.add_parser("doctor", help="Check JIF runtime health and environment.")
    p_doctor.add_argument("--json", action="store_true", help="Emit JSON report.")
    p_doctor.set_defaults(func=_cmd_doctor)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
