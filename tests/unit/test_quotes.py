import time

import pytest

from foundation.domain.quotes import Source, sentences

TEXT = "We allocated 84 office\nworkers to a “20–minute” nap.  It was eﬀective, not ineffective."


def test_quotes_are_found_whatever_their_spacing_and_punctuation_style() -> None:
    span = Source(TEXT).find('84 OFFICE workers to a "20-minute" nap')
    assert span is not None and TEXT[span[0] : span[1]] == "84 office\nworkers to a “20–minute” nap"


@pytest.mark.parametrize("quote", ["ffice workers to a", "84 office work", "a 30-minute nap", "nap", "", "  "])
def test_parts_of_words_other_words_and_short_quotes_are_not_found(quote: str) -> None:
    assert Source(TEXT).find(quote) is None


def test_positions_survive_letters_that_change_length() -> None:
    text = "İstanbul ﬁrst: the final answer"
    span = Source(text).find("the final answer")
    assert span is not None and text[span[0] : span[1]] == "the final answer"


def test_sentences_end_at_full_stops_and_blank_lines_but_not_at_abbreviations() -> None:
    text = "Smith et al. Found it (e.g. Here). Yes!\n\nA title\n\n It fell by 3.5%. so far"
    assert [text[a:b] for a, b in sentences(text)] == [
        "Smith et al. Found it (e.g. Here).", "Yes!", "A title", "It fell by 3.5%. so far"
    ]
    assert sentences(" \n ") == []


@pytest.mark.parametrize("piece", ["No. ", "a", "a ", ".'\") (", "\n", "\n \t", "e.g. ("])
def test_long_hostile_text_is_quick(piece: str) -> None:
    text = piece * (300_000 // len(piece))
    started = time.process_time()
    sentences(text)
    Source(text).find(piece * 500 + "b")
    assert time.process_time() - started < 3
