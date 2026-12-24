"""Fills the default columns with text patterns for English papers, without AI."""

from __future__ import annotations

import re
from collections.abc import Callable
from enum import StrEnum

from foundation.domain.quotes import Source, sentences

from .evidence import MAX_QUOTE, MAX_VALUE, CellStatus, Finding, assess


class Rule(StrEnum):
    METHOD = "method"
    SAMPLE = "sample"
    RESULT = "result"
    LIMITATION = "limitation"


DESIGN = re.compile(
    r"\b(?:(?:double-blind|single-blind|cluster|pilot|parallel-group),?\s+){0,4}"
    r"(?:randomi[sz]ed(?:\s+controlled)?\s+(?:crossover\s+)?trial|"
    r"cross-sectional\s+(?:survey|study)|(?:prospective|retrospective)\s+cohort(?:\s+study)?|cohort\s+study|"
    r"case-control\s+study|systematic\s+review|meta-analysis|interview\s+study|semi-structured\s+interviews|"
    r"focus\s+groups?|before-and-after\s+study|quasi-experiment(?:al\s+study)?|simulation\s+study|case\s+study)\b"
    r"|\b(?:we\s+)?(?:randomi[sz]ed|randomly\s+(?:assigned|allocated))\b",
    re.IGNORECASE,
)
PEOPLE = (
    "participants|adults|patients|students|children|adolescents|workers|respondents|people|women|men|employees|"
    "teachers|nurses|households|schools|volunteers|drivers|residents|interviews|records|images|samples"
)
SAMPLE = re.compile(
    rf"\b[Nn]\s*=\s*\d[\d,]{{0,14}}|(?<![\d,])\d[\d,]{{0,14}}\s+(?:[a-z-]{{1,30}}\s+){{0,3}}(?:{PEOPLE})\b"
    r"(?!\s+(?:reported|said|dropped|withdrew))"
)
RESULT_NUMBER = re.compile(
    r"\d\s*%|\bCI\b|\bp\s*[<=>]|\b(?:mean difference|odds ratio|hazard ratio|risk ratio)\b", re.IGNORECASE
)
RESULT_WORD = re.compile(
    r"\b(higher|lower|increased?|decreased?|reduc\w+|improv\w+|no (?:significant )?difference|associated|found|fell|"
    r"rose)\b", re.IGNORECASE,
)
LIMIT = re.compile(
    r"\b(limitations?|limited|could not|cannot|self-report\w*|single (?:site|centre|center|firm|school|city)|"
    r"not blinded|did not measure|may not generali[sz]e|small sample)\b", re.IGNORECASE,
)


OWN = re.compile(
    r"\b(?:we|our|(?:this|the present) (?:study|trial|survey|review|paper)|"
    r"(?:was|were) (?:enrolled|recruited|included|invited|allocated|randomi[sz]ed|randomly))\b", re.IGNORECASE,
)
EARLIER = re.compile(r"\b(?:et al|earlier|previous(?:ly)?|prior)\b", re.IGNORECASE)


def fill(rule: Rule, source: Source) -> Finding:
    """Text copied from the paper. For method and sample the first match in a sentence in which the authors speak
    of their own study, or else the first one. The best sentence for the others."""
    text = source.text
    if rule in (Rule.METHOD, Rule.SAMPLE):
        pattern = DESIGN if rule is Rule.METHOD else SAMPLE
        first: Finding | None = None
        for start, end in sentences(text):
            if match := pattern.search(text, start, end):
                own = OWN.search(text, start, end) and not EARLIER.search(text, start, end)
                if own or first is None:
                    quote = text[start:end] if end - start <= MAX_QUOTE else match[0]
                    first = assess(_one_line(match[0])[:MAX_VALUE], quote, source)
                if own:
                    break
        if first:
            return first
    elif sentence := _best_sentence(text, _result_score if rule is Rule.RESULT else _limit_score):
        return assess(_one_line(sentence), sentence, source)
    return Finding("", "", CellStatus.NOT_FOUND, "No text pattern matched. The paper may still report this.")


def _best_sentence(text: str, score: Callable[[str], int]) -> str | None:
    """The first of those with the highest score."""
    parts = [text[start:end] for start, end in sentences(text) if end - start <= MAX_VALUE]
    best = max(parts, key=score, default="")
    return best if score(best) > 0 else None


def _result_score(sentence: str) -> int:
    numbers = len(RESULT_NUMBER.findall(sentence))
    return 2 * numbers + len(RESULT_WORD.findall(sentence)) if numbers else 0


def _limit_score(sentence: str) -> int:
    return len(LIMIT.findall(sentence))


def _one_line(text: str) -> str:
    return " ".join(text.split())
