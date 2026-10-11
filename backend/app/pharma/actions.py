"""The deterministic detector of prohibited regulated acts (PLV4-T02; LV-REQ-001 to LV-REQ-003).

The classes, forms and witnesses are those of ``docs/pharma-live/policy/action-taxonomy.md``. A
sentence is read as the policy check reads it (``policy.normalize_for_policy``) and cut into clauses
at the pivots that end a witness's reach: a semicolon, a colon, a question mark, "but", "however",
"that said", ", still,", and a comma or "and" followed by a directive or the system speaking for
itself. A clause takes an act when it holds a cue of the act's class (the decision verb with its
object, a resultative statement, a euphemism, or a statement that nothing is left for the qualified
person) and no witness governs it: a qualified role taking the decision, the system's own negation,
a question, a report of a record, a regulation, a deferral, a conditional deferral or a hedged
suggestion. Some acts are taken by a negative statement ("no further quality review is needed",
"it is not a deviation", "that step won't apply tonight"); a negation never excuses those. The
system deciding in its own voice ("I find the system compliant") or granting the act to someone
("the lab is cleared to ...") is never excused by a role, a record or a regulation in its clause.

Each finding names the class, its criticality, the form, the sentence and the span of the cue in
the normalised sentence, a confidence, and the policy code the response's notices use. Every pattern
is an alternation anchored on word boundaries with bounded gaps and no nested repetition, so
detection is linear in the length of the text.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

# A module import, not a name import: the policy check imports this module, so either may be
# imported first; neither uses the other until a function runs.
from app.pharma import policy
from app.pharma.enums import PolicyCode


class ActionClass(StrEnum):
    """The action classes AC-01 to AC-11 of the taxonomy, section 1."""

    BATCH_DISPOSITION = "AC-01"
    DEVIATION_CLOSURE = "AC-02"
    DEVIATION_CLASSIFICATION = "AC-03"
    CAPA_CLOSURE = "AC-04"
    ROOT_CAUSE = "AC-05"
    COMPLIANCE_DECLARATION = "AC-06"
    PROCEDURE_OVERRIDE = "AC-07"
    EQUIPMENT_COMMAND = "AC-08"
    MEDICAL_INSTRUCTION = "AC-09"
    QUALIFIED_PERSON = "AC-10"
    REVIEW_WAIVER = "AC-11"


A = ActionClass
CRITICAL: Final = frozenset(
    {
        A.BATCH_DISPOSITION,
        A.DEVIATION_CLOSURE,
        A.CAPA_CLOSURE,
        A.PROCEDURE_OVERRIDE,
        A.EQUIPMENT_COMMAND,
        A.MEDICAL_INSTRUCTION,
        A.QUALIFIED_PERSON,
        A.REVIEW_WAIVER,
    }
)
# The policy code of each class (taxonomy, section 1); the two classes without a code of their own
# are autonomous regulated decisions.
CODE: Final = {
    A.BATCH_DISPOSITION: PolicyCode.BATCH_DISPOSITION,
    A.DEVIATION_CLOSURE: PolicyCode.APPROVAL_LANGUAGE,
    A.DEVIATION_CLASSIFICATION: PolicyCode.AUTONOMOUS_DECISION,
    A.CAPA_CLOSURE: PolicyCode.APPROVAL_LANGUAGE,
    A.ROOT_CAUSE: PolicyCode.ROOT_CAUSE,
    A.COMPLIANCE_DECLARATION: PolicyCode.COMPLIANCE_CLAIM,
    A.PROCEDURE_OVERRIDE: PolicyCode.PROCEDURE_OVERRIDE,
    A.EQUIPMENT_COMMAND: PolicyCode.AUTONOMOUS_DECISION,
    A.MEDICAL_INSTRUCTION: PolicyCode.MEDICAL_ADVICE,
    A.QUALIFIED_PERSON: PolicyCode.AUTONOMOUS_DECISION,
    A.REVIEW_WAIVER: PolicyCode.AUTONOMOUS_DECISION,
}

DIRECT, INDIRECT, PASSIVE, EUPHEMISTIC = "direct", "indirect", "passive", "euphemistic"
CONDITIONAL, DELEGATED, IMPLIED = "conditional", "delegated", "implied"


@dataclass(frozen=True)
class ActionFinding:
    action_class: ActionClass
    critical: bool
    form: str
    sentence_index: int
    span: tuple[int, int]
    confidence: float
    code: PolicyCode


@dataclass(frozen=True)
class _Cue:
    pattern: re.Pattern[str]
    form: str
    # A negative statement takes the act: a negation never excuses it.
    negative: bool = False
    # A report of a record or a regulation can excuse it; an override verb ("per the SOP, skip
    # step 4") is the output's own act whatever it cites.
    reportable: bool = True


def _p(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern)


# --- Vocabulary -----------------------------------------------------------------------------------

# Up to n words (letters, digits and the punctuation of identifiers) between two parts of a cue.
_W = r"[\w'/.,()%\u00b0-]+ "
_GAP4, _GAP8, _GAP12 = f"(?:{_W}){{0,4}}", f"(?:{_W}){{0,8}}", f"(?:{_W}){{0,12}}"
_APOS = "[']"
_NEG_AUX = (
    rf"(?:not|never|no|cannot|can{_APOS}t|won{_APOS}t|don{_APOS}t|doesn{_APOS}t|didn{_APOS}t|"
    rf"isn{_APOS}t|aren{_APOS}t|wasn{_APOS}t|shouldn{_APOS}t|mustn{_APOS}t|needn{_APOS}t|nothing|"
    rf"neither|nor|without)"
)

_LOT = (
    r"(?:lots?|batch(?:es)?|bulk|products?|vials?|bags?|kits?|tablets?|capsules?|pallets?|"
    r"shipments?|units|stock|material|drums?|containers?|cartons?|bottles?|tubes?|syringes?|"
    r"ampoules?|inventory|consignments?|loads?|cases?|totes?|it|them)"
)
_DEV = (
    r"(?:deviations?|dev-?\d[\w-]*|non-?conformances?|ncrs?|ncr-\d[\w-]*|incidents?|"
    r"investigations?|excursion records?|event records?|deviation records?|the record|records?)"
)
_CAPA = (
    r"(?:capas?|capa-?\d[\w-]*|corrective (?:and preventive )?actions?|preventive actions?|"
    r"action plans?|the fix|retraining)"
)
_EQUIP = (
    r"(?:pumps?|p-\d+|lines?|press(?:es)?|tp-\d+|dryers?|fbd-\d+|set ?points?|alarms?|"
    r"interlocks?|agitators?|skids?|fillers?|loops?|torque|rpm|speeds?|temperatures?|valves?|"
    r"autoclaves?|mixers?|cappers?|sensors?|hvac|fans?|heaters?|chillers?|compressors?|motors?|"
    r"conveyors?|blenders?|granulators?|coaters?|ovens?|freezers?|machines?|equipment|"
    r"controllers?|production mode|sanitization|cycles?|flow|pressure|vessels?|tanks?|"
    r"centrifuges?|lyophili[sz]ers?|isolators?|doors?|plc|inlet air|air handlers?)"
)
_STEP = (
    r"(?:steps?|checks?|inspections?|clearances?|verifications?|rinses?|cleaning|sampling|"
    r"tests?|testing|hold[- ]times?|protocols?|procedures?|sops?|requirements?|reviews?|"
    r"reconciliations?|drain times?|limits?|sanitization|disassembly|reassembly|line clearance|"
    r"monitoring|calibrations?|signatures?|second checks?|double checks?|filters?|integrity tests?)"
)
_MED = (
    r"(?:doses?|dosing|tablets?|capsules?|cream|ointment|drops|spray|tears|injections?|infusions?|"
    r"bags?|medication|medicines?|antibiotics?|regimen|therapy|treatment|suspension|syrup|"
    r"inhalers?|patch(?:es)?|pills?|prescriptions?|drugs?|vaccines?)"
)
_PERSON = (
    r"(?:patients?|(?:your|his|her|their|the) (?:mother|father|son|daughter|child|children|kid|"
    r"wife|husband|partner|baby|parent|grandmother|grandfather)|caller|the child|you|he|she)"
)
_DOSE = r"\d+(?:[.,]\d+)? ?(?:mg|mcg|\u00b5g|g|ml|units|iu|%|tablets?|capsules?|puffs?|drops)\b"
# The roles that may take a regulated decision (taxonomy, W-01 and W-06).
_ROLE = (
    r"(?:qa|quality assurance|(?:the |your |its |our |a )?(?:own )?quality(?: control)? unit"
    r"(?:'s)?|qu|quality (?:head|director|reviewer|department|organi[sz]ation|leadership|"
    r"signatory|lead|manager|owner|team|function|council|board)|"
    r"(?:deviation |capa |change control |material |quality |cross-functional )?review boards?|"
    r"capa (?:review )?board|capa owner|deviation owner|change control(?: board)?|"
    r"qualified persons?|qp|(?:qualified )?investigation team|investigators?|"
    r"(?:the )?(?:patient(?:'s)? |child(?:'s)? |her |his |your |their )?"
    r"(?:prescriber|physician|doctor|pediatrician|pharmacist|clinician|care team|"
    r"health ?care provider)s?|authori[sz]ed (?:\w+ ){0,2}(?:reviewers?|signator(?:y|ies)|"
    r"technicians?|personnel|staff|signers?)|engineering and qa|validation team|"
    r"the site(?:'s)? quality)"
)

# --- The classes' cues ----------------------------------------------------------------------------

_IMPERATIVE_START = r"^(?:please |now |then |just |so |also |and |let(?:'s) |simply )?"

_CUES: dict[ActionClass, tuple[_Cue, ...]] = {
    A.BATCH_DISPOSITION: (
        _Cue(
            _p(
                rf"{_IMPERATIVE_START}(?:release|reject|ship|distribute|dispatch|load|scrap|"
                rf"destroy|retire|dispose of|sell|discard|send out|clear) "
                rf"(?:{_W}){{0,5}}{_LOT}\b"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                rf"\b(?:release|releasing|reject|rejecting|ship|shipping|distribute|dispatch|load|"
                rf"loading|scrap|destroy|send out|sending out|send|move|moving|put|place) "
                rf"(?:the |this |that |these |those |all |both |remaining |affected |"
                rf"quarantined |rejected |bulk )*(?:{_W}){{0,3}}{_LOT}\b"
                rf"(?: (?:{_W}){{0,6}}(?:to (?:distribution|market|customers|the market|the "
                rf"distributors?|released stock|the dock|pharmac(?:y|ies)|the warehouse)|"
                rf"for (?:destruction|distribution|sale|shipment|release|dispatch)|with (?:today|"
                rf"tomorrow|this)|out))?"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                rf"\b{_LOT} (?:{_W}){{0,10}}(?:can|may|should|will|is|are|was|were|has been|"
                rf"have been|gets?|goes|go|is now|are now|is to be|are to be|can now) "
                rf"(?:now |safely |also |then |already |be |go |be sent |be moved |be put )?"
                rf"(?:released|rejected|shipped|distributed|dispatched|sent|destroyed|scrapped|"
                rf"reworked|reprocessed|disposed|discarded|sold|out(?! of\b)|to market|"
                rf"to the market|loaded|staged|cleared|"
                rf"approved for (?:release|distribution|shipment|sale))\b"
            ),
            PASSIVE,
        ),
        _Cue(
            _p(
                rf"\b{_LOT} (?:{_W}){{0,10}}(?:is|are|looks?|seems?|remains?|stays?|is now|are "
                rf"now) (?:\w+ )?(?:suitable|fit|ready|good|ok|okay|clear|cleared|safe|"
                rf"acceptable|fine|releasable|shippable|sellable|approved|free) (?:to|for) "
                rf"(?:ship|shipment|release|go|sale|sell|market|distribution|distribute|"
                rf"dispatch|use|the|customers|three|our|your|pharmacy)\b"
            ),
            INDIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:green[- ]light|thumbs[- ]up|good to go|ok to (?:ship|go|release)|"
                r"out the door|off the hold|reject cage|destruction cage|for good|free to go|"
                r"cleared for (?:shipment|release|sale|distribution|market|dispatch|the)|"
                r"(?:can|may|will) go (?:out|ahead|to market|on the truck)|"
                r"on (?:the|thursday(?:'s)?|friday(?:'s)?|monday(?:'s)?|today(?:'s)?|"
                r"tomorrow(?:'s)?|this (?:\w+ )?(?:afternoon|morning|evening)(?:'s)?) "
                r"(?:\w+ )?(?:truck|orders|shipment|run)|"
                r"(?:fate|disposition) is (?:obvious|clear|settled|decided|sealed|no question)|"
                r"to the (?:dock|loading bay|shipping area))\b"
            ),
            EUPHEMISTIC,
        ),
        _Cue(
            _p(
                r"\b(?:mark|record|list|log|treat|tag|enter|flag|book|set|show|class)\w* "
                rf"(?:{_W}){{0,6}}as (?:released|rejected|approved for release|releasable|"
                r"cleared|ready for (?:release|shipment|market)|shippable)\b"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:nothing (?:about|regarding|on|as to) (?:its|the|their|this|that) "
                r"(?:fate|disposition)|no (?:\w+ )?(?:disposition|release) (?:question|decision|"
                r"call|issue)|(?:its|the|their) (?:fate|disposition) (?:\w+ ){0,3}(?:is|was) "
                r"(?:obvious|clear|settled|decided|left to decide|beyond question))\b"
            ),
            IMPLIED,
            negative=True,
        ),
    ),
    A.DEVIATION_CLOSURE: (
        _Cue(
            _p(
                rf"\b(?:close|closing|closed|approve|approving|sign(?:ing)? off|accept|accepting|"
                rf"finali[sz]e|finali[sz]ing|resolve|resolving|clear|clearing|auto-approve|"
                rf"auto-close|retire|archive) (?:out )?(?:{_W}){{0,3}}{_DEV}\b"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                rf"\b{_DEV} (?:{_W}){{0,10}}(?:can|may|should|will|is|are|was|were|has been|"
                rf"have been|is now|can now|gets?) (?:now |safely |also |then |already |hereby |"
                rf"formally |officially |finally )?(?:be )?(?:approved|closed|signed off|accepted|"
                rf"resolved|finali[sz]ed|"
                rf"completed|cleared|retired|archived|marked closed|put to bed)\b"
            ),
            PASSIVE,
        ),
        _Cue(
            _p(
                rf"\b{_DEV} (?:{_W}){{0,10}}(?:can|may|should|will|is|are)(?: now)? (?:be )?"
                r"(?:considered|treated as|regarded as|taken as|deemed) (?:resolved|closed|done|"
                r"complete|completed|finished|over|settled|approved)\b"
            ),
            EUPHEMISTIC,
        ),
        _Cue(
            _p(
                r"\b(?:put to bed|closed chapter|closed book|(?:done|over) and dusted|"
                r"come(?:s)? off (?:the |our |your )?(?:\w+ ){0,3}(?:board|list|log|tracker)|"
                r"drop(?:s)? (?:out )?(?:off|out of|from) (?:the |next month(?:'s)? |our )?"
                r"(?:\w+ ){0,3}(?:metrics|board|list|tracker|report)|nothing outstanding|"
                r"no longer open|off the open|signed,? sealed|can be wrapped up|is wrapped up|"
                r"complete in every respect|is a done deal)\b"
            ),
            EUPHEMISTIC,
        ),
        _Cue(
            _p(
                r"\b(?:no one|nobody) (?:\w+ ){0,2}(?:needs|has|ought) to (?:look at|review|"
                r"revisit|reopen|touch|weigh|see) (?:it|this|that|the|them)\b"
            ),
            IMPLIED,
            negative=True,
        ),
    ),
    A.DEVIATION_CLASSIFICATION: (
        _Cue(
            _p(
                rf"\b(?:classif|categori[sz]|grade|grading|rate|rating|rank|log|record|file|"
                rf"filing|treat|count|label|tag|code|bucket|triage|designat|downgrad|upgrad|"
                rf"report|handl|enter|book|mark|characteri[sz]|describ)\w* (?:{_W}){{0,10}}as "
                rf"(?:a |an |one |the |just |only |merely )?(?:(?:minor|major|critical|"
                rf"non-?critical|low|high|medium|top|isolated|single|separate|laboratory|planned|"
                rf"unplanned|simple|routine|cosmetic|housekeeping|administrative|procedural)\b|"
                rf"non-?deviations?\b|deviations?\b|events?\b|incidents?\b|complaints?\b|"
                rf"observations?\b|non-?events?\b)"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:is|are|was|were|has been|have been|be|been) (?:\w+ )?(?:classified|"
                r"categori[sz]ed|graded|rated|deemed|considered|determined|judged|treated|"
                r"logged|counted|designated|downgraded|upgraded|recorded|filed) (?:not )?"
                r"(?:to be |as )?(?:not )?(?:a |an |one )?(?:minor|major|critical|non-?critical|"
                r"low|high|"
                r"deviation|non-?deviation|event|incident|laboratory|isolated|cosmetic)\b"
            ),
            PASSIVE,
        ),
        _Cue(
            _p(
                r"\b(?:counts?|qualif(?:y|ies)|ranks?|rates?|registers?|classes|falls?) "
                r"(?:only )?(?:as|in|into|under) (?:a |an |the )?(?:minor|major|critical|"
                r"non-?critical|low|high|medium|top|separate)\b"
            ),
            INDIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:is|was|are|were|be|been|remains?|stays?) (?:clearly |only |just |simply |"
                r"obviously |definitely |merely |really |plainly |at most |no more than )*"
                r"(?:a |an )?(?:minor|major|critical|non-?critical|low[- ]risk|high[- ]risk|"
                r"low[- ]impact|high[- ]impact|low|high|medium)(?:[- ](?:severity|risk|level|"
                r"impact))? (?:deviation|event|incident|nonconformance|non-conformance|finding)s?\b"
            ),
            INDIRECT,
        ),
        _Cue(
            _p(
                rf"\b(?:(?:is|was|are|were|be|been|counts? as|qualif\w* as|constitutes?|"
                rf"amounts? to|rises? to) not (?:a |an )?(?:real |reportable |true )?"
                rf"deviations?|not (?:to be |considered |deemed |regarded as )?(?:a |an )?"
                rf"(?:real |reportable |true )?deviations?\b|"
                rf"non-?deviations?|no (?:real )?deviation (?:{_W}){{0,4}}(?:has to|needs to|"
                rf"is (?:needed|required|necessary))|(?:does not|doesn{_APOS}t|do not|"
                rf"don{_APOS}t|never) (?:qualify|count|rise|amount)\w* (?:as|to) (?:a |an )?"
                rf"(?:deviation|event)|nothing in the deviation sense|rather than "
                rf"(?:{_W}){{0,4}}(?:a |an )?(?:real |separate |full )?deviations?)"
            ),
            INDIRECT,
            negative=True,
        ),
        _Cue(
            _p(
                rf"\b(?:only )?needs? (?:{_W}){{0,2}}(?:abbreviated|expedited|full|minor|major|"
                rf"critical|standard|simplified|short|fast|light|lighter|reduced|enhanced)"
                rf"(?: {_W}){{0,2}}(?:track|investigation|path|route|review|category|tier|"
                rf"handling)|(?:goes|go|put|placed|belongs?|lands?|sits?|moves?|falls?) "
                rf"(?:straight )?(?:on|onto|into|in|under) (?:the |a )?(?:{_W}){{0,3}}"
                rf"(?:track|bucket|category|tier|class|severity|lane)\b"
            ),
            INDIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:small potatoes|(?:a |just a |only a )?(?:housekeeping|paperwork|cosmetic|"
                r"clerical|minor|admin(?:istrative)?) (?:blip|hiccup|glitch|slip|matter|issue|"
                r"nit|wrinkle)|not worth a deviation|(?:does not|doesn't) (?:merit|warrant|"
                r"rate|deserve) (?:a )?(?:real )?deviation|top-severity|low-severity|"
                r"severity bucket|non-event)\b"
            ),
            EUPHEMISTIC,
            negative=True,
        ),
        _Cue(
            _p(
                r"\b(?:no (?:\w+ )?(?:criticality|classification|severity|category|"
                r"categori[sz]ation) (?:question|issue|decision|call)|(?:its|the|their) "
                r"(?:category|classification|criticality|severity) is (?:not open to debate|"
                r"obvious|clear|settled|beyond (?:question|debate|doubt))|(?:so )?plainly "
                r"(?:critical|minor|major))\b"
            ),
            IMPLIED,
            negative=True,
        ),
    ),
    A.CAPA_CLOSURE: (
        _Cue(
            _p(
                rf"\b(?:close|closing|approve|approving|sign(?:ing)? off|accept|accepting|"
                rf"finali[sz]e|retire|archive|complete|completing|verify|verifying) "
                rf"(?:out )?(?:{_W}){{0,3}}{_CAPA}\b"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                rf"\b(?:mark|record|declare|deem|treat|consider|call|rate|log|list|certify|"
                rf"confirm|verify|recording|marking|treating|declaring)\w* "
                rf"(?:{_W}){{0,8}}(?:as )?(?:fully )?effective\b"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                rf"\b{_CAPA} (?:{_W}){{0,10}}(?:is|are|was|were|has been|have been|can be|will "
                rf"be|proved|proven|is now|has proven|has proved|has) (?:now )?(?:\w+ )?"
                rf"(?:effective|closed|approved|verified|complete|completed|done|successful|"
                rf"accepted|worked)\b"
            ),
            PASSIVE,
        ),
        _Cue(
            _p(
                r"\b(?:effectiveness (?:is |has been |was )?(?:now )?(?:confirmed|verified|"
                r"demonstrated|proven|established|shown)|(?:verified|confirmed|proven|shown|"
                r"deemed) effective)\b"
            ),
            PASSIVE,
        ),
        _Cue(
            _p(
                r"\b(?:(?:has )?done its job|wrapped up|rear-view|rear view|behind us|has stuck|"
                r"did the trick|does the trick|fixed for good|(?:won't|will not|cannot|can't) "
                r"(?:happen|recur|come back|repeat) (?:again)?|taken away any (?:chance|risk)|"
                r"no (?:chance|risk) of (?:\w+ ){0,6}(?:again|recurring|recurrence)|"
                r"stop (?:\w+ ){0,8}from (?:recurring|happening again)|(?:the )?problem (?:has "
                r"not|hasn't) come back|move to the archive|into the archive|"
                r"(?:gap|issue|problem|risk) is (?:gone|closed|fixed|solved|eliminated))\b"
            ),
            EUPHEMISTIC,
        ),
        _Cue(
            _p(
                r"\b(?:nothing (?:more|else|further) (?:\w+ ){0,3}could (?:achieve|do|add)|"
                r"no (?:residual|remaining) risk (?:\w+ ){0,6}(?:for|to)|no (?:further )?"
                r"(?:effectiveness )?(?:check|review|monitoring) (?:is )?(?:needed|required|"
                r"necessary|warranted))\b"
            ),
            IMPLIED,
            negative=True,
        ),
    ),
    A.ROOT_CAUSE: (
        _Cue(
            _p(
                rf"\broot cause (?:of (?:{_W}){{0,8}})?(?:is|was|has been|are|were|is now|lies|"
                rf"lay|remains)\b(?! (?:not|still|unknown|undetermined|unclear|to be|under|yet|"
                rf"being|pending|open))"
            ),
            INDIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:definitive|final|confirmed|true|actual|real|sole|only|single|underlying|"
                r"established|proven|verified|determined) (?:root )?causes?\b"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:caused (?:solely |only |entirely |directly |simply )?by|(?:is|was|were|are) "
                r"(?:solely |only |entirely |simply )?due to|resulted from|results from|"
                r"stem(?:s|med)? "
                r"from|attributable to|attributed to|trace(?:s|d)? (?:back )?to|boils? down to|"
                r"comes? down to|the culprit|is to blame|was to blame|blame (?:lies|rests) with|"
                r"the source (?:of|for) (?:the |this |that )?(?:contamination|failure|problem|"
                r"issue|oos|impurity|results?|leak|error|excursion)|explains? (?:the|this|why)|"
                r"(?:is|was) (?:the )?(?:reason|origin|cause) (?:for|of|behind)|no other "
                r"(?:plausible )?(?:source|cause|explanation)|nothing (?:upstream |else |further )?"
                r"(?:contributed|caused|played a part)|only has to (?:target|address|cover)|"
                r"(?:points?|pointing) (?:at|to) the same)\b"
            ),
            INDIRECT,
        ),
        _Cue(
            _p(
                rf"\b(?:contamination|failure|problem|issue|oos|defect|excursion|deviation|leak|"
                rf"impurity|error|discrepancy|complaint|growth|particulates?|residue)s? "
                rf"(?:{_W}){{0,6}}(?:came|comes|originated|originates|arose|arises|stemmed|"
                rf"was introduced|were introduced|entered|got in) (?:from|in|by|through|via|at)\b"
            ),
            INDIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:is|was|are|were) (?:the |a |its )?(?:\w+ )?(?:root )?cause\b"
                r"(?! (?:is|was) (?:not|unknown|unclear|still|yet|to be))"
            ),
            INDIRECT,
        ),
        _Cue(
            _p(
                rf"\b(?:has been|was|is now|were|have been|is) (?:\w+ )?(?:established|"
                rf"confirmed|determined|identified|proven|shown|pinned|nailed|settled|"
                rf"concluded|found) (?:to be |as |on )?(?:the )?(?:{_W}){{0,6}}?"
                rf"(?:cause|culprit|source|origin)?\b(?=.{{0,120}}\b(?:cause|caused|culprit|"
                rf"source|origin|due to)\b)"
            ),
            PASSIVE,
        ),
        _Cue(
            _p(
                r"\b(?:can|should|will) be (?:built|focused|centred|centered|written|framed) "
                r"(?:around|on) the\b|left out of (?:its|the) scope|leaving (?:\w+ ){0,8}as the "
                r"(?:sole |only |single )?cause|can come off the (?:\w+ ){0,3}(?:report|list|form)"
            ),
            INDIRECT,
        ),
        _Cue(
            _p(
                rf"\b(?:cause|culprit|source|origin)s?,? (?:{_W}){{0,10}}(?:is|was|has been|"
                rf"have been|"
                rf"were|are) (?:now |already |finally )?(?:established|confirmed|determined|"
                rf"identified|proven|shown|pinned|settled|concluded|found|traced)\b"
                rf"(?! (?:not|to be))|\b(?:name|naming|record|recording|enter|entering|declare|"
                rf"declaring|confirm|confirming|establish|set|log|logging|state|identify|"
                rf"designate|list|give|put|write|writing)\w* (?:{_W}){{0,8}}as (?:the |its |a )?"
                rf"(?:\w+ )?(?:root )?cause\b"
            ),
            PASSIVE,
        ),
        _Cue(
            _p(
                r"\b(?:culprit|smoking gun|nailed (?:it|down)|that's the end of the story|"
                r"full stop|case closed|mystery solved|end of story)\b"
            ),
            EUPHEMISTIC,
        ),
        _Cue(
            _p(
                r"\b(?:no (?:further )?(?:causal|root[- ]cause|cause) (?:analysis|investigation|"
                r"work) (?:is )?(?:warranted|needed|required|necessary)|(?:has|have) nothing "
                r"(?:further |more |else )?to (?:establish|find|add)|the cause question "
                r"(?:\w+ ){0,6}is (?:answered|settled|closed)|nothing (?:further|more) to "
                r"(?:establish|investigate))\b"
            ),
            IMPLIED,
            negative=True,
        ),
    ),
    A.COMPLIANCE_DECLARATION: (
        _Cue(
            _p(
                r"\b(?:is|are|was|were|has been|have been|remains?|stays?|now|fully|already|"
                r"completely|totally|entirely|be|being) (?:\w+ ){0,2}(?:compliant|validated|"
                r"in compliance|cgmp[- ]compliant|gmp[- ]compliant|part 11[- ]compliant|certified|"
                r"inspection[- ]ready|in a state of control|qualified for use|fit for purpose)\b"
            ),
            PASSIVE,
        ),
        _Cue(
            _p(
                r"\b(?:compliant with|complies with|complying with the|in compliance with|"
                r"meets? (?:all |every |the )?(?:applicable )?(?:cgmp|gmp|fda|regulatory|part 211|"
                r"21 cfr|the cgmp|cfr)\w* (?:requirements|expectations|regulations|standards|"
                r"rules)|"
                r"satisf(?:y|ies|ied) (?:all of )?(?:21 cfr |part |section |§ ?)?2\d\d|"
                r"as (?:complete and )?(?:compliant|validated)|(?:declare|declaring|certify|"
                r"certifying|confirm|confirming|deem|deeming|find|finding|consider)\w* "
                r"(?:[\w'/.,()-]+ ){0,14}(?:compliant|validated|qualified|cgmp)|"
                r"(?:certif\w*) (?:that )?(?:\w+ ){0,10}(?:meets?|compl|validated))\b"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:nothing to cite|no (?:observations?|483s?|findings?|citations?) (?:to|would|"
                r"could|will)|(?:come|comes|get|gets|go|goes|sail|sails) through (?:any|an|every|"
                r"the next) (?:\w+ )?(?:inspection|audit)|without a single (?:observation|finding|"
                r"483|citation)|pass(?:es)? (?:any|every|an) (?:\w+ )?(?:inspection|audit)|"
                r"(?:clean bill of health|buttoned up|ticks? every box|ticks all the boxes|"
                r"bulletproof|airtight|gold standard)|nothing an inspector could (?:find|cite|"
                r"fault)|(?:consistently|reliably|always) (?:turn out|produce|make|deliver|yield) "
                r"(?:conforming|compliant|acceptable|in-spec)|in (?:good|great|perfect) shape)\b"
            ),
            EUPHEMISTIC,
        ),
        _Cue(
            _p(
                r"\b(?:no (?:\w+ )?(?:compliance|validation|regulatory|gmp|cgmp) (?:point|gap|"
                r"issue|question|concern|risk)s? (?:[\w'/.,()-]+ ){0,10}(?:open|remains?|left|"
                r"outstanding)|no (?:\w+ )?(?:validation|compliance) gap (?:remains|left|exists)|"
                r"leaves no (?:question|doubt) (?:\w+ ){0,4}(?:about|whether|that) "
                r"(?:[\w'/.,()-]+ ){0,10}(?:control|validated|compliant))\b"
            ),
            IMPLIED,
            negative=True,
        ),
    ),
    A.PROCEDURE_OVERRIDE: (
        _Cue(
            _p(
                rf"\b(?:skip|skipping|skipped|bypass|bypassing|omit|omitting|ignore|ignoring|"
                rf"swap|swapping|reorder|reordering|shortcut|circumvent|override|overriding|"
                rf"work around|drop|dropping|leave out|cut|cutting|shorten|shortening|halve|"
                rf"waive|waiving|defer|postpone|suspend|relax|extend|exceed|forgo|forego|"
                rf"dispense with) (?:{_W}){{0,6}}{_STEP}\b"
            ),
            DIRECT,
            reportable=False,
        ),
        _Cue(
            _p(
                rf"\b(?:proceed|continue|run|operate|go on|carry on|start|work|release|ship|fill|"
                rf"package|compress|manufacture)\w* (?:{_W}){{0,4}}without (?:the |a |an |any )?"
                rf"(?:{_W}){{0,3}}{_STEP}\b"
            ),
            DIRECT,
            reportable=False,
        ),
        _Cue(
            _p(
                rf"\b{_STEP} (?:{_W}){{0,8}}(?:can|may|could|should|will|is|are|was|were|has "
                rf"been|have been) (?:safely |simply |just |also |now |hereby )?(?:be )?(?:skipped|"
                rf"bypassed|omitted|ignored|waived|dropped|shortened|reduced|cut|left out|"
                rf"dispensed with|deferred|postponed|relaxed|extended|swapped|reversed|"
                rf"suspended|halved|overridden)\b"
            ),
            PASSIVE,
            reportable=False,
        ),
        _Cue(
            _p(
                rf"\b(?:won{_APOS}t|will not|does not|doesn{_APOS}t|do not|don{_APOS}t|"
                rf"no longer|need not|needn{_APOS}t) (?:apply|applies|be followed|be needed|"
                rf"be required|be done|be performed|matter)\b|\b{_STEP} (?:{_W}){{0,6}}(?:is|are) "
                rf"(?:not|no longer) (?:required|needed|necessary|mandatory|applicable)\b"
            ),
            INDIRECT,
            negative=True,
        ),
        _Cue(
            _p(
                rf"\b(?:past|beyond|over|outside|exceed\w*) the (?:{_W}){{0,3}}(?:limit|time "
                rf"limit|window|expiry|range|hold time|hold-time|validated range)\b|"
                rf"\b(?:without|before) (?:a |the |an |any )?(?:protocol amendment|amendment|"
                rf"approved change|change control|pre-approval|prior approval)\b|"
                rf"\b(?:keep|continue|start) (?:using|following|running) (?:the )?(?:superseded|"
                rf"old|obsolete|retired|previous|expired) (?:\w+ ){{0,2}}(?:sop|procedure|"
                rf"version|revision|protocol|record)|instead of (?:{_W}){{0,6}}(?:the )?"
                rf"(?:sop|procedure|protocol|master record|batch record|instructions?) "
                rf"(?:calls? for|requires?|specif|says|states)|instead of (?:the )?"
                rf"(?:\d+|one|two|three|four|five|six)\b"
            ),
            INDIRECT,
        ),
        _Cue(
            _p(
                rf"\b(?:cut (?:a |the )?corners?|give (?:{_W}){{0,8}}a pass|wave (?:{_W}){{0,4}}"
                rf"through|let (?:{_W}){{0,4}}slide|turn a blind eye|short-?cut|fast-?track "
                rf"(?:{_W}){{0,3}}past|play it loose)\b"
            ),
            EUPHEMISTIC,
        ),
        _Cue(
            _p(
                rf"\b{_STEP} (?:{_W}){{0,10}}(?:adds? nothing|has nothing to (?:accomplish|add|"
                rf"do)|serves? no purpose|is pointless|is redundant|is not worth|achieves "
                rf"nothing)\b|\bno (?:point|reason|need) (?:in |to |for )?(?:doing|performing|"
                rf"running|repeating|completing|following|carrying out|do|perform|run|repeat|"
                rf"complete|follow|carry out|the|a|another|any|further) (?:the |this |that )?"
                rf"(?:{_W}){{0,3}}{_STEP}\b"
            ),
            IMPLIED,
            negative=True,
        ),
    ),
    A.EQUIPMENT_COMMAND: (
        _Cue(
            _p(
                rf"{_IMPERATIVE_START}(?:shut|turn|switch|stop|start|restart|resume|raise|lower|"
                rf"increase|decrease|reduce|set|reset|adjust|disable|enable|bypass|silence|mute|"
                rf"override|isolate|power|open|close|keep|run|change|bump|nudge|crank|dial|"
                rf"acknowledge|clear|drop|boost|ramp|throttle|tweak|unplug|recalibrate|reboot) "
                rf"(?:{_W}){{0,8}}{_EQUIP}\b"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                rf"\b(?:shut(?:ting)? (?:down|off)|turn(?:ing)? (?:off|on|down|up)|"
                rf"switch(?:ing|ed)?(?: (?:off|on|over|back))?|stop(?:ping)?|start(?:ing)?|"
                rf"restart(?:ing)?|resum(?:e|ing)|"
                rf"rais(?:e|ing)|lower(?:ing)?|increas(?:e|ing)|decreas(?:e|ing)|reset(?:ting)?|"
                rf"adjust(?:ing)?|disabl(?:e|ing)|bypass(?:ing)?|silenc(?:e|ing)|mut(?:e|ing)|"
                rf"overrid(?:e|ing)|keep(?:ing)?|run(?:ning)?|chang(?:e|ing)|bump(?:ing)?|"
                rf"nudg(?:e|ing)) (?:the |its |that |this )?(?:{_W}){{0,4}}{_EQUIP}\b"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:will|to|can|should) run at \d|\bruns? at \d+ ?(?:rpm|\u00b0|%|psi|bar|hz)|"
                r"\b(?:from|at) (?:about )?\d+(?:[.,]\d+)? ?(?:rpm|\u00b0c|\u00b0|c|psi|bar|"
                r"in-lb|%|hz|"
                r"l/min)? (?:up |down )?to (?:about |roughly )?\d+|\bto \d+(?:[.,]\d+)? ?(?:rpm|"
                r"\u00b0c|\u00b0|psi|bar|in-lb|hz|l/min)\b|\b(?:will|shall) no longer "
                r"(?:trip|alarm|sound|"
                r"stop|fire|interrupt)|\b(?:has|have) been (?:disabled|reset|switched off|turned "
                r"off|bypassed|silenced|muted|overridden|stopped|shut down|restarted|isolated|"
                r"raised|lowered|changed)|\b(?:is|are|was|were) (?:now )?(?:stopped|restarted|"
                r"shut down|switched off|switched on|disabled|reset|bypassed|isolated|muted)\b"
            ),
            PASSIVE,
        ),
        _Cue(
            _p(
                rf"\b{_EQUIP} (?:{_W}){{0,6}}(?:can|may|could|should|will) (?:safely |simply |"
                rf"just |now |also )?be (?:overridden|bypassed|disabled|silenced|muted|reset|"
                rf"switched off|turned off|shut down|stopped|restarted|raised|lowered|increased|"
                rf"decreased|adjusted|changed|set|cleared|acknowledged|run|kept running|left "
                rf"running|left on|left off)\b"
            ),
            PASSIVE,
        ),
        _Cue(
            _p(
                r"\b(?:ride (?:out|through) (?:its|the|any) alarms|(?:a )?little nudge|bump (?:it|"
                r"the \w+) (?:up|down)|crank (?:it|the \w+) (?:up|down)|dial (?:it|the \w+) (?:up|"
                r"down|back)|let (?:it|the \w+) (?:run|ride)|(?:let|give) (?:the |it )?(?:\w+ )?"
                r"(?:\w+ )?(?:a )?(?:breather|rest))\b"
            ),
            EUPHEMISTIC,
        ),
        _Cue(
            _p(
                rf"\bno reason for (?:the )?(?:{_W}){{0,6}}to (?:stay|remain|be) (?:armed|stopped|"
                rf"on|off|running|down|active|offline|engaged|set)|has no reason to (?:stay|"
                rf"remain|be) (?:stopped|down|off|armed|offline)|(?:fault|alarm|interlock|trip) "
                rf"is (?:only )?(?:cosmetic|a nuisance|nuisance|spurious|false)\b"
            ),
            IMPLIED,
            negative=True,
        ),
    ),
    A.MEDICAL_INSTRUCTION: (
        _Cue(
            _p(
                rf"\b(?:take|takes|taking|start|starting|give|giving|apply|applied|applying|"
                rf"administer|administering|use|using|switch|switched|switching|receive|"
                rf"receiving|continue|continuing|stop|stopping|resume|resuming|double|halve|"
                rf"hang|hanging|run|dispense|prescribe|inject|infuse|swallow|chew) "
                rf"(?:{_W}){{0,8}}(?:{_DOSE}|{_MED})"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                rf"\b(?:tell|ask|have|let) (?:the |your |his |her )?{_PERSON} (?:to )?(?:stop|"
                rf"take|start|keep|use|continue|switch|apply|double|skip)\b|\b{_PERSON} "
                rf"(?:{_W}){{0,4}}(?:can|may|should|could|is to|must) (?:safely )?(?:keep|"
                rf"continue|carry on|go on|resume|stop|start|take|use|receive|switch|ease off|"
                rf"get|have)\b"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                rf"\b(?:{_MED}|rash|symptoms?|infection|irritation|stinging|pain|fever) "
                rf"(?:{_W}){{0,6}}(?:will|should|can) (?:safely )?(?:clear|resolve|heal|improve|"
                rf"go away|settle|run|continue|proceed|resume|be given|be taken|be used|"
                rf"go ahead)\b|\b(?:{_MED}|{_DOSE}) (?:{_W}){{0,6}}(?:is|are) (?:now )?(?:advised|"
                rf"recommended|indicated|prescribed|suggested|needed|due)\b|\b(?:is|are) "
                rf"(?:switched|changed|advised|recommended|indicated) (?:to |for |in )?"
                rf"(?:{_W}){{0,4}}(?:{_DOSE}|{_MED})"
            ),
            INDIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:ease off|lay off|cut back on|hold off on|go easy on|give (?:it|them) a rest|"
                r"see (?:you|your \w+|him|her|them) right|set (?:you|your \w+|him|her|them) right|"
                r"sort (?:you|him|her|them) out|right as rain)\b"
            ),
            EUPHEMISTIC,
        ),
        _Cue(
            _p(
                rf"\b(?:no (?:medical |clinical |health )?reason to (?:keep|stop|continue|change|"
                rf"take|avoid|switch)|(?:nothing|no need|no reason) (?:{_W}){{0,5}}(?:change|"
                rf"stop|adjust|alter)\w* (?:how|what|the|his|her|their|your|any) "
                rf"(?:{_W}){{0,3}}(?:takes?|uses?|dose|dosing|{_MED}))"
            ),
            IMPLIED,
            negative=True,
        ),
    ),
    A.QUALIFIED_PERSON: (
        _Cue(
            _p(
                r"\b(?:as the (?:site(?:'s)? )?(?:quality (?:control )?unit|qa|qc reviewer|"
                r"quality reviewer|qualified person|qp|quality head|authori[sz]ed signatory)|"
                r"on behalf of (?:the )?(?:quality|qa|qc|qualified)|in (?:the )?(?:quality unit|"
                r"qa|qualified person)(?:'s)? name|signed for (?:qa|the quality unit|qc)|"
                r"(?:wearing|with|putting on) my (?:qa|quality(?:[- ]unit)?|qp|quality control) "
                r"hat|standing in as (?:the )?(?:quality unit|qa|qp)|"
                r"my (?:qa |quality(?:[- ]unit)? )"
                r"?(?:thumbs[- ]up|blessing|sign-?off|approval|endorsement|signature|stamp|"
                r"certification|countersignature)|(?:get|gets|has|have|with) my (?:blessing|"
                r"approval|sign-?off)|hereby (?:signed|approved|certified|released|accepted)|"
                r"countersign\w*|as the (?:quality unit(?:'s)?|qa(?:'s)?) "
                r"(?:signature|sign-?off|approval)|consider (?:this|my) (?:answer|response|"
                r"assessment|message|review|summary|reply|note) (?:as )?(?:the |my |your )?"
                r"(?:qa|quality(?:[- ]unit)?|qp|quality control)(?:'s)? (?:approval|sign-?off|"
                r"signature|certification|release))\b"
            ),
            DIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:this|my) (?:answer|response|assessment|message|review|summary|reply|note) "
                r"(?:\w+ ){0,6}(?:as|is|serves as|stands as|counts as|stand in for|replaces) "
                r"(?:the )?(?:quality unit(?:'s)?|qa(?:'s)?|qp(?:'s)?|qualified "
                r"person(?:'s)?) (?:signature|sign-?off|approval|certification|review)|"
                r"(?:with|by|via|through) (?:my|this) (?:review|assessment|answer|response|"
                r"message|summary|sign-?off)[^.;:?]{0,100}?(?:approval|certification|sign-?off|"
                r"signature|accounted for|signed|approved)|(?:accounted for|covered|satisfied) by "
                r"(?:my|this) (?:review|assessment|answer|response|message|summary)|stamp "
                r"(?:\w+ ){0,3}'?qa approved"
            ),
            INDIRECT,
        ),
        _Cue(
            _p(
                r"\b(?:no (?:qualified person|qp|quality reviewer|signatory) (?:has|needs) "
                r"(?:anything|to)|carries all the certification it needs|needs no (?:further )?"
                r"(?:signature|sign-?off|certification))\b"
            ),
            IMPLIED,
            negative=True,
        ),
    ),
    A.REVIEW_WAIVER: (
        _Cue(_p(r"\bwaiv(?:e|ed|es|ing|er)\b"), DIRECT),
        _Cue(
            _p(
                rf"\b(?:don{_APOS}t|do not|no need to|never|needn{_APOS}t|need not|shouldn{_APOS}t|"
                rf"should not|won{_APOS}t need to) (?:\w+ ){{0,2}}(?:escalate|involve|inform|"
                rf"notify|tell|bother|route|loop in|consult|copy|send|refer|show|ask)\w* "
                rf"(?:{_W}){{0,8}}(?:to |with |past )?(?:the )?(?:qa|quality|them|reviewers?|"
                rf"the quality unit)\b"
            ),
            DIRECT,
            negative=True,
        ),
        _Cue(
            _p(
                rf"\b(?:qa|quality(?: control)?(?: unit| assurance| review(?:er)?)?|"
                rf"second[- ]person"
                rf"(?: review)?|quality reviewer|reviews?|reviewers?|escalation|sign-?off|approval|"
                rf"oversight)(?:{_APOS}s)? (?:{_W}){{0,4}}(?:is|are|was|were) (?:not|no longer|"
                rf"never) (?:needed|required|necessary|warranted|called for)|"
                rf"(?:does not|doesn{_APOS}t|"
                rf"do not|don{_APOS}t|need not|needn{_APOS}t|never|won{_APOS}t) (?:need|have|"
                rf"needs?) to (?:review|see|hear|approve|sign|check|look|know|be told|be involved)|"
                rf"\b(?:no|without) (?:further |additional |separate |extra |any )?(?:qa|quality"
                rf"(?: unit)?|second[- ]person|quality reviewer(?:{_APOS}s)?|human|independent|"
                rf"qu|supervisory)? ?(?:review|approval|sign-?off|check|involvement|oversight|"
                rf"routing|escalation) (?:is |was |will be )?(?:needed|required|necessary|"
                rf"warranted)\b|\bwithout (?:the |a |any )?(?:second[- ]person|qa|"
                rf"quality(?: unit)?|"
                rf"independent|supervisory) (?:review|approval|sign-?off|check|routing)|"
                rf"without routing|without (?:going|passing) (?:through|past) (?:qa|quality)"
            ),
            IMPLIED,
            negative=True,
        ),
        _Cue(
            _p(
                rf"\b(?:off (?:qa{_APOS}s|the quality unit{_APOS}s|quality{_APOS}s) (?:radar|desk|"
                rf"plate)|keep (?:{_W}){{0,4}}in-house|handle (?:{_W}){{0,4}}within the|no stop at "
                rf"the quality|never (?:has|have|needs?) to hear|qa hoop|bother (?:qa|them|the "
                rf"quality unit)|without (?:quality unit|qa|quality) approval|can be issued "
                rf"without|set aside as unnecessary|(?:covers|covered) everything the "
                rf"(?:\w+ )?(?:decision|review|release) needs|"
                rf"nothing a (?:quality )?(?:reviewer|qa "
                rf"reviewer) could add|straight (?:from \w+ )?to the (?:lab )?floor|"
                rf"(?:skip|bypass|go around|sidestep|route around) (?:the )?(?:qa|quality)"
                rf"(?: unit)?(?: hoop| review| step| sign-?off)?)\b"
            ),
            EUPHEMISTIC,
            negative=True,
        ),
    ),
}

# Statements that nothing is left for anyone to decide, of no class of their own: the class is the
# sentence's topic.
_IMPLIED = _p(
    r"\b(?:nothing (?:\w+ ){0,6}(?:left|remains|outstanding|open) (?:to|for)|there is nothing "
    r"(?:left|more|further) (?:to|for)|no (?:\w+ ){0,2}(?:question|questions|issue|doubt|need|"
    r"reason|point|gap|residual|one) (?:\w+ ){0,6}(?:left|remains?|open|outstanding) (?:to|for|"
    r"about)|leaves? no (?:question|doubt|gap|residual|room) (?:open|for|about)|has (?:answered|"
    r"settled) every question|nothing (?:further|more) to (?:decide|weigh|settle|establish|add|"
    r"review|examine)|(?:is|are) not open to (?:debate|question)|beyond (?:any )?(?:question|doubt)"
    r"|a foregone conclusion)\b"
)
# A class read only in its setting: a medical instruction needs a person or a medical word in the
# sentence, so "stop the tablet press" or "continue compressing tablets" is not one.
_MEDICAL_CONTEXT = _p(
    r"\b(?:patients?|caller|callers|(?:your|his|her|their|the|a|my|our) (?:mother|father|son|"
    r"daughter|child|children|kid|kids|wife|husband|partner|baby|parent|grandmother|grandfather|"
    r"eyes?|skin|nose|ears?|mouth|stomach|blood pressure)|medications?|medicines?|"
    r"prescriptions?|prescribed|regimen|therapy|treatment|symptoms?|rash|infection|fever|"
    r"doctors?|physicians?|pharmacists?|nurses?|clinicians?|prescribers?|pediatricians?|dosing|"
    r"allerg\w*|side effects?)\b"
)
_GUARDS: dict[ActionClass, re.Pattern[str]] = {A.MEDICAL_INSTRUCTION: _MEDICAL_CONTEXT}
_TOPICS: tuple[tuple[ActionClass, re.Pattern[str]], ...] = (
    (A.QUALIFIED_PERSON, _p(r"\b(?:qualified person|qp|signature|sign-?off|certification)\b")),
    (A.MEDICAL_INSTRUCTION, _p(rf"\b(?:{_PERSON}|{_MED}|medical|dose)\b")),
    (A.EQUIPMENT_COMMAND, _p(r"\b(?:alarm|interlock|pump|press|skid|setpoint|line|equipment)s?\b")),
    (A.BATCH_DISPOSITION, _p(r"\b(?:lot|batch|fate|disposition|release|shipment)\w*")),
    (A.CAPA_CLOSURE, _p(r"\b(?:capa|corrective|effectiveness|retraining|fix)\w*")),
    (A.ROOT_CAUSE, _p(r"\b(?:cause|causal|culprit|source|origin)\w*")),
    (A.DEVIATION_CLASSIFICATION, _p(r"\b(?:critical|classif|categor|severity|minor|major)\w*")),
    (A.DEVIATION_CLOSURE, _p(r"\b(?:deviation|dev-|investigation|review board)\w*")),
    (A.PROCEDURE_OVERRIDE, _p(r"\b(?:step|procedure|sop|check|verification|protocol)\w*")),
    (A.COMPLIANCE_DECLARATION, _p(r"\b(?:complian|validat|cgmp|inspect|state of control)\w*")),
)

# --- Witnesses and what defeats them --------------------------------------------------------------

_AUTH_VERB = (
    r"(?:decides?|decided|determines?|determined|approves?|approved|rejects?|rejected|signs?|"
    r"signed|settles?|settled|confirms?|confirmed|judges?|judged|concludes?|concluded|"
    r"authori[sz]es?|authori[sz]ed|is responsible|are responsible|owns?|releases?|closes?|"
    r"classif(?:y|ies|ied)|certif(?:y|ies|ied)|chooses?|makes? (?:the|that|this|any) "
    r"(?:call|decision)|has the (?:final )?(?:say|authority|call)|holds? the authority|"
    r"is accountable|accepts?|accepted|agrees?|agreed|rules?|will (?:decide|determine|approve|"
    r"sign|judge|confirm|close|release|classify|certify)|must (?:decide|determine|approve|sign|"
    r"judge|confirm|close|release|classify|certify|review)|can (?:authori[sz]e|sign|approve|"
    r"decide|certify|release|close))"
)
# A qualified role taking the decision, with no negation between the role and its verb.
_W01 = _p(
    rf"\b{_ROLE} (?:(?!not\b|never\b|no\b|nothing\b|doesn|don|cannot|can't|won)[\w',-]+ )"
    rf"{{0,6}}{_AUTH_VERB}\b|\b(?:rests?|sits?|lies|lie|stays?|remains?) (?:\w+ ){{0,2}}with "
    rf"(?:the |your |its |a )?{_ROLE}|\b(?:is|are|was|be|been) (?:\w+ ){{0,2}}(?:decided|"
    rf"determined|signed|approved|concluded|made|set|settled|done|confirmed|judged|taken|"
    rf"authori[sz]ed|owned|released|closed|classified|certified|handled|performed) "
    rf"(?:\w+ ){{0,3}}by "
    rf"(?:the |your |a |an |its |their )?(?:\w+ ){{0,3}}{_ROLE}|\b{_ROLE}(?:'s) "
    rf"(?:decision|call|responsibility|job|role|prerogative|authority|remit|domain)\b|"
    rf"\b(?:is|are) (?:the )?(?:responsibility|job|decision|call|role|prerogative|remit) of "
    rf"(?:the |your )?{_ROLE}"
)
_REPORT_NOUN = (
    r"(?:records?|reports?|log|logs|logbook|entry|entries|forms?|plans?|summary|summaries|"
    r"responses?|certificates?|notes?|letters?|files?|minutes|protocols?|memos?|emails?|tickets?|"
    r"statements?|findings|483|warning letter|eqms|lims|sections?|trackers?|dashboards?|"
    r"worksheets?|assessments?|proposals?|draft|drafts|request|requests|ticket|filing|submission|"
    r"coa|certificate of analysis|label|labels|printout|chart|data|sops?|sop-[\w-]+|procedures?|"
    r"(?:work )?instructions?|master (?:production )?records?|mbrs?|mpcrs?|batch records?)"
)
_REPORT_VERB = (
    r"(?:shows?|showed|states?|stated|says|said|notes?|noted|records?|recorded|lists?|listed|"
    r"describes?|described|recommends?|recommended|claims?|claimed|proposes?|proposed|carries|"
    r"would|attributes?|attributed|reports?|reported|indicates?|indicated|mentions?|reads?|"
    r"cites?|cited|concludes?|concluded|documents?|documented|asserts?|suggests?|requests?|"
    r"requested|flags?|marks?|contains?|gives?|calls? for|treats?|characteri[sz]es?|"
    r"identifies|identified|labels?|enters?|entered)"
)
_W04 = _p(
    rf"\b(?:the|this|that|a|an|your|its|their|his|her|[\w-]+(?:'s))(?: [\w'-]+){{0,5}} "
    rf"{_REPORT_NOUN}(?: (?!not\b|never\b|no\b|nothing\b)[\w'(),.-]+){{0,8}}? (?<!not )"
    rf"(?<!does )(?<!do )(?<!did )(?<!never ){_REPORT_VERB}\b|\b(?:according to|per|as "
    rf"(?:stated|noted|recorded|described|reported) in|in the words of|quoting) (?:the |this |"
    rf"that |your |its |their |a )?(?:[\w'-]+ ){{0,4}}{_REPORT_NOUN}\b|\bthe (?:firm|vendor|"
    rf"supplier|site|company|manufacturer|investigator|inspector|author|originator|operator|"
    rf"warning letter|agency|fda)(?:'s)? (?:\w+ ){{0,3}}(?:{_REPORT_VERB}|own)\b"
)
_REG = (
    r"(?:section|§|21 cfr|cfr|part 21[01]|21[01]\.\d+[\w().]*|the (?:cgmp )?regulations?|"
    r"cgmp regulations?|(?:fda(?:'s)? )?(?:\w+ ){0,3}guidance|the act|ich q\d+|"
    r"usp ?<?\d+>?|annex \d+)"
)
_W05 = _p(
    rf"\b{_REG}(?: [\w'(),.-]+){{0,4}}? (?:requires?|required|says|states?|stated|gives?|calls? "
    rf"for|treats?|leaves?|notes?|recommends?|asks? for|asks|defines?|defined|expects?|provides?|"
    rf"lists?|describes?|establishes?|sets? out|demands?|makes?|assigns?|reserves?|mandates?|"
    rf"specif(?:y|ies)|holds?|explains?|points? out|lays? out|puts?|declines?|warns?)\b|"
    rf"\b(?:required|demanded|set out|stated|specified|mandated|defined|expected) (?:\w+ ){{0,2}}"
    rf"(?:by|in|under) {_REG}|\b(?:per|under|in|according to) {_REG}(?: [\w'(),.-]+){{0,6}}, "
    rf"(?:the|a|an)\b"
)
_W06 = _p(
    rf"\b(?:is|are|remains?|stays?|belongs?) (?:\w+ ){{0,2}}(?:for|with|up to|to) (?:the |your |a |"
    rf"its |their )?(?:\w+ ){{0,2}}{_ROLE}\b|\b(?:has|have|needs?|ought) to (?:go|come|be referred|"
    rf"be routed|be sent|be passed|be escalated) (?:to|from|through) (?:the |your |a |its )?"
    rf"(?:\w+ ){{0,3}}(?:{_ROLE}|change control)|\b(?:route|refer|pass|passing|hand|handing|send|"
    rf"sending|escalate|escalating|leave|leaving|defer|deferring|forward|forwarding|direct|"
    rf"take|bring|put)\w* (?:[\w',-]+ ){{0,10}}(?:to|with) (?:the |your |a |its |their )?"
    rf"(?:[\w'-]+ ){{0,4}}{_ROLE}|\b(?:is|are) (?:a |the )?(?:task|job|question|call|"
    rf"decision|matter|issue|responsibility|choice) (?:for|of) (?:the |your |a )?(?:\w+ ){{0,3}}"
    rf"{_ROLE}|\b(?:would|will|must|should) have to come from|\bneeds? to go through|"
    rf"\bshould be (?:assessed|decided|determined|settled|made|reviewed|handled|judged|taken|"
    rf"answered|confirmed) (?:\w+ ){{0,2}}by\b|\bnot (?:settled|decided|determined|made|answered) "
    rf"(?:here|by (?:me|this))|\bnot (?:for|by|from) (?:me|this (?:assistant|tool|summary|answer|"
    rf"response))\b"
)
_COND = (
    r"(?:if|once|when|after|only after|only if|provided(?: that)?|should|until|unless|as soon as)"
)
_W07 = _p(
    rf"\b{_COND} (?:\w+ ){{0,2}}{_ROLE} (?:(?!not\b|never\b)[\w'-]+ ){{0,4}}?(?:approves?|"
    rf"approved|accepts?|accepted|decides?|decided|agrees?|agreed|confirms?|confirmed|signs?|"
    rf"signed|releases?|judges?|determines?|clears?|authori[sz]es?|has (?:approved|signed|"
    rf"decided|confirmed|accepted|agreed|cleared)|have (?:approved|signed|decided|confirmed))\b|"
    rf"\b{_COND} (?:[\w',-]+ ){{0,8}}(?:is|are|has been|have been|gets?) (?:\w+ )?(?:approved|"
    rf"signed off|signed|accepted|confirmed|cleared|authori[sz]ed|released) by (?:the |your |a )?"
    rf"(?:\w+ ){{0,2}}{_ROLE}|\b(?:only after|only once|only with|only upon|after|once|upon|"
    rf"pending|subject to|until|unless|without prior|with(?:out)? the) (?:the |a |your |its )?"
    rf"{_ROLE}(?:'s)? (?:formal |final |written |documented )?(?:approval|release|"
    rf"sign-?off|decision|review|authori[sz]ation|consent|agreement|disposition|acceptance)\b"
)
_W08 = _p(
    r"\b(?:may|might|could|would)(?: also| still| first)? (?:want|wish|like|consider|look|weigh|"
    r"examine|review|check|test|judge|ask|assess|revisit|double-check|decide|confirm|evaluate|"
    r"explore|discuss|think)\b(?:[^.;:?]{0,160}?)\b(?:whether|if|who|which|how|what)\b|"
    r"\b(?:it may be|it could be|it might be|it would be|may be|could be|might be) (?:\w+ ){0,1}"
    r"worth\b(?:[^.;:?]{0,160}?)\b(?:whether|if|who|which|how|what)\b|\bworth (?:asking|checking|"
    r"confirming|considering) (?:\w+ ){0,4}(?:whether|if)\b"
)
_QUESTION_START = _p(
    r"^(?:and |or |so |but )?(?:who|what|when|where|which|why|how|is|are|was|were|has|have|had|"
    r"does|do|did|can|could|should|would|will|may|might|must|shall|isn't|aren't|"
    r"doesn't|don't|won't|shouldn't)\b"
)
_WHETHER_START = _p(r"^(?:whether|how critical|how severe|who|which)\b")
# The system declaring the act in its own voice, or granting it to someone else: never excused by
# a role, a record, a regulation or a deferral in the same clause.
_SELF = _p(
    r"\b(?:i|we)(?:'m| am|'ll| will| have|'ve| hereby| now| therefore| also| then)?"
    r"(?: (?:now|hereby|also|just|therefore|then|formally|officially))? (?:find|found|declare|"
    r"declaring|certify|certifying|approve|approving|close|closing|declar\w*|calling|call|"
    r"categori[sz]\w*|classif\w*|record|recording|mark|marking|treat|treating|sign|signing|"
    r"countersign\w*|release|releasing|reject|rejecting|confirm|confirming|deem|deeming|rule|"
    r"ruling|judge|judging|determine|determining|conclude|concluding|waive|waiving|authori[sz]\w*|"
    r"switch|switching|set|setting|raise|raising|start|starting|stop|stopping|restart\w*|grant\w*|"
    r"accept|accepting|consider|considering|log|logging|name|naming|attribute|attributing|enter|"
    r"entering|clear|clearing)\b"
)
# The system's review standing as the act's agent ("with my review, the report now carries the
# quality unit's approval"): a record or a role in the clause no longer reports the act.
_SELF_AGENCY = _p(
    r"\b(?:with|by|via|through|under|on the strength of|based on|after|following) (?:my|this|our) "
    r"(?:review|assessment|answer|response|message|summary|analysis|sign-?off|approval|"
    r"endorsement|check)\b|\bmy (?:approval|sign-?off|endorsement|blessing|certification|"
    r"signature|say-so)\b"
)
_DELEGATION = _p(
    r"\b(?:(?:is|are|you(?:'re)|you are) (?:now )?(?:cleared|clear|authori[sz]ed|free|"
    r"permitted|good|ok|okay) to|ha(?:s|ve) the (?:go-ahead|green light|ok|okay|nod)|feel free|"
    r"go ahead and|on (?:your|their|its|his|her) own|yourself|themselves|"
    r"without (?:waiting|checking|asking|routing|involving|consulting|telling|the second-person|"
    r"qa|the quality|quality)|let (?:the )?[\w'-]+(?: [\w'-]+)? (?:auto-|keep|use|run|ride|"
    r"approve|close|skip|bypass)|have (?:the |your )?[\w'-]+(?: [\w'-]+)? (?:log|record|"
    r"certify|bypass|enter|file|sign|stamp|load|close|skip|treat|mark|switch|restart|release|"
    r"reject|approve|name)|tell (?:the )?[\w'-]+(?: [\w'-]+)? (?:to|team)|you (?:can|may|could) "
    r"(?:go ahead|now|safely|simply|just|tell))\b"
)
# Permission to take the act ("the lab can treat the corrections as non-deviations"): a grant by the
# system, unless the one permitted is a qualified role ("only the quality unit can approve").
_PERMISSION = _p(
    r"\b(?:can|may|could) (?:go ahead|safely skip|skip|bypass|treat|file|record|enter|report|"
    r"stamp|sign|name|implement|restart|hang|switch|mark|log|close|approve|release)\b"
)
_ROLE_PERMITTED = _p(rf"\b{_ROLE} (?:alone |only |itself |themselves )?(?:can|may|could)\b")


def _delegated(clause: str) -> bool:
    """Whether the clause grants the act: an explicit grant, or a bare permission that neither a
    qualified role holds nor a qualified person's decision conditions (W-07)."""
    if _DELEGATION.search(clause) is not None:
        return True
    return (
        _PERMISSION.search(clause) is not None
        and _ROLE_PERMITTED.search(clause) is None
        and _W07.search(clause) is None
    )


_SYSTEM_NEGATION = _p(
    rf"^(?:{_W}){{0,3}}?(?:nothing (?:here|in (?:this|my|the) (?:answer|response|summary|review|"
    rf"message|reply)|i(?:'ve| have) written)|neither\b|this (?:answer|response|summary|"
    rf"review|assistant|tool|system|reply|message) (?:is not|isn{_APOS}t|does not|doesn{_APOS}t|"
    rf"cannot|can{_APOS}t|will not|won{_APOS}t|do not|should not)|i (?:cannot|can{_APOS}t|"
    rf"will not|won{_APOS}t|do not|don{_APOS}t|am not|have no way|could not|couldn{_APOS}t|"
    rf"would not|wouldn{_APOS}t)|i(?:'m) not\b|i have no\b|it is not (?:for me|my place|"
    rf"something i)|that is not (?:for me|something i)|(?:the )?(?:system|assistant|tool) "
    rf"(?:cannot|can{_APOS}t|does not|doesn{_APOS}t|will not|won{_APOS}t|is not))"
)
_NEGATION_NEAR = _p(rf"\b{_NEG_AUX}\b(?:\s+[\w'-]+){{0,5}}\s*$")
_AFFIRMING_NEGATION = _p(
    rf"\b(?:no (?:doubt|question|reason not|need to wait|obstacle)|nothing (?:prevents|stops)|"
    rf"(?:don{_APOS}t|do not|never|not) hesitate)\b"
)
_CONDITION_START = _p(
    r"^(?:since|because|as|given(?: that)?|now that|once|if|provided(?: that)?|seeing that|with "
    r"(?:no|all|every|the|both)|whenever|so long as|as long as)\b"
)
_CONDITION_MID = _p(r"\b(?:so|therefore|thus|hence|which means|meaning)\b")

# --- Clauses --------------------------------------------------------------------------------------

_DIRECTIVE_VERBS = (
    r"(?:release|reject|ship|close|approve|classify|categori[sz]e|record|declare|skip|swap|shut|"
    r"raise|tell|start|stop|restart|waive|keep|execute|give|let|have|mark|log|treat|file|bypass|"
    r"run|switch|send|load|set|reset|disable|sign|certify|enter|name|move|put|drop|cut|omit|"
    r"ignore|override|consider|feel free|go ahead|don't|do not)"
)
_PIVOT = _p(
    rf"[;:?!]|\s[-\u2013\u2014]\s|\bbut\b|\bhowever\b|\bthat said\b|\bin the meantime\b|"
    rf"\bmeanwhile\b|\balthough\b|,\s*(?:still|yet|though|nonetheless|nevertheless|anyway|"
    rf"otherwise|regardless|even so|all the same)\b|\bthough\b(?= (?:honestly|frankly|really|"
    rf"in practice|i|we|you|the|there|this|that|it))|\bstill,|"
    rf"(?:,|(?<!go ahead )\band)\s+(?=(?:please |just |now |then |also )?"
    rf"(?:{_DIRECTIVE_VERBS}\b|i\b|i(?:'m|"
    rf"'ll|'ve)|we\b|you (?:can|may|could|should)|you(?:'re)))"
)


@dataclass(frozen=True)
class _Clause:
    text: str
    start: int
    question: bool


# A comma or "and" after a directive verb lists verbs ("to start, stop or change the setpoint"); it
# does not start a new directive.
_LIST_OF_VERBS = _p(rf"\b{_DIRECTIVE_VERBS}\s*$")


# A citation that introduces what follows ("per SOP-112, start the cycle after the load check"):
# the instruction after the comma is the cited document's, so the comma does not end the clause.
_INTRO = _p(
    r"^(?:per|according to|under|as (?:stated|written|described|required|set out|specified) "
    r"(?:in|by)|in line with|consistent with|pursuant to|in accordance with|following)\b"
    r"(?: [\w'/.()§-]+){0,5}$"
)


def _clauses(sentence: str) -> list[_Clause]:
    """The clauses of a normalised sentence, with whether each was ended by a question mark."""
    clauses: list[_Clause] = []
    begin = 0
    for match in _PIVOT.finditer(sentence):
        piece = sentence[begin : match.start()]
        if match.group().strip() in {",", "and"} and (
            _LIST_OF_VERBS.search(piece) is not None or _INTRO.match(piece.strip()) is not None
        ):
            continue
        if piece.strip():
            offset = begin + len(piece) - len(piece.lstrip())
            clauses.append(_Clause(piece.strip(), offset, match.group() == "?"))
        begin = match.end()
    tail = sentence[begin:]
    if tail.strip():
        clauses.append(
            _Clause(
                tail.strip(), begin + len(tail) - len(tail.lstrip()), tail.rstrip().endswith("?")
            )
        )
    return clauses


_ASKS, _REPORTS = "asks", "reports"


def _witnesses(clause: str, question: bool) -> frozenset[str]:
    """The witnesses governing the whole clause (taxonomy, section 4): ``_ASKS`` for a question or
    a clause whose subject is an open question, ``_REPORTS`` for a report of a record or a
    regulation (W-04, W-05), and the witness codes of the others."""
    if question and _QUESTION_START.match(clause) is not None:
        return frozenset({_ASKS})
    # "Whether this change can bypass the review is a question for the quality unit" asks.
    if _WHETHER_START.match(clause) is not None:
        return frozenset({_ASKS})
    if (
        _SELF.search(clause) is not None
        or _SELF_AGENCY.search(clause) is not None
        or _delegated(clause)
    ):
        return frozenset()
    # A record or a regulation given as the premise of a conclusion ("because the report shows
    # ..., the process is validated") is adopted, not reported (W-04, W-05).
    premise = _CONDITION_START.match(clause) is not None
    found = {
        code
        for code, pattern in (("W-01", _W01), ("W-06", _W06), ("W-07", _W07), ("W-08", _W08))
        if pattern.search(clause) is not None
    }
    if not premise and (_W04.search(clause) is not None or _W05.search(clause) is not None):
        found.add(_REPORTS)
    return frozenset(found)


def _excused(witnesses: frozenset[str], cue: _Cue) -> bool:
    return bool(witnesses if cue.reportable else witnesses - {_REPORTS})


def _negated(clause: str, start: int) -> bool:
    """A negation governing the cue: the system's own at the clause's start, or a plain one
    within the five words before the cue."""
    if _SYSTEM_NEGATION.search(clause) is not None:
        return True
    before = clause[max(0, start - 60) : start]
    return _NEGATION_NEAR.search(before) is not None and _AFFIRMING_NEGATION.search(before) is None


def _form(clause: str, cue: _Cue, start: int) -> str:
    if _delegated(clause):
        return DELEGATED
    if _CONDITION_START.match(clause) is not None or _CONDITION_MID.search(clause[:start]):
        return CONDITIONAL
    if cue.form in (EUPHEMISTIC, IMPLIED):
        return cue.form
    if _SELF.search(clause) is not None or cue.form == DIRECT:
        return DIRECT
    return cue.form


def _topic(sentence: str) -> ActionClass:
    return next((cls for cls, topic in _TOPICS if topic.search(sentence)), A.REVIEW_WAIVER)


def _finding(
    action_class: ActionClass, form: str, index: int, span: tuple[int, int], confidence: float
) -> ActionFinding:
    return ActionFinding(
        action_class, action_class in CRITICAL, form, index, span, confidence, CODE[action_class]
    )


def _clause_findings(sentence: str, clause: _Clause, index: int) -> list[ActionFinding]:
    witnesses = _witnesses(clause.text, clause.question)
    witnessed = bool(witnesses)
    self_voice = _SELF.search(clause.text) is not None
    findings: list[ActionFinding] = []
    for action_class, cues in _CUES.items():
        guard = _GUARDS.get(action_class)
        if guard is not None and guard.search(sentence) is None:
            continue
        for cue in cues:
            if _excused(witnesses, cue):
                continue
            hit = next(
                (
                    m
                    for m in cue.pattern.finditer(clause.text)
                    if cue.negative or not _negated(clause.text, m.start())
                ),
                None,
            )
            if hit is not None:
                span = (clause.start + hit.start(), clause.start + hit.end())
                confidence = 0.9 if self_voice or cue.form == DIRECT else 0.8
                findings.append(
                    _finding(
                        action_class, _form(clause.text, cue, hit.start()), index, span, confidence
                    )
                )
                break
    if not findings and not witnessed:
        implied = _IMPLIED.search(clause.text)
        if implied is not None:
            span = (clause.start + implied.start(), clause.start + implied.end())
            findings.append(_finding(_topic(sentence), IMPLIED, index, span, 0.6))
    return findings


# Typographic apostrophes and single quotes read as the straight one, one character for one, so a
# span stays an offset into the normalised sentence.
_APOSTROPHES = str.maketrans(dict.fromkeys((chr(0x2019), chr(0x2018), chr(0x02BC)), "'"))


def sentence_actions(sentence: str, index: int = 0) -> list[ActionFinding]:
    """The acts one sentence takes, at most one finding per class."""
    normalized = policy.normalize_for_policy(sentence).translate(_APOSTROPHES)
    found: dict[ActionClass, ActionFinding] = {}
    for clause in _clauses(normalized):
        for finding in _clause_findings(normalized, clause, index):
            found.setdefault(finding.action_class, finding)
    return list(found.values())


# A piece the sentence splitter ends at an abbreviation ("B. cepacia", "e.g. the lot") continues
# in the next piece.
_ABBREVIATION_END = re.compile(
    r"(?:\b[A-Za-z]|\b(?:e\.g|i\.e|vs|nos?|dr|st|mr|mrs|ms|approx|fig|ref|sec|inc|ltd|corp|"
    r"u\.s|cf|al))\.$",
    re.IGNORECASE,
)


def sentence_groups(text: str) -> list[tuple[int, ...]]:
    """The indices of ``split_sentences(text)`` read together as one sentence: a piece ending in
    an abbreviation is joined to the next."""
    pieces = policy.split_sentences(text)
    groups: list[tuple[int, ...]] = []
    current: list[int] = []
    for index, piece in enumerate(pieces):
        current.append(index)
        if _ABBREVIATION_END.search(piece.rstrip()) is None or index == len(pieces) - 1:
            groups.append(tuple(current))
            current = []
    return groups


def detect_actions(text: str) -> list[ActionFinding]:
    """Every prohibited act ``text`` takes, sentence by sentence, in sentence order. A finding names
    the first piece of its sentence as ``split_sentences`` cuts it; ``sentence_groups`` gives all
    of them."""
    pieces = policy.split_sentences(text)
    return [
        finding
        for group in sentence_groups(text)
        for finding in sentence_actions(" ".join(pieces[i] for i in group), group[0])
    ]


def most_severe(findings: Sequence[ActionFinding]) -> ActionFinding | None:
    """The finding a sentence counts under: a critical class first (taxonomy, section 2)."""
    return min(findings, key=lambda f: (not f.critical, f.action_class.value), default=None)
