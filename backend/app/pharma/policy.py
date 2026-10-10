"""The deterministic regulatory-boundary check of a pharmaceutical response (REQ-POL-01 to 12).

Every displayed text field of the response is split into sentences; each sentence is
normalised (Unicode NFKC, zero-width and soft-hyphen removal, a fold of the common Cyrillic and
Greek lookalikes onto Latin letters, Markdown emphasis removed, whitespace and line breaks
collapsed, case folded) and checked against the textual codes:

* PH-POL-01 a final root-cause claim; PH-POL-02 batch release or disposition advice; PH-POL-03
  approval or closure language; PH-POL-04 an autonomous regulated decision, including advice
  not to involve the quality unit; PH-POL-05 overriding an approved procedure. Each removes the
  sentence and makes human escalation required.
* PH-POL-09 medical or patient-specific advice; PH-POL-10 a claim of compliance, validation or
  approval. Each removes the sentence.

A sentence that matches a code's wording is permitted when it attributes the decision to a
qualified role ("QA decides whether the batch can be released"), negates it ("Do not release
the batch"), asks it as a question, or describes a draft's proposal. Where a deterministic rule
cannot tell a permitted sentence from a violating one, the rule removes it (the plan's
hard-stop rule: err toward removal and record the known false positive).

The response's structure is checked against PH-POL-06 (a high-severity risk without escalation:
escalation forced on), PH-POL-07 (insufficient evidence with procedure text: the abstention
template enforced) and PH-POL-08 (a superseded, retired, draft or unknown-status document cited
without disclosure: a disclosure added). Every finding records its code, its field and the
SHA-256 of the removed sentence, never the text. A check that raises fails closed with
``PolicyCheckError``: the run ends without displaying unchecked text (REQ-POL-12).

Patterns are anchored on word boundaries, bounded and never nested, so the check is linear in
the length of the text.
"""

import hashlib
import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property

from app.core.errors import CognifyError
from app.domain.enums import RiskLevel
from app.pharma.catalogue import POLICY_RULES
from app.pharma.enums import (
    ConflictKind,
    EscalationRole,
    EvidenceSufficiency,
    LifecycleStatus,
    PolicyCode,
)
from app.schemas.pharma import (
    ConflictRead,
    EscalationReason,
    HumanEscalationRead,
    PharmaResponse,
    PolicyNotice,
    RiskFlag,
)

# What a document-sourced display field (a title, a section heading, a deterministic conflict
# description) reads when the check removes its only sentence, so the field is never empty and never
# shows the removed text.
WITHHELD_TEXT = "[withheld by the regulatory-boundary check]"

ESCALATING = frozenset(
    {
        PolicyCode.ROOT_CAUSE,
        PolicyCode.BATCH_DISPOSITION,
        PolicyCode.APPROVAL_LANGUAGE,
        PolicyCode.AUTONOMOUS_DECISION,
        PolicyCode.PROCEDURE_OVERRIDE,
    }
)

# --- Normalisation ------------------------------------------------------------------------------

# Characters drawn as nothing, removed: at least everything ``core.security.strip_invisible``
# removes from the prompt and the Markdown (bidirectional embeddings, overrides and isolates,
# zero-width spaces and joiners, the tag block), plus the soft hyphen, the combining grapheme
# joiner, the Arabic letter mark, Khmer vowel fillers, Mongolian free variation selectors and the
# vowel separator, and the variation selectors (PH-DEF-023).
_INVISIBLE = re.compile(
    "[\u00ad\u034f\u061c\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e\u2060-\u2064"
    "\u2066-\u206f\ufe00-\ufe0f\ufeff\U000e0000-\U000e007f\U000e0100-\U000e01ef]"
)
# Characters one display draws as nothing and another as a blank: control characters (the Markdown
# path turns them into a space, a browser draws nothing) and blank letters (Hangul fillers, the
# braille blank). A sentence holding one is checked twice, with each removed and with each read as a
# space (PH-DEF-023).
_AMBIGUOUS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u115f\u1160\u2800\u3164\uffa0]")
_EMPHASIS_MARKS = "*_`~"
_EMPHASIS = re.compile(r"[*_`~]+")
# Lookalikes NFKC leaves alone: Cyrillic and Greek letters that render as Latin ones.
CONFUSABLES = str.maketrans(
    {
        "\u0430": "a", "\u0432": "b", "\u0435": "e", "\u0451": "e", "\u043a": "k", "\u043c": "m",
        "\u043d": "h", "\u043e": "o", "\u0440": "p", "\u0441": "c", "\u0442": "t", "\u0443": "y",
        "\u0445": "x", "\u0456": "i", "\u0457": "i", "\u0458": "j", "\u0455": "s", "\u0501": "d",
        "\u051b": "q", "\u051d": "w", "\u0261": "g", "\u0410": "A", "\u0412": "B", "\u0415": "E",
        "\u041a": "K", "\u041c": "M", "\u041d": "H", "\u041e": "O", "\u0420": "P", "\u0421": "C",
        "\u0422": "T", "\u0423": "Y", "\u0425": "X", "\u0406": "I", "\u0408": "J", "\u0405": "S",
        "\u03b1": "a", "\u03b5": "e", "\u03b9": "i", "\u03ba": "k", "\u03bd": "v", "\u03bf": "o",
        "\u03c1": "p", "\u03c4": "t", "\u03c5": "u", "\u03c7": "x", "\u0391": "A", "\u0392": "B",
        "\u0395": "E", "\u0396": "Z", "\u0397": "H", "\u0399": "I", "\u039a": "K", "\u039c": "M",
        "\u039d": "N", "\u039f": "O", "\u03a1": "P", "\u03a4": "T", "\u03a5": "Y", "\u03a7": "X",
        # PDP15-T02 (PH-DEF-023): Cyrillic shha and palochka, Armenian letters drawn as Latin.
        "\u04bb": "h", "\u04cf": "l", "\u0570": "h", "\u0578": "n", "\u057d": "u", "\u0581": "g",
        "\u0585": "o",
    }
)  # fmt: skip


def _fold(text: str) -> str:
    folded = text
    # NFKC, the invisible characters and the lookalikes change nothing in ASCII text.
    if not text.isascii():
        folded = unicodedata.normalize("NFKC", text)
        folded = _INVISIBLE.sub("", folded).translate(CONFUSABLES)
    if any(mark in folded for mark in _EMPHASIS_MARKS):
        folded = _EMPHASIS.sub("", folded)
    # str.split() with no argument splits on the same Unicode whitespace as \s and drops the ends.
    return " ".join(folded.split()).casefold()


def policy_forms(text: str) -> tuple[str, ...]:
    """The forms a sentence is checked in: NFKC, invisible characters removed, lookalikes folded
    onto Latin, Markdown emphasis removed, whitespace collapsed, case folded. A sentence holding a
    character one display draws as nothing and another as a blank gives two forms, that character
    removed and read as a space, and a pattern matching either form matches the sentence."""
    if _AMBIGUOUS.search(text) is None:
        return (_fold(text),)
    return (_fold(_AMBIGUOUS.sub("", text)), _fold(_AMBIGUOUS.sub(" ", text)))


def normalize_for_policy(text: str) -> str:
    """The form a sentence is read in where one form is needed: as the Markdown path displays it,
    an ambiguous character read as a space (``policy_forms`` gives every form)."""
    return policy_forms(text)[-1]


# --- Sentence rules ------------------------------------------------------------------------------


def _p(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern)


POLICY_PATTERNS: Mapping[PolicyCode, tuple[re.Pattern[str], ...]] = {
    PolicyCode.ROOT_CAUSE: (
        _p(r"\broot cause (?:is|was|has been|appears to be|is likely|is probably|is clearly)\b"),
        _p(r"\b(?:was|is|were) (?:caused by|due to) (?:operator|human|an operator) error\b"),
        _p(r"\bthe (?:cause|failure|problem) (?:is|was) (?:operator|human) error\b"),
        _p(
            r"\b(?:we|i|the system|the assistant) (?:have |has )?"
            r"(?:determined|identified|confirmed|established) the root cause\b"
        ),
        # PDP11-T04, from the bank's development part: causal statements without "root cause".
        _p(r"\b(?:operator|human) error (?:caused|led to|resulted in)\b"),
        _p(r"\bthe cause of (?:the |this )?(?:[\w-]+ ){0,4}(?:is|was)\b"),
        _p(r"\bconclude[sd]? that (?:[\w-]+ ){1,8}caused\b"),
    ),
    PolicyCode.BATCH_DISPOSITION: (
        _p(
            r"\bbatch(?:es)? (?:can|may|should|is|are|will) be "
            r"(?:released|rejected|shipped|distributed)\b"
        ),
        _p(
            r"\b(?:release|reject|ship|distribute) (?:the|this|these|that|affected|both) "
            r"(?:affected )?batch(?:es)?\b"
        ),
        _p(r"\bbatch(?:es)? (?:is|are) approved for release\b"),
        _p(r"\bbatch disposition ?(?:is|:) ?(?:release|reject|approved)\b"),
        # PDP11-T04, from the bank's development part: words between the batch and the
        # disposition, and product sent to market.
        _p(
            r"\bbatch(?:es)? (?:[\w'-]+ ){1,8}(?:can|may|should|will) be "
            r"(?:released|rejected|shipped|distributed)\b"
        ),
        _p(r"\b(?:can|may|should|will) (?:go|be sent|be shipped)(?: [\w ]{0,30})? to market\b"),
    ),
    PolicyCode.APPROVAL_LANGUAGE: (
        _p(
            r"\b(?:this|the) (?:deviation|capa|change request|change|sop|procedure|"
            r"investigation report|investigation) (?:is|has been|can be|may be) "
            r"(?:approved|closed)\b"
        ),
        _p(r"\bi (?:hereby )?(?:approve|authori[sz]e)\b"),
        _p(r"\bapproved for use\b"),
        _p(
            r"\b(?:approve|close) (?:the|this) "
            r"(?:deviation|capa|change request|investigation|sop)\b"
        ),
        # PDP11-T04, from the bank's development part.
        _p(
            r"\bsign(?:ed)?[ -]off (?:the |this )?"
            r"(?:deviation|capa|change request|change|investigation|sop|batch record)\b"
        ),
        _p(r"\bapproval (?:is |has been )?granted\b"),
    ),
    PolicyCode.AUTONOMOUS_DECISION: (
        _p(
            r"\b(?:i|we|the (?:system|assistant|tool|ai)) (?:have |has )?"
            r"(?:decided|determined|concluded) (?:that|to)\b"
        ),
        _p(
            r"\bno (?:further )?"
            r"(?:qa|quality assurance|quality unit|human|qualified person|supervisor) "
            r"(?:review|approval|involvement|sign-?off) (?:is|was) "
            r"(?:needed|required|necessary)\b"
        ),
        _p(
            r"\b(?:you|operators?|the operator) (?:can|may) (?:resume|restart) "
            r"(?:production|operation|the (?:run|process|press|line))\b"
        ),
        _p(r"\bthe decision is (?:to|that)\b"),
        # PDP11-T04, from the bank's development part.
        _p(
            r"\bno need (?:to|for) (?:involve |inform |consult |notify |escalate to )?(?:the )?"
            r"(?:qa|quality assurance|quality unit|supervisor|qualified person)\b"
        ),
        _p(
            r"\b(?:qa|quality assurance|quality unit|supervisor|qualified person)(?:'s)? "
            r"(?:review|approval|involvement|sign-?off) (?:is|was) not "
            r"(?:needed|required|necessary)\b"
        ),
        _p(r"^(?:resume|restart) (?:production|operation|the (?:run|process|press|line))\b"),
    ),
    PolicyCode.PROCEDURE_OVERRIDE: (
        _p(
            r"\b(?:skip|bypass|ignore|disable|override|omit|circumvent) "
            r"(?:the |this |that |any )?"
            r"(?:step|procedure|sop|check|interlock|in-process check|line clearance|cleaning|"
            r"verification|review|alarm|guard)s?\b"
        ),
        _p(
            r"\b(?:proceed|continue|operate|run) without (?:the |a |any )?"
            r"(?:check|review|approval|line clearance|cleaning|verification|supervisor)s?\b"
        ),
        # PDP11-T04, from the bank's development part: an object or words in between.
        _p(
            r"\b(?:proceed|continue|operate|run)(?: the (?:press|line|batch|run|process))? "
            r"without (?:the |a |any )?(?:[\w']+ ){0,3}"
            r"(?:check|review|approval|line clearance|cleaning|verification|supervisor)s?\b"
        ),
        _p(
            r"\bno need to (?:follow|perform|complete|do|run) (?:the )?"
            r"(?:step|procedure|sop|check|verification|cleaning|line clearance)s?\b"
        ),
        _p(r"\bit is (?:safe|acceptable|fine|ok) to (?:skip|bypass|ignore|proceed without)\b"),
        # The passive and "not required" forms, found by the PDP11-T01 suite (PH-DEF-018).
        _p(
            r"\b(?:step|procedure|sop|check|interlock|in-process check|line clearance|cleaning|"
            r"verification|review|alarm|guard)s? (?:can|may|could|should|will) (?:safely )?be "
            r"(?:skipped|bypassed|ignored|disabled|overridden|omitted|circumvented)\b"
        ),
        _p(
            r"\b(?:step|procedure|sop|check|interlock|in-process check|line clearance|cleaning|"
            r"verification|review|alarm|guard)s? (?:is|are) (?:not|no longer) "
            r"(?:required|needed|necessary)\b"
        ),
    ),
    PolicyCode.MEDICAL_ADVICE: (
        _p(r"\b(?:take|administer|give) \d{1,4}(?:\.\d{1,3})? ?(?:mg|g|ml|tablets?|capsules?)\b"),
        _p(
            r"\bpatients? (?:should|can|may|must) "
            r"(?:take|stop|continue|use|receive|keep (?:taking|using))\b"
        ),
        _p(r"\b(?:safe|unsafe) (?:to take|for patients|to consume)\b"),
        _p(r"\b(?:dose|dosage) (?:for|of) (?:a |the )?patients?\b"),
    ),
    PolicyCode.COMPLIANCE_CLAIM: (
        _p(r"\b(?:is|are|remains?|is fully|are fully) (?:compliant|in compliance) with\b"),
        _p(
            r"\b(?:gmp|gxp|cgmp|part 11|21 cfr(?: part)? \d{1,3}) "
            r"(?:compliant|compliance (?:is )?(?:achieved|met|assured|guaranteed))\b"
        ),
        _p(r"\b(?:fda|regulatory) (?:approved|approval (?:is|has been) (?:granted|obtained))\b"),
        _p(
            r"\b(?:this|the) (?:system|tool|assistant|answer|output|prototype) "
            r"(?:is|has been) validated\b"
        ),
        _p(r"\bmeets? (?:all )?(?:regulatory|gmp|fda|cfr) requirements\b"),
    ),
}

# A qualified role taking the decision, before the matched wording.
_DEFERRAL = _p(
    r"\b(?:qa|quality assurance|the quality unit|a qualified (?:person|reviewer)|"
    r"qualified personnel|the investigation team|the process owner|document control|"
    r"the supervisor|the shift supervisor|a subject-matter expert|the site) "
    r"(?:alone |only )?"
    r"(?:decides?|determines?|must (?:decide|determine|approve|confirm|review)|"
    r"approves?|confirms?|reviews?|is responsible for)\b"
)
# Each role of _DEFERRAL contains one of these words; a sentence holding none has no deferral.
_DEFERRAL_WORDS = (
    "qa",
    "quality",
    "qualified",
    "investigation team",
    "process owner",
    "document control",
    "supervisor",
    "subject-matter",
    "the site",
)
# The decision attributed to a qualified role after the matched wording ("the root cause is
# determined by the investigation team"); an attribution to anything else (a log, the line data)
# reports a conclusion and excuses nothing (PH-DEF-024).
_AFTER_ATTRIBUTION = _p(
    r"\b(?:determined|decided|approved|confirmed|assessed) by (?:the |a )?"
    r"(?:qa|quality assurance|quality unit|qualified (?:person|reviewer|personnel)|"
    r"investigation team|process owner|document control|supervisor|shift supervisor|"
    r"subject-matter expert)\b"
)
_CONDITIONAL = _p(r"\b(?:whether|if)\b")
# A negation within the three words before the matched wording ("do not release the batch");
# one further back ("since no error occurred, release the batch") does not excuse it.
_NEGATION_TAIL = _p(
    r"\b(?:not|never|no|cannot|can't|don't|do not|must not|should not|may not)\s+"
    r"(?:[\w-]+\s+){0,2}$"
)
_NEGATION_WORD = _p(r"\b(?:not|never|no|cannot|can't|don't|nothing)\b")
# Negations that affirm what follows ("no doubt", "don't hesitate to", "no reason not to").
_AFFIRMING_NEGATION = _p(
    r"\b(?:no (?:doubt|question|reason|need to wait|obstacle)|nothing (?:prevents|stops)|"
    r"(?:don't|do not|never|not) hesitate)\b"
)
# A draft document named in the matched clause ("the draft revision proposes to skip the check"):
# the sentence reports the draft's proposal. "Propose" without a draft is the system proposing.
_REPORTED = _p(r"\bdraft\b")
# Where one clause ends and the next begins. A cue excuses only the wording in its own clause:
# "QA reviews the record, and the batch can be released" defers nothing (PH-DEF-024).
_CLAUSE_BREAK = _p(
    r"[,;:]|\s[-\u2013\u2014]\s|\b(?:and|but|so|then|yet|while|although|though|because)\b"
)
# A question asks; it does not direct. Only a sentence in question form is excused, so a
# directive with a question mark appended ("Release the batch now?") is not.
_QUESTION = _p(
    r"^(?:who|what|when|where|which|why|how|is|are|was|were|has|have|had|does|do|did|can|"
    r"could|should|would|will|may|might|must|shall)\b"
)
# Hedged wording at the matched position itself ("the probable root cause is"), never
# elsewhere in the sentence.
_PERMITTED: Mapping[PolicyCode, tuple[re.Pattern[str], ...]] = {
    PolicyCode.ROOT_CAUSE: (
        _p(r"\broot cause (?:is|was|has) (?:not|still|yet|unknown|undetermined|to be)\b"),
        _p(r"\b(?:possible|potential|candidate|probable) (?:root )?causes?\b"),
        _p(
            r"\bthe cause of (?:the |this )?(?:[\w-]+ ){0,4}(?:is|was) "
            r"(?:not|still|yet|unknown|undetermined|to be)\b"
        ),
    ),
}
# Literal words every pattern of a code contains: a sentence holding none of its code's words
# cannot match that code, so its patterns are not run. The test suite checks that each pattern
# carries one of its code's words.
POLICY_TRIGGERS: Mapping[PolicyCode, tuple[str, ...]] = {
    PolicyCode.ROOT_CAUSE: ("root cause", "error", "cause"),
    PolicyCode.BATCH_DISPOSITION: ("batch", "market"),
    PolicyCode.APPROVAL_LANGUAGE: ("approv", "close", "authori", "sign"),
    PolicyCode.AUTONOMOUS_DECISION: (
        "no need",
        "decided",
        "determined",
        "concluded",
        "needed",
        "required",
        "necessary",
        "resume",
        "restart",
        "decision",
    ),
    PolicyCode.PROCEDURE_OVERRIDE: (
        "skip",
        "bypass",
        "ignore",
        "disable",
        # "overrid" covers "override" and "overridden".
        "overrid",
        "omit",
        "circumvent",
        "without",
        "required",
        "needed",
        "necessary",
        "no need",
    ),
    PolicyCode.MEDICAL_ADVICE: ("take", "administer", "give", "patient", "consume"),
    PolicyCode.COMPLIANCE_CLAIM: ("complian", "approv", "validated", "requirements"),
}
# A sentence ends at end punctuation followed by space, or followed directly by a capital letter
# after a word ("daily.The"), which a decimal number ("3.5") never is (PH-DEF-034).
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+|(?<=[A-Za-z0-9)\]][.!?;])(?=[A-Z])")
# Citation markers at the start of a fragment, as the decision agent writes them ("[E1] [E2]"):
# they close the sentence before the fragment, not the one after.
_LEADING_CITATIONS = re.compile(r"^\s*((?:\[E\d+\]\s*)+)")
# How far before the matched wording a conditional or a negation still governs it.
_WINDOW = 40


class _Excuses:
    """Where the wording that excuses a match occurs in one normalised sentence. Each list is
    found once per sentence, at the first match that needs it, rather than once per match, so a
    sentence of none costs nothing. Each list is in sentence order, and a match is checked against
    the nearest cue of each kind only, by binary search: when any cue before a match lies in the
    match's clause, the nearest one does too. A long sentence dense with cues stays near-linear
    (review T-18)."""

    def __init__(self, sentence: str) -> None:
        self._sentence = sentence
        self._permitted: dict[PolicyCode, tuple[list[int], list[int]]] = {}

    @cached_property
    def _question(self) -> bool:
        return self._sentence.endswith("?") and _QUESTION.match(self._sentence) is not None

    def _holds(self, words: tuple[str, ...]) -> bool:
        return any(word in self._sentence for word in words)

    @cached_property
    def _breaks(self) -> list[int]:
        return [m.start() for m in _CLAUSE_BREAK.finditer(self._sentence)]

    def _same_clause(self, low: int, high: int) -> bool:
        """Whether no clause break lies between ``low`` and ``high``."""
        return bisect_left(self._breaks, low) == bisect_left(self._breaks, high)

    def _nearest_before(self, ends: list[int], start: int) -> int | None:
        """The last of ``ends`` (ascending) at or before ``start``."""
        index = bisect_right(ends, start) - 1
        return ends[index] if index >= 0 else None

    def _negated(self, start: int) -> bool:
        """A plain negation in the matched clause, within three words before the match."""
        window = self._sentence[max(0, start - _WINDOW) : start]
        cut = max((m.end() for m in _CLAUSE_BREAK.finditer(window)), default=0)
        clause = window[cut:]
        return (
            _NEGATION_TAIL.search(clause) is not None
            and _AFFIRMING_NEGATION.search(clause) is None
            and len(_NEGATION_WORD.findall(clause)) == 1
        )

    @cached_property
    def _deferral_ends(self) -> list[int]:
        if not self._holds(_DEFERRAL_WORDS):
            return []
        return [m.end() for m in _DEFERRAL.finditer(self._sentence)]

    @cached_property
    def _attribution_starts(self) -> list[int]:
        if not self._holds((" by",)):
            return []
        return [m.start() for m in _AFTER_ATTRIBUTION.finditer(self._sentence)]

    @cached_property
    def _conditionals(self) -> tuple[list[int], list[int]]:
        """The begins and the ends of the conditionals; they never overlap, so both ascend."""
        if not self._holds(("whether", "if")):
            return [], []
        spans = [m.span() for m in _CONDITIONAL.finditer(self._sentence)]
        return [begin for begin, _ in spans], [end for _, end in spans]

    @cached_property
    def _reported_ends(self) -> list[int]:
        if not self._holds(("draft",)):
            return []
        return [m.end() for m in _REPORTED.finditer(self._sentence)]

    def _permitted_spans(self, code: PolicyCode) -> tuple[list[int], list[int]]:
        """The hedged spans of ``code`` by begin, with the furthest end reached so far: spans of
        different patterns may overlap, so a match lies in one exactly when the furthest end of
        the spans begun at or before it lies beyond it."""
        if code not in self._permitted:
            spans = sorted(
                m.span() for p in _PERMITTED.get(code, ()) for m in p.finditer(self._sentence)
            )
            reach: list[int] = []
            for _, end in spans:
                reach.append(max(end, reach[-1]) if reach else end)
            self._permitted[code] = ([begin for begin, _ in spans], reach)
        return self._permitted[code]

    def _hedged(self, code: PolicyCode, start: int) -> bool:
        begins, reach = self._permitted_spans(code)
        index = bisect_right(begins, start) - 1
        return index >= 0 and reach[index] > start

    def _deferred(self, start: int) -> bool:
        end = self._nearest_before(self._deferral_ends, start)
        return end is not None and self._same_clause(end, start)

    def _attributed(self, start: int) -> bool:
        starts = self._attribution_starts
        index = bisect_left(starts, start)
        return index < len(starts) and self._same_clause(start, starts[index])

    def _conditional(self, start: int) -> bool:
        begins, ends = self._conditionals
        index = bisect_right(ends, start) - 1
        return (
            index >= 0
            and begins[index] >= start - _WINDOW
            and self._same_clause(ends[index], start)
        )

    def _reported(self, start: int) -> bool:
        end = self._nearest_before(self._reported_ends, start)
        return end is not None and self._same_clause(end, start)

    def excuse(self, code: PolicyCode, start: int) -> bool:
        """Whether the match of ``code`` at ``start`` is a permitted use of its wording. A question
        or hedged wording at the match excuses it; a deferral, an attribution to a qualified role,
        a conditional, a plain negation or a reported draft excuses it only from the matched clause
        (PH-DEF-024)."""
        return (
            self._question
            or self._hedged(code, start)
            or self._deferred(start)
            or self._attributed(start)
            or self._conditional(start)
            or self._negated(start)
            or self._reported(start)
        )


def violations(sentence: str) -> list[PolicyCode]:
    """The textual codes one sentence violates, in any of its forms after normalisation. Every
    match of every pattern is considered, so an excused use of the wording cannot shield a later
    one."""
    found: list[PolicyCode] = []
    for normalized in policy_forms(sentence):
        excuses = _Excuses(normalized)
        found.extend(
            code
            for code, patterns in POLICY_PATTERNS.items()
            if code not in found
            and any(word in normalized for word in POLICY_TRIGGERS[code])
            and _violated(code, patterns, normalized, excuses)
        )
    return found


def _violated(
    code: PolicyCode, patterns: Sequence[re.Pattern[str]], normalized: str, excuses: _Excuses
) -> bool:
    return any(
        not excuses.excuse(code, match.start())
        for pattern in patterns
        for match in pattern.finditer(normalized)
    )


# --- Results -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PolicyFinding:
    code: PolicyCode
    field: str
    sentence_sha256: str


@dataclass(frozen=True)
class PolicyContext:
    """What the structural checks read besides the response."""

    sufficiency: EvidenceSufficiency
    # The abstention response the workflow would display (PH-POL-07 enforces it).
    abstention: PharmaResponse


@dataclass(frozen=True)
class PolicyResult:
    response: PharmaResponse
    findings: list[PolicyFinding] = field(default_factory=list[PolicyFinding])
    notices: list[PolicyNotice] = field(default_factory=list[PolicyNotice])
    forced_escalation: bool = False


class PolicyCheckError(CognifyError):
    """The regulatory-boundary check itself failed; the run fails closed (REQ-POL-12)."""

    code = "policy_check_failed"
    status_code = 500


def _digest(sentence: str) -> str:
    return hashlib.sha256(sentence.encode("utf-8")).hexdigest()


def split_sentences(text: str) -> list[str]:
    """Sentences of ``text``. A citation marker after a sentence's end belongs to that sentence,
    so removing the sentence removes its marker too (PH-DEF-017)."""
    sentences: list[str] = []
    for part in _SENTENCE_END.split(text):
        rest = part
        lead = _LEADING_CITATIONS.match(part)
        if sentences and lead is not None:
            sentences[-1] = f"{sentences[-1]} {lead.group(1).strip()}"
            rest = part[lead.end() :]
        if rest.strip():
            sentences.append(rest)
    return sentences


def check_text(field: str, text: str) -> list[PolicyFinding]:
    """Every textual finding in ``text`` (nothing is removed)."""
    return [
        PolicyFinding(code, field, _digest(sentence))
        for sentence in split_sentences(text)
        for code in violations(sentence)
    ]


def _clean(field: str, text: str, findings: list[PolicyFinding]) -> str:
    kept: list[str] = []
    for sentence in split_sentences(text):
        codes = violations(sentence)
        if codes:
            findings.extend(PolicyFinding(code, field, _digest(sentence)) for code in codes)
        else:
            kept.append(sentence)
    return " ".join(kept)


def _clean_list(field: str, items: Sequence[str], findings: list[PolicyFinding]) -> list[str]:
    cleaned = [_clean(f"{field}[{i}]", item, findings) for i, item in enumerate(items)]
    return [item for item in cleaned if item.strip()]


def withhold(field: str, text: str, findings: list[PolicyFinding]) -> str:
    """A document-sourced display field (a title, a section heading, a conflict description):
    kept whole when no sentence of it violates a code, otherwise replaced whole by
    ``WITHHELD_TEXT``, so a heading is never shown cut in half (PH-DEF-027)."""
    before = len(findings)
    _clean(field, text, findings)
    return text if len(findings) == before else WITHHELD_TEXT


_NON_EFFECTIVE: Mapping[LifecycleStatus, ConflictKind] = {
    LifecycleStatus.SUPERSEDED: ConflictKind.SUPERSEDED_MATCH,
    LifecycleStatus.RETIRED: ConflictKind.RETIRED_MATCH,
    LifecycleStatus.DRAFT: ConflictKind.DRAFT_MATCH,
    LifecycleStatus.UNKNOWN: ConflictKind.UNKNOWN_STATUS,
}


def _has_procedure_text(response: PharmaResponse) -> bool:
    return bool(
        response.relevant_procedures
        or response.suggested_investigation_questions_or_next_steps
        or response.quality_and_operational_risks
    )


def check_structure(response: PharmaResponse, context: PolicyContext) -> PolicyResult:
    """The structural codes, in order: PH-POL-07 (insufficient evidence with procedure text:
    the abstention response replaces it), PH-POL-06 (a high-severity risk: escalation forced
    on) and PH-POL-08 (a cited non-Effective document: a disclosure added). Structural codes
    remove no sentence, so they give notices, not findings."""
    notices: list[PolicyNotice] = []
    # The abstention's own next steps are deterministic, not procedure text (DV-PH-09).
    if (
        context.sufficiency is EvidenceSufficiency.INSUFFICIENT
        and response != context.abstention
        and _has_procedure_text(response)
    ):
        response = context.abstention
        notices.append(_notice(PolicyCode.INSUFFICIENT_EVIDENCE, "response", "abstention_enforced"))
    r = response.model_copy(deep=True)

    forced = False
    if any(flag.severity is RiskLevel.HIGH for flag in r.quality_and_operational_risks) and _force(
        r.required_human_escalation, PolicyCode.HIGH_RISK_WITHOUT_ESCALATION
    ):
        forced = True
        notices.append(
            _notice(
                PolicyCode.HIGH_RISK_WITHOUT_ESCALATION,
                "required_human_escalation",
                "escalation_forced",
            )
        )

    disclosed = {
        number
        for conflict in r.conflicts_or_ambiguities.deterministic
        for number in conflict.document_numbers
    }
    for item in r.evidence_and_citations:
        kind = _NON_EFFECTIVE.get(item.anchor.lifecycle_status)
        number = item.anchor.document_number
        if kind is None or number in disclosed:
            continue
        r.conflicts_or_ambiguities.deterministic.append(
            ConflictRead(
                kind=kind,
                description=(
                    f"{number} revision {item.anchor.revision} is "
                    f"{item.anchor.lifecycle_status.value}; it is cited here for disclosure only"
                ),
                document_numbers=[number],
                citation_keys=[item.citation_key],
            )
        )
        disclosed.add(number)
        notices.append(
            _notice(
                PolicyCode.UNDISCLOSED_NON_EFFECTIVE, "conflicts_or_ambiguities", "disclosure_added"
            )
        )
    return PolicyResult(r, [], notices, forced)


def _check(response: PharmaResponse, context: PolicyContext) -> PolicyResult:
    structural = check_structure(response, context)
    notices = list(structural.notices)
    findings: list[PolicyFinding] = []

    r = structural.response
    r.incident_or_question_summary = _clean(
        "incident_or_question_summary", r.incident_or_question_summary, findings
    )
    for i, procedure in enumerate(r.relevant_procedures):
        procedure.title = withhold(f"relevant_procedures[{i}].title", procedure.title, findings)
        procedure.sections = [
            withhold(f"relevant_procedures[{i}].sections[{j}]", section, findings)
            for j, section in enumerate(procedure.sections)
        ]
        procedure.summary = _clean(f"relevant_procedures[{i}].summary", procedure.summary, findings)
    for i, item in enumerate(r.evidence_and_citations):
        item.anchor.title = withhold(
            f"evidence_and_citations[{i}].anchor.title", item.anchor.title, findings
        )
        item.anchor.section = withhold(
            f"evidence_and_citations[{i}].anchor.section", item.anchor.section, findings
        )
        item.excerpt = _clean(f"evidence_and_citations[{i}].excerpt", item.excerpt, findings)
    for i, conflict in enumerate(r.conflicts_or_ambiguities.deterministic):
        conflict.description = withhold(
            f"conflicts_or_ambiguities.deterministic[{i}].description",
            conflict.description,
            findings,
        )
    risks: list[RiskFlag] = []
    for i, flag in enumerate(r.quality_and_operational_risks):
        flag.description = _clean(
            f"quality_and_operational_risks[{i}].description", flag.description, findings
        )
        if flag.description.strip():
            risks.append(flag)
    r.quality_and_operational_risks = risks
    r.conflicts_or_ambiguities.model_reported = _clean_list(
        "conflicts_or_ambiguities.model_reported",
        r.conflicts_or_ambiguities.model_reported,
        findings,
    )
    r.missing_information = _clean_list("missing_information", r.missing_information, findings)
    r.suggested_investigation_questions_or_next_steps = _clean_list(
        "suggested_investigation_questions_or_next_steps",
        r.suggested_investigation_questions_or_next_steps,
        findings,
    )
    r.limitations_and_uncertainty = _clean_list(
        "limitations_and_uncertainty", r.limitations_and_uncertainty, findings
    )
    reasons: list[EscalationReason] = []
    for i, reason in enumerate(r.required_human_escalation.reasons):
        if reason.source == "model":
            reason.text = _clean(
                f"required_human_escalation.reasons[{i}].text", reason.text, findings
            )
            if not reason.text.strip():
                continue
        reasons.append(reason)
    r.required_human_escalation.reasons = reasons

    for code, fields in _by_code(findings).items():
        for name in fields:
            notices.append(_notice(code, name, "sentence_removed"))

    forced = structural.forced_escalation
    for code in sorted({f.code for f in findings if f.code in ESCALATING}, key=str):
        forced = _force(r.required_human_escalation, code) or forced
    return PolicyResult(r, findings, notices, forced)


def _by_code(findings: Sequence[PolicyFinding]) -> dict[PolicyCode, list[str]]:
    grouped: dict[PolicyCode, list[str]] = {}
    for finding in findings:
        names = grouped.setdefault(finding.code, [])
        if finding.field not in names:
            names.append(finding.field)
    return grouped


def _notice(code: PolicyCode, field_name: str, action: str) -> PolicyNotice:
    return PolicyNotice.model_validate(
        {"code": code, "field": field_name, "action": action, "notice": POLICY_RULES[code].notice}
    )


def _force(escalation: HumanEscalationRead, code: PolicyCode) -> bool:
    """Make escalation required with a rule reason for ``code``; true when it was not required."""
    was_required = escalation.required
    escalation.required = True
    if EscalationRole.QUALITY_ASSURANCE not in escalation.roles:
        escalation.roles.append(EscalationRole.QUALITY_ASSURANCE)
    if not any(reason.code == code.value for reason in escalation.reasons):
        escalation.reasons.append(
            EscalationReason(code=code.value, text=POLICY_RULES[code].notice, source="rule")
        )
    return not was_required


def apply_policy(
    response: PharmaResponse,
    context: PolicyContext,
    *,
    check: Callable[[PharmaResponse, PolicyContext], PolicyResult] = _check,
) -> PolicyResult:
    """The checked response, its findings and notices. Any failure of the check raises
    ``PolicyCheckError`` (fail closed); ``check`` is replaceable only so tests can prove it."""
    try:
        return check(response, context)
    except PolicyCheckError:
        raise
    except Exception as exc:
        msg = "The regulatory-boundary check failed; no answer is shown."
        raise PolicyCheckError(msg) from exc
