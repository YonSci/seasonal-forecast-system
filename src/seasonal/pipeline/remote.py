"""The pipeline's storage in Cloudflare R2 (methodology, System architecture and
deployment; decisions of 2027-01-02).

Two buckets (proposed by Claude and implemented at the user's request of
2027-01-02; awaiting review), because R2 makes a whole bucket public or none:

- ``R2_BUCKET``, private: ``state/``, this project's stores and downloads that
  the monthly run needs, the same paths as under ``SEASONAL_DATA_DIR``
  (``state/zarr/...``, ``state/raw/...``). Seeded once from the laptop, then
  extended by each run.
- ``R2_PUBLIC_BUCKET``, public: the published forecasts at its root, the same
  tree as ``<SEASONAL_DATA_DIR>/outputs/published``, read by the site and the API.

Run the seed once, from the machine that holds the stores::

    python -m seasonal.pipeline.remote seed --domain <key> --season <key> [--plan]

R2 is reached through its S3-compatible interface with s3fs, from
``R2_ACCOUNT_ID``, ``R2_ACCESS_KEY_ID``, ``R2_SECRET_ACCESS_KEY``, ``R2_BUCKET``
and ``R2_PUBLIC_BUCKET``. The functions take any fsspec filesystem, so the tests use a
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
from seasonal.data.download import ERA5_MONTHS_DIR, c3s_dir, raw_dir
from seasonal.data.ersst import store_path as ersst_store_path
from seasonal.data.targets import issue_parts, target_months
from seasonal.outputs.publish import EOF_MODEL
from seasonal.predictors import indices

R2_VARS = (
    "R2_ACCOUNT_ID",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "R2_BUCKET",
    "R2_PUBLIC_BUCKET",
)
STATE = "state"
PUBLISHED = ""  # the published tree is the root of the public bucket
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


def r2_buckets() -> Buckets:
    """The private state bucket and the public published bucket on R2."""
    import s3fs

    s = r2_settings()
    fs = s3fs.S3FileSystem(
        key=s["R2_ACCESS_KEY_ID"],
        secret=s["R2_SECRET_ACCESS_KEY"],
        endpoint_url=f"https://{s['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
        client_kwargs={"region_name": "auto"},
    )
    if s["R2_BUCKET"] == s["R2_PUBLIC_BUCKET"]:
        raise config.ConfigError(
            "R2_BUCKET and R2_PUBLIC_BUCKET must differ: the state stays private"
        )
    return Buckets(Remote(fs, s["R2_BUCKET"]), Remote(fs, s["R2_PUBLIC_BUCKET"]))


@dataclass(frozen=True)
class Remote:
    fs: fsspec.AbstractFileSystem
    root: str  # the bucket on R2, a folder in the tests

    def path(self, rel: str) -> str:
        rel = rel.strip("/")
        return f"{self.root.rstrip('/')}/{rel}" if rel else self.root.rstrip("/")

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


@dataclass(frozen=True)
class Buckets:
    state: Remote  # private
    published: Remote  # public; the published tree at its root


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
    # the predictor values of the analogue years (download list, section 9)
    paths += [
        ersst_store_path(base),
        *indices.output_paths(base),
        raw_dir(base) / "ersst_v5" / "receipts.json",
        raw_dir(base) / ERA5_MONTHS_DIR / "receipts.json",
    ]
    paths += [
        eof_hindcast_dir(domain, season, target, m, base)
        for m in months
        for target in forecast_targets(season, m)
    ]
    return paths


EOF_HINDCAST = EOF_MODEL  # the analogue years' weights (methodology, Analogue years)


def forecast_targets(season: config.Season, start_month: int) -> list[str]:
    """The targets with months still to come at a start month."""
    return [
        key
        for key, months in target_months(season).items()
        if issue_parts(months, start_month)[1]
    ]


def eof_hindcast_dir(
    domain: config.Domain,
    season: config.Season,
    target: str,
    start_month: int,
    data_dir: Path | None = None,
) -> Path:
    """The EOF baseline's hindcast of one target, with its cache of finished
    years: kept in the state, so that a scheduled run reruns it in seconds."""
    return (
        (data_dir or config.data_dir())
        / "outputs"
        / "hindcast"
        / EOF_HINDCAST
        / domain.key
        / season.key
        / target
        / f"start{start_month:02d}"
    )


def rel_state(path: Path, data_dir: Path | None = None) -> str:
    base = data_dir or config.data_dir()
    return f"{STATE}/{path.relative_to(base).as_posix()}"


def seed(
    buckets: Buckets,
    domain: config.Domain,
    season: config.Season,
    plan_only: bool = False,
    data_dir: Path | None = None,
) -> dict[str, int]:
    """Upload the state and the published tree once (decision of 2027-01-02).
    A state path the private bucket already holds is left as it is: the seed
    never overwrites what a scheduled run has written. The published tree is
    pushed whole, and an issued forecast there is never replaced."""
    base = data_dir or config.data_dir()
    counts = {"uploaded": 0, "present": 0, "missing here": 0, "files": 0}
    for local in state_paths(domain, season, None, base):
        rel = rel_state(local, base)
        if not local.exists():
            counts["missing here"] += 1
            print(f"missing here: {local}")
            continue
        if buckets.state.exists(rel):
            counts["present"] += 1
            continue
        n = _count(local)
        if not plan_only:
            n = buckets.state.push(local, rel)
            counts["uploaded"] += 1
        counts["files"] += n
        print(f"{'plan' if plan_only else 'uploaded'} {rel}: {n} files", flush=True)
    published = base / "outputs" / "published"
    if published.is_dir():
        n = _count(published)
        if not plan_only:
            n = push_published_tree(buckets.published, published)
            counts["uploaded"] += 1
        counts["files"] += n
        print(f"{'plan' if plan_only else 'uploaded'} the published tree: {n} files")
    return counts


def _count(local: Path) -> int:
    return 1 if local.is_file() else sum(1 for f in local.rglob("*") if f.is_file())


def published_rel(path: Path, root: Path) -> str:
    """A path of the local published tree, as a path in the public bucket."""
    return path.relative_to(root).as_posix()


def push_published_tree(remote: Remote, root: Path) -> int:
    """Every published forecast, then the catalogue and outlines, to the public
    bucket. A forecast it holds with a status other than demonstration is
    never replaced (CLAUDE.md, rule 11)."""
    n = 0
    for meta in sorted(root.glob("*/*/*/*/metadata.json")):
        n += push_issue_folder(remote, meta.parent, published_rel(meta.parent, root))
    for f in [root / "catalog.json", *sorted(root.glob("*/outline.geojson"))]:
        if f.is_file():
            n += remote.push(f, published_rel(f, root), CACHE_CHANGING)
    for season_dir in sorted({p.parent for p in root.glob("*/*/scorecard_*.json")}):
        n += push_scorecard(remote, season_dir, root)
    return n


def push_scorecard(remote: Remote, season_dir: Path, root: Path) -> int:
    """A season's scorecard records and observed category maps (phase 9)."""
    n = 0
    for f in sorted(season_dir.glob("scorecard_*.json")):
        n += remote.push(f, published_rel(f, root), CACHE_CHANGING)
    observed = season_dir / "observed"
    if observed.is_dir():
        n += remote.push(observed, published_rel(observed, root), CACHE_CHANGING)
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
    counts = seed(
        r2_buckets(),
        config.domain(args.domain),
        config.seasons()[args.season],
        args.plan,
    )
    print(f"seed: {counts}")


if __name__ == "__main__":
    main()
