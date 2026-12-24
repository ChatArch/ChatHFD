<div align="center">
    <a href="https://pypi.python.org/pypi/ChatHFD"><img src="https://img.shields.io/pypi/v/ChatHFD.svg" alt="PyPI version" /></a>
    <a href="https://github.com/ChatArch/ChatHFD/actions/workflows/ci.yml"><img src="https://github.com/ChatArch/ChatHFD/actions/workflows/ci.yml/badge.svg" alt="Tests" /></a>
</div>

<div align="center">[英文版](README.en.md) | [简体中文](README.md)</div>

# ChatHFD

ChatHFD 是 ChatArch 的开源模型与数据集直连下载工具，原生支持 **HF-Mirror（默认）**、**ModelScope** 与 Hugging Face 兼容端点，配合 `aria2c`（或内网 `chatmesh` 多出口协同引擎）进行多线程、批量与断点续传下载；所有元数据与文件传输默认**直连不走代理**，避免大模型权重消耗代理流量。要求 Python 3.10+ 和 `aria2c`（或 `--engine chatmesh`）；只支持公开仓库，不在命令行传递 Token。

从 0.2.0 起新增 `--source`（`hf-mirror` / `modelscope` / `huggingface`）、`--engine`（`aria2c` / `chatmesh`）、默认强制清代理直连，以及 `chathfd batch <MANIFEST>` 多仓库批量下载。

## 文档导航

| 你要做什么 | 文档入口 |
| --- | --- |
| 第一次安装与下载 | [快速开始](https://arch.gh.wzhecnu.cn/ChatHFD/quickstart/) |
| 查看全部命令、参数与默认值 | [完整 CLI 树](https://arch.gh.wzhecnu.cn/ChatHFD/cli-tree/) |
| 配置镜像、目录和续传 | [下载配置](https://arch.gh.wzhecnu.cn/ChatHFD/configuration/) |
| 从 Python 调用 | [Python 接口](https://arch.gh.wzhecnu.cn/ChatHFD/python-api/)与[接口树](https://arch.gh.wzhecnu.cn/ChatHFD/interface-tree/) |
| 查看当前支持范围 | [能力地图](https://arch.gh.wzhecnu.cn/ChatHFD/capability-map/) |
| 解决失败或对照旧参数 | [故障排查](https://arch.gh.wzhecnu.cn/ChatHFD/troubleshooting/) |

## 下载示例

```bash
pip install ChatHFD==0.2.0
chathfd --tree
chathfd setup  # 检查 aria2c；未安装时提示命令
# HF-Mirror（默认，直连不走代理）预检并下载小文件
chathfd download Qwen/Qwen3.8-Flash-Next --include config.json --dry-run
chathfd download Qwen/Qwen3.8-Flash-Next --include config.json --local-dir ./models/qwen-sample
# ModelScope 原生直连（默认 revision 为 master，支持 aria2c 或 chatmesh）
chathfd download Comfy-Org/MiniMax-H3 --source modelscope --include 'vae/*' --dry-run
chathfd download Comfy-Org/MiniMax-H3 --source modelscope --include 'vae/*' --engine chatmesh --local-dir ./models/minimax-h3
# 多仓库 JSON 清单批量下载
chathfd batch manifest.json --dry-run
# 数学数据集（HF-Mirror）
chathfd download MathArena/arxivmath-0926 --repo-type dataset --dry-run
```

默认下载源为 `--source hf-mirror`（`https://hf-mirror.com`，默认分支 `main`）；切换 `--source modelscope` 使用 `https://www.modelscope.cn`（默认分支 `master`，忽略 `HF_ENDPOINT`）；`--endpoint` 仍可显式覆盖兼容 HTTPS origin。元数据查询与子进程传输均显式绕过 `http_proxy`/`https_proxy`/`all_proxy`，并向 `aria2c` 传入 `--no-conf=true --no-netrc=true --all-proxy=`。

使用 `--include` / `--exclude`（可重复）筛选仓库路径，`--revision` 固定版本，`--jobs`（默认 5）控制并发文件数，`--connections`（默认 4）控制每文件连接数。默认最多选择 10 GiB 文件；超过 10 GiB 需先 `--dry-run` 再显式传入 `--allow-large`。默认根目录为当前目录，可用 `CHATHFD_DOWNLOAD_ROOT` 进程变量或 ChatEnv 活动 profile 配置；`--local-dir` 始终指定精确最终目录并优先覆盖。

参考：[HF-Mirror](https://hf-mirror.com/) · [ModelScope](https://www.modelscope.cn/) · [Qwen 模型](https://huggingface.co/Qwen/Qwen3.8-Flash-Next) · [MathArena 数据集](https://huggingface.co/datasets/MathArena/arxivmath-0926)。

## 当前 CLI 树（`--tree`）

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

`--tree-brief` 省略子命令参数签名。`src/` 是源码；`tests/cli-tests/` 是真实 CLI 测试；`tests/mock-cli-tests/` 是模拟测试；`docs/` 是长期文档。扩展前请阅读 `DEVELOP.md` 和 `AGENTS.md`。
