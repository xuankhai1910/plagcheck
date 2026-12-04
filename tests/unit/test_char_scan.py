"""make char-scan (eval/char_scan.py): code points and counts, never text."""

from __future__ import annotations

from collections import Counter

from eval.char_scan import VIETNAMESE, count_chars, render


def test_vietnamese_letters_and_ascii_are_standard() -> None:
    assert len(VIETNAMESE) == 2 * (12 * 6 + 1)  # 12 vowels x 6 tones + đ, both cases
    words = ["Người", "dùng", "THỦY", "hoà", "“x”", "a-b", "x²", chr(0x01A3) + "c"]
    assert count_chars(words) == Counter({"²": 1, chr(0x01A3): 1})


def test_render_has_code_points_only() -> None:
    table = render({"S21": Counter({chr(0x01A3): 3}), "S05": Counter({chr(0x01A3): 1})})
    assert "| U+01A3 | LATIN SMALL LETTER OI | Ll | 4 | 2 | S21 (3), S05 (1) | có |" in table
