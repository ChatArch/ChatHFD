<div align="center">
    <a href="https://pypi.python.org/pypi/ChatHFD"><img src="https://img.shields.io/pypi/v/ChatHFD.svg" alt="PyPI version" /></a>
    <a href="https://github.com/ChatArch/ChatHFD/actions/workflows/ci.yml"><img src="https://github.com/ChatArch/ChatHFD/actions/workflows/ci.yml/badge.svg" alt="Tests" /></a>
</div>

<div align="center">[English](README.en.md) | [简体中文](README.md)</div>

# ChatHFD

ChatHFD is ChatArch's direct (no-proxy) downloader for public open-weight models and datasets. It natively supports **HF-Mirror (default)**, **ModelScope**, and Hugging Face-compatible HTTPS origins with `aria2c` (or `chatmesh` cooperative multi-egress transfer) for multi-connection, batch, and resumable downloads. All metadata requests and child transfers strip shell proxy variables by default so large checkpoints never consume proxy quota. Requires Python 3.10+ and `aria2c` (or `--engine chatmesh`). Public repositories only; no CLI token handling.

Version 0.2.0 adds `--source` (`hf-mirror` / `modelscope` / `huggingface`), `--engine` (`aria2c` / `chatmesh`), enforced direct/no-proxy transfers, and `chathfd batch <MANIFEST>` for multi-repository batch downloads.

## Documentation

| Task | Guide |
| --- | --- |
| First installation and download | [Quickstart](https://arch.gh.wzhecnu.cn/ChatHFD/en/quickstart/) |
| Every command, option and default | [Complete CLI Tree](https://arch.gh.wzhecnu.cn/ChatHFD/en/cli-tree/) |
| Endpoint, destination and resume | [Configuration](https://arch.gh.wzhecnu.cn/ChatHFD/en/configuration/) |
| Python integration | [Python API](https://arch.gh.wzhecnu.cn/ChatHFD/en/python-api/) and [Interface Tree](https://arch.gh.wzhecnu.cn/ChatHFD/en/interface-tree/) |
| Implemented scope | [Capability Map](https://arch.gh.wzhecnu.cn/ChatHFD/en/capability-map/) |
| Failures and legacy flags | [Troubleshooting](https://arch.gh.wzhecnu.cn/ChatHFD/en/troubleshooting/) |

## Examples

```bash
pip install ChatHFD==0.2.0
chathfd --tree
chathfd setup  # Check aria2c; if missing, show installation guidance
# HF-Mirror (default, direct/no-proxy) preview and download
chathfd download Qwen/Qwen3.8-Flash-Next --include config.json --dry-run
chathfd download Qwen/Qwen3.8-Flash-Next --include config.json --local-dir ./models/qwen-sample
# Native ModelScope direct download (default revision: master; aria2c or chatmesh)
chathfd download Comfy-Org/MiniMax-H3 --source modelscope --include 'vae/*' --dry-run
chathfd download Comfy-Org/MiniMax-H3 --source modelscope --include 'vae/*' --engine chatmesh --local-dir ./models/minimax-h3
# Batch download multiple repositories from a JSON manifest
chathfd batch manifest.json --dry-run
# Math dataset (HF-Mirror)
chathfd download MathArena/arxivmath-0926 --repo-type dataset --dry-run
```

The default source is `--source hf-mirror` (`https://hf-mirror.com`, default revision `main`). Pass `--source modelscope` for `https://www.modelscope.cn` (default revision `master`, ignoring `HF_ENDPOINT`), or `--endpoint` to override with an explicit HTTPS origin. Both metadata requests and child transfer commands explicitly bypass `http_proxy`/`https_proxy`/`all_proxy`, and `aria2c` receives `--no-conf=true --no-netrc=true --all-proxy=`.

Repeat `--include` / `--exclude` to select repository paths, pin `--revision`, set `--jobs` (5 concurrent files by default) and `--connections` (4 connections per file by default). Selections over 10 GiB require an explicit `--allow-large` after reviewing `--dry-run` and free space. Default root is cwd; `CHATHFD_DOWNLOAD_ROOT` in process env or active ChatEnv profile changes the root, while `--local-dir` overrides the exact final directory.

References: [HF-Mirror](https://hf-mirror.com/) · [ModelScope](https://www.modelscope.cn/) · [Qwen model](https://huggingface.co/Qwen/Qwen3.8-Flash-Next) · [MathArena dataset](https://huggingface.co/datasets/MathArena/arxivmath-0926).

## Current CLI tree (`--tree`)

```text
chathfd
├── --help  # Show this message and exit.
├── --version  # Show the version and exit.
├── --tree  # Print the registered CLI tree and exit.
├── --tree-brief  # Print the registered CLI tree without parameter signatures and exit.
├── batch <MANIFEST> [--source SOURCE] [--engine ENGINE] [--connections CONNECTIONS] [--jobs JOBS] [--dry-run] [--allow-large]  # Batch-download repositories from a JSON manifest direct (no proxy).
├── download [REPO-ID] [--source SOURCE] [--repo-type REPO-TYPE] [--revision REVISION] [--endpoint ENDPOINT] [--local-dir LOCAL-DIR] [--include INCLUDE] [--exclude EXCLUDE] [--engine ENGINE] [--connections CONNECTIONS] [--jobs JOBS] [--dry-run] [--allow-large] [--interactive]  # Download a public model or dataset direct (no proxy) with aria2c or chatmesh.
└── setup [--install]  # Check the aria2c download engine and offer installation.
```

`--tree-brief` omits parameter signatures. See `DEVELOP.md` and `AGENTS.md` before extending the package; `src/` contains source, `tests/cli-tests/` the real CLI tests, and `docs/` long-lived documentation.
