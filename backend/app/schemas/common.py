from decimal import Decimal

PG_INT32_MAX = 2_147_483_647
MAX_NUMERIC_12_2 = Decimal("9999999999.99")


def require_non_blank(value: str, *, min_length: int = 1, field_label: str = "value") -> str:
    """Strip surrounding whitespace and reject blank or under-length strings."""
    cleaned = value.strip()
    if len(cleaned) < min_length:
        if min_length <= 1:
            raise ValueError(f"{field_label} must not be blank")
        raise ValueError(f"{field_label} must contain at least {min_length} non-whitespace characters")
    return cleaned


def require_non_blank_optional(
    value: str | None,
    *,
    min_length: int = 1,
    field_label: str = "value",
) -> str | None:
    """Optional variant of require_non_blank that passes None through unchanged."""
    if value is None:
        return None
    return require_non_blank(value, min_length=min_length, field_label=field_label)


def escape_like_pattern(value: str) -> str:
    """Escape SQL LIKE/ILIKE wildcard characters (\\, %, _) for literal substring matching."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
