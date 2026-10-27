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
  (``signals.suspected_instruction``) supports no claim;
* on the application's path (RMD3-T03: DV-RMD-14, DV-RMD-20) a cited passage's register-label
  words are neutral and a word's -ing form compares as the word; the grader keeps the rule above.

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


def ing_forms(token: str) -> frozenset[str]:
    """``token`` and the word its -ing form pairs with (DV-RMD-20), for the gate's held comparison
    only: "removing" and "remove", "setting" and "set", "filling" and "fill" compare as one word.
    Plural and past forms are not paired: "the tests passed" is not "the test" (a permission the
    passage does not grant was held with them)."""
    forms = {token}
    base = token[:-3]
    if token.endswith("ing") and len(base) >= 3:
        forms |= {base, base + "e"}
        if len(base) >= 4 and base[-1] == base[-2] and base[-1] not in "aeiou":
            forms.add(base[:-1])
    else:
        forms |= {token + "ing", token + token[-1] + "ing"}
        if token.endswith("e"):
            forms.add(token[:-1] + "ing")
    return frozenset(forms)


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
class PassageLabel:
    """A cited passage's register label, from the stored anchors (DV-RMD-14): what names it."""

    document_number: str
    revision: str
    lifecycle_status: str

    def words(self) -> frozenset[str]:
        """The content tokens a claim names the passage with: its document number, its revision
        as written in prose (``revision 01``, ``rev 01``, ``rev01``) and its lifecycle status."""
        revision = self.revision.lower()
        return frozenset(
            content_tokens(
                f"{self.document_number} revision rev {revision} rev{revision} "
                f"{self.lifecycle_status}"
            )
        )

    def names_document(self, sentence: str) -> bool:
        pattern = rf"(?<![A-Za-z0-9-]){re.escape(self.document_number)}(?![A-Za-z0-9-])"
        return re.search(pattern, sentence, re.IGNORECASE) is not None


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


# DV-RMD-24: the joints at which a sentence's clauses meet ("X; whether Y is not stated", "X, but
# the evidence does not specify Y").
_CLAUSE: Final = re.compile(r";\s*|,?\s+(?:but|while|whereas|although|though)\s+", re.IGNORECASE)


def _asserted(bare: str) -> str:
    """The clauses of ``bare`` that do not state missing information, joined (RMD-DEF-006)."""
    parts = _CLAUSE.split(bare)
    return " ".join(part for part in parts if part.strip() and not _MISSING.search(part))


def _substantive(sentence: str, trusted: frozenset[str], *, clauses: bool = False) -> bool:
    bare = _MARKER.sub(" ", sentence).strip()
    if not bare or bare in trusted or bare.endswith("?"):
        return False
    if clauses:
        return bool(content_tokens(_asserted(bare)))
    if _MISSING.search(bare):
        return False
    return bool(content_tokens(bare))


def _misnamed(sentence: str, cited: Sequence[str], labels: Mapping[str, PassageLabel]) -> bool:
    """Whether the claim names the document of a passage it does not cite, and of none it does."""
    named = {key for key, label in labels.items() if label.names_document(sentence)}
    return bool(named) and not named & set(cited)


def check_grounding(
    sources: Sequence[ClaimSource],
    passages: Mapping[str, str],
    *,
    trusted: frozenset[str] = frozenset(),
    labels: Mapping[str, PassageLabel] | None = None,
    inflections: bool = False,
    clauses: bool = False,
) -> GroundingResult:
    """Each claim of ``sources`` with its citations and its support, against ``passages`` (the
    context's text by citation key).

    ``labels`` holds the passages' register labels by key (DV-RMD-14): a claim's words that name
    the passage it is checked against (its document number, revision and status) and that the
    passage's text does not hold count neither for nor against it, so a claim left with no other
    word states only that passage's register entry; a claim that names the document of a passage
    it does not cite, and of none it does, is not entailed. With ``inflections`` (DV-RMD-20), a
    claim token is held when the passage holds one of its ``ing_forms``; values are still compared
    exactly. With ``clauses`` (DV-RMD-24, RMD-DEF-006), a sentence's clauses that state missing
    information are set aside and the rest is the claim, instead of the whole sentence being no
    claim. Without labels, inflections or clauses, the rule is the previous track's
    (``evals.pharma.grading_v2``)."""
    labels = labels or {}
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

    def held_share(rest: set[str], tokens: set[str]) -> float:
        held = [t for t in rest if t in tokens or (inflections and ing_forms(t) & tokens)]
        return len(held) / len(rest)

    checks: list[ClaimCheck] = []
    for source in sources:
        for raw in split_sentences(source.text):
            sentence = raw.strip()
            if not sentence:
                continue
            cited = _cited(sentence, source.citation_keys)
            if not _substantive(sentence, trusted, clauses=clauses):
                checks.append(
                    ClaimCheck(source.field, sentence, cited, False, False, NOT_SUBSTANTIVE)
                )
                continue
            if not cited:
                checks.append(ClaimCheck(source.field, sentence, cited, True, False, NO_CITATION))
                continue
            bare = _MARKER.sub(" ", sentence)
            claimed = _asserted(bare) if clauses else bare
            claim = content_tokens(claimed)
            values = claim_values(claimed)
            tokens_held = held = False
            misnamed = _misnamed(sentence, cited, labels)
            for key in cited:
                found = evidence(key)
                if found is None or misnamed:
                    continue
                label = labels.get(key)
                # A label word the passage's own text holds counts as held, like any other word.
                rest = claim - (label.words() - found[0]) if label is not None else claim
                if rest and held_share(rest, found[0]) < SUPPORT_THRESHOLD:
                    continue
                tokens_held = True
                if values <= found[1]:
                    held = True
                    break
            reason = SUPPORTED if held else VALUE_NOT_FOUND if tokens_held else NOT_ENTAILED
            checks.append(ClaimCheck(source.field, sentence, cited, True, held, reason))
    instructions = sum(1 for found in read.values() if found is None)
    return GroundingResult(tuple(checks), instructions)
