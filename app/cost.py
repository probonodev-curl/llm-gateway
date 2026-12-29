# Local inference costs nothing. This module reports the EQUIVALENT cost:
# what the same tokens would cost on a typical paid API.
# USD per 1 million tokens: (input_price, output_price).
# Copy real numbers from any provider's pricing page; these are placeholders.
REFERENCE_PRICE = (0.50, 1.50)


def calculate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    in_price, out_price = REFERENCE_PRICE
    return (input_tokens * in_price + output_tokens * out_price) / 1_000_000
