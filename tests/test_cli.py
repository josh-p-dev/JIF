"""Tests for the JIF flagship CLI (src/jif/cli.py)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image

from jif import cli
from jif.pipeline import PipelineResult
from jif.stores.base import ReactionClip


def _make_sample_gif(path: Path) -> Path:
    frames = [
        Image.new("RGB", (32, 32), (20, 40, 80)),
        Image.new("RGB", (32, 32), (80, 120, 200)),
    ]
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=100,
        loop=0,
    )
    return path


@pytest.mark.parametrize(
    "subcmd",
    [None, "search", "overlay", "index", "save", "tray", "profile", "bench", "doctor"],
)
def test_help_exits_zero(subcmd: str | None) -> None:
    argv = ["--help"] if subcmd is None else [subcmd, "--help"]
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 0


def test_doctor_never_leaks_env_values(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    secrets = {
        "JEV_API_KEY": "jev-super-secret-value-12345",
        "OPENROUTER_API_KEY": "or-super-secret-value-67890",
        "KLIPY_API_KEY": "klipy-super-secret-value-abc",
        "GIPHY_API_KEY": "giphy-super-secret-value-xyz",
    }
    for key, val in secrets.items():
        monkeypatch.setenv(key, val)

    assert cli.main(["doctor"]) == 0
    out_text = capsys.readouterr().out
    for val in secrets.values():
        assert val not in out_text

    assert cli.main(["doctor", "--json"]) == 0
    out_json = capsys.readouterr().out
    for val in secrets.values():
        assert val not in out_json

    payload = json.loads(out_json)
    assert payload["sqlite_fts5"]["ok"] is True
    for key in secrets:
        assert payload["env_keys_present"][key] is True


def test_search_offline_json_mocked(capsys: pytest.CaptureFixture[str]) -> None:
    sample_clip = ReactionClip(
        clip_id="clip_1",
        store_id="local",
        title="Slow Blink",
        url_or_path="/tmp/slow_blink.gif",
        tags=("blink", "disbelief"),
        description="A slow blink.",
        attribution="Local CC0",
    )
    fake_result = PipelineResult(
        results=[sample_clip],
        native_tab_results={},
        context_need=SimpleNamespace(slot="reaction_search"),  # type: ignore[arg-type]
        context_slice=SimpleNamespace(slot="reaction_search", items=()),  # type: ignore[arg-type]
        scoring_mode="offline_fts",
        outbound_queries={"local": "disbelief"},
        why_by_clip={"clip_1": {"score": 0.91, "explanation": "Matches blink beat."}},
    )

    with patch("jif.cli.JifPipeline.run", return_value=fake_result):
        rc = cli.main(["search", "disbelief", "--offline", "--json", "--why"])

    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["scoring_mode"] == "offline_fts"
    assert len(payload["results"]) == 1
    assert payload["results"][0]["clip_id"] == "clip_1"
    assert payload["results"][0]["why"]["score"] == 0.91


def test_index_tmp_folder_with_gif(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _make_sample_gif(tmp_path / "happy_dance.gif")
    db_path = tmp_path / "index.db"

    rc = cli.main(["index", str(tmp_path), "--db", str(db_path), "--vision"])
    assert rc == 0
    assert db_path.exists()
    out = capsys.readouterr().out
    assert "Indexed" in out


@pytest.mark.parametrize(
    "argv",
    [
        ["save", "reaction.gif"],
        ["tray", "--demo"],
        ["profile", "list"],
    ],
)
def test_optional_module_fallbacks(
    argv: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    with patch("jif.cli._optional_import", return_value=None):
        rc = cli.main(argv)
    assert rc == 0
    out = capsys.readouterr().out
    assert "unavailable" in out.lower()


def test_index_vision_creates_vision_db(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _make_sample_gif(tmp_path / "wave.gif")
    db_path = tmp_path / "index.db"

    rc = cli.main(["index", str(tmp_path), "--db", str(db_path), "--vision"])
    assert rc == 0
    assert db_path.exists()
    assert db_path.with_suffix(".vision.db").exists()
    out = capsys.readouterr().out
    assert "Vision pre-indexing complete:" in out


def test_save_local_file_integration(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gif = _make_sample_gif(tmp_path / "clap.gif")
    stash_dir = tmp_path / "stash"

    rc = cli.main(
        [
            "save",
            str(gif),
            "--stash-dir",
            str(stash_dir),
            "--title",
            "Golf Clap",
            "--tags",
            "clap,polite",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "Saved reaction to stash:" in out
    assert (stash_dir / "clap.gif").exists()


def test_save_url_offline_raises(tmp_path: Path) -> None:
    stash_dir = tmp_path / "stash"
    with pytest.raises(PermissionError):
        cli.main(
            [
                "save",
                "https://example.com/reaction.gif",
                "--stash-dir",
                str(stash_dir),
                "--offline",
            ]
        )


def test_tray_uses_tray_config_and_start() -> None:
    started: list[bool] = []

    class FakeDaemon:
        def __init__(self, config: object = None) -> None:
            self.config = config

        def start(self) -> None:
            started.append(getattr(self.config, "hotkey", None) == "Ctrl+Shift+G")

    def fake_opt_import(module_name: str, attr_name: str) -> object | None:
        if attr_name == "JifTrayDaemon":
            return FakeDaemon
        if attr_name == "TrayConfig":
            from jif.ui.tray_win import TrayConfig

            return TrayConfig
        return None

    with patch("jif.cli._optional_import", side_effect=fake_opt_import):
        rc = cli.main(["tray", "--hotkey", "Ctrl+Shift+G", "--audience", "work_slack"])
    assert rc == 0
    assert started == [True]


def test_profile_show_and_reset_integration(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_path = tmp_path / "taste.db"
    rc_show = cli.main(
        ["profile", "show", "--audience", "work_slack", "--db", str(db_path)]
    )
    assert rc_show == 0
    payload = json.loads(capsys.readouterr().out)
    assert "work_slack" in payload

    rc_reset = cli.main(
        ["profile", "reset", "--audience", "work_slack", "--db", str(db_path)]
    )
    assert rc_reset == 0
    assert "Reset taste profile: work_slack" in capsys.readouterr().out


def test_bench_passes_argv_to_run_first_proof(tmp_path: Path) -> None:
    captured: list[list[str]] = []

    def fake_main(argv: list[str]) -> int:
        captured.append(list(argv))
        return 0

    with patch("jif.cli._optional_import", return_value=fake_main):
        rc = cli.main(
            [
                "bench",
                "--offline",
                "--limit",
                "3",
                "--output-dir",
                str(tmp_path),
            ]
        )
    assert rc == 0
    assert captured == [
        [
            "--offline",
            "--limit-queries",
            "3",
            "--json-out",
            str(tmp_path / "first_proof_latest.json"),
        ]
    ]
