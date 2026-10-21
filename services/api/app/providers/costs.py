"""Versioned configured unit rates; absent billing data or missing modalities stays unknown."""

import math


def estimate_cost(model, usage, config):
    rates = config.model_unit_prices.get(model)
    if not usage or not rates or config.price_version == "unconfigured":
        return None
    details = usage.get("prompt_tokens_details") or {}
    required = [
        f"prompt_tokens_details.{k}"
        for k, v in details.items()
        if k in ("audio_tokens", "video_tokens", "text_tokens", "image_tokens") and v
    ]
    if not required and usage.get("prompt_tokens"):
        required = ["prompt_tokens"]
    if usage.get("completion_tokens"):
        required.append("completion_tokens")
    if "seconds" in usage:
        required.append("seconds")
    elif "duration" in usage:
        required.append("duration")
    if not required or not set(required) <= set(rates):
        return None
    cost = 0
    for path in required:
        value = usage
        for key in path.split("."):
            value = value.get(key) if isinstance(value, dict) else None
        if (
            not isinstance(value, (float, int))
            or isinstance(value, bool)
            or not math.isfinite(value)
            or value < 0
            or not math.isfinite(rates[path])
            or rates[path] < 0
        ):
            return None
        cost += value * rates[path]
    return cost if math.isfinite(cost) else None
