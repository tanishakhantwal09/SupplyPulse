"""Archive a raw run file (git-ignored, in experiments/runs/) into experiments/results/raw/ as .gz, with SHA-256s.

The .gz is written byte-for-byte reproducibly (mtime 0, no file name in the header), so the same input always gives
the same SHA-256. MANIFEST.json holds, per archive: SHA-256 of the .gz, SHA-256 of the uncompressed content, line
count, source path and a note. Refuses a file that contains the value of any key in .env.

Run:  python3 -m experiments.archive_raw experiments/runs/llm_vs_code_decision/runs.jsonl NAME --note "..."
"""
import argparse
import gzip
import hashlib
import io
import json
import re
from pathlib import Path

from experiments import common

RAW_DIR = common.RESULTS_DIR / "raw"
MANIFEST = RAW_DIR / "MANIFEST.json"
SECRET_PATTERNS = re.compile(r"gsk_[A-Za-z0-9]{8}|sk-[A-Za-z0-9]{16}|bearer\s+[A-Za-z0-9]|api[_-]?key\s*[:=]",
                             re.IGNORECASE)


def env_values(path=common.ROOT / ".env"):
    if not Path(path).exists():
        return []
    out = []
    for line in open(path, encoding="utf-8"):
        m = re.match(r"\s*[A-Za-z_][A-Za-z0-9_]*\s*=\s*['\"]?([^'\"\s#]+)", line)
        if m and len(m.group(1)) >= 12:
            out.append(m.group(1))
    return out


def secret_problems(text, secrets):
    problems = [f"pattern {m.group(0)[:6]}..." for m in SECRET_PATTERNS.finditer(text)]
    problems += ["value of a .env key" for v in secrets if v in text]
    return problems


def gzip_bytes(data):
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as f:
        f.write(data)
    return buf.getvalue()


def archive(src, name, note, raw_dir=RAW_DIR, secrets=None):
    src = Path(src)
    data = src.read_bytes()
    problems = secret_problems(data.decode("utf-8"), env_values() if secrets is None else secrets)
    if problems:
        raise SystemExit(f"not archived, possible secret in {src}: {problems[:3]}")
    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    gz = gzip_bytes(data)
    out = raw_dir / f"{name}.gz"
    out.write_bytes(gz)
    manifest_path = raw_dir / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    manifest[out.name] = {"sha256_gz": hashlib.sha256(gz).hexdigest(),
                          "sha256_uncompressed": hashlib.sha256(data).hexdigest(),
                          "lines": data.count(b"\n"), "source": str(src.relative_to(common.ROOT))
                          if src.is_absolute() and common.ROOT in src.parents else str(src), "note": note}
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return out, manifest[out.name]


def verify(raw_dir=RAW_DIR):
    """{file: problem} for every archive whose bytes do not match the manifest ({} = all good)."""
    raw_dir = Path(raw_dir)
    manifest = json.loads((raw_dir / "MANIFEST.json").read_text())
    bad = {}
    for fname, entry in manifest.items():
        gz = (raw_dir / fname).read_bytes()
        if hashlib.sha256(gz).hexdigest() != entry["sha256_gz"]:
            bad[fname] = "sha256_gz"
        elif hashlib.sha256(gzip.decompress(gz)).hexdigest() != entry["sha256_uncompressed"]:
            bad[fname] = "sha256_uncompressed"
    return bad


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("src")
    p.add_argument("name", help="archive name without .gz, e.g. llm_vs_code_decision_runs.jsonl")
    p.add_argument("--note", required=True)
    args = p.parse_args(argv)
    out, entry = archive(args.src, args.name, args.note)
    print(f"archived {out} sha256 {entry['sha256_gz']} ({entry['lines']} lines)")


if __name__ == "__main__":
    main()
