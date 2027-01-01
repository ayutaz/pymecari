"""One bounded Arrow batch shared by pandas, Polars and HF Datasets.

Install only the integrations you use. Run main() with all four to compare.
"""

from pymecari import Analyzer
from pymecari.arrow import add_pronunciation as _add_pronunciation


def add_pronunciation(batch, analyzer):
    """Preserve nulls, empty strings, input order and all other columns."""
    return _add_pronunciation(batch, analyzer)


def main():
    import pandas as pd  # noqa: PLC0415
    import polars as pl  # noqa: PLC0415
    import pyarrow as pa  # noqa: PLC0415
    from datasets import Dataset  # noqa: PLC0415

    batch = pa.record_batch({"id": [1, 2, 3, 4], "text": ["東京", None, "", "東京"]})
    with Analyzer("prons") as analyzer:
        output = add_pronunciation(batch, analyzer)
    table = pa.Table.from_batches([output])
    pandas_frame = table.to_pandas(types_mapper=pd.ArrowDtype)
    polars_frame = pl.from_arrow(table)
    dataset = Dataset(table)
    assert pa.Table.from_pandas(pandas_frame, preserve_index=False).to_pylist() == table.to_pylist()
    assert polars_frame.to_dicts() == table.to_pylist()
    assert dataset.to_list() == table.to_pylist()
    print(table.to_pylist())


if __name__ == "__main__":
    main()
