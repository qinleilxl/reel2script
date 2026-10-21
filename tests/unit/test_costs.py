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


def test_nonfinite_or_negative_prices_and_usage_are_unknown():
    for price, seconds in [
        (float("nan"), 1), (float("inf"), 1), (1, float("nan")), (1, -1), (1, True), (1e308, 1e308)
    ]:
        config = Settings(
            _env_file=None, model_unit_prices={"test": {"seconds": price}}, price_version="synthetic"
        )
        assert estimate_cost("test", {"seconds": seconds}, config) is None
