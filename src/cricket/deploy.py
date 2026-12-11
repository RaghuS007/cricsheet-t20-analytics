"""Data for the hosted dashboard (Streamlit Community Cloud).

The hosted app can't run the pipeline or reach SQL Server, and a 1 GB snapshot can't live in
git, so it gets the snapshot the pipeline last published (`cricket publish`), via a release:

  upload   gzip the current snapshot into data/deploy/ and put it, then manifest.json, on the
           GitHub release `data` (gh CLI, as the logged-in user); older snapshot assets are deleted.
  sync     (hosted app) read manifest.json; if it names a snapshot not on disk, download it,
           check its SHA-256, unzip it and point CURRENT at it.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import shutil
import subprocess
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cricket.config import Settings
from cricket.publish.snapshot import POINTER, _replace_with_retry, current_snapshot, prune

log = logging.getLogger(__name__)

DEPLOY_DIR = Path("data/deploy")
RELEASE_TAG = "data"
MANIFEST = "manifest.json"


class DeployError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _gh(*args: str) -> str:
    res = subprocess.run(["gh", *args], capture_output=True, text=True)
    if res.returncode != 0:
        raise DeployError(f"gh {' '.join(args[:3])} failed: {res.stderr.strip()[:300]}")
    return res.stdout


def upload(settings: Settings) -> dict[str, Any]:
    snap = current_snapshot(settings.path(settings.paths.serving_dir))
    if snap is None:
        raise DeployError("nothing published yet: run `cricket publish` first")
    out = settings.path(DEPLOY_DIR)
    out.mkdir(parents=True, exist_ok=True)
    gz = out / (snap.name + ".gz")
    with open(snap, "rb") as f, gzip.open(out / (gz.name + ".tmp"), "wb", compresslevel=6) as dst:
        shutil.copyfileobj(f, dst, 1 << 20)
    os.replace(out / (gz.name + ".tmp"), gz)
    manifest = {"snapshot": snap.name, "asset": gz.name, "sha256": _sha256(gz), "bytes": gz.stat().st_size,
                "uploaded_at": datetime.now(UTC).isoformat(timespec="seconds")}
    man = out / MANIFEST
    man.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    if subprocess.run(["gh", "release", "view", RELEASE_TAG], capture_output=True).returncode != 0:
        _gh("release", "create", RELEASE_TAG, "--title", "Dashboard data",
            "--notes", "Serving snapshot for the hosted dashboard. Replaced by `cricket deploy-data`.",
            "--latest=false")
    _gh("release", "upload", RELEASE_TAG, str(gz), "--clobber")
    _gh("release", "upload", RELEASE_TAG, str(man), "--clobber")  # last: never names a missing asset
    assets = json.loads(_gh("release", "view", RELEASE_TAG, "--json", "assets"))["assets"]
    for a in assets:
        if a["name"].endswith(".duckdb.gz") and a["name"] != gz.name:
            _gh("release", "delete-asset", RELEASE_TAG, a["name"], "--yes")
    gz.unlink()
    log.info("deploy: uploaded %s (%.0f MB)", gz.name, manifest["bytes"] / 1e6)
    return manifest


# -- hosted app ------------------------------------------------------------------------------
_SYNC_LOCK = threading.Lock()


def sync(serving: Path, base_url: str) -> str:
    """Make CURRENT name the snapshot in the release's manifest, downloading it if needed.
    Returns the snapshot name. If the manifest can't be read, keeps whatever is on disk."""
    import httpx

    serving.mkdir(parents=True, exist_ok=True)
    with _SYNC_LOCK, httpx.Client(follow_redirects=True, timeout=httpx.Timeout(60, connect=20)) as client:
        try:
            r = client.get(f"{base_url.rstrip('/')}/{MANIFEST}")
            r.raise_for_status()
            m = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            have = current_snapshot(serving)
            if have is not None:
                log.warning("data manifest unavailable (%s); keeping %s", exc, have.name)
                return have.name
            raise DeployError(f"could not read the data manifest: {exc}") from exc

        final = serving / m["snapshot"]
        if not final.exists():
            gz = serving / (m["asset"] + ".part")
            h = hashlib.sha256()
            with client.stream("GET", f"{base_url.rstrip('/')}/{m['asset']}") as resp, open(gz, "wb") as f:
                resp.raise_for_status()
                for chunk in resp.iter_bytes(1 << 20):
                    h.update(chunk)
                    f.write(chunk)
            if h.hexdigest() != m["sha256"]:
                gz.unlink(missing_ok=True)
                raise DeployError("downloaded data failed its checksum; reload to try again")
            building = final.with_name(final.name + ".building")
            with gzip.open(gz, "rb") as f, open(building, "wb") as out:
                shutil.copyfileobj(f, out, 1 << 20)
            gz.unlink()
            os.replace(building, final)
        if current_snapshot(serving) != final:
            tmp = serving / (POINTER + ".tmp")
            tmp.write_text(final.name, encoding="utf-8")
            _replace_with_retry(tmp, serving / POINTER)
            prune(serving, keep=1)
        return final.name
