"""Strict Style-Bert-VITS2 input adapter.

The adapter contains no tokenizer or model dependency.  Callers pass the
half-open character spans produced by their own BERT tokenizer and receive the
three arrays expected by the Japanese frontend.
"""

from ..tts import StyleBertVITS2Features, style_bert_vits2_features, to_style_bert_vits2

__all__ = ["StyleBertVITS2Features", "style_bert_vits2_features", "to_style_bert_vits2"]
