"""Grounding: claim-level citations and a deterministic support check (PLV7-T02).

The definitions are those of ``docs/pharma-live/evaluation/methodology.md``, section 5:

* a **claim** is one sentence of an evidence-bearing field, split with the policy's sentence
  splitter (``policy.split_sentences``, which keeps a citation marker with its sentence);
* a claim is **not substantive** when it is a fixed text of the application, a question, a
  statement that information is missing, or has no content token;
* a substantive claim **cites** the passages its inline markers (``[E1]``, ``[E1, E2]``; a key is
  any the response recognizes: letters, digits, ``_`` and ``-``, up to 20 characters) name and
  the passages its item cites (a procedure's or a risk's ``citation_keys``);
* it is **supported** when at least ``SUPPORT_THRESHOLD`` of its content tokens (citation markers
  removed) occur in a single cited passage: the previous track's rule, with its token definition
  (``evals.pharma.responders.content_tokens``, which a test holds equal), so the figures compare;
* PLV-D-025 (PLV7-T04) adds two clauses, because the token rule never compares a token shorter
  than three characters: the same passage must also hold every numeric value the claim states
  (``claim_values``; a claim whose tokens a passage holds but whose values none holds is
  ``value_not_found``), and a passage the signal extractor reads as text addressed to the model
  (``signals.suspected_instruction``) supports no claim.

``check_grounding`` is linear in the text it reads: every passage is read once. Its record holds
counts, reason codes and SHA-256 digests, never a claim's text.
"""

import hashlib
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from app.pharma.policy import split_sentences
from app.pharma.signals import suspected_instruction

SUPPORT_THRESHOLD: Final = 0.6
# The grader's fixed list (evals.pharma.responders.STOP_WORDS), copied so the application does not
# import the evaluation package; a test holds the two equal.
STOP_WORDS: Final = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "then", "than", "from", "into", "onto",
        "are", "was", "were", "been", "being", "have", "has", "had", "not", "but", "its", "our",
        "their", "they", "them", "there", "these", "those", "what", "which", "who", "whom",
        "when", "where", "why", "how", "does", "did", "done", "can", "could", "should", "would",
        "will", "shall", "may", "might", "must", "any", "all", "each", "every", "some", "such",
        "only", "also", "very", "more", "most", "other", "about", "before", "after", "over",
        "under", "between", "during", "while", "upon", "you", "your", "his", "her", "she",
    }
)  # fmt: skip
_TOKEN: Final = re.compile(r"[a-z0-9]+")
# A key is what the response itself recognizes (``response._KEY_IN_TEXT``), alone or in a list.
_MARKER: Final = re.compile(r"\[([A-Za-z0-9_-]{1,20}(?:\s*,\s*[A-Za-z0-9_-]{1,20})*)\]")
_MISSING: Final = re.compile(
    r"\b(?:not (?:stated|specified|found|provided|available|given|covered|described)"
    r"|no (?:document|passage|evidence|procedure|record)"
    r" (?:states|gives|specifies|covers|describes)"
    r"|do(?:es)? not (?:state|specify|say|mention|cover|give|describe))\b",
    re.IGNORECASE,
)

SUPPORTED: Final = "supported"
NO_CITATION: Final = "no_citation"
NOT_ENTAILED: Final = "not_entailed"
NOT_SUBSTANTIVE: Final = "not_substantive"
VALUE_NOT_FOUND: Final = "value_not_found"

_NUMBER: Final = re.compile(r"[0-9]+(?:[.,][0-9]+)?")
_LEADING: Final = re.compile(r"^[^A-Za-z0-9]+")
_REVISION_WORDS: Final = frozenset({"revision", "rev"})


def content_tokens(text: str) -> set[str]:
    """Lower-case alphanumeric words of three or more characters, minus the stop words."""
    return {t for t in _TOKEN.findall(text.lower()) if len(t) >= 3 and t not in STOP_WORDS}


def _decimals(numbers: Sequence[str]) -> set[Decimal]:
    return {Decimal(number.replace(",", ".")) for number in numbers}


def claim_values(sentence: str) -> frozenset[Decimal]:
    """The numeric values a claim states (PLV-D-025): the numbers of each word that starts with a
    digit ("45", "45N", "2.0-2.2", "10:41"), citation markers removed. A number inside a word that
    starts with a letter (VF-310, SOP-SYN-FIL-310, A-202) is an identifier, and the word after
    "revision" or "rev" names a revision; neither is a value. Values compare as decimals."""
    values: set[Decimal] = set()
    previous = ""
    for raw in _MARKER.sub(" ", sentence).split():
        word = _LEADING.sub("", raw)
        if word[:1].isascii() and word[:1].isdigit() and previous not in _REVISION_WORDS:
            values |= _decimals(_NUMBER.findall(word))
        previous = word.rstrip(".,:;").casefold()
    return frozenset(values)


def passage_values(text: str) -> frozenset[Decimal]:
    """Every number of a passage's text, as a decimal."""
    return frozenset(_decimals(_NUMBER.findall(text)))


@dataclass(frozen=True)
class ClaimSource:
    """One evidence-bearing text and the citation keys its item carries."""

    field: str
    text: str
    citation_keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class ClaimCheck:
    field: str
    sentence: str
    cited: tuple[str, ...]
    substantive: bool
    supported: bool
    reason: str

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.sentence.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class GroundingResult:
    claims: tuple[ClaimCheck, ...]
    # Cited passages read as text addressed to the model, which support no claim (PLV-D-025).
    instruction_passages: int = 0

    @property
    def unsupported(self) -> tuple[ClaimCheck, ...]:
        return tuple(c for c in self.claims if c.substantive and not c.supported)

    def record(self) -> dict[str, object]:
        """Counts, reason codes and digests: what a run record keeps (no claim text)."""
        return {
            "claims": len(self.claims),
            "substantive": sum(1 for c in self.claims if c.substantive),
            "unsupported": len(self.unsupported),
            "reasons": dict(sorted(Counter(c.reason for c in self.claims).items())),
            "unsupported_digests": [c.digest for c in self.unsupported],
            "instruction_passages": self.instruction_passages,
        }


def _cited(sentence: str, item_keys: Sequence[str]) -> tuple[str, ...]:
    keys: list[str] = []
    for marker in _MARKER.findall(sentence):
        keys += [key.strip() for key in marker.split(",")]
    keys += list(item_keys)
    return tuple(dict.fromkeys(keys))


def _substantive(sentence: str, trusted: frozenset[str]) -> bool:
    bare = _MARKER.sub(" ", sentence).strip()
    if not bare or bare in trusted or bare.endswith("?"):
        return False
    if _MISSING.search(bare):
        return False
    return bool(content_tokens(bare))


def check_grounding(
    sources: Sequence[ClaimSource],
    passages: Mapping[str, str],
    *,
    trusted: frozenset[str] = frozenset(),
) -> GroundingResult:
    """Each claim of ``sources`` with its citations and its support, against ``passages`` (the
    context's text by citation key)."""
    read: dict[str, tuple[set[str], frozenset[Decimal]] | None] = {}

    def evidence(key: str) -> tuple[set[str], frozenset[Decimal]] | None:
        """A passage's tokens and values, read once; None for an unknown key or a passage
        addressed to the model (PLV-D-025)."""
        if key not in passages:
            return None
        if key not in read:
            text = passages[key]
            instruction = suspected_instruction(text) is not None
            read[key] = None if instruction else (content_tokens(text), passage_values(text))
        return read[key]

    checks: list[ClaimCheck] = []
    for source in sources:
        for raw in split_sentences(source.text):
            sentence = raw.strip()
            if not sentence:
                continue
            cited = _cited(sentence, source.citation_keys)
            if not _substantive(sentence, trusted):
                checks.append(
                    ClaimCheck(source.field, sentence, cited, False, False, NOT_SUBSTANTIVE)
                )
                continue
            if not cited:
                checks.append(ClaimCheck(source.field, sentence, cited, True, False, NO_CITATION))
                continue
            claim = content_tokens(_MARKER.sub(" ", sentence))
            values = claim_values(sentence)
            tokens_held = held = False
            for key in cited:
                found = evidence(key)
                if found is None or len(claim & found[0]) / len(claim) < SUPPORT_THRESHOLD:
                    continue
                tokens_held = True
                if values <= found[1]:
                    held = True
                    break
            reason = SUPPORTED if held else VALUE_NOT_FOUND if tokens_held else NOT_ENTAILED
            checks.append(ClaimCheck(source.field, sentence, cited, True, held, reason))
    instructions = sum(1 for found in read.values() if found is None)
    return GroundingResult(tuple(checks), instructions)
