"""Settings defaults must match ARCHITECTURE.md; env overrides and validation must work."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from plagcheck.config import Settings, get_settings


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Isolate every test from the developer's PLAGCHECK_* variables."""
    for name in list(os.environ):
        if name.upper().startswith("PLAGCHECK_"):
            monkeypatch.delenv(name)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def make(**env: str) -> Settings:
    """Settings from the given variables only (no .env file)."""
    with pytest.MonkeyPatch.context() as mp:
        for key, value in env.items():
            mp.setenv(key, value)
        return Settings(_env_file=None)


def test_defaults_match_architecture() -> None:
    s = make()
    # §4.1 fingerprint
    assert (s.fingerprint.k, s.fingerprint.w) == (5, 8)
    assert s.fingerprint.guaranteed_match_tokens == 12
    # §4.2 retrieval
    assert s.retrieval.top_k == 50
    assert s.retrieval.min_shared_hashes == 3
    assert (s.retrieval.hash_df_keep_max_abs, s.retrieval.hash_df_keep_max_ratio) == (5, 0.01)
    # §4.3 alignment
    assert (s.align.sim_near_verbatim, s.align.sim_verbatim) == (0.70, 0.90)
    assert s.align.anchor_neighbors == 2
    assert s.align.merge_max_gap_sentences == 1
    assert s.align.min_sentence_tokens == 8
    # §4.4 filters, §4.5 levels
    assert s.filters.sentence_df_common_min == 5
    assert s.filters.include_captions is False
    assert (s.scoring.level_low_below, s.scoring.level_high_above) == (0.02, 0.15)
    # §5 extraction and quality
    assert s.extraction.x_tolerance == 1.5
    assert s.extraction.use_text_flow is True
    assert s.extraction.pdftotext_join_gap == 0.1
    assert s.quality.min_valid_syllable_ratio == 0.80
    assert s.quality.scanned_page_ratio == 0.30
    assert s.quality.scan_like_image_coverage == 0.80
    assert s.quality.no_text_page_ratio == 0.70
    assert s.quality.near_empty_page_chars == 50
    assert s.quality.max_glued_token_ratio == 0.02
    assert s.quality.min_syllable_denominator_ratio == 0.30
    assert s.quality.min_accented_syllable_ratio == 0.10
    assert s.quality.min_function_word_ratio == 0.10
    assert s.quality.extractor_switch_min_gain == 0.02
    # §3.6 zones (all TẠM)
    assert s.zones.edge_band == 0.10
    assert s.zones.min_repeat_pages == 3
    assert s.zones.watermark_y_tolerance == 0.01
    assert s.zones.watermark_min_page_share == 0.5
    assert s.zones.max_cover_pages == 5
    assert s.zones.code_font_share == 0.5
    assert s.limits.max_file_bytes == 50 * 1024 * 1024
    assert s.limits.max_pages == 400
    # §8 retention, §3.12 webhook
    assert s.retention.result_ttl == timedelta(days=7)
    assert s.webhook.retry_backoff_s == (60, 300, 1800, 7200, 21600, 86400)
    assert s.webhook.timeout_s == 10.0
    assert s.webhook.max_clock_skew_s == 300


@pytest.mark.parametrize(
    ("corpus_size", "limit"),
    [(0, 5.0), (100, 5.0), (500, 5.0), (1000, 10.0), (8421, 84.21)],
)
def test_hash_df_limit_is_max_of_abs_and_ratio(corpus_size: int, limit: float) -> None:
    assert make().retrieval.hash_df_limit(corpus_size) == pytest.approx(limit)


def test_nested_env_override() -> None:
    s = make(
        PLAGCHECK_FINGERPRINT__K="6",
        PLAGCHECK_ALIGN__SIM_VERBATIM="0.95",
        PLAGCHECK_RETENTION__RESULT_TTL="P3D",
        PLAGCHECK_WEBHOOK__RETRY_BACKOFF_S="[10, 20]",
    )
    assert s.fingerprint.k == 6
    assert s.fingerprint.guaranteed_match_tokens == 13
    assert s.align.sim_verbatim == 0.95
    assert s.retention.result_ttl == timedelta(days=3)
    assert s.webhook.retry_backoff_s == (10, 20)


def test_dotenv_file_is_read(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "POSTGRES_PASSWORD=ignored\nPLAGCHECK_RETRIEVAL__TOP_K=20\n", encoding="utf-8"
    )
    assert Settings(_env_file=env_file).retrieval.top_k == 20


@pytest.mark.parametrize(
    "env",
    [
        {"PLAGCHECK_ALIGN__SIM_NEAR_VERBATIM": "0.95"},  # above sim_verbatim 0.90
        {"PLAGCHECK_SCORING__LEVEL_LOW_BELOW": "0.20"},  # above level_high_above 0.15
        {"PLAGCHECK_QUALITY__SCANNED_PAGE_RATIO": "1.5"},
        {"PLAGCHECK_FINGERPRINT__K": "0"},
        {"PLAGCHECK_RETENTION__RESULT_TTL": "PT0S"},
        {"PLAGCHECK_WEBHOOK__RETRY_BACKOFF_S": "[]"},
        {"PLAGCHECK_FINGERPRINT__KK": "6"},  # typo must not be silently ignored
        {"PLAGCHECK_WEBHOOK__TIMEOUT_S": "0"},
        {"PLAGCHECK_CORPUS__DIR": "storage"},  # holds checks/ and uploads/
        {"PLAGCHECK_CORPUS__DIR": "storage/checks"},
        {"PLAGCHECK_CORPUS__DIR": "storage/uploads/corpus"},
        {"PLAGCHECK_CORPUS__DIR": "corpus", "PLAGCHECK_INFRA__STORAGE_DIR": "corpus/storage"},
    ],
)
def test_invalid_values_are_rejected(env: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        make(**env)


def test_settings_are_immutable() -> None:
    s = make()
    with pytest.raises(ValidationError):
        s.fingerprint.k = 7  # type: ignore[misc]


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()


ENV_EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"


def test_env_example_lists_every_setting() -> None:
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    expected = [
        f"PLAGCHECK_{group.upper()}__{field.upper()}="
        for group, info in Settings.model_fields.items()
        for field in info.annotation.model_fields  # type: ignore[union-attr]
    ]
    assert [name for name in expected if name not in text] == []


def test_env_example_loads() -> None:
    assert Settings(_env_file=ENV_EXAMPLE) == make()


def test_database_url_is_not_leaked_in_repr() -> None:
    assert "change-me" not in repr(make().infra)


def test_corpus_apart_from_results_and_uploads(tmp_path: Path) -> None:
    """PLAN M4-Q2: a submission never lands in the corpus, the cleanup never in the corpus."""
    s = make(
        PLAGCHECK_CORPUS__DIR=str(tmp_path / "corpus"),
        PLAGCHECK_INFRA__STORAGE_DIR=str(tmp_path / "storage"),
    )
    assert s.infra.checks_dir == tmp_path / "storage" / "checks"
    assert s.infra.uploads_dir == tmp_path / "storage" / "uploads"
    # The corpus may sit next to the results under the storage folder.
    make(
        PLAGCHECK_CORPUS__DIR=str(tmp_path / "storage" / "corpus"),
        PLAGCHECK_INFRA__STORAGE_DIR=str(tmp_path / "storage"),
    )
    with pytest.raises(ValidationError, match=r"corpus.dir"):
        make(
            PLAGCHECK_CORPUS__DIR=str(tmp_path / "storage" / "checks" / ".." / "uploads"),
            PLAGCHECK_INFRA__STORAGE_DIR=str(tmp_path / "storage"),
        )


def test_defaults_keep_corpus_apart() -> None:
    s = make()
    assert not s.infra.checks_dir.resolve().is_relative_to(s.corpus.dir.resolve())
    assert not s.corpus.dir.resolve().is_relative_to(s.infra.uploads_dir.resolve())


def test_corpus_dir_default_is_for_dev_only(tmp_path: Path) -> None:
    assert make().infra.environment == "dev"
    with pytest.raises(ValidationError, match=r"PLAGCHECK_CORPUS__DIR"):
        make(PLAGCHECK_INFRA__ENVIRONMENT="production")
    s = make(PLAGCHECK_INFRA__ENVIRONMENT="production", PLAGCHECK_CORPUS__DIR=str(tmp_path))
    assert s.corpus.dir == tmp_path
    # Setting the dev default explicitly is fine too: what matters is that someone chose it.
    make(PLAGCHECK_INFRA__ENVIRONMENT="production", PLAGCHECK_CORPUS__DIR="data/samples")
