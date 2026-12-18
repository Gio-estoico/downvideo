"""Offline tests: no network, no models, synthetic data only."""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from downvideo import (
    cli,
    clients,
    config,
    engine,
    media,
    options,
    pipeline,
    server,
    translate,
    worker,
)
from downvideo.errors import Cancelled


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("DOWNVIDEO_SETTINGS", str(tmp_path / "settings.json"))
    monkeypatch.delenv("DOWNVIDEO_DIR", raising=False)
    monkeypatch.delenv("DOWNVIDEO_MODEL", raising=False)


INFO = {
    "duration": 100,
    "formats": [
        {"vcodec": "none", "acodec": "aac", "ext": "m4a", "tbr": 128},
        {
            "vcodec": "h264",
            "acodec": "none",
            "ext": "mp4",
            "height": 720,
            "width": 1280,
            "tbr": 2000,
        },
        {
            "vcodec": "vp9",
            "acodec": "none",
            "ext": "webm",
            "height": 360,
            "width": 640,
            "filesize": 3_000_000,
        },
        {"acodec": "opus", "vcodec": "none", "ext": "webm", "tbr": 96},
    ],
}


def test_qualities_add_audio_and_sort_best_first():
    assert options.qualities(INFO) == [
        {"res": 720, "bytes": 2000 * 12500 + 128 * 12500},
        {"res": 360, "bytes": 3_000_000 + 128 * 12500},
    ]


def test_vertical_video_uses_smaller_side():
    info = {"formats": [{"height": 1280, "width": 720, "ext": "mp4"}]}
    assert options.qualities(info) == [{"res": 720, "bytes": 0}]


@pytest.mark.parametrize(
    ("res", "expected"),
    [
        (0, ["mp4", "mkv", "webm"]),
        (360, ["mp4", "mkv", "webm"]),
        (720, ["mp4", "mkv"]),
    ],
)
def test_webm_only_when_source_has_it(res, expected):
    assert options.containers(INFO, res) == expected


@pytest.mark.parametrize(
    ("size", "speed", "expected"),
    [
        (12_000_000, 3_000_000, "~12 MB · ~4 s"),
        (4_700_000, 0, "~4.7 MB"),
        (600_000_000, 1_000_000, "~600 MB · ~10 min"),
        (0, 5, "tamaño sin dato"),
    ],
)
def test_describe(size, speed, expected):
    assert options.describe(size, speed) == expected


def _format_args(monkeypatch, **kwargs):
    monkeypatch.setattr(media, "ffmpeg_exe", lambda: "ffmpeg")
    monkeypatch.setattr(media, "deno_exe", lambda: "")
    cmd = media.ytdlp_cmd("URL", media.Path("dest"), **kwargs)
    return cmd[cmd.index("-o") + 2 :]


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, ["-f", "bv*+ba/b", "--merge-output-format", "mp4", "URL"]),
        ({"audio_only": True}, ["-f", "bestaudio/best", "-x", "--audio-format", "m4a", "URL"]),
        (
            {"quality": 720},
            ["-f", "bv*+ba/b", "--merge-output-format", "mp4", "-S", "res:720,ext:mp4:m4a", "URL"],
        ),
        (
            {"container": "webm"},
            [
                "-f",
                "bv*+ba/b",
                "--merge-output-format",
                "webm",
                "-S",
                "ext:webm:webm",
                "--remux-video",
                "webm",
                "URL",
            ],
        ),
    ],
)
def test_ytdlp_format_arguments(monkeypatch, kwargs, expected):
    assert _format_args(monkeypatch, **kwargs) == expected


@pytest.mark.parametrize(
    ("raw", "url"),
    [
        ("mira https://a.com/v). ", "https://a.com/v"),
        ("123456", "https://player.vimeo.com/video/123456"),
        ("jNQXAC9IVRw", "https://www.youtube.com/watch?v=jNQXAC9IVRw"),
    ],
)
def test_normalize_url(raw, url):
    assert media.normalize_url(raw) == url


def test_ytdlp_referer_is_passed(monkeypatch):
    monkeypatch.setattr(media, "ffmpeg_exe", lambda: "ffmpeg")
    monkeypatch.setattr(media, "deno_exe", lambda: "")
    cmd = media.ytdlp_cmd("URL", media.Path("dest"), referer="R")
    assert cmd[cmd.index("--referer") + 1] == "R"


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("this is the thing that you have to see and they know it", "en"),
        ("la verdad es que el video de los elefantes no se ve por acá", "es"),
        ("zzz qqq www", ""),
        ("", ""),
    ],
)
def test_language_of(text, lang):
    assert translate.language_of(text) == lang


def test_read_srt(tmp_path):
    f = tmp_path / "a.srt"
    f.write_text("1\nT1\nhello\nworld\n\n2\nT2\nbye\n\n", encoding="utf-8")
    assert translate.read_srt(str(f)) == [("T1", "hello world"), ("T2", "bye")]


def test_spread_gives_time_of_empty_cue_to_previous_one():
    cues = [("00:00 --> 00:01", "aaaaaaaaaa"), ("00:01 --> 00:02", "b")]
    assert translate._spread(["uno"], cues) == [("00:00 --> 00:02", "uno")]


def test_cues_split_on_sentence_end():
    seg = SimpleNamespace(
        start=10.0,
        end=13.0,
        text="Hi there. Bye",
        tokens=[" Hi", " the", "re.", " Bye"],
        timestamps=[0, 0.5, 0.8, 2.0],
    )
    assert engine._cues(seg) == [(10.0, 12.0, "Hi there."), (12.0, 13.0, "Bye")]


def test_cues_keep_segment_without_timestamps():
    seg = SimpleNamespace(start=1.0, end=2.0, text=" hola ")
    assert engine._cues(seg) == [(1.0, 2.0, "hola")]


def test_out_path(tmp_path):
    src = str(tmp_path / "Folder" / "clip.mp4")
    assert pipeline.out_path(src, "txt") == str(tmp_path / "Folder" / "clip.txt")
    assert pipeline.out_path(src, "srt", True) == str(tmp_path / "Folder" / "Folder.srt")


def test_pending_skips_transcribed_media(tmp_path):
    for name in ("done.mp4", "done.txt", "todo.mp3", "notes.pdf"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    assert pipeline.pending(str(tmp_path)) == [str(tmp_path / "todo.mp3")]


def test_check_format():
    assert pipeline.check_format(".SRT") == "srt"
    with pytest.raises(pipeline.DownVideoError) as error:
        pipeline.check_format("doc")
    assert error.value.code == pipeline.EXIT_USAGE


def test_set_folder_accepts_quoted_path_and_remembers_it(tmp_path):
    target = tmp_path / "mis videos ñ"
    assert config.set_folder(f'"{target}"') == target
    assert config.base_dir() == target
    assert config.resolve("sub") == target / "sub"


def test_set_folder_rejects_relative_and_protected(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="ruta completa"):
        config.set_folder("videos")
    monkeypatch.setattr(config, "PROTECTED", [config.os.path.normcase(str(tmp_path / "no"))])
    with pytest.raises(ValueError, match="protegida"):
        config.set_folder(str(tmp_path / "no" / "x"))


def test_damaged_settings_fall_back_to_defaults():
    config.settings_file().write_text("{broken", encoding="utf-8")
    assert config.settings() == {}
    assert config.default_model() == config.PARAKEET


def test_short_hides_home():
    assert config.short(config.HOME / "a") == str(config.Path("~") / "a")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (["URL"], ["get", "URL"]),
        (["--json", "doctor"], ["doctor", "--json"]),
        (["-q", "URL"], ["get", "-q", "URL"]),
        (["--json"], ["get", "--json"]),
        (["--version"], ["--version"]),
        (["mcp"], ["mcp"]),
        ([], []),
    ],
)
def test_normalize_args(raw, expected):
    assert cli.normalize_args(raw) == expected


def test_read_chunk_pages(tmp_path):
    f = tmp_path / "t.txt"
    f.write_text("abcdef", encoding="utf-8")
    assert pipeline.read_chunk(f, 0, 4)["siguiente"] == 4
    assert pipeline.read_chunk(f, 4)["texto"] == "ef"


def test_register_keeps_other_servers(tmp_path):
    config_file = tmp_path / "claude_desktop_config.json"
    config_file.write_text('{"mcpServers": {"other": {"command": "x"}}, "keep": 1}', "utf-8")
    backup = clients.register(config_file)
    data = json.loads(config_file.read_text("utf-8"))
    assert set(data["mcpServers"]) == {"other", "downvideo"}
    assert data["keep"] == 1
    assert backup.is_file()


def test_register_refuses_invalid_json(tmp_path):
    config_file = tmp_path / "claude_desktop_config.json"
    config_file.write_text("{ broken", "utf-8")
    with pytest.raises(ValueError, match="JSON"):
        clients.register(config_file)
    assert config_file.read_text("utf-8") == "{ broken"


def test_save_notes_only_in_video_folders(tmp_path):
    assert "error" in server.guardar_apuntes(str(tmp_path), "x")
    folder = tmp_path / "Clase"
    folder.mkdir()
    (folder / "Clase.txt").write_text("[00:00] hola", "utf-8")
    assert server.guardar_apuntes(str(folder), "# uno")["caracteres"] == 5
    assert "error" in server.guardar_apuntes(str(folder), "# dos")
    assert (folder / "Clase.md").read_text("utf-8") == "# uno"
    assert (folder / "Clase.txt").read_text("utf-8") == "[00:00] hola"


def test_read_tool_rejects_other_files(tmp_path):
    secret = tmp_path / "secret.env"
    secret.write_text("x", "utf-8")
    assert "error" in server.leer_transcripcion(str(secret))


def test_server_stays_light():
    code = (
        "import sys; from downvideo import server;"
        "server.listar_biblioteca(); server.jobs_listar();"
        "heavy = {'numpy', 'onnxruntime', 'onnx_asr', 'soundfile', 'sentencepiece', 'yt_dlp'};"
        "print(sorted(heavy & set(sys.modules)))"
    )
    env = {**os.environ, "PYTHONPATH": str(Path(server.__file__).parents[1])}
    out = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "[]"


def test_worker_reports_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(Path(server.__file__).parents[1]))
    files = [(str(tmp_path / "missing.mp4"), str(tmp_path / "out.txt"))]
    with pytest.raises(RuntimeError, match="missing"):
        worker.run("files", {"files": files})


def test_worker_can_be_cancelled(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(Path(server.__file__).parents[1]))
    with pytest.raises(Cancelled):
        worker.run("doctor", cancelled=lambda: True)


def test_second_register_keeps_first_backup(tmp_path):
    config_file = tmp_path / "claude_desktop_config.json"
    config_file.write_text('{"keep": 1}', "utf-8")
    first = clients.register(config_file)
    assert clients.register(config_file) != first
    assert json.loads(first.read_text("utf-8")) == {"keep": 1}


def test_ytdlp_output_is_utf8():
    cmd = media._ytdlp_base("")
    assert cmd[cmd.index("--encoding") + 1] == "utf-8"


def test_download_without_media_is_an_error(tmp_path):
    cmd = [sys.executable, "-c", "print('nada')"]
    with pytest.raises(RuntimeError, match="no dejó un archivo"):
        media.run_ytdlp(cmd, tmp_path, lambda kind, text: None, lambda: False)
