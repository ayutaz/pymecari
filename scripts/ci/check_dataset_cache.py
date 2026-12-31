"""Check multiprocessing and disk reuse with the real optional datasets library."""

import tempfile
from pathlib import Path

from datasets import Dataset, load_from_disk
from examples.hf_datasets import SAMPLES, add_pron, cache_tag


def main():
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "dataset"
        Dataset.from_dict({"text": SAMPLES * 4}).save_to_disk(str(source))
        ds = load_from_disk(str(source))

        def annotate(tag):
            return ds.map(
                add_pron,
                batched=True,
                batch_size=3,
                num_proc=2,
                fn_kwargs={"num_threads": 1, "tag": tag},
            )

        first = annotate(cache_tag())

        def versions(result):
            return {
                f["filename"]: Path(f["filename"]).stat().st_mtime_ns for f in result.cache_files
            }

        files = versions(first)
        reused = annotate(cache_tag())
        assert files
        assert files == versions(reused)
        assert (
            list(reused["pron"])
            == list(first["pron"])
            == add_pron({"text": SAMPLES}, num_threads=1)["pron"] * 4
        )
        changed = annotate(cache_tag() + "-different")
        assert not files.keys() & versions(changed).keys()
        del ds, first, reused, changed
        print("datasets parallel map, warm cache and version invalidation passed")


if __name__ == "__main__":
    main()
