"""PII scrubbing for data sent to an AI provider.

Removes a candidate's name (diacritic-insensitive), emails, phone numbers and links
from free text. Single name syllables are only removed when capitalized, because
Vietnamese name syllables are also common words ("văn bản", "an toàn").
"""

import re
import unicodedata

NAME_TOKEN = "[ứng viên]"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
_PHONE = re.compile(r"(?<!\w)\+?\d[\d\s.\-()]{6,}\d(?!\w)")


def _fold_char(char: str) -> str:
    if char in "đĐ":
        return "d"
    return unicodedata.normalize("NFD", char)[0].lower()


def _fold(text: str) -> str:
    """Lower-case, mark-free copy with exactly one character per input character."""
    return "".join(_fold_char(char) for char in text)


def _replace_spans(text: str, spans: list[tuple[int, int]], token: str) -> str:
    if not spans:
        return text
    merged: list[list[int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    parts, cursor = [], 0
    for start, end in merged:
        parts.append(text[cursor:start])
        parts.append(token)
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def _scrub_name(text: str, name: str) -> str:
    parts = [_fold(part) for part in name.split() if len(part) >= 2]
    if not parts:
        return text
    folded = _fold(text)
    spans = []
    # Họ tên đầy đủ và mọi chuỗi liền nhau từ hai phần tên trở lên, không phân biệt dấu.
    for size in range(len(parts), 1, -1):
        for start in range(len(parts) - size + 1):
            run = r"\s+".join(re.escape(part) for part in parts[start : start + size])
            spans += [m.span() for m in re.finditer(rf"(?<!\w){run}(?!\w)", folded)]
    # Tên gọi đứng riêng chỉ bị xoá khi viết hoa: âm tiết tên cũng là từ thường ("an toàn").
    given = parts[-1]
    for match in re.finditer(rf"(?<!\w){re.escape(given)}(?!\w)", folded):
        if text[match.start()].isupper():
            spans.append(match.span())
    return _replace_spans(text, spans, NAME_TOKEN)


def _scrub_phones(text: str) -> str:
    def replace(match: re.Match) -> str:
        digits = sum(char.isdigit() for char in match.group())
        return "[số điện thoại]" if 9 <= digits <= 15 else match.group()

    return _PHONE.sub(replace, text)


def scrub_pii(text: str, pii: list[str]) -> str:
    """Remove the candidate's name, emails, phone numbers and links from free text."""
    text = unicodedata.normalize("NFC", text)
    for value in pii:
        value = unicodedata.normalize("NFC", value or "").strip()
        if not value:
            continue
        if "@" in value or any(char.isdigit() for char in value):
            text = text.replace(value, "[liên hệ]")
        else:
            text = _scrub_name(text, value)
    text = _URL.sub("[liên kết]", text)
    text = _EMAIL.sub("[email]", text)
    return _scrub_phones(text)


def scrub_tree(value, pii: list[str]):
    if isinstance(value, str):
        return scrub_pii(value, pii)
    if isinstance(value, list):
        return [scrub_tree(item, pii) for item in value]
    if isinstance(value, dict):
        return {key: scrub_tree(item, pii) for key, item in value.items()}
    return value
