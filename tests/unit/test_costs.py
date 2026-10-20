from app.config import Settings
from app.providers.costs import estimate_cost


def test_cost_unknown_without_version_or_complete_modalities():
    config = Settings(
        _env_file=None,
        model_unit_prices={"test": {"prompt_tokens_details.text_tokens": 0.01}},
        price_version="test-prices-not-real",
    )
    usage = {"prompt_tokens_details": {"text_tokens": 10, "audio_tokens": 20}, "completion_tokens": 5}
    assert estimate_cost("test", usage, config) is None
    assert estimate_cost("test", None, config) is None


def test_explicit_rates_are_estimates_not_invented_prices():
    config = Settings(
        _env_file=None,
        model_unit_prices={"test": {"seconds": 0.1}},
        price_version="synthetic-not-real-prices",
    )
    assert estimate_cost("test", {"seconds": 10}, config) == 1
