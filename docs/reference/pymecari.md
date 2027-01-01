# `pymecari`

## Version and model metadata

- <a id="pymecari.__version__"></a>`pymecari.__version__` gives the Python package version.
- <a id="pymecari.MODEL_RELEASE"></a>`pymecari.MODEL_RELEASE` identifies the upstream Mecari model release.
- <a id="pymecari.MODELS"></a>`pymecari.MODELS` maps analyzer names to [model specifications](#pymecarimodels). Auxiliary models are in `pymecari.models.AUX_MODELS` and can have their own release.

## Functions and classes

::: pymecari
    options:
      members: [reading, pronunciation, accent, g2p, analyze, normalize, split_moras, count_moras, download_model, model_path, cache_dir, get_shared_analyzer, close_shared_analyzers, UserDictionary, ContextDictionary, ContextRule, ContextMatch, AnalysisMapping, map_analysis, PronAligner, ForeignToKanaConverter, TenjiConverter, TenjiResult, EditSpan, kana_to_tenji, tenji_to_hiragana, to_ipa, download_training_kit, install_training_kit, ensure_training_kit, training_kit_supported, TrainingKitError, TrainingKitUnavailable, TrainingKitUnsupportedPlatform, TrainingKitIntegrityError]

## `pymecari.models`

::: pymecari.models

## `pymecari.errors`

::: pymecari.errors

## Correction review

::: pymecari.review
    options:
      members: [scan, review, review_file, build, apply, read_rows, decisions, correction, output]

## Training

::: pymecari.training
    options:
      members: [train, render_report, audit_examples, split_examples, compare_settings, validate_training_data, load_examples, find_near_duplicates, adoption_decision, TrainingExample, TrainingValidation, AdoptionDecision, NearDuplicate]

## Reading profiles

::: pymecari.profiles
    options:
      members: [profile, numeric_reading, inspect_rules, difference, merge, import_rules, usage]

## Local candidate history

::: pymecari.registry.ModelRegistry
    options:
      members: [list, register, history, activate, remove, analyzer]

## Dataset review

::: pymecari.review_index.ReviewIndex

## Arrow output

::: pymecari.arrow
