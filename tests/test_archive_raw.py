"""Raw-run archive: reproducible gzip, SHA-256 manifest, secret check."""
import gzip
import json

import pytest

from experiments import archive_raw as ar
from experiments import common


def test_archive_is_reproducible_and_verified(tmp_path):
    src = tmp_path / "runs.jsonl"
    src.write_text('{"a": 1}\n{"a": 2}\n')
    out1, e1 = ar.archive(src, "r.jsonl", "test", raw_dir=tmp_path / "raw", secrets=[])
    first = out1.read_bytes()
    out2, e2 = ar.archive(src, "r.jsonl", "test", raw_dir=tmp_path / "raw", secrets=[])
    assert out2.read_bytes() == first and e1 == e2 and e1["lines"] == 2
    assert gzip.decompress(first) == src.read_bytes()
    assert ar.verify(tmp_path / "raw") == {}
    out1.write_bytes(ar.gzip_bytes(b"changed\n"))
    assert ar.verify(tmp_path / "raw") == {"r.jsonl.gz": "sha256_gz"}


@pytest.mark.parametrize("text", ['{"k": "gsk_abcdefghijkl"}', '{"h": "Bearer abc"}', '{"x": "api_key=1"}',
                                  '{"x": "MYSECRETVALUE123"}'])
def test_archive_refuses_secrets(tmp_path, text):
    src = tmp_path / "runs.jsonl"
    src.write_text(text + "\n")
    with pytest.raises(SystemExit, match="possible secret"):
        ar.archive(src, "r.jsonl", "t", raw_dir=tmp_path / "raw", secrets=["MYSECRETVALUE123"])


def test_committed_raw_archives_match_their_manifest():
    raw = common.RESULTS_DIR / "raw"
    if not (raw / "MANIFEST.json").exists():
        pytest.skip("no raw archive yet")
    assert ar.verify(raw) == {}
    manifest = json.loads((raw / "MANIFEST.json").read_text())
    for fname in manifest:
        text = gzip.decompress((raw / fname).read_bytes()).decode("utf-8")
        assert ar.secret_problems(text, ar.env_values()) == []
