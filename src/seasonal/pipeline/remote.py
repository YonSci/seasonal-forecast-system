"""The pipeline's storage in Cloudflare R2 (methodology, System architecture and
deployment; decisions of 2027-01-02).

One bucket, ``R2_BUCKET``, holds two trees:

- ``state/``: this project's stores and downloads that the monthly run needs,
  the same paths as under ``SEASONAL_DATA_DIR`` (``state/zarr/...``,
  ``state/raw/...``). Seeded once from the laptop, then extended by each run.
- ``published/``: the published forecasts, the same tree as
  ``<SEASONAL_DATA_DIR>/outputs/published``, read by the site and the API.

Run the seed once, from the machine that holds the stores::

    python -m seasonal.pipeline.remote seed --domain <key> --season <key> [--plan]

R2 is reached through its S3-compatible interface with s3fs, from
``R2_ACCOUNT_ID``, ``R2_ACCESS_KEY_ID``, ``R2_SECRET_ACCESS_KEY`` and
``R2_BUCKET``. The functions take any fsspec filesystem, so the tests use a
local folder and never touch R2.
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path

import fsspec

from seasonal import config
from seasonal.data import mask
from seasonal.data.c3s import store_path as c3s_store_path
from seasonal.data.chirps import prelim_store_path
from seasonal.data.chirps import store_path as chirps_store_path
from seasonal.data.download import c3s_dir, raw_dir

R2_VARS = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")
STATE, PUBLISHED = "state", "published"
# Files of a forecast issue are replaced only while it is a demonstration, so
# the CDN keeps them a day; an issued forecast never changes. The catalogue
# and the outline change with every run.
CACHE_DEMONSTRATION = "public, max-age=86400"
CACHE_ISSUED = "public, max-age=31536000, immutable"
CACHE_CHANGING = "public, max-age=300"
CONTENT_TYPES = {
    ".json": "application/json",
    ".geojson": "application/geo+json",
    ".tif": "image/tiff",
    ".pmtiles": "application/vnd.pmtiles",
    ".parquet": "application/vnd.apache.parquet",
}


def r2_settings() -> dict[str, str]:
    """The R2 variables; fails with the names of those missing (CLAUDE.md)."""
    missing = [v for v in R2_VARS if not os.environ.get(v, "").strip()]
    if missing:
        raise config.ConfigError(
            f"{', '.join(missing)} not set. Add them to .env locally, or as "
            "GitHub Actions secrets for the scheduled run."
        )
    return {v: os.environ[v].strip() for v in R2_VARS}


def r2_filesystem() -> tuple[fsspec.AbstractFileSystem, str]:
    """The R2 filesystem and the bucket, the root of every remote path."""
    import s3fs

    s = r2_settings()
    fs = s3fs.S3FileSystem(
        key=s["R2_ACCESS_KEY_ID"],
        secret=s["R2_SECRET_ACCESS_KEY"],
        endpoint_url=f"https://{s['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
        client_kwargs={"region_name": "auto"},
    )
    return fs, s["R2_BUCKET"]


@dataclass(frozen=True)
class Remote:
    fs: fsspec.AbstractFileSystem
    root: str  # the bucket on R2, a folder in the tests

    def path(self, rel: str) -> str:
        return f"{self.root.rstrip('/')}/{rel.strip('/')}"

    def exists(self, rel: str) -> bool:
        return self.fs.exists(self.path(rel))

    def read_json(self, rel: str) -> dict | None:
        p = self.path(rel)
        return json.loads(self.fs.cat_file(p)) if self.fs.exists(p) else None

    def pull(self, rel: str, local: Path) -> int:
        """Copy a remote file or folder to local; returns the files copied. A
        folder replaces the local one; nothing there is a missing path."""
        p = self.path(rel)
        if not self.fs.exists(p):
            return 0
        if self.fs.isfile(p):
            local.parent.mkdir(parents=True, exist_ok=True)
            self.fs.get_file(p, str(local))
            return 1
        count = 0
        for remote_file in self.fs.find(p):
            sub = remote_file[len(p.rstrip("/")) + 1 :]
            dest = local / sub
            dest.parent.mkdir(parents=True, exist_ok=True)
            self.fs.get_file(remote_file, str(dest))
            count += 1
        return count

    def push(
        self, local: Path, rel: str, cache: str | None = None, replace: bool = False
    ) -> int:
        """Copy a local file or folder to the remote; returns the files copied.
        replace: afterwards remove the remote files of the folder that the local
        one no longer has, so that no file of an older version is left (a Zarr
        store rewritten whole, a republished issue). The new files are all in
        place before any old one goes: a run that fails half way leaves every
        file a reader needs, never a folder with files missing."""
        p = self.path(rel)
        files = (
            [local]
            if local.is_file()
            else sorted(f for f in local.rglob("*") if f.is_file())
        )
        written = set()
        for f in files:
            dest = p if local.is_file() else f"{p}/{f.relative_to(local).as_posix()}"
            if _is_local(self.fs):  # object stores have no folders to make
                self.fs.makedirs(dest.rsplit("/", 1)[0], exist_ok=True)
            self.fs.put_file(str(f), dest, **_headers(f, cache, self.fs))
            written.add(self.fs._strip_protocol(dest))
        if replace and not local.is_file() and self.fs.exists(p):
            stale = [
                f for f in self.fs.find(p) if self.fs._strip_protocol(f) not in written
            ]
            if stale:
                self.fs.rm(stale)
        return len(files)


def _is_local(fs) -> bool:
    protocol = fs.protocol if isinstance(fs.protocol, tuple) else (fs.protocol,)
    return bool({"file", "local"} & set(protocol))


def _headers(f: Path, cache: str | None, fs) -> dict:
    """Content type and cache lifetime for R2; a plain filesystem takes none."""
    if _is_local(fs):
        return {}
    out = {"ContentType": CONTENT_TYPES.get(f.suffix, "application/octet-stream")}
    if cache:
        out["CacheControl"] = cache
    return out


def state_paths(
    domain: config.Domain,
    season: config.Season,
    start_months: tuple[int, ...] | None = None,
    data_dir: Path | None = None,
) -> list[Path]:
    """This project's files the published forecast of a domain and season needs,
    under the data folder: the C3S rainfall stores of the start months (all by
    default), the CHIRPS stores, the masks, the national boundary and the
    download receipts. Nothing of another project's folder."""
    base = data_dir or config.data_dir()
    settings = config.c3s_settings()
    months = start_months or season.start_months
    paths = [
        chirps_store_path(domain, base),
        prelim_store_path(domain, base),
        mask.country_store(domain, base),
        mask.dry_store(season, domain, base),
        *mask.boundary_paths(domain, base),
    ]
    if domain.regimes is not None:
        paths.append(mask.regime_store(domain, base))
    for sys_ in settings.systems.values():
        for m in months:
            if m in sys_.systems:
                paths.append(c3s_store_path(sys_.key, "rainfall", m, domain, base))
        receipts = c3s_dir(base) / sys_.key / "rainfall" / "receipts.json"
        paths.append(receipts)
    chirps_raw = raw_dir(base) / "chirps_v3"
    paths += [
        chirps_raw / "africa_monthly" / "receipts.json",
        chirps_raw / "prelim_global_monthly" / "receipts.json",
    ]
    return paths


def rel_state(path: Path, data_dir: Path | None = None) -> str:
    base = data_dir or config.data_dir()
    return f"{STATE}/{path.relative_to(base).as_posix()}"


def seed(
    remote: Remote,
    domain: config.Domain,
    season: config.Season,
    plan_only: bool = False,
    data_dir: Path | None = None,
) -> dict[str, int]:
    """Upload the state and the published tree once (decision of 2027-01-02).
    A path the remote already holds is left as it is: the seed never
    overwrites what a scheduled run has written."""
    base = data_dir or config.data_dir()
    counts = {"uploaded": 0, "present": 0, "missing here": 0, "files": 0}
    items = [(p, rel_state(p, base)) for p in state_paths(domain, season, None, base)]
    items.append((base / "outputs" / "published", PUBLISHED))
    for local, rel in items:
        if not local.exists():
            counts["missing here"] += 1
            print(f"missing here: {local}")
            continue
        if remote.exists(rel) and rel != PUBLISHED:
            counts["present"] += 1
            continue
        if plan_only:
            n = (
                1
                if local.is_file()
                else sum(1 for f in local.rglob("*") if f.is_file())
            )
            print(f"plan {rel}: {n} files")
            counts["files"] += n
            continue
        if rel == PUBLISHED:
            n = push_published_tree(remote, local)
        else:
            n = remote.push(local, rel)
        counts["uploaded"] += 1
        counts["files"] += n
        print(f"uploaded {rel}: {n} files", flush=True)
    return counts


def push_published_tree(remote: Remote, root: Path) -> int:
    """Every published forecast not yet on the remote, then the catalogue and
    outlines. A forecast the remote holds with a status other than
    demonstration is never replaced (CLAUDE.md, rule 11)."""
    n = 0
    for meta in sorted(root.glob("*/*/*/*/metadata.json")):
        folder = meta.parent
        rel = f"{PUBLISHED}/{folder.relative_to(root).as_posix()}"
        n += push_issue_folder(remote, folder, rel)
    for f in [root / "catalog.json", *sorted(root.glob("*/outline.geojson"))]:
        if f.is_file():
            n += remote.push(
                f, f"{PUBLISHED}/{f.relative_to(root).as_posix()}", CACHE_CHANGING
            )
    return n


def push_issue_folder(remote: Remote, folder: Path, rel: str) -> int:
    """One published target of one issue; refuses to replace an issued one."""
    there = remote.read_json(f"{rel}/metadata.json")
    if there is not None and there.get("status") != "demonstration":
        raise FileExistsError(
            f"{rel} holds a forecast with status {there.get('status')!r} on R2; "
            "it is never overwritten"
        )
    status = json.loads((folder / "metadata.json").read_text())["status"]
    cache = CACHE_DEMONSTRATION if status == "demonstration" else CACHE_ISSUED
    return remote.push(folder, rel, cache, replace=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["seed"])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--plan", action="store_true", help="list, upload nothing")
    args = parser.parse_args(argv)
    config.load_env()
    fs, bucket = r2_filesystem()
    counts = seed(
        Remote(fs, bucket),
        config.domain(args.domain),
        config.seasons()[args.season],
        args.plan,
    )
    print(f"seed: {counts}")


if __name__ == "__main__":
    main()
