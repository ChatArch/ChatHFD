"""Tests for ModelScope, HF-Mirror, direct/no-proxy transfer, chatmesh engine, and batch manifests."""

from __future__ import annotations

import json
import os
from pathlib import Path

from click.testing import CliRunner

from chathfd import download
from chathfd.cli import main

COMMIT = "c" * 40
SHA256 = "d" * 64


def test_modelscope_source_resolves_master_and_ignores_hf_endpoint(monkeypatch, tmp_path):
    called_urls = []

    def fake_get_json(url, *, source_label, endpoint):
        called_urls.append(url)
        if url.endswith("/revisions"):
            return {"Data": {"RevisionMap": {"Branches": [{"Revision": "master", "Sha": COMMIT}], "Tags": []}}}
        return {"Data": {"Files": [
            {"Path": "vae", "Type": "tree", "Size": 0},
            {"Path": "vae/audio.safetensors", "Type": "blob", "Size": 6, "Sha256": SHA256},
            {"Path": "README.md", "Type": "blob", "Size": 10},
        ]}}

    monkeypatch.setenv("HF_ENDPOINT", "https://hf-mirror.com")
    monkeypatch.setattr(download, "_direct_get_json", fake_get_json)
    monkeypatch.setattr(download.shutil, "which", lambda _: "/usr/bin/aria2c")

    commands = []

    def fake_run(command, check):
        commands.append(command)
        target = tmp_path / "ms" / "vae" / "audio.safetensors"
        target.write_bytes(b"123456")

    monkeypatch.setattr(download.subprocess, "run", fake_run)
    res = CliRunner().invoke(main, [
        "download", "Comfy-Org/MiniMax-H3",
        "--source", "modelscope",
        "--include", "vae/*.safetensors",
        "--local-dir", str(tmp_path / "ms"),
        "-I",
    ])
    assert res.exit_code == 0, res.output
    assert any("https://www.modelscope.cn/api/v1/models/Comfy-Org/MiniMax-H3/revisions" == u for u in called_urls)
    assert any(f"Revision={COMMIT}" in u for u in called_urls)
    assert "--all-proxy=" in commands[0]
    urls_txt = (tmp_path / "ms" / ".chathfd" / "urls.txt").read_text()
    assert f"https://www.modelscope.cn/models/Comfy-Org/MiniMax-H3/resolve/{COMMIT}/vae/audio.safetensors" in urls_txt


def test_modelscope_rejects_dataset_cleanly(monkeypatch, tmp_path):
    res = CliRunner().invoke(main, [
        "download", "org/ds", "--source", "modelscope", "--repo-type", "dataset",
        "--local-dir", str(tmp_path / "ds"), "--dry-run", "-I",
    ])
    assert res.exit_code != 0
    assert "ModelScope" in res.output


def test_proxy_env_is_stripped_during_aria2_and_restored(monkeypatch, tmp_path):
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:7890")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:7890")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:7890")
    monkeypatch.setattr(download, "fetch_metadata", lambda *args: {
        "sha": COMMIT, "gated": False, "siblings": [{"rfilename": "a.bin", "size": 4}],
    })
    monkeypatch.setattr(download.shutil, "which", lambda _: "/usr/bin/aria2c")

    seen_proxy = {}

    def fake_run(command, check):
        for k in ("http_proxy", "https_proxy", "ALL_PROXY"):
            seen_proxy[k] = os.environ.get(k)
        (tmp_path / "out" / "a.bin").write_bytes(b"abcd")

    monkeypatch.setattr(download.subprocess, "run", fake_run)
    res = CliRunner().invoke(main, ["download", "team/repo", "--local-dir", str(tmp_path / "out"), "-I"])
    assert res.exit_code == 0, res.output
    assert seen_proxy == {"http_proxy": None, "https_proxy": None, "ALL_PROXY": None}
    assert os.environ.get("http_proxy") == "http://127.0.0.1:7890"
    assert os.environ.get("ALL_PROXY") == "http://127.0.0.1:7890"


def test_chatmesh_engine_invokes_chatmesh_download_with_sha256(monkeypatch, tmp_path):
    monkeypatch.setattr(download, "fetch_metadata", lambda *args: {
        "sha": COMMIT, "gated": False,
        "siblings": [{"rfilename": "weights.safetensors", "size": 5, "sha256": SHA256}],
    })
    monkeypatch.setattr(download.shutil, "which", lambda name: "/usr/local/bin/chatmesh" if name == "chatmesh" else None)

    calls = []

    def fake_run(command, check):
        calls.append(command)
        target = Path(command[command.index("--to") + 1])
        target.write_bytes(b"12345")

    monkeypatch.setattr(download.subprocess, "run", fake_run)
    res = CliRunner().invoke(main, [
        "download", "Comfy-Org/MiniMax-H3",
        "--source", "modelscope",
        "--engine", "chatmesh",
        "--connections", "6",
        "--local-dir", str(tmp_path / "cm"),
        "-I",
    ])
    assert res.exit_code == 0, res.output
    assert len(calls) == 1
    assert calls[0][:2] == ["chatmesh", "download"]
    assert f"https://www.modelscope.cn/models/Comfy-Org/MiniMax-H3/resolve/{COMMIT}/weights.safetensors" in calls[0]
    assert "--sha256" in calls[0] and SHA256 in calls[0]
    assert "--conns" in calls[0] and "6" in calls[0]


def test_batch_manifest_downloads_mixed_sources(monkeypatch, tmp_path):
    manifest = tmp_path / "batch.json"
    manifest.write_text(json.dumps({
        "downloads": [
            {"repo_id": "Wan-AI/Wan2.2", "source": "hf-mirror", "include": ["a.bin"], "local_dir": str(tmp_path / "wan")},
            {"repo_id": "Comfy-Org/MiniMax-H3", "source": "modelscope", "include": ["b.bin"], "local_dir": str(tmp_path / "h3")},
        ]
    }), encoding="utf-8")

    meta_calls = []

    def fake_meta(endpoint, repo_id, repo_type, revision):
        meta_calls.append((endpoint, repo_id, revision))
        fname = "a.bin" if "Wan" in repo_id else "b.bin"
        return {"sha": COMMIT, "gated": False, "siblings": [{"rfilename": fname, "size": 3}]}

    monkeypatch.setattr(download, "fetch_metadata", fake_meta)
    monkeypatch.setattr(download.shutil, "which", lambda _: "/usr/bin/aria2c")

    def fake_run(command, check):
        urls_file = Path([a.split("=", 1)[1] for a in command if a.startswith("--input-file=")][0])
        lines = urls_file.read_text().splitlines()
        out_dir = Path(lines[1].split("=", 1)[1])
        out_name = lines[2].split("=", 1)[1]
        (out_dir / out_name).write_bytes(b"xyz")

    monkeypatch.setattr(download.subprocess, "run", fake_run)
    res = CliRunner().invoke(main, ["batch", str(manifest), "--connections", "6", "--jobs", "3"])
    assert res.exit_code == 0, res.output
    assert meta_calls == [
        ("https://hf-mirror.com", "Wan-AI/Wan2.2", "main"),
        ("https://www.modelscope.cn", "Comfy-Org/MiniMax-H3", "master"),
    ]
    assert (tmp_path / "wan" / "a.bin").read_bytes() == b"xyz"
    assert (tmp_path / "h3" / "b.bin").read_bytes() == b"xyz"
