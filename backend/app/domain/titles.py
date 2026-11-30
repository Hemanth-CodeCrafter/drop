def task_code(prefix: str, sequence: int) -> str:
    return f"{prefix}-{sequence:02d}"


def display_title(title_body: str, prefix: str | None, sequence: int | None) -> str:
    """Unnumbered tasks show the body; permanent or explicitly provisional IDs may prefix it."""
    if (prefix is None) != (sequence is None):
        raise ValueError("prefix and sequence must both be set or both be null")
    return title_body if sequence is None else f"{task_code(prefix, sequence)} {title_body}"
