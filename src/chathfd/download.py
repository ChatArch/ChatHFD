"""Bounded, resumable public Hub downloads through aria2c or ChatMesh without proxy leakage."""

from __future__ import annotations

from contextlib import contextmanager
import fnmatch
import json
import os
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import ProxyHandler, build_opener

import click

DEFAULT_SOURCE = "hf-mirror"
DEFAULT_ENDPOINT = "https://hf-mirror.com"
MODELSCOPE_ENDPOINT = "https://www.modelscope.cn"
HUGGINGFACE_ENDPOINT = "https://huggingface.co"
SOURCES: tuple[str, ...] = ("hf-mirror", "modelscope", "huggingface")
SOURCE_ENDPOINTS: dict[str, str] = {
    "hf-mirror": DEFAULT_ENDPOINT,
    "modelscope": MODELSCOPE_ENDPOINT,
    "huggingface": HUGGINGFACE_ENDPOINT,
}
SOURCE_REVISIONS: dict[str, str] = {
    "hf-mirror": "main",
    "modelscope": "master",
    "huggingface": "main",
}
ENGINES: tuple[str, ...] = ("aria2c", "chatmesh")
DEFAULT_ENGINE = "aria2c"
DEFAULT_MAX_BYTES = 10 * 1024**3
_ID_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_REV_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_PROXY_ENV_KEYS: tuple[str, ...] = (
    "http_proxy", "https_proxy", "all_proxy", "ftp_proxy",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "FTP_PROXY",
)


def _parts(value: str, pattern: re.Pattern[str], label: str) -> list[str]:
    parts = value.split("/")
    if not all(part not in (".", "..") and pattern.fullmatch(part) for part in parts):
        raise click.ClickException(f"Invalid {label}: {value!r}")
    return parts


def _endpoint(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ("", "/"):
        raise click.ClickException("Endpoint must be an HTTPS origin without credentials, path or query")
    return value.rstrip("/")


def is_modelscope_endpoint(endpoint: str) -> bool:
    host = (urlsplit(endpoint).hostname or "").lower()
    return host == "modelscope.cn" or host.endswith(".modelscope.cn")


def resolve_source_defaults(
    source: str | None = None,
    endpoint: str | None = None,
    revision: str | None = None,
    *,
    env_hf_endpoint: str | None = None,
) -> tuple[str, str, str]:
    """Resolve (source, endpoint, revision) without falling back to Hugging Face via proxy."""
    if source is not None and source not in SOURCE_ENDPOINTS:
        raise click.ClickException(f"Unsupported source: {source!r}")
    if endpoint is not None:
        resolved_endpoint = _endpoint(endpoint)
        resolved_source = source or ("modelscope" if is_modelscope_endpoint(resolved_endpoint) else ("huggingface" if (urlsplit(resolved_endpoint).hostname or "").lower() == "huggingface.co" else DEFAULT_SOURCE))
    elif source is not None:
        resolved_source = source
        resolved_endpoint = SOURCE_ENDPOINTS[source]
    else:
        raw_env = env_hf_endpoint if env_hf_endpoint is not None else os.environ.get("HF_ENDPOINT")
        resolved_endpoint = _endpoint(raw_env) if raw_env else DEFAULT_ENDPOINT
        resolved_source = "modelscope" if is_modelscope_endpoint(resolved_endpoint) else DEFAULT_SOURCE
    resolved_revision = revision or SOURCE_REVISIONS[resolved_source]
    return resolved_source, resolved_endpoint, resolved_revision


def _direct_get_json(url: str, *, source_label: str, endpoint: str) -> dict[str, Any]:
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(url, timeout=30) as response:
            payload = response.read(8 * 1024 * 1024 + 1)
    except (HTTPError, URLError, TimeoutError) as exc:
        # Do not include the exception's URL or headers in output.
        raise click.ClickException(f"Failed to fetch {source_label} metadata from {endpoint}: {type(exc).__name__}") from exc
    if len(payload) > 8 * 1024 * 1024:
        raise click.ClickException("Repository metadata exceeds 8 MiB; refusing incomplete preflight")
    try:
        data = json.loads(payload)
    except (ValueError, UnicodeDecodeError) as exc:
        raise click.ClickException("Invalid repository metadata response") from exc
    if not isinstance(data, dict):
        raise click.ClickException("Unexpected repository metadata response")
    return data


@contextmanager
def _without_proxy_env() -> Iterator[None]:
    """Temporarily clear proxy env vars so child transfer tools never burn proxy quota."""
    saved = {k: os.environ.pop(k) for k in _PROXY_ENV_KEYS if k in os.environ}
    try:
        yield
    finally:
        os.environ.update(saved)


def _fetch_modelscope_metadata(endpoint: str, repo_id: str, repo_type: str, revision: str) -> dict[str, Any]:
    if repo_type != "model":
        raise click.ClickException("ModelScope public file-list downloads currently support models only; use --source hf-mirror for datasets")
    repo_parts = _parts(repo_id, _ID_PART, "repository ID")
    _parts(revision, _REV_PART, "revision")
    encoded_repo = "/".join(quote(part, safe="") for part in repo_parts)

    commit: str | None = revision if _SHA1_RE.fullmatch(revision) else None
    if commit is None:
        rev_url = f"{endpoint}/api/v1/models/{encoded_repo}/revisions"
        rev_data = _direct_get_json(rev_url, source_label="model", endpoint=endpoint)
        rev_map = (rev_data.get("Data") or {}).get("RevisionMap") or {}
        for group in ("Branches", "Tags"):
            for item in rev_map.get(group) or []:
                if isinstance(item, dict) and item.get("Revision") == revision:
                    sha = item.get("Sha")
                    if isinstance(sha, str) and _SHA1_RE.fullmatch(sha):
                        commit = sha
                        break
            if commit:
                break
        if commit is None:
            raise click.ClickException(f"Revision {revision!r} not found in ModelScope repository {repo_id!r}")

    files_url = f"{endpoint}/api/v1/models/{encoded_repo}/repo/files?Recursive=True&Revision={quote(commit, safe='')}"
    files_data = _direct_get_json(files_url, source_label="model", endpoint=endpoint)
    raw_files = (files_data.get("Data") or {}).get("Files")
    if not isinstance(raw_files, list):
        raise click.ClickException("Repository metadata has no file list")

    siblings = []
    for entry in raw_files:
        if not isinstance(entry, dict) or entry.get("Type") != "blob":
            continue
        item: dict[str, Any] = {
            "rfilename": entry.get("Path"),
            "size": entry.get("Size"),
        }
        sha256 = entry.get("Sha256")
        if isinstance(sha256, str) and _SHA256_RE.fullmatch(sha256.lower()):
            item["sha256"] = sha256.lower()
        siblings.append(item)
    return {
        "id": repo_id,
        "sha": commit,
        "gated": False,
        "private": False,
        "source": "modelscope",
        "siblings": siblings,
    }


def fetch_metadata(endpoint: str, repo_id: str, repo_type: str, revision: str) -> dict:
    if is_modelscope_endpoint(endpoint):
        return _fetch_modelscope_metadata(endpoint, repo_id, repo_type, revision)
    prefix = "models" if repo_type == "model" else "datasets"
    segments = ["api", prefix, *_parts(repo_id, _ID_PART, "repository ID")]
    if revision != "main":
        segments += ["revision", *_parts(revision, _REV_PART, "revision")]
    url = endpoint + "/" + "/".join(quote(part, safe="") for part in segments) + "?blobs=true"
    return _direct_get_json(url, source_label=repo_type, endpoint=endpoint)


def _selected_files(metadata: dict, includes: tuple[str, ...], excludes: tuple[str, ...]) -> list[tuple[str, int, str | None]]:
    if metadata.get("gated") or metadata.get("private"):
        raise click.ClickException("Gated/private repositories are not supported; no token is forwarded")
    siblings = metadata.get("siblings")
    if not isinstance(siblings, list):
        raise click.ClickException("Repository metadata has no file list")
    files: list[tuple[str, int, str | None]] = []
    for entry in siblings:
        name = entry.get("rfilename") if isinstance(entry, dict) else None
        if not isinstance(name, str):
            raise click.ClickException("Repository metadata contains an invalid filename")
        path = PurePosixPath(name)
        if path.is_absolute() or "\\" in name or any(ord(char) < 32 or ord(char) == 127 for char in name) or any(part in ("", ".", "..") for part in name.split("/")):
            raise click.ClickException(f"Unsafe repository path: {name!r}")
        if includes and not any(fnmatch.fnmatchcase(name, p) for p in includes):
            continue
        if any(fnmatch.fnmatchcase(name, p) for p in excludes):
            continue
        if path.parts[0] == ".chathfd":
            raise click.ClickException("Repository file conflicts with the reserved .chathfd directory")
        size = entry.get("size")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise click.ClickException(f"Missing file size for {name!r}; cannot preflight")
        sha256 = entry.get("sha256")
        if not isinstance(sha256, str):
            lfs = entry.get("lfs")
            if isinstance(lfs, dict) and isinstance(lfs.get("sha256"), str):
                sha256 = lfs["sha256"]
            else:
                sha256 = None
        if sha256 is not None and not _SHA256_RE.fullmatch(sha256.lower()):
            sha256 = None
        files.append((name, size, sha256.lower() if sha256 else None))
    if not files:
        raise click.ClickException("No files match the include/exclude filters")
    names = {name for name, _, _ in files}
    for name in names:
        if name + ".aria2" in names or any(str(parent) in names for parent in PurePosixPath(name).parents if str(parent) != "."):
            raise click.ClickException(f"Repository file paths conflict with each other: {name!r}")
    return files


def _check_paths(root: Path, files: list[tuple[str, int, str | None]]) -> None:
    base = root.resolve()
    if any(ord(char) < 32 or ord(char) == 127 for char in str(base)):
        raise click.ClickException("Destination contains control characters unsafe for aria2c")
    for name, size, _ in files:
        ancestor = root
        for part in name.split("/"):
            ancestor = ancestor / part
            if ancestor.is_symlink():
                raise click.ClickException(f"Destination contains a symlink: {name!r}")
        target = root.joinpath(*name.split("/"))
        if Path(str(target) + ".aria2").is_symlink():
            raise click.ClickException(f"Destination contains a symlinked aria2 state file: {name!r}")
        if not target.resolve().is_relative_to(base):
            raise click.ClickException(f"File path escapes destination: {name!r}")
        if target.exists() and target.is_file() and target.stat().st_size != size and not Path(str(target) + ".aria2").exists():
            raise click.ClickException(f"Existing file has wrong size: {name!r}; move it aside before retrying")
        if target.exists() and not target.is_file():
            raise click.ClickException(f"Destination is not a regular file: {name!r}")
    control = root / ".chathfd"
    if not control.resolve().is_relative_to(base) or control.is_symlink() or (control / "urls.txt").is_symlink() or (control / "selection.json").is_symlink():
        raise click.ClickException("Unsafe downloader control path")


def _check_selection(root: Path, files: list[tuple[str, int, str | None]], identity: dict) -> None:
    control = root / ".chathfd"
    receipt = control / "selection.json"
    if receipt.is_file():
        try:
            previous = json.loads(receipt.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            raise click.ClickException("Unreadable download selection; choose a fresh destination") from exc
        if previous != identity:
            raise click.ClickException("Destination belongs to another repository, endpoint, commit or file selection; choose a fresh destination")
    elif control.exists() or any(
        target.exists() or Path(str(target) + ".aria2").exists()
        for name, _, _ in files
        for target in (root.joinpath(*name.split("/")),)
    ):
        raise click.ClickException("Existing files have no matching download selection; choose a fresh destination")


def resolve_download_directory(repo_id: str, local_dir: Path | None = None) -> Path:
    """Return the exact explicit directory or configured-root/repository path."""
    from chathfd.config import resolve_download_root, _directory_path

    parts = _parts(repo_id, _ID_PART, "repository ID")
    if local_dir is not None:
        return _directory_path(local_dir, "--local-dir")
    base = resolve_download_root()
    destination = _directory_path(base.joinpath(*parts), "Download directory")
    if not destination.is_relative_to(base):
        raise click.ClickException("Repository destination escapes the configured download root")
    return destination


def _resolve_url_prefix(endpoint: str, repo_parts: list[str], repo_type: str, commit: str) -> str:
    if is_modelscope_endpoint(endpoint):
        prefix = ["models"] if repo_type == "model" else ["datasets"]
    else:
        prefix = ["datasets"] if repo_type == "dataset" else []
    return endpoint + "/" + "/".join(quote(part, safe="") for part in [*prefix, *repo_parts, "resolve", commit])


def download_repo(
    repo_id: str, repo_type: str, revision: str, endpoint: str, local_dir: Path | None,
    includes: tuple[str, ...], excludes: tuple[str, ...], connections: int, jobs: int,
    dry_run: bool, allow_large: bool, *, confirm: Callable[[int, int], bool] | None = None,
    engine: str = DEFAULT_ENGINE,
) -> None:
    if engine not in ENGINES:
        raise click.ClickException(f"Unsupported download engine: {engine!r}")
    repo_parts = _parts(repo_id, _ID_PART, "repository ID")
    _parts(revision, _REV_PART, "revision")
    endpoint = _endpoint(endpoint)
    root = resolve_download_directory(repo_id, local_dir)
    metadata = fetch_metadata(endpoint, repo_id, repo_type, revision)
    files = _selected_files(metadata, includes, excludes)
    commit = metadata.get("sha")
    if not isinstance(commit, str) or not _SHA1_RE.fullmatch(commit):
        raise click.ClickException("Repository metadata has no valid commit SHA; refusing unpinned download")
    _check_paths(root, files)
    total = sum(size for _, size, _ in files)
    click.echo(f"{repo_type} {repo_id}@{revision} ({commit}): {len(files)} files, {total} bytes -> {root} (endpoint {endpoint}, engine {engine}, direct/no-proxy)")
    for name, size, _ in files:
        click.echo(f"  {name}: {size} bytes")
    if dry_run:
        if total > DEFAULT_MAX_BYTES and not allow_large:
            click.echo("Selection exceeds 10 GiB; a real download requires --allow-large or narrower --include")
        click.echo("Dry run: no files downloaded")
        return
    if total > DEFAULT_MAX_BYTES and not allow_large:
        raise click.ClickException("Selected files exceed 10 GiB; narrow --include or pass --allow-large explicitly")
    identity = {
        "version": 1, "endpoint": endpoint, "repo_id": repo_id,
        "repo_type": repo_type, "commit": commit,
        "files": sorted([name, size] for name, size, _ in files),
    }
    _check_selection(root, files, identity)
    if confirm is not None and not confirm(len(files), total):
        raise click.Abort()
    if engine == "aria2c" and not shutil.which("aria2c"):
        raise click.ClickException("aria2c is required; run chathfd setup for instructions or chathfd setup --install")
    if engine == "chatmesh" and not shutil.which("chatmesh"):
        raise click.ClickException("chatmesh is required when --engine chatmesh is selected")

    control = root / ".chathfd"
    control.mkdir(parents=True, exist_ok=True)
    (control / "selection.json").write_text(json.dumps(identity, sort_keys=True) + "\n", encoding="utf-8")
    urls = control / "urls.txt"
    url_prefix = _resolve_url_prefix(endpoint, repo_parts, repo_type, commit)
    pending_items: list[tuple[str, Path, str | None]] = []
    pending_lines: list[str] = []
    for name, size, sha256 in files:
        target = root.joinpath(*name.split("/"))
        if target.is_file() and target.stat().st_size == size and not Path(str(target) + ".aria2").exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        url = url_prefix + "/" + "/".join(quote(part, safe="") for part in name.split("/"))
        pending_items.append((url, target, sha256))
        pending_lines.extend([url, f" dir={target.parent.resolve()}", f" out={target.name}"])
    urls.write_text("\n".join(pending_lines) + ("\n" if pending_lines else ""), encoding="utf-8")

    if pending_items:
        with _without_proxy_env():
            if engine == "aria2c":
                command = [
                    "aria2c", "--no-conf=true", "--no-netrc=true", "--all-proxy=",
                    f"--input-file={urls}",
                    "--continue=true", "--auto-file-renaming=false",
                    f"--max-connection-per-server={connections}", f"--split={connections}",
                    f"--max-concurrent-downloads={jobs}", "--file-allocation=none",
                ]
                try:
                    subprocess.run(command, check=True)
                except (OSError, subprocess.CalledProcessError) as exc:
                    raise click.ClickException(f"aria2c failed ({type(exc).__name__}); re-run to resume") from exc
            else:
                for url, target, sha256 in pending_items:
                    command = [
                        "chatmesh", "download", url,
                        "--to", str(target.resolve()),
                        "--conns", str(connections),
                    ]
                    if sha256:
                        command.extend(["--sha256", sha256])
                    try:
                        subprocess.run(command, check=True)
                    except (OSError, subprocess.CalledProcessError) as exc:
                        raise click.ClickException(f"chatmesh download failed ({type(exc).__name__}) for {target.name}") from exc

    for name, size, _ in files:
        target = root.joinpath(*name.split("/"))
        if not target.is_file() or target.stat().st_size != size or Path(str(target) + ".aria2").exists():
            raise click.ClickException(f"Download incomplete or size mismatch: {name!r}")
    click.echo(f"Verified {len(files)} files by size (not cryptographic hashes)")


def _as_tuple(value: Any, label: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,) if value.strip() else ()
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return tuple(item for item in value if item.strip())
    raise click.ClickException(f"Manifest field {label!r} must be a string or list of strings")


def download_batch(
    manifest: Path,
    *,
    default_source: str | None = None,
    default_engine: str = DEFAULT_ENGINE,
    connections: int = 4,
    jobs: int = 5,
    dry_run: bool = False,
    allow_large: bool = False,
) -> None:
    """Run multiple repository downloads from a JSON manifest file."""
    try:
        raw = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise click.ClickException(f"Failed to read batch manifest {manifest}: {type(exc).__name__}") from exc
    entries = raw.get("downloads") if isinstance(raw, dict) else raw
    if not isinstance(entries, list) or not entries:
        raise click.ClickException("Batch manifest must be a non-empty JSON list or object with a 'downloads' list")

    validated: list[dict[str, Any]] = []
    for idx, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict) or not isinstance(entry.get("repo_id"), str) or not entry["repo_id"].strip():
            raise click.ClickException(f"Manifest entry #{idx} must be an object with a string 'repo_id'")
        repo_type = entry.get("repo_type") or "model"
        if repo_type not in ("model", "dataset"):
            raise click.ClickException(f"Manifest entry #{idx} has invalid repo_type: {repo_type!r}")
        source = entry.get("source") if entry.get("source") is not None else default_source
        endpoint = entry.get("endpoint")
        revision = entry.get("revision")
        _, resolved_endpoint, resolved_revision = resolve_source_defaults(source, endpoint, revision)
        local_dir_val = entry.get("local_dir")
        if local_dir_val is not None and not isinstance(local_dir_val, str):
            raise click.ClickException(f"Manifest entry #{idx} field 'local_dir' must be a string")
        entry_engine = entry.get("engine") or default_engine
        if entry_engine not in ENGINES:
            raise click.ClickException(f"Manifest entry #{idx} has unsupported engine: {entry_engine!r}")
        validated.append({
            "repo_id": entry["repo_id"].strip(),
            "repo_type": repo_type,
            "revision": resolved_revision,
            "endpoint": resolved_endpoint,
            "local_dir": Path(local_dir_val) if local_dir_val else None,
            "includes": _as_tuple(entry.get("include"), "include"),
            "excludes": _as_tuple(entry.get("exclude"), "exclude"),
            "connections": int(entry.get("connections") or connections),
            "jobs": int(entry.get("jobs") or jobs),
            "allow_large": bool(allow_large or entry.get("allow_large", False)),
            "engine": entry_engine,
        })

    click.echo(f"Batch manifest {manifest}: {len(validated)} entries")
    for idx, item in enumerate(validated, start=1):
        click.echo(f"[{idx}/{len(validated)}] {item['repo_id']} ({item['endpoint']})")
        download_repo(
            item["repo_id"], item["repo_type"], item["revision"], item["endpoint"], item["local_dir"],
            item["includes"], item["excludes"], item["connections"], item["jobs"],
            dry_run, item["allow_large"], engine=item["engine"],
        )
