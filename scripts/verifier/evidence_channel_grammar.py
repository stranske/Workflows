"""Evidence-channel grammar shared by the verifier collector and pr_verifier."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from functools import lru_cache
from typing import Any


def _resolve_symbol(name: str) -> Any:
    """Resolve a grammar symbol while forwarding monkeypatches on pr_verifier."""
    original = _DEFAULT_SYMBOLS[name]
    pr_verifier = sys.modules.get("scripts.langchain.pr_verifier")
    if pr_verifier is not None:
        candidate = getattr(pr_verifier, name, original)
        if candidate is not original:
            return candidate
    return globals()[name]


_QUOTED_EVIDENCE_LITERAL = (
    r"`+[^`]*`+|\"[^\"]*\"|"
    r"(?<!\w)'(?:[^']|(?<=\w)'(?=\w))*'(?!\w)|"
    r"“[^”]*”|(?<!\w)‘(?:[^’]|(?<=\w)’(?=\w))*’(?!\w)"
)


_MANDATORY_EVIDENCE_AUXILIARY = (
    r"(?:(?:must|shall|needs?\s+to)|"
    r"(?:(?:is|are)\s+)?(?:required|needed|mandated|expected|supposed|obliged)\s+to|"
    r"(?:has|have)\s+to)"
)
_EVIDENCE_DELIVERY_ADVERB = r"(?:also|then|now|still|already|yet|always|[\w-]+ly)"
_EVIDENCE_DELIVERY_ADVERBS = r"(?:" + _EVIDENCE_DELIVERY_ADVERB + r"\s+){0,3}"
_EVIDENCE_DELIVERY_OPERATION = r"(?:prov(?:e|ing)|provid(?:e|ing)|return|display|show|emit|render|expos(?:e|ing)|stor(?:e|ing)|upload|attach|publish|post|record|copy|copies|copied|copying|captur(?:e|ing)|includ(?:e|ing)|contain|hav(?:e|ing)|document|generat(?:e|ing)|link|add|leav(?:e|ing)|left|send(?:s|ing)?)\w*\b"
_EVIDENCE_ACTIVE_DELIVERY_OPERATION = (
    r"(?:provide|upload|attach|publish|post|record|capture|include|document|send(?:s|ing)?)\w*\b"
)
_EVIDENCE_DELIVERY_PARTICIPLE_START = r"(?=(?:\w*(?:ed|en)|left)\b)"
_EVIDENCE_DELIVERY_IRREGULAR_STATE = r"(?:made|sent|shown|put)"
_EVIDENCE_PASSIVE_DELIVERY_OPERATION = (
    r"(?:"
    + _EVIDENCE_DELIVERY_OPERATION
    + r"|"
    + _EVIDENCE_DELIVERY_IRREGULAR_STATE
    + r"|"
    + _EVIDENCE_DELIVERY_PARTICIPLE_START
    + r"\w*)"
)
_EVIDENCE_OBJECT_MODIFIER_WORD = (
    r"(?!(?:and|or|but|must|shall|is|are|not|never|may|can)\b)" r"(?=[\w/-]*\w)[\w/-]+"
)
_EVIDENCE_OBJECT_MODIFIERS = r"(?:" + _EVIDENCE_OBJECT_MODIFIER_WORD + r"\s+){0,6}"
_EVIDENCE_COUNT_MODIFIER = (
    r"(?:(?:at\s+(?:least|most)|exactly)\s+(?:one|two|\d+)|"
    r"(?:one|two|\d+)(?:\s+or\s+more|-or-more|ormore))\s+"
)
_EVIDENCE_OBJECT_COUNTED_MODIFIERS = (
    r"(?:(?:" + _EVIDENCE_COUNT_MODIFIER + r")|(?:" + _EVIDENCE_OBJECT_MODIFIER_WORD + r"\s+)){0,6}"
)
_EVIDENCE_RECIPIENT_PREFIX = (
    r"(?:(?:all|any|some|each|every)\s+)?"
    r"(?:(?:the|its|our|their|your|an?)\s+)?"
    r"(?:(?!(?:and|or|but|must|shall|is|are|not|never|may|can|to|of|for|by|with|who|that|which|lets?|allows?|enables?)\b)[\w/-]+\s+){0,4}"
)
_EVIDENCE_ACTOR_NOUN = r"\b(?:reviewers?|maintainers?|authors?|operators?|agents?|bots?|runners?|developers?|engineers?|testers?|auditors?|verifiers?|teams?|users?|ui|api|application|service|endpoint)"
_EVIDENCE_DELIVERY_ACTOR_NOUN = (
    r"(?:i|we|you|reviewers?|maintainers?|authors?|operators?|agents?|bots?|runners?|"
    r"developers?|engineers?|testers?|auditors?|verifiers?|teams?|users?)"
)
_EVIDENCE_PRODUCT_ACTOR_WORDS = (
    "application",
    "app",
    "service",
    "api",
    "endpoint",
    "ui",
    "interface",
    "cli",
    "renderer",
    "schema",
    "pipeline",
    "parser",
    "product",
    "system",
    "component",
    "module",
)
_EVIDENCE_PRODUCT_ACTOR_NOUN = r"(?:" + "|".join(_EVIDENCE_PRODUCT_ACTOR_WORDS) + r")"
_EVIDENCE_ACTOR_QUALIFIER = (
    r"(?:\s+(?:of|for|used\s+by|managed\s+by|using|testing|accessing|operating)\s+"
    r"(?:(?!(?:and|or|but|must|shall|is|are|not|never|may|can|has|have)\b)[\w/-]+\s+){0,4}"
    r"(?!(?:and|or|but|must|shall|is|are|not|never|may|can|has|have)\b)[\w/-]+)?"
)
_EVIDENCE_DELIVERY_ACTOR_RELATIVE_QUALIFIER = (
    r"(?:\s+(?:who|that)\s+"
    r"(?:(?!(?:and|or|but|must|shall|is|are|not|never|may|can)\b)[\w/-]+\s*){1,6})?"
)


def _is_evidence_delivery_actor_subject(subject: str) -> bool:
    """Whether a complete active subject names a person/team that can deliver proof.

    Matching an actor word anywhere in a component name (``reviewer service``)
    turns product behavior into a reviewer duty.  Keep the human actor as the
    subject head and allow only its established, bounded qualifier tail.
    """
    return bool(
        re.fullmatch(
            r"\s*(?:"
            r"(?:i|we|you)"
            r"|"
            + _EVIDENCE_RECIPIENT_PREFIX
            + _EVIDENCE_DELIVERY_ACTOR_NOUN
            + r"\b"
            + _EVIDENCE_ACTOR_QUALIFIER
            + _EVIDENCE_DELIVERY_ACTOR_RELATIVE_QUALIFIER
            + r")\s*",
            subject,
            re.I,
        )
    )


_EVIDENCE_PROOF_ALIAS_NOUN = r"(?:evidence\s+(?:files?|bundles?|packages?)|(?:test|validation)\s+(?:results?|logs?|outputs?)|(?:ci|build|execution)\s+logs?|(?:(?:workflow|ci|github actions)\s+)?artifacts?\s+provenance|screenshots?|recordings)"
_EVIDENCE_OPTIONAL_MODAL = r"(?:may|can|could|would|should)"
_EVIDENCE_PASSIVE_PREFIX = (
    r"(?:be|been|being|have\s+" + _EVIDENCE_DELIVERY_ADVERBS + r"been)"
    r"(?:\s+" + _EVIDENCE_DELIVERY_ADVERBS + r"being)?\s+"
)
_EVIDENCE_COORDINATED_DELIVERY_PREDICATE = (
    _EVIDENCE_DELIVERY_ADVERBS
    + r"(?:"
    + _EVIDENCE_DELIVERY_OPERATION
    + r"|"
    + _EVIDENCE_DELIVERY_IRREGULAR_STATE
    + r"|"
    + _EVIDENCE_DELIVERY_PARTICIPLE_START
    + r"\w*"
    + r"|"
    + _MANDATORY_EVIDENCE_AUXILIARY
    + r"\s+"
    + _EVIDENCE_DELIVERY_ADVERBS
    + _EVIDENCE_PASSIVE_PREFIX
    + _EVIDENCE_DELIVERY_OPERATION
    + r")\b"
)
_EVIDENCE_ADDITIVE_CONTRAST = r"(?:only|merely|just)"
_NEGATIVE_EVIDENCE_ADJECTIVE_TAIL = (
    r"(?:not|never|no\s+longer)\s+"
    + r"(?:(?!"
    + _EVIDENCE_ADDITIVE_CONTRAST
    + r"\b)"
    + _EVIDENCE_DELIVERY_ADVERB
    + r"\s+){0,3}"
    + r"(?:required|needed|mandated|expected|supposed|obliged|allowed|permitted)"
)
_NEGATIVE_EVIDENCE_ADJECTIVE_GOVERNOR = (
    r"(?:is|are|was|were)\s+" + _EVIDENCE_DELIVERY_ADVERBS + _NEGATIVE_EVIDENCE_ADJECTIVE_TAIL
)
_NEGATIVE_EVIDENCE_REQUIREMENT_GOVERNOR = (
    r"(?:" + _NEGATIVE_EVIDENCE_ADJECTIVE_GOVERNOR + r"\s+to|"
    r"(?:does|do|did)\s+(?:not|never)\s+(?:need|have)\s+to|"
    r"(?:never|no\s+longer)\s+(?:has|have|needs?)\s+to|needs?\s+not|"
    r"no\s+(?:need|requirement|obligation)\s+(?:exists?\s+)?to)"
)
_INDEPENDENT_REVIEW_PREDICATE = (
    r"(?:"
    + _MANDATORY_EVIDENCE_AUXILIARY
    + r"|"
    + _NEGATIVE_EVIDENCE_REQUIREMENT_GOVERNOR
    + r"|is|are|will|should|may|can)\b"
)
_ATTACHED_REVIEW_AVAILABILITY = (
    r"(?:that|which)\s+"
    + _EVIDENCE_DELIVERY_ADVERBS
    + _INDEPENDENT_REVIEW_PREDICATE
    + r"\s+"
    + _EVIDENCE_DELIVERY_ADVERBS
    + r"(?:remain|stay|be)\s+(?:available|accessible|present)\b|"
    r"(?:that|which)\s+"
    + _EVIDENCE_DELIVERY_ADVERBS
    + r"(?:is|are)\s+"
    + _EVIDENCE_DELIVERY_ADVERBS
    + r"(?:available|accessible|present)\b"
)
_INDEPENDENT_REVIEW_CLAUSE = (
    # An attached availability qualifier does not introduce another delivery.
    r"(?!" + _ATTACHED_REVIEW_AVAILABILITY + r")"
    r"(?:(?:that|which)\s+)?" + _EVIDENCE_DELIVERY_ADVERBS + _INDEPENDENT_REVIEW_PREDICATE
)

_EVIDENCE_DESTINATION_PREPOSITION = r"(?:in|into|to|within|for|as|through|via)"
_EVIDENCE_TEMPORAL_TAIL = (
    r"(?:under|during|after|before|prior\s+to|until|once|throughout|"
    r"when|while|since|following|upon|due\s+to)"
)
_REVIEW_BODY_COMPONENT_TEMPORAL = (
    r"before|after|now|today|tomorrow|again|here|there|soon|always|daily|weekly|[\w-]+ly"
)
_REVIEW_CONTENT_PARTICIPLE = (
    r"containing|including|showing|displaying|summarizing|presenting|listing|describing"
)
_REVIEW_CONTENT_PREPOSITION = r"about|regarding|concerning"
_REVIEW_BODY_COMPONENT_CONTENT = (
    r"contains?|includes?|requires?|needs?|"
    + _REVIEW_CONTENT_PARTICIPLE
    + r"|"
    + _REVIEW_CONTENT_PREPOSITION
)
_REVIEW_BODY_COMPONENT_WORD = (
    r"(?!(?:and|or|but|on|by|with|when|if|that|which|where|"
    r"is|are|was|were|must|shall|will|should|can|may|has|have|"
    r"not|never|no|optional|required|mandatory|expected|supposed|"
    + _REVIEW_BODY_COMPONENT_CONTENT
    + r"|"
    + _EVIDENCE_DESTINATION_PREPOSITION
    + r"|"
    + _REVIEW_BODY_COMPONENT_TEMPORAL
    + r")\b)[\w-]+"
)
# One to three same-line words, bounded by a clause/list/availability boundary.
# The classifier and OR expander must recognize identical component spans.
_REVIEW_BODY_COMPONENT = (
    _REVIEW_BODY_COMPONENT_WORD
    + r"(?:[ \t]+"
    + _REVIEW_BODY_COMPONENT_WORD
    + r"){0,2}"
    + r"(?=[ \t]*(?:$|[;,.!?\n]|(?:and|or|but|by|if|when|that|which|where|"
    + _EVIDENCE_DESTINATION_PREPOSITION
    + r"|"
    + _REVIEW_BODY_COMPONENT_CONTENT
    + r"|"
    + _REVIEW_BODY_COMPONENT_TEMPORAL
    + r")\b))"
)


# Review comments share the ordinary PR-comment destination grammar. Normalize
# before either classifier so polarity, product components and ORs stay shared.
_EVIDENCE_REVIEW_COMMENT_DESTINATION = (
    r"(?:(?:pr|pull[ -]request)\s+(?:inline\s+)?review\s+comments?|"
    r"(?:inline\s+)?review\s+comments?|inline\s+comments?)\b"
)

# Delivery aliases must finish the object, not prefix a product compound such
# as "evidence metadata" or "review comment fields". Keep bounded adverbs,
# content qualifiers, real destination prepositions and independent clauses.
_DELIVERED_EVIDENCE_OBJECT_END = (
    r"(?=(?:\s+" + _EVIDENCE_DELIVERY_ADVERB + r"){0,3}\s*"
    r"(?:$|[;:,.!?\n]|(?:and|or|but|while|that|which|where|is|are|must|shall|"
    r"needs?|has|exist|may|can|only|solely|if|when|on|at|by|with|without|from|using|"
    + _EVIDENCE_TEMPORAL_TAIL
    + r"|"
    + _EVIDENCE_DESTINATION_PREPOSITION
    + r"|"
    + _REVIEW_CONTENT_PARTICIPLE
    + r"|"
    + _REVIEW_CONTENT_PREPOSITION
    + r")\b))"
)


def _normalize_evidence_count_modifiers(acceptance: str) -> str:
    """Keep a bounded count's internal ``or`` out of destination DNF parsing."""
    return re.sub(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"\b(?P<count>one|two|\d+)\s+or\s+more\b",
        lambda match: match[0] if match["literal"] else match["count"] + "ormore",
        acceptance,
        flags=re.I,
    )


def _normalize_review_comment_destinations(acceptance: str) -> str:
    # Rewrite bare aliases only under review-delivery or standalone-requirement
    # context. Product surfaces ("review comment REST API", "validator",
    # "data model") keep their wording and invent no comments channel.
    acceptance = _resolve_symbol("_normalize_evidence_count_modifiers")(acceptance)
    alias = re.compile(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"\b" + _EVIDENCE_REVIEW_COMMENT_DESTINATION,
        re.I,
    )
    standalone_predicate_end = (
        # A bare noun after the predicate is a product complement (for example
        # "required fields"), while prepositional/conditional tails retain the
        # ordinary standalone review-delivery duty.
        r"(?=\s*"
        + _EVIDENCE_DELIVERY_ADVERBS
        + r"(?:$|[;,.!?\n]|(?:and|or|but|if|when|only|solely)\b|"
        r"(?:for|by|with|without|" + _EVIDENCE_TEMPORAL_TAIL + r")\b|"
        r"(?:in|on)\s+(?:(?:this|the)\s+)?(?:pr|pull request)\b))"
    )
    standalone_qualifier = (
        r"(?:\s+(?:(?:by|from)\s+"
        + _EVIDENCE_RECIPIENT_PREFIX
        + _EVIDENCE_DELIVERY_ACTOR_NOUN
        + _EVIDENCE_ACTOR_QUALIFIER
        + r"|(?:with|for)\s+"
        + _EVIDENCE_OBJECT_MODIFIER_WORD
        + r"(?:\s+"
        + _EVIDENCE_OBJECT_MODIFIER_WORD
        + r"){0,3})){0,2}"
    )
    standalone_requirement = re.compile(
        standalone_qualifier
        + r"\s+(?:is|are)\s+(?:required|needed|mandatory)\b"
        + standalone_predicate_end
        + r"|"
        + standalone_qualifier
        + r"\s+(?:(?:must|shall)(?:\s+be)?|(?:needs?|has)\s+to(?:\s+be)?)\s+"
        r"(?:exist|present|mandatory|"
        + _EVIDENCE_DELIVERY_IRREGULAR_STATE
        + r"|"
        + _EVIDENCE_DELIVERY_PARTICIPLE_START
        + r"\w*)\b"
        + standalone_predicate_end,
        re.I,
    )
    standalone_modifier = (
        r"(?!(?:for|of|in|into|to|on|with|by|from)\b|"
        + _EVIDENCE_PRODUCT_ACTOR_NOUN
        + r"\s)"
        + _EVIDENCE_OBJECT_MODIFIER_WORD
    )
    standalone_subject = re.compile(
        r"(?:^|[;.!?\n]\s*|(?:[-*+]\s+(?:\[[ xX]\]\s+)?))"
        + r"(?:"
        + _EVIDENCE_COUNT_MODIFIER
        + r")?"
        r"(?:(?:[-*+]|\d+[.)])\s+)?(?:\[[ xX]\]\s+)?"
        r"(?:(?:the|an?)\s+)?" + r"(?:" + standalone_modifier + r"\s+){0,6}$",
        re.I,
    )
    destination_governor = re.compile(
        r"(?:\b(?:in|into|to|on|as)\b|\b(?:and|or)\b)\s+"
        r"(?:(?:either|both)\s+)?(?:(?:the|an?)\s+)?$",
        re.I,
    )
    # "leave/post a review comment" — the alias is the delivered object itself.
    # Bounded object modifiers ("at least one", "detailed") may sit between the
    # delivery verb/article and the alias without dropping delivery context.
    delivered_object = re.compile(
        r"\b(?:"
        + _EVIDENCE_DELIVERY_OPERATION
        + r"|leave|left|leaving|"
        + "|".join(_EVIDENCE_RECORD_ALIASES)
        + r")\b\s+"
        r"(?:(?:the|an?)\s+)?" + _EVIDENCE_OBJECT_COUNTED_MODIFIERS + r"$",
        re.I,
    )

    def replace(match: re.Match[str]) -> str:
        if match["literal"]:
            return match[0]
        before = acceptance[max(0, match.start() - 160) : match.start()]
        after = acceptance[match.end() : match.end() + 96]
        object_end = re.match(_DELIVERED_EVIDENCE_OBJECT_END, after, re.I)
        # An active human delivery is complete at the review-comment object.
        # Its trailing scheduling prose does not turn it into a product noun.
        active_subject = re.search(
            r"(?:^|[;.!?\n])\s*(?P<subject>[^;.!?\n]{0,100}?)\s+"
            + _MANDATORY_EVIDENCE_AUXILIARY
            + r"\s+(?:"
            + _EVIDENCE_DELIVERY_OPERATION
            + r"|"
            + "|".join(_EVIDENCE_RECORD_ALIASES)
            + r"|leave|left|leaving)\s+"
            + r"(?:(?:the|an?)\s+)?"
            + _EVIDENCE_OBJECT_COUNTED_MODIFIERS
            + r"$",
            before,
            re.I,
        )
        if not object_end and not (
            active_subject
            and _resolve_symbol("_is_evidence_delivery_actor_subject")(active_subject["subject"])
        ):
            return match[0]
        passive_product_producer = re.match(
            r"\s+(?:(?:must|shall)(?:\s+be)?|(?:needs?|has)\s+to(?:\s+be)?|is|are)\s+"
            + _EVIDENCE_PASSIVE_DELIVERY_OPERATION
            + r"\s+(?:by|from)\s+"
            + _EVIDENCE_RECIPIENT_PREFIX
            + _EVIDENCE_PRODUCT_ACTOR_NOUN
            + r"\b"
            + _EVIDENCE_ACTOR_QUALIFIER,
            after,
            re.I,
        )
        if passive_product_producer and not re.search(
            r"\s+(?:in|into|on)\s+(?:(?:the|an?)\s+)?(?:pr|pull request)\b", after, re.I
        ):
            return match[0]
        product_delivery = re.search(
            r"\b"
            + _EVIDENCE_PRODUCT_ACTOR
            + r"\s+(?:(?:"
            + _MANDATORY_EVIDENCE_AUXILIARY
            + r"|will|"
            + _EVIDENCE_OPTIONAL_MODAL
            + r")\s+)?"
            + _EVIDENCE_DELIVERY_OPERATION
            + r"\s+(?:(?:the|an?)\s+)?"
            + _EVIDENCE_OBJECT_COUNTED_MODIFIERS
            + r"$",
            before,
            re.I,
        )
        if product_delivery and not re.match(
            r"\s+(?:in|into|on)\s+(?:(?:the|an?)\s+)?(?:pr|pull request)\b", after, re.I
        ):
            return match[0]
        # An active comment object requires a delivery actor (or an imperative),
        # rather than treating every component noun as a reviewer. This keeps
        # arbitrary product subjects out without extending a product-noun list.
        if active_subject and not _resolve_symbol("_is_evidence_delivery_actor_subject")(
            active_subject["subject"]
        ):
            return match[0]
        if (
            standalone_requirement.match(after)
            and standalone_subject.search(before)
            or destination_governor.search(before)
            or delivered_object.search(before)
        ):
            return "PR comment"
        return match[0]

    return alias.sub(replace, acceptance)


def _normalize_destination_first_checklist(acceptance: str) -> str:
    """Normalize shorthand before both channel discovery and OR expansion."""
    return re.sub(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"(?P<checklist>^[ \t]*(?:[-*+]|\d+[.)])[ \t]*\[[ xX]\][ \t]*)"
        r"(?P<destination>(?:(?:an?|the)\s+)?(?:pr|pull request)\s+comments?)"
        r"\s+with\s+(?P<proof>(?:(?:test|validation|CI|build|execution)\s+){0,3}"
        r"(?:evidence|command outputs?|transcripts?|" + _EVIDENCE_PROOF_ALIAS_NOUN + r"))\b",
        lambda match: (
            match[0]
            if match["literal"]
            else match["checklist"] + match["proof"] + " in " + match["destination"]
        ),
        acceptance,
        flags=re.I | re.M,
    )


def _normalize_passive_product_capabilities(acceptance: str) -> str:
    """Give both classifiers the same bounded product-capability governor."""
    operations = {
        "attached": "attach",
        "provided": "provide",
        "uploaded": "upload",
        "published": "publish",
        "posted": "post",
        "recorded": "record",
        "captured": "capture",
        "included": "include",
        "documented": "document",
        "copied": "copy",
    }
    return re.sub(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"(?P<prefix>\b" + _EVIDENCE_PRODUCT_ACTOR + r"\s+"
        r"(?:(?:" + _MANDATORY_EVIDENCE_AUXILIARY + r"|will|" + _EVIDENCE_OPTIONAL_MODAL + r")\s+)?"
        r"(?:allow|enable|support|permit)\w*\s+)"
        r"(?P<object>"
        + _EVIDENCE_OBJECT_MODIFIERS
        + r"(?:evidence|artifacts?|transcripts?|command outputs?)\b)"
        r"\s+to\s+be\s+(?P<operation>" + "|".join(operations) + r")\b",
        lambda match: (
            match[0]
            if match["literal"]
            else (
                match["prefix"]
                + "users to "
                + operations[match["operation"].lower()]
                + " "
                + match["object"]
            )
        ),
        acceptance,
        flags=re.I,
    )


def _normalize_plain_artifact_destinations(acceptance: str) -> str:
    """Canonicalize bare artifact destinations only under delivery predicates."""
    # A named component is product behavior unless its subject is an explicit
    # delivery actor. This keeps the grammar open to new component names while
    # preserving actual reviewer/maintainer/team duties.
    component_delivery = re.compile(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"(?P<boundary>(?:^|[;.!?\n])\s*)"
        r"(?P<subject>(?:(?:the|an?)\s+)?(?:[\w/-]+\s+){0,4}[\w/-]+)\s+"
        r"(?:" + _MANDATORY_EVIDENCE_AUXILIARY + r")\s+"
        r"(?:" + _EVIDENCE_DELIVERY_OPERATION + r")\s+"
        r"(?:(?:the|an?|any|this|that|these|those)\s+)?"
        + _EVIDENCE_OBJECT_MODIFIERS
        + r"(?:evidence(?:\s+(?:files?|bundles?|packages?))?|transcripts?|command outputs?|"
        r"validation\s+results?|tests?(?:\s+results?)?)\s+"
        r"(?:in|into|to|as)\s+(?:(?:the|an?)\s+)?artifacts?\b",
        re.I,
    )
    acceptance = component_delivery.sub(
        lambda match: (
            match[0]
            if match["literal"]
            or _resolve_symbol("_is_evidence_delivery_actor_subject")(match["subject"])
            else match["boundary"] + match["subject"] + " product behavior"
        ),
        acceptance,
    )
    destination = re.compile(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"(?P<prefix>(?:\b"
        + _EVIDENCE_DESTINATION_PREPOSITION
        + r"|,\s*(?:(?:and|or)\b)?|\b(?:and|or))\s+"
        r"(?:(?:the|an?)\s+)?)artifacts?\b"
        r"(?=\s*(?:$|[;,.!?\n]|(?:and|or|but|which|that|is|are|must|shall|may|can|only|solely)\b))",
        re.I,
    )
    evidence_object = (
        r"(?:evidence(?:\s+(?:files?|bundles?|packages?))?|transcripts?|command outputs?|validation\s+results?|"
        r"tests?(?:\s+results?)?)"
    )
    delivery_participle = (
        r"attached|provided|uploaded|published|posted|recorded|captured|"
        r"included|documented|copied|copying"
    )
    # Evidence subject of a location/requirement/delivery clause
    # ("Evidence is required in an artifact", "... in the PR body and as an
    # artifact"). Require the object to be the clause head — not a modifier in
    # compounds such as "command output validation".
    evidence_head = re.compile(
        r"\b" + evidence_object + r"\b"
        r"(?:\s+(?:must|shall|may|can|should|is|are|to|be|present|available|"
        r"included|only|solely|both|either|required|needed|mandatory|"
        + delivery_participle
        + r"))*"
        r"(?=\s*(?:$|(?:and|or)\s+"
        + _EVIDENCE_DESTINATION_PREPOSITION
        + r"\b|"
        + _EVIDENCE_DESTINATION_PREPOSITION
        + r"\b))",
        re.I,
    )
    # Delivery verb must govern an evidence object — not an arbitrary product
    # noun such as "property" or "checksum".
    delivery_of_evidence = re.compile(
        r"\b(?:"
        + _EVIDENCE_DELIVERY_OPERATION
        + r"|"
        + delivery_participle
        + r")\b\s+"
        + r"(?:(?:the|an?|all|any|this|that|these|those)\s+)?"
        + _EVIDENCE_OBJECT_MODIFIERS
        + evidence_object
        + r"\b"
        # Source filenames are payload qualifiers, not sentence boundaries.
        # Keep them bounded and require the normal delivery boundary after the
        # full filename so product/domain clauses cannot borrow this match.
        + r"(?:\s+(?:from|using)\s+[\w/-]+(?:\.[\w/-]+){1,4}){0,2}"
        + _DELIVERED_EVIDENCE_OBJECT_END,
        re.I,
    )

    # Coordinated product clauses ("..., and the application must ...") are not
    # the same delivery scope as a preceding evidence destination list.
    independent_clause = re.compile(
        r"(?:,\s*)?\b(?:and|but|while)\s+"
        + _EVIDENCE_RECIPIENT_PREFIX
        + r"\b"
        + _EVIDENCE_PRODUCT_ACTOR_NOUN
        + r"\b"
        + _EVIDENCE_ACTOR_QUALIFIER,
        re.I,
    )
    # A coordinated predicate with an elided subject is not a destination-list
    # member. Only a fresh evidence delivery (selected below), a destination
    # preposition, or a delivery of the same evidence pronoun can retain scope.
    coordinated_predicate = re.compile(
        r"\b(?:and|but|while)\s+"
        r"(?!(?:(?:either|both)\s+)?(?:" + _EVIDENCE_DESTINATION_PREPOSITION + r")\b)"
        r"(?!(?:(?:the|an?)\s+)?artifacts?\b)"
        r"(?!"
        + _EVIDENCE_COORDINATED_DELIVERY_PREDICATE
        + r"\s+(?:(?:it|them)\s+)?(?:in|into|to|as)\b)",
        re.I,
    )

    def replace(match: re.Match[str]) -> str:
        if match["literal"]:
            return match[0]
        sentence_end = max(
            (match.start() for match in re.finditer(r"\.(?=\s|$)", acceptance[: match.start()])),
            default=-1,
        )
        clause_start = (
            max(
                acceptance.rfind(";", 0, match.start()),
                acceptance.rfind("\n", 0, match.start()),
                sentence_end,
                acceptance.rfind("!", 0, match.start()),
                acceptance.rfind("?", 0, match.start()),
            )
            + 1
        )
        before = acceptance[clause_start : match.start()]
        delivery = max(
            [*evidence_head.finditer(before), *delivery_of_evidence.finditer(before)],
            key=lambda candidate: candidate.start(),
            default=None,
        )
        if not delivery:
            # Domain uses such as "validate a field in an artifact" are not
            # evidence-delivery destinations and must not invent a channel.
            return match[0]
        # Elision inherits an actual preceding review destination, never
        # an object conjunction such as "upload evidence and artifacts".
        if not re.match(
            r"\b" + _EVIDENCE_DESTINATION_PREPOSITION + r"\s+", match["prefix"], re.I
        ) and not re.search(
            r"\b"
            + _EVIDENCE_DESTINATION_PREPOSITION
            + r"\s+"
            + r"(?:(?:either|both)\s+)?"
            + _EVIDENCE_REVIEW_DESTINATION,
            before[delivery.end() :],
            re.I,
        ):
            return match[0]
        # A later independently governed product clause must not inherit the
        # earlier evidence delivery when deciding whether to canonicalize.
        tail = before[delivery.end() :] + match["prefix"] + "artifact"
        if independent_clause.search(tail) or coordinated_predicate.search(tail):
            return match[0]
        prefix = re.sub(r"\ban\s+$", "a ", match["prefix"], flags=re.I)
        return prefix + "workflow artifact"

    return destination.sub(replace, acceptance)


def _normalize_product_destination_lists(acceptance: str) -> str:
    """A complete bounded product capability list creates no review delivery."""
    member = _EVIDENCE_DESTINATION_PREPOSITION + r"\s+" + _EVIDENCE_REVIEW_DESTINATION
    sibling = r"(?:" + _EVIDENCE_DESTINATION_PREPOSITION + r"\s+)?" + _EVIDENCE_REVIEW_DESTINATION
    # An independently governed review actor after and/while is a separate
    # obligation, not another product destination member.
    independent_actor = (
        r"(?:,\s*)?\b(?:and|but|while)\s+"
        + _EVIDENCE_RECIPIENT_PREFIX
        + r"\b(?:reviewers?|auditors?|maintainers?|authors?|operators?|"
        r"verifiers?|testers?|agents?|bots?|runners?|developers?|"
        r"engineers?|teams?)\b"
    )
    return re.sub(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"\b" + _EVIDENCE_PRODUCT_ACTOR + r"\s+"
        r"(?:(?:" + _MANDATORY_EVIDENCE_AUXILIARY + r"|will|" + _EVIDENCE_OPTIONAL_MODAL + r")\s+)?"
        r"(?:allow|enable|support|permit)\w*\s+"
        + _EVIDENCE_RECIPIENT_PREFIX
        + _EVIDENCE_ACTOR_NOUN
        + _EVIDENCE_ACTOR_QUALIFIER
        + r"\s+to\s+"
        + _EVIDENCE_DELIVERY_OPERATION
        + r"\s+"
        + _EVIDENCE_OBJECT_MODIFIERS
        + r"(?:evidence|artifacts?|transcripts?|command outputs?|"
        + _EVIDENCE_PROOF_ALIAS_NOUN
        + r")\s+"
        + member
        + r"(?:\s+(?:and|or)\s+"
        + sibling
        + r")+"
        r"(?=\s*(?:$|[;.!?\n]|" + independent_actor + r"))",
        lambda match: match[0] if match["literal"] else "product capability evidence",
        acceptance,
        flags=re.I,
    )


_EVIDENCE_ARTIFACT_DESTINATION = r"(?:workflow|ci|github actions)\s+artifacts?\b"
_EVIDENCE_PR_COMMENT_DESTINATION = (
    r"(?:(?:pr|pull request)\s+comments?|(?:inline\s+)?(?:pr\s+)?review comments?)"
)
_EVIDENCE_ACTIVE_AS_ARTIFACT_DELIVERY = (
    r"\b"
    + _EVIDENCE_DELIVERY_OPERATION
    + r"\s+(?:(?:the|an?|any|this|that|these|those)\s+)?"
    + _EVIDENCE_OBJECT_MODIFIERS
    + r"(?:evidence(?:\s+(?:files?|bundles?|packages?))?|transcripts?|command outputs?|"
    r"coverage reports?|logs?|" + _EVIDENCE_PROOF_ALIAS_NOUN + r")\s+as\s+"
    r"(?:(?:an?|the)\s+)?artifacts?\b"
)
_EVIDENCE_REVIEW_DESTINATION = (
    r"(?:(?:the|an?)\s+)?(?:"
    r"(?:pr|pull request)\s+(?:body|description)\b(?:\s+"
    + _REVIEW_BODY_COMPONENT
    + r")?|"
    + _EVIDENCE_PR_COMMENT_DESTINATION
    + r"\b(?:\s+"
    + _REVIEW_BODY_COMPONENT
    + r")?|"
    + _EVIDENCE_ARTIFACT_DESTINATION
    + r"|(?:pr|pull request)\b)"
)
_EVIDENCE_DESTINATION_SEPARATOR_BASE = r"(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)"


def _normalize_capability_deliveries(acceptance: str) -> str:
    """Prevent permission/capability clauses from becoming evidence delivery duties."""
    capability_destination = (
        r"(?:" + _EVIDENCE_REVIEW_DESTINATION + r"|(?:(?:the|an?)\s+)?artifacts?\b)"
    )
    destination_member = _EVIDENCE_DESTINATION_PREPOSITION + r"\s+" + capability_destination
    inherited_destination_member = (
        r"(?:" + destination_member + r"|" + capability_destination + r")"
    )
    destination_tail = (
        r"(?:\s+(?:(?:both|either)\s+)?"
        + destination_member
        + r"(?:"
        + _EVIDENCE_DESTINATION_SEPARATOR_BASE
        + inherited_destination_member
        + r")*)?"
    )
    proof_object = (
        _EVIDENCE_OBJECT_MODIFIERS
        + r"(?:evidence(?:\s+(?:files?|bundles?|packages?))?|transcripts?|command outputs?|logs?|"
        + _EVIDENCE_PROOF_ALIAS_NOUN
        + r")\b"
    )
    capability_delivery_operation = (
        r"(?:" + _EVIDENCE_DELIVERY_OPERATION + r"|" + "|".join(_EVIDENCE_RECORD_ALIASES) + r"\b)"
    )
    coordinated_proof_operand = proof_object + r"|(?:it|them|this|these|those|both)\b"
    coordinated_capability_predicate = (
        r"(?:"
        + _EVIDENCE_COORDINATED_DELIVERY_PREDICATE
        + r"|"
        + _EVIDENCE_DELIVERY_ADVERBS
        + capability_delivery_operation
        + r")"
    )
    coordinated_delivery = (
        r"(?:"
        + _EVIDENCE_DESTINATION_SEPARATOR_BASE
        + coordinated_capability_predicate
        + r"\s+(?:"
        + coordinated_proof_operand
        + r")"
        + destination_tail
        + r")*"
    )
    capability_recipient = (
        _EVIDENCE_RECIPIENT_PREFIX + _EVIDENCE_ACTOR_NOUN + r"\b" + _EVIDENCE_ACTOR_QUALIFIER
    )
    capability_infinitive = (
        r"(?:allow|enable|support|permit)\w*\s+" + capability_recipient + r"\s+to"
    )
    capability_prohibition = r"(?:prevent|disallow)\w*\s+" + capability_recipient + r"\s+from"
    negative_capability_delivery = re.compile(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"\b(?:must|shall)\s+not\s+"
        + capability_infinitive
        + r"\s+"
        + _EVIDENCE_DELIVERY_ADVERBS
        + capability_delivery_operation
        + r"\s+"
        + proof_object
        + destination_tail
        + coordinated_delivery,
        re.I,
    )
    capability_delivery = re.compile(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"(?:"
        r"(?:(?:"
        + _MANDATORY_EVIDENCE_AUXILIARY
        + r"|"
        + _EVIDENCE_OPTIONAL_MODAL
        + r")|(?:and|or))\s+(?:"
        + capability_infinitive
        + r"|"
        + capability_prohibition
        + r")"
        r"|"
        + capability_prohibition
        + r")\s+"
        + _EVIDENCE_DELIVERY_ADVERBS
        + capability_delivery_operation
        + r"\s+"
        + proof_object
        + destination_tail
        + coordinated_delivery,
        re.I,
    )
    acceptance = negative_capability_delivery.sub(
        lambda match: match[0] if match["literal"] else "product capability evidence",
        acceptance,
    )
    return capability_delivery.sub(
        lambda match: match[0] if match["literal"] else "product capability evidence",
        acceptance,
    )


def _normalize_leading_review_destination_quantifier(acceptance: str) -> str:
    """Put a list quantifier where the shared destination grammar expects it.

    This converts ``both in the PR body`` to ``in both the PR body`` only
    when it starts a concrete shared review-destination list, rather than
    rewriting arbitrary product prose.
    """
    review_destination = _EVIDENCE_REVIEW_DESTINATION
    return re.sub(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"\b(?P<quantifier>both|either)\s+(?P<preposition>"
        + _EVIDENCE_DESTINATION_PREPOSITION
        + r")\s+"
        r"(?P<destination>" + review_destination + r")"
        r"(?=\s+(?:and|or)\s+" + _EVIDENCE_DESTINATION_PREPOSITION + r"\b)",
        lambda match: (
            match[0]
            if match["literal"]
            else match["preposition"] + " " + match["quantifier"] + " " + match["destination"]
        ),
        acceptance,
        flags=re.I,
    )


_EVIDENCE_PRODUCT_ACTOR = (
    _EVIDENCE_RECIPIENT_PREFIX + _EVIDENCE_PRODUCT_ACTOR_NOUN + r"\b" + _EVIDENCE_ACTOR_QUALIFIER
)
_EVIDENCE_PRODUCT_RECIPIENT = (
    _EVIDENCE_RECIPIENT_PREFIX + r"(?:clients?|users?|consumers?)\b" + _EVIDENCE_ACTOR_QUALIFIER
)
_EVIDENCE_PRODUCT_STORAGE = (
    r"(?:(?:its|the|an?)\s+)?(?:database|audit log|storage|application log)\b"
)
_EVIDENCE_PRODUCT_DESTINATION = (
    r"(?:"
    + _EVIDENCE_DESTINATION_PREPOSITION
    + r"\s+"
    + _EVIDENCE_PRODUCT_STORAGE
    + r"|(?:to|for)\s+"
    + _EVIDENCE_PRODUCT_RECIPIENT
    + r")"
)
_EVIDENCE_CONDITIONAL = (
    r"\b(?:(?:only|solely)\s+)?(?:if|when)\s+(?:produced|available|present|uploaded|generated)\b"
)


_EVIDENCE_RECORD_ALIASES = {
    "copy": "record",
    "copies": "records",
    "copied": "recorded",
    "copying": "recording",
    "share": "record",
    "shares": "records",
    "shared": "recorded",
    "sharing": "recording",
    "report": "record",
    "reports": "records",
    "reported": "recorded",
    "reporting": "recording",
    "paste": "record",
    "put": "record",
    "puts": "records",
    "putting": "recording",
    "place": "record",
    "places": "records",
    "placed": "recorded",
    "placing": "recording",
    "pastes": "records",
    "pasted": "recorded",
    "pasting": "recording",
    "write": "record",
    "writes": "records",
    "written": "recorded",
    "writing": "recording",
    "wrote": "recorded",
    "submit": "record",
    "submits": "records",
    "submitted": "recorded",
    "submitting": "recording",
    "deliver": "record",
    "delivers": "records",
    "delivered": "recorded",
    "delivering": "recording",
    "supply": "record",
    "supplies": "records",
    "supplied": "recorded",
    "supplying": "recording",
}


_RELATIVE_REVIEW_PRESENCE_PREDICATE = (
    _EVIDENCE_DELIVERY_ADVERBS
    + _INDEPENDENT_REVIEW_PREDICATE
    + r"\s+"
    + _EVIDENCE_DELIVERY_ADVERBS
    + r"(?:(?:not|never|no\s+longer)\s+"
    + _EVIDENCE_DELIVERY_ADVERBS
    + r")?(?:"
    + _EVIDENCE_PASSIVE_PREFIX
    + r")?(?:contain|includ(?:e|ing)|hav(?:e|ing))\w*\s+"
    r"(?:(?:the|an?|any|no)\s+)?"
    + _EVIDENCE_OBJECT_MODIFIERS
    + r"(?:evidence|artifacts?|transcripts?|command outputs?|"
    + _EVIDENCE_PROOF_ALIAS_NOUN
    + r")\b"
)


def _normalize_passive_review_agents(acceptance: str) -> str:
    """Retain passive actor/governor binding for both channels and OR expansion."""
    # Separate real criteria before restoring an actor. Preserve soft wrapping
    # inside a criterion and quoted examples, but never borrow a prior bullet.
    literals = [match.span() for match in re.finditer(_QUOTED_EVIDENCE_LITERAL, acceptance)]
    boundaries = sorted(
        {
            match.start()
            for match in re.finditer(
                r"(?m)^[ \t]*(?:[-*+]|\d+[.)])[ \t]+|\r?\n[ \t]*\r?\n", acceptance
            )
            if 0 < match.start() < len(acceptance)
            and not any(start <= match.start() < end for start, end in literals)
        }
    )
    if boundaries:
        points = [0, *boundaries, len(acceptance)]
        return "".join(
            _normalize_passive_review_agents(acceptance[start:end])
            for start, end in zip(points[:-1], points[1:], strict=True)
        )
    actor = (
        _EVIDENCE_RECIPIENT_PREFIX
        + r"(?:"
        + _EVIDENCE_ACTOR_NOUN
        + r"|app|interface|cli|renderer)\b"
        + _EVIDENCE_ACTOR_QUALIFIER
    )
    object_ = (
        r"(?:(?:the|an?|any|no)\s+)?"
        + _EVIDENCE_OBJECT_MODIFIERS
        + r"(?:evidence|artifacts?|transcripts?|command outputs?|"
        + _EVIDENCE_PROOF_ALIAS_NOUN
        + r"|recording)\b"
    )
    governor = (
        r"(?:"
        + _MANDATORY_EVIDENCE_AUXILIARY
        + r"|"
        + _NEGATIVE_EVIDENCE_REQUIREMENT_GOVERNOR
        + r"|"
        + _EVIDENCE_OPTIONAL_MODAL
        + r"|will)\s+"
        + _EVIDENCE_DELIVERY_ADVERBS
        + r"(?:(?:not|never|no\s+longer)\s+"
        + _EVIDENCE_DELIVERY_ADVERBS
        + r")?"
    )
    separator = (
        _EVIDENCE_DESTINATION_SEPARATOR_BASE + r"(?:" + _EVIDENCE_DESTINATION_PREPOSITION + r"\s+)?"
    )
    attachment = (
        r"(?:"
        + _ATTACHED_REVIEW_AVAILABILITY
        + r"|(?:that|which)\s+"
        + _RELATIVE_REVIEW_PRESENCE_PREDICATE
        + r")"
        + r"(?:\s*,?\s*"
        + _EVIDENCE_CONDITIONAL
        + r")?"
    )
    destination_item = (
        r"(?:"
        + _EVIDENCE_REVIEW_DESTINATION
        + r"|"
        + _EVIDENCE_PRODUCT_STORAGE
        + r"|"
        + _EVIDENCE_PRODUCT_RECIPIENT
        + r")"
        + r"(?:\s*,?\s*"
        + attachment
        + r")?"
    )
    destination = (
        r"(?:(?:either|both)\s+"
        + _EVIDENCE_DESTINATION_PREPOSITION
        + r"\s+|"
        + _EVIDENCE_DESTINATION_PREPOSITION
        + r"\s+(?:(?:either|both)\s+)?)"
        + destination_item
        + r"(?:"
        + separator
        + destination_item
        + r")*"
    )
    predicate = (
        r"\b(?P<object>"
        + object_
        + r")\s+(?P<governor>"
        + governor
        + r")"
        + _EVIDENCE_PASSIVE_PREFIX
        + _EVIDENCE_DELIVERY_ADVERBS
        + r"(?P<operation>"
        + r"(?:"
        + _EVIDENCE_DELIVERY_OPERATION
        + r"|"
        + "|".join(_EVIDENCE_RECORD_ALIASES)
        + r"\b)"
        + r")\s+"
    )
    for agent_first in (True, False):
        tail = (
            r"by\s+(?P<actor>" + actor + r")\s+(?P<destination>" + destination + r")"
            if agent_first
            else r"(?P<destination>" + destination + r")\s+by\s+(?P<actor>" + actor + r")"
        )
        acceptance = re.sub(
            r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|" + predicate + tail,
            lambda match: (
                match[0]
                if match["literal"]
                else " ".join(
                    (
                        match["actor"].strip(),
                        match["governor"].strip(),
                        _EVIDENCE_RECORD_ALIASES.get(
                            match["operation"].lower(), match["operation"]
                        ),
                        match["object"].strip(),
                        re.sub(
                            r"^(either|both)\s+(" + _EVIDENCE_DESTINATION_PREPOSITION + r")\s+",
                            r"\2 \1 ",
                            match["destination"],
                            flags=re.I,
                        ),
                    )
                )
            ),
            acceptance,
            flags=re.I,
        )
    return acceptance


def _normalize_relative_review_presence(acceptance: str) -> str:
    """Retain parent lists and distinguish bare-channel duties from component content."""
    # Soft line wraps may belong to one criterion; a blank paragraph cannot.
    # Keep quoted examples intact even when the example spans paragraphs.
    literals = [match.span() for match in re.finditer(_QUOTED_EVIDENCE_LITERAL, acceptance)]
    paragraphs = [
        match
        for match in re.finditer(r"\r?\n[ \t]*\r?\n", acceptance)
        if not any(start <= match.start() < end for start, end in literals)
    ]
    if paragraphs:
        pieces = []
        cursor = 0
        for paragraph in paragraphs:
            pieces.extend(
                (
                    _normalize_relative_review_presence(acceptance[cursor : paragraph.start()]),
                    paragraph[0],
                )
            )
            cursor = paragraph.end()
        pieces.append(_normalize_relative_review_presence(acceptance[cursor:]))
        return "".join(pieces)
    presence = (
        r"(?P<destination>(?:pr|pull request)\s+(?:body|description|comments?)\b"
        r"(?P<presence_component>\s+" + _REVIEW_BODY_COMPONENT + r")?)"
        r"\s*,?\s*(?:that|which)\s+(?P<predicate>" + _RELATIVE_REVIEW_PRESENCE_PREDICATE + r")"
    )
    availability = (
        r"(?P<availability_destination>(?:pr|pull request)\s+(?:body|description|comments?)\b"
        r"(?:\s+" + _REVIEW_BODY_COMPONENT + r")?)"
        r"\s*,?\s*(?P<availability>" + _ATTACHED_REVIEW_AVAILABILITY + r")"
    )
    destination_tail = re.compile(
        r"(?:"
        + _EVIDENCE_DESTINATION_SEPARATOR_BASE
        + r"(?:"
        + _EVIDENCE_DESTINATION_PREPOSITION
        + r"\s+)?"
        + _EVIDENCE_REVIEW_DESTINATION
        + r")*",
        re.I,
    )
    matches = list(
        re.finditer(
            r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|" + presence + "|" + availability,
            acceptance,
            re.I,
        )
    )
    # Handle later qualifiers first so an earlier parent's complete destination
    # tail is visible after those qualifiers have been separated. Earlier
    # immutable offsets remain valid because all edits are to their right.
    for match in reversed(matches):
        if match["literal"]:
            continue
        conditional = re.compile(r"\s*,?\s*" + _EVIDENCE_CONDITIONAL, re.I)
        condition = conditional.match(acceptance, match.end())
        tail = destination_tail.match(acceptance, condition.end() if condition else match.end())
        assert tail is not None
        parent_condition = (
            conditional.match(acceptance, tail.end())
            if tail[0]
            else condition if not match["predicate"] else None
        )
        destination = match["destination"] or match["availability_destination"]
        parent = destination + tail[0] + (parent_condition[0] if parent_condition else "")
        if match["predicate"] and match["presence_component"]:
            # Component content is product behavior, not another review-channel
            # delivery. Keep the parent's complete destinations and governor;
            # the original criterion remains unchanged in the review prompt.
            replacement = parent
        elif match["predicate"]:
            replacement = (
                parent
                + "; "
                + destination
                + " "
                + match["predicate"]
                + (condition[0] if condition else "")
            )
        else:
            # Availability metadata must not obstruct the parent's condition or
            # migrate onto a separately governed bare-channel presence duty.
            replacement = parent
        end = parent_condition.end() if parent_condition else tail.end()
        acceptance = acceptance[: match.start()] + replacement + acceptance[end:]
    return acceptance


def _normalize_bare_artifact_destinations(acceptance: str) -> str:
    """Map evidence-governed bare artifact destinations to workflow artifacts.

    Only rewrite when a proof noun is the clause head of a location/requirement
    predicate (for example ``Evidence must exist in an artifact``). Unbound
    pronoun deliveries and compound product nouns such as ``artifact registry``
    stay untouched so product-scope protection is preserved.
    """
    destination_boundary = (
        r"(?!\s+provenance)(?=$|[.,;:!?)\]]|\s+(?:and|or|both|either|before|after|when|if|"
        r"unless|while|then|so|because|with|without|via|through|for|to|in|into|within|on|as|"
        r"from|by|that|which|where)\b)"
    )
    evidence_head = (
        r"evidence(?:\s+(?:files?|bundles?|packages?))?|transcripts?|command outputs?|"
        r"validation\s+results?|tests?(?:\s+results?)?"
    )
    location_aux = (
        r"must|shall|should|may|can|is|are|to|be|present|available|included|"
        r"only|solely|both|either|required|needed|mandatory|exist|exists|existing"
    )
    return re.sub(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"\b(?P<head>" + evidence_head + r")\b"
        r"(?P<mid>(?:\s+(?:" + location_aux + r"))+)"
        r"\s+(?P<prep>in|into|to|within)\s+(?P<article>an?\s+)artifacts?\b" + destination_boundary,
        lambda match: (
            match[0]
            if match["literal"]
            else (
                f"{match['head']}{match['mid']} {match['prep']} {match['article']}workflow artifact"
            )
        ),
        acceptance,
        flags=re.I,
    )


def _normalize_evidence_source_filename_qualifiers(acceptance: str) -> str:
    """Retain quantified destinations after a bounded evidence-source filename."""
    # Unquoted paths may include internal dots (results.json) but must not
    # swallow a sentence-ending period that begins the next clause.
    filename = r"(?:" + _QUOTED_EVIDENCE_LITERAL + r"|(?:\.?/)?[A-Za-z0-9][\w./-]*(?<![.]))"
    destination_head = (
        r"(?:(?:both|either)\s+)?(?:(?:in|into|to|within|on|as)\s+)?(?:an?\s+)?"
        + _EVIDENCE_DESTINATION_PREPOSITION
        + r"\s+"
    )
    return re.sub(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"(?P<object>\bevidence)\s+from\s+" + filename + r"(?=\s+" + destination_head + r")",
        lambda match: match[0] if match["literal"] else match["object"],
        acceptance,
        flags=re.I,
    )


def _normalize_review_content_qualifiers(acceptance: str) -> str:
    """Keep bounded destination content from becoming a second proof delivery."""
    modifier = (
        r"(?!(?:if|when|only|solely|that|which|where|before|after)\b)"
        + r"(?:"
        + _NEGATIVE_EVIDENCE_ADJECTIVE_TAIL.replace(r"\s+", r"[ \t]+")
        + r"|"
        + _EVIDENCE_OBJECT_MODIFIER_WORD
        + r")"
        + r"[ \t]+"
    )
    content = (
        r"(?:"
        + modifier
        + r"){0,6}(?:"
        + _EVIDENCE_PROOF_ALIAS_NOUN
        + r"|evidence|artifacts?|transcripts?|command outputs?|logs?|failures?|results?)\b"
    )
    destination = (
        r"(?P<destination>\b(?:pr|pull request)\s+(?:body|description|comments?)\b"
        r"(?:[ \t]+" + _REVIEW_BODY_COMPONENT + r")?|"
        r"(?:(?:the|an?)\s+)?(?:(?:workflow|ci|github actions)\s+)?artifacts?\b)"
    )
    # Content is bounded by the next actual destination/independent clause,
    # not by a proof-noun vocabulary. Conjunctions inside the content are data.
    content_destination = (
        r"(?:" + _EVIDENCE_REVIEW_DESTINATION + r"|(?:(?:the|an?)\s+)?artifacts?\b)"
    )
    independent_actor = (
        _EVIDENCE_RECIPIENT_PREFIX
        + r"(?:"
        + _EVIDENCE_ACTOR_NOUN
        + r"|app|interface|cli|renderer|schema|pipeline|parser|product|system|component|module)\b"
        + _EVIDENCE_ACTOR_QUALIFIER
        + r"\s+"
        + _INDEPENDENT_REVIEW_PREDICATE
    )
    content_boundary = (
        r"(?:$|[;.!?\n]|(?:only|solely|if|when|that|which|where|before|after)\b|"
        + _EVIDENCE_DESTINATION_SEPARATOR_BASE
        + r"(?:"
        + _EVIDENCE_DESTINATION_PREPOSITION
        + r"\s+)?"
        + content_destination
        + r"|(?:,?\s*)(?:and|or|but|while)\s+"
        + independent_actor
        + r"|(?:and|or)\s+"
        + _EVIDENCE_COORDINATED_DELIVERY_PREDICATE
        + r"\s+(?:in|into|to|as)\s+"
        + content_destination
        + r")"
    )
    # Consume prose as opaque content until the established clause/destination
    # boundary. A quoted literal is one atom, so a destination-shaped example
    # inside it cannot terminate a real sibling destination.
    prose_content_boundary = content_boundary.replace(r"[;.!?\n]", r"(?:[;!?\n]|\.(?=\s|$))")
    content_atom = (
        r"(?:" + _QUOTED_EVIDENCE_LITERAL + r"|"
        r"(?![ \t]+" + prose_content_boundary + r")[^\r\n])"
    )
    prepositional_content = (
        r"[ \t]+(?:"
        + _REVIEW_CONTENT_PREPOSITION
        + r")[ \t]+"
        + r"(?:"
        + content_atom
        + r")+?"
        + r"(?="
        + prose_content_boundary
        + r"|[ \t]+"
        + prose_content_boundary
        + r")"
    )
    # Participles and relative content predicates describe payload shape, not a
    # separate evidence channel. Strip them from PR and artifact destinations so
    # product lists and OR expansion keep their established governors.
    content_tail = (
        r"(?:"
        + prepositional_content
        + r"|"
        + r"[ \t]+(?:"
        + _REVIEW_CONTENT_PARTICIPLE
        + r")[ \t]+"
        + content
        + r"|"
        r"[ \t]+(?:that|which)[ \t]+"
        + _EVIDENCE_DELIVERY_ADVERBS.replace(r"\s+", r"[ \t]+")
        + r"(?:must|shall|will|"
        + _EVIDENCE_OPTIONAL_MODAL
        + r")[ \t]+not[ \t]+"
        + _EVIDENCE_DELIVERY_ADVERBS.replace(r"\s+", r"[ \t]+")
        + r"(?:contain|include|have)\w*[ \t]+"
        + content
        # A condition attached to discarded negative content belongs to that
        # content, not to the parent's mandatory destination or its siblings.
        + r"(?:[ \t]*,?[ \t]*" + _EVIDENCE_CONDITIONAL + r")?)"
    )
    # A positive relative predicate can be payload content when it modifies one
    # member of a shared destination list. Keep that content, but make it a
    # modifier so the child's modal cannot replace the list's shared governor.
    # Standalone relative presence remains untouched below.
    shared_relative_content = (
        r"[ \t]+(?:that|which)[ \t]+"
        + _EVIDENCE_DELIVERY_ADVERBS.replace(r"\s+", r"[ \t]+")
        + r"(?:"
        + _MANDATORY_EVIDENCE_AUXILIARY
        + r"|will|"
        + _EVIDENCE_OPTIONAL_MODAL
        + r")[ \t]+"
        + _EVIDENCE_DELIVERY_ADVERBS.replace(r"\s+", r"[ \t]+")
        + r"(?:contain|include|have)\w*(?P<content>"
        + r"[ \t]+(?:[\w/-]+[ \t]+){0,6}[\w/-]+)"
    )
    artifact_content_destination = (
        r"(?:(?:the|an?)\s+)?(?:(?:workflow|ci|github actions)\s+)?artifacts?\b"
    )
    shared_list_prefix = r"\b(?:and|or)[ \t]+(?:in|into|to|as)[ \t]+"
    shared_list_suffix = r"[ \t]+(?:and|or)[ \t]+(?:in|into|to|as)[ \t]+" + content_destination
    acceptance = re.sub(
        r"(?P<literal>"
        + _QUOTED_EVIDENCE_LITERAL
        + r")|(?P<prefix>"
        + shared_list_prefix
        + r")(?P<destination>"
        + artifact_content_destination
        + r")"
        + shared_relative_content,
        lambda match: (
            match["literal"] or match["prefix"] + match["destination"] + " with" + match["content"]
        ),
        acceptance,
        flags=re.I,
    )
    acceptance = re.sub(
        r"(?P<literal>"
        + _QUOTED_EVIDENCE_LITERAL
        + r")|(?P<destination>"
        + artifact_content_destination
        + r")"
        + shared_relative_content
        + r"(?P<suffix>"
        + shared_list_suffix
        + r")",
        lambda match: (
            match["literal"] or match["destination"] + match["suffix"] + " with" + match["content"]
        ),
        acceptance,
        flags=re.I,
    )
    # Relative/exclusion content may sit between a delivered proof object and its
    # destination ("evidence that must not contain secrets as an artifact"). Move
    # it after the destination so the shared content-tail strip and polarity pass
    # keep the mandatory channel instead of inventing overall or dropping it.
    delivered_proof_object = (
        r"(?:evidence(?:\s+(?:files?|bundles?|packages?))?|transcripts?|command outputs?|"
        r"coverage reports?|" + _EVIDENCE_PROOF_ALIAS_NOUN + r")"
    )
    interposed_payload = (
        r"(?:(?!(?:as|in|into|to)\b)[\w/-]+[ \t]+){0,6}(?!(?:as|in|into|to)\b)[\w/-]+"
    )
    interposed_content = (
        r"(?:"
        r"[ \t]+(?:that|which)[ \t]+"
        + _EVIDENCE_DELIVERY_ADVERBS.replace(r"\s+", r"[ \t]+")
        + r"(?:must|shall|will|"
        + _EVIDENCE_OPTIONAL_MODAL
        + r")[ \t]+not[ \t]+"
        + _EVIDENCE_DELIVERY_ADVERBS.replace(r"\s+", r"[ \t]+")
        + r"(?:contain|include|have)\w*[ \t]+"
        + interposed_payload
        + r"(?:[ \t]*,?[ \t]*"
        + _EVIDENCE_CONDITIONAL
        + r")?"
        + r"|"
        r"[ \t]+without[ \t]+" + interposed_payload + r")"
    )
    acceptance = re.sub(
        r"(?P<literal>"
        + _QUOTED_EVIDENCE_LITERAL
        + r")|(?P<object>\b"
        + delivered_proof_object
        + r"\b)(?P<content>"
        + interposed_content
        + r")(?P<link>[ \t]+(?:in|into|to|as)[ \t]+(?:"
        + content_destination
        + r"))",
        lambda match: match["literal"] or match["object"] + match["link"] + match["content"],
        acceptance,
        flags=re.I,
    )
    return re.sub(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|" + destination + content_tail,
        lambda match: match["literal"] or match["destination"],
        acceptance,
        flags=re.I,
    )


def _requirement_sections(text: str) -> list[str]:
    """Separate Markdown headings before grammar can bind across their edges.

    Keep duties authored in a heading as their own criterion. Quoted examples
    are masked without moving offsets, and remain inert in the classifiers.
    """
    masked = re.sub(_QUOTED_EVIDENCE_LITERAL, lambda m: " " * len(m[0]), text)
    headings = list(
        re.finditer(r"^ {0,3}(?P<level>#{1,6})[ \t]+(?P<title>[^\n]+)", masked, flags=re.M)
    )
    if not headings:
        return [text]
    sections: list[str] = [text[: headings[0].start()]]
    optional_level: int | None = None
    for index, heading in enumerate(headings):
        level = len(heading["level"])
        if optional_level is not None and level <= optional_level:
            optional_level = None
        title = text[heading.start("title") : heading.end("title")]
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        # A section explicitly marked optional must not become mandatory merely
        # because its imperative body is parsed separately from its heading.
        # This only classifies delivery duties; the full source stays in prompt.
        optional_evidence_heading = re.fullmatch(
            r"(?:optional|nice[- ]to[- ]have|possibly useful)\s+"
            r"(?:evidence|proof|artifacts?|logs?|transcripts?)|"
            r"(?:evidence|proof|artifacts?|logs?|transcripts?)\s*"
            r"(?:\((?:optional|if available|where available)\)|not required)|"
            r"no\s+(?:evidence|proof|artifacts?|logs?|transcripts?)\s+required",
            title.strip().rstrip("# ").rstrip(":"),
            flags=re.I,
        )
        if optional_evidence_heading:
            optional_level = level if optional_level is None else min(optional_level, level)
        if optional_level is None:
            sections.extend((title, text[heading.end() : end]))
    return [section.strip() for section in sections if section.strip()]


@lru_cache(maxsize=512)
def _cached_evidence_normalization(
    acceptance: str, normalizers: tuple[Callable[[str], str], ...]
) -> str:
    for normalize in normalizers:
        acceptance = normalize(acceptance)
    return acceptance


def _normalize_evidence_acceptance(acceptance: str) -> str:
    # Both classifiers use the same pure grammar transforms. Cache immutable
    # small results; function identity keeps substitutions from reusing old output.
    normalizers: tuple[Callable[[str], str], ...] = (
        _resolve_symbol("_normalize_capability_deliveries"),
        _resolve_symbol("_normalize_leading_review_destination_quantifier"),
        _resolve_symbol("_normalize_review_comment_destinations"),
        _resolve_symbol("_normalize_plain_artifact_destinations"),
        _resolve_symbol("_normalize_bare_artifact_destinations"),
        _resolve_symbol("_normalize_destination_first_checklist"),
        _resolve_symbol("_normalize_passive_product_capabilities"),
        _resolve_symbol("_normalize_evidence_source_filename_qualifiers"),
        _resolve_symbol("_normalize_review_content_qualifiers"),
        _resolve_symbol("_normalize_plain_artifact_destinations"),
        _resolve_symbol("_normalize_bare_artifact_destinations"),
        _resolve_symbol("_normalize_passive_review_agents"),
        _resolve_symbol("_normalize_relative_review_presence"),
        _resolve_symbol("_normalize_product_destination_lists"),
    )
    if len(acceptance) <= _resolve_symbol("_EVIDENCE_CACHE_MAX_CHARS"):
        return _resolve_symbol("_cached_evidence_normalization")(acceptance, normalizers)
    for normalize in normalizers:
        acceptance = normalize(acceptance)
    return acceptance


def _classify_evidence_channels(acceptance: str, *, _bind_attached: bool = True) -> set[str]:
    """Identify explicit evidence deliverables without treating negations as requirements."""

    sections = _resolve_symbol("_requirement_sections")(acceptance)
    if sections != [acceptance]:
        classify_channels = _resolve_symbol("_classify_evidence_channels")
        return set().union(
            *(classify_channels(section, _bind_attached=_bind_attached) for section in sections)
        )
    acceptance = _resolve_symbol("_normalize_evidence_acceptance")(acceptance)
    if len(acceptance) > _resolve_symbol("_EVIDENCE_CACHE_MAX_CHARS"):
        return _resolve_symbol("_classify_normalized_evidence_channels")(
            acceptance, _bind_attached=_bind_attached
        )
    return set(_resolve_symbol("_cached_normalized_evidence_channels")(acceptance, _bind_attached))


@lru_cache(maxsize=512)
def _cached_normalized_evidence_channels(acceptance: str, bind_attached: bool) -> frozenset[str]:
    return frozenset(
        _resolve_symbol("_classify_normalized_evidence_channels")(
            acceptance, _bind_attached=bind_attached
        )
    )


def _classify_normalized_evidence_channels(
    acceptance: str, *, _bind_attached: bool = True
) -> set[str]:
    """Classify the exact normalized criterion after section handling is complete."""
    channels: set[str] = set()
    response_operation = (
        r"(?:include|contain|have|return|display|show|store|emit|render|expose|provide)\w*\b"
    )
    delivery_operation = _EVIDENCE_DELIVERY_OPERATION
    capability_operation = r"(?:(?:allow|enable|support|permit)\w*|let(?:s|ting)?)"
    evidence_modifiers = _EVIDENCE_OBJECT_MODIFIERS
    mandatory_auxiliary = _MANDATORY_EVIDENCE_AUXILIARY
    delivery_adverb = _EVIDENCE_DELIVERY_ADVERB
    delivery_adverbs = _EVIDENCE_DELIVERY_ADVERBS
    possession_modifiers = r"(?:(?:not|never|no\s+longer|" + delivery_adverb + r")\s+){0,3}"
    passive_delivery_prefix = _EVIDENCE_PASSIVE_PREFIX
    delivery_action_prefix = (
        r"(?:" + passive_delivery_prefix + r"|have\s+" + delivery_adverbs + r")"
    )
    negative_adjective_governor = _NEGATIVE_EVIDENCE_ADJECTIVE_GOVERNOR
    negative_requirement_governor = _NEGATIVE_EVIDENCE_REQUIREMENT_GOVERNOR
    optional_delivery_modal = _EVIDENCE_OPTIONAL_MODAL
    delivery_governor_auxiliary = (
        r"(?:"
        + mandatory_auxiliary
        + r"|will|"
        + optional_delivery_modal
        + r"|has|have|had|is|are|was|were|do|does|did)"
    )
    quoted_evidence_literal = _QUOTED_EVIDENCE_LITERAL
    # Canonical governors precede every normalization; quoted input stays literal.
    acceptance = re.sub(
        r"(?P<literal>" + quoted_evidence_literal + r")|"
        r"\b(?P<auxiliary>is|are|does|do|did|must|should|could|would|need|has|have|had|was|were|ca)n['’]t\b",
        lambda match: (
            match[0]
            if match["literal"]
            else ("can" if match["auxiliary"].lower() == "ca" else match["auxiliary"]) + " not"
        ),
        acceptance,
        flags=re.I,
    )
    # Lexical aliases share obligation, negation, destination and product rules,
    # including the earlier proof-pronoun antecedent path.
    record_aliases = _EVIDENCE_RECORD_ALIASES

    def record_alias_has_delivery_governor(
        alias: str, prefix: str, *, allow_actor: bool = False
    ) -> bool:
        """Distinguish ambiguous record-alias verbs from noun phrases."""
        if alias.lower() not in {
            "supply",
            "supplies",
            "supplying",
            "share",
            "shares",
            "sharing",
            "report",
            "reports",
            "reporting",
        }:
            return True
        prefix = re.split(
            r"[;,.!?\n]|\b(?:and|or|but|while|whereas)\b",
            prefix,
            flags=re.I,
        )[-1]
        prefix = re.sub(
            r"^\s*(?:(?:[-*+]|\d+[.)])\s*(?:\[[ xX]\]\s*)?|\[[ xX]\]\s*)?",
            "",
            prefix,
        )
        imperative = not prefix.strip()
        # Alias recognition precedes clause-level contraction expansion.
        # Normalize only the inspected governor, never quoted input bytes.
        prefix = re.sub(
            r"\b(does|do|did)n['’]t\b",
            lambda match: match[1] + " not",
            prefix,
            flags=re.I,
        )
        verbal_governor = mandatory_auxiliary + r"|will|may|can|could|would|should|do|does|did"
        if alias.lower() in {"supplying", "sharing", "reporting"}:
            verbal_governor += r"|is|are|was|were|be|been|being"
        governed = bool(
            re.search(
                r"\b(?:" + verbal_governor + r")\s+"
                r"(?:(?:not|never|no\s+longer|" + delivery_adverb + r")\s+)*$",
                prefix,
                re.I,
            )
        )
        actor = allow_actor and bool(
            re.fullmatch(
                r"\s*"
                + qualified_delivery_actor
                + r"(?:(?:never|no\s+longer)\s+"
                + delivery_adverbs
                + r")?",
                prefix,
                re.I,
            )
        )
        return imperative or governed or actor

    # Identical coordinated verbs share one governor and object. Coalesce
    # before aliasing/clause splitting so a later bare verb cannot lose may/not.
    acceptance = re.sub(
        r"(?P<literal>" + quoted_evidence_literal + r")|"
        r"\b(?P<operation>(?:"
        + delivery_operation
        + r"|"
        + "|".join(record_aliases)
        + r"))\s+(?:and|or)\s+(?P=operation)(?:\s+(?:and|or)\s+(?P=operation))*\b",
        lambda match: (
            match[0]
            if match["literal"]
            or not record_alias_has_delivery_governor(
                match["operation"], acceptance[: match.start("operation")]
            )
            else match["operation"]
        ),
        acceptance,
        flags=re.I,
    )
    # Record aliases normalize to one delivery category, so a bounded mixed
    # chain shares the preceding governor before a bare alias can lose may/not.
    acceptance = re.sub(
        r"(?P<literal>" + quoted_evidence_literal + r")|"
        r"\b(?P<operation>(?:"
        + "|".join(record_aliases)
        + r"))(?:\s+(?:and|or)\s+(?:"
        + "|".join(record_aliases)
        + r"))+\b",
        lambda match: (
            match[0]
            if match["literal"]
            or not record_alias_has_delivery_governor(
                match["operation"], acceptance[: match.start("operation")]
            )
            else match["operation"]
        ),
        acceptance,
        flags=re.I,
    )
    # Object-level polarity is not a delivery governor. Preserve its bytes in
    # the prompt, but use the shared bounded adjective grammar for classification.
    acceptance = re.sub(
        r"(?P<literal>" + quoted_evidence_literal + r")|"
        r"(?P<operation>\b(?:"
        + delivery_operation
        + r"|"
        + "|".join(record_aliases)
        + r")\s+)"
        + _NEGATIVE_EVIDENCE_ADJECTIVE_TAIL
        + r"\s+(?="
        + evidence_modifiers
        + r"(?:evidence|artifacts?|transcripts?|command outputs?|"
        + _EVIDENCE_PROOF_ALIAS_NOUN
        + r")\b)",
        lambda match: match[0] if match["literal"] else match["operation"],
        acceptance,
        flags=re.I,
    )
    shared_proof_delivery_operation = (
        r"(?:" + delivery_operation + r"|" + "|".join(record_aliases) + r"\b)"
    )
    # A comment contained by the PR is a PR comment, not an overall/body
    # deliverable. Preserve its actual governor for the shared polarity pass.
    acceptance = re.sub(
        r"(?P<literal>" + quoted_evidence_literal + r")|"
        r"(?P<prefix>\b(?:pr|pull request)\s+(?:"
        + mandatory_auxiliary
        + r"|"
        + negative_requirement_governor
        + r"|may|can|should|will)\s+"
        + delivery_adverbs
        + r"(?:(?:not|never)\s+)?(?:include|contain|have)\s+(?:(?:an?|the)\s+)?)"
        r"comments?\b(?=\s*(?:$|[;,.!?\n]|(?:with|containing|that|which|"
        r"in|on|for|to|and|or|but)\b))",
        lambda match: (
            match[0]
            if match["literal"]
            else re.sub(
                r"\b(?:contain|have)\b(?=\s+(?:(?:an?|the)\s+)?$)",
                "include",
                match["prefix"],
                flags=re.I,
            )
            + "PR comment"
        ),
        acceptance,
        flags=re.I,
    )
    conditional_evidence = _EVIDENCE_CONDITIONAL
    recipient_prefix = _EVIDENCE_RECIPIENT_PREFIX
    recipient_noun = _EVIDENCE_PRODUCT_RECIPIENT
    product_recipient = r"(?:to|for)\s+" + recipient_noun
    product_actor = _EVIDENCE_PRODUCT_ACTOR
    product_destination = _EVIDENCE_PRODUCT_DESTINATION
    artifact_destination_object = _EVIDENCE_ARTIFACT_DESTINATION
    body_component = _REVIEW_BODY_COMPONENT
    review_destination_noun = _EVIDENCE_REVIEW_DESTINATION
    independent_review_predicate = _INDEPENDENT_REVIEW_PREDICATE
    destination_preposition_head = _EVIDENCE_DESTINATION_PREPOSITION
    destination_preposition = destination_preposition_head + r"\s+"
    delivery_destination_item = r"(?:" + review_destination_noun + "|" + recipient_noun + ")"
    delivery_destination_separator_base = _EVIDENCE_DESTINATION_SEPARATOR_BASE
    delivery_destination_separator = (
        delivery_destination_separator_base + r"(?:" + destination_preposition + r")?"
    )
    shared_storage_separator_base = delivery_destination_separator_base.replace("(?:and|or)", "and")
    shared_storage_separator = (
        shared_storage_separator_base + r"(?:" + destination_preposition + r")?"
    )
    bound_review_destinations = (
        destination_preposition + r"(?:both\s+)?"
        r"(?=(?:"
        + delivery_destination_item
        + delivery_destination_separator
        + r")*"
        + review_destination_noun
        + r")"
        + delivery_destination_item
        + r"(?:"
        + delivery_destination_separator
        + r"(?!"
        + delivery_destination_item
        + r"\s+"
        + _INDEPENDENT_REVIEW_CLAUSE
        + r")"
        + delivery_destination_item
        + r")*"
    )

    # Common proof nouns reuse shared polarity/product/literal grammar, but
    # destinations must belong to this object's own finite actor clause.
    parenthetical_actor = _EVIDENCE_ACTOR_NOUN
    independent_proof_actor = recipient_prefix + (
        r"(?:" + parenthetical_actor + r"|clients?|consumers?|interface|cli|renderer|"
        r"(?:pr|pull request)(?:\s+body)?)\b"
    )
    independent_proof_predicate = (
        r"(?:"
        + delivery_governor_auxiliary
        + r"|"
        + negative_requirement_governor
        + r"|"
        + shared_proof_delivery_operation
        + r")"
    )
    proof_actor_boundary = (
        r"(?:(?:,?\s+)(?:and|or|but)\s+|;\s*|[.!?]\s+)(?="
        + independent_proof_actor
        + _EVIDENCE_ACTOR_QUALIFIER
        + r"\s+(?!"
        + _ATTACHED_REVIEW_AVAILABILITY
        + r")(?:(?:that|which)\s+)?"
        + delivery_adverbs
        + independent_proof_predicate
        + r")"
    )

    # Checklist shorthand is a bounded delivery predicate. Reuse the normal
    # destination grammar so AND/OR lists retain their established semantics.
    def normalize_checklist_delivery(match: re.Match) -> str:
        if match["literal"] or re.search(r"\r?\n[ \t]*\r?\n", match[0]):
            return match[0]
        subject = match["checklist"] + match["object"]
        following = re.sub(
            r"(?P<literal>" + quoted_evidence_literal + r")|" + proof_actor_boundary,
            lambda boundary: boundary[0] if boundary["literal"] else "; ",
            match["following"] or "",
            flags=re.I,
        )
        if match["relative_negative"]:
            return (
                subject
                + " "
                + match["relative_negative"]
                + " to be "
                + match["destinations"]
                + " "
                + match["relative_negative_adverbs"]
                + following
            )
        if match["relative_predicate"]:
            return (
                subject
                + " "
                + match["relative_predicate"]
                + " "
                + match["destinations"]
                + " "
                + match["relative_adverbs"]
                + following
            )
        if match["conditional"]:
            # Scope boundary normalization to this postposed condition only.
            # Product capability clauses elsewhere keep their governing actor.
            qualification = re.sub(
                r"(?P<literal>" + quoted_evidence_literal + r")|" + proof_actor_boundary,
                lambda boundary: boundary[0] if boundary["literal"] else "; ",
                match["qualification"],
                flags=re.I,
            )
            return subject + " may be " + match["destinations"] + qualification + following
        if match["negative"]:
            return (
                subject
                + " is "
                + match["negative"]
                + " to be "
                + match["destinations"]
                + " "
                + match["qualifier_adverbs"]
                + following
            )
        return match["checklist"] + "Provide " + match["object"] + " " + match["destinations"]

    acceptance = re.sub(
        r"(?P<literal>" + quoted_evidence_literal + r")|"
        r"(?P<checklist>^[ \t]*(?:[-*+]|\d+[.)])[ \t]*\[[ xX]\][ \t]*(?:\r?\n[ \t]*)?)"
        r"(?P<object>(?:(?:test|validation|CI|build|execution)\s+){0,3}"
        r"(?:evidence|command outputs?|transcripts?|" + _EVIDENCE_PROOF_ALIAS_NOUN + r"))\s+"
        r"(?P<destinations>" + bound_review_destinations + r")"
        r"(?P<qualification>\s+(?:"
        r"(?:that|which)\s+(?P<relative_negative_adverbs>"
        + delivery_adverbs
        + r")(?P<relative_negative>"
        + negative_adjective_governor
        + r")|"
        r"(?:that|which)\s+(?P<relative_adverbs>"
        + delivery_adverbs
        + r")(?P<relative_predicate>(?:"
        + negative_requirement_governor
        + r"|"
        + optional_delivery_modal
        + r"(?:\s+(?:not|never|no\s+longer))?|"
        + mandatory_auxiliary
        + r"\s+(?:not|never|no\s+longer))\s+"
        + delivery_adverbs
        + r"(?:"
        + delivery_action_prefix
        + r")?(?:"
        + shared_proof_delivery_operation
        + r"|omit\w*\b))|"
        r"(?P<conditional>(?:only|solely)\s+(?:if|when)\b[^\n;.!]*)|"
        r"(?P<qualifier_adverbs>" + delivery_adverbs + r")"
        r"(?P<negative>" + _NEGATIVE_EVIDENCE_ADJECTIVE_TAIL + r")))?"
        r"(?=[ \t]*(?:[,;.!]|$|(?:and|or|but|if|when|that|which|where|"
        + _REVIEW_BODY_COMPONENT_TEMPORAL
        + r")\b))(?(qualification)(?P<following>[^\n]*))",
        normalize_checklist_delivery,
        acceptance,
        flags=re.I | re.M,
    )

    # Enforcing provenance at a storage location is a property, not delivery.
    # Bind only that property's own enforcement predicate/destination; never
    # suppress independent actual deliveries elsewhere in the same criterion.
    acceptance = re.sub(
        r"(?P<literal>" + quoted_evidence_literal + r")|"
        r"(?P<property>\b(?:(?:workflow|ci|github actions)\s+)?artifact\s+provenance\s+"
        r"(?:(?:must|shall|will|should)\s+)?(?:(?:remain|remains|be|is)\s+)?enforced\s+"
        r"(?:in|within)\s+(?:the\s+)?)(?:workflow|ci|github actions)\s+artifacts?\b",
        lambda match: match[0] if match["literal"] else match["property"] + "workflow storage",
        acceptance,
        flags=re.I,
    )
    # Keep offsets but exclude literals from all contextual destination/actor tests.
    proof_context = re.sub(quoted_evidence_literal, lambda match: " " * len(match[0]), acceptance)

    def normalize_proof_object(match: re.Match[str]) -> str:
        if match["literal"]:
            return match[0]
        before = re.split(
            r"[;\n.!?]|" + proof_actor_boundary, proof_context[: match.start()], flags=re.I
        )[-1]
        tail = proof_context[match.end() :]
        after = re.split(r"[;\n.!?]|" + proof_actor_boundary, tail, flags=re.I)[0]
        provenance_property = bool(
            re.fullmatch(
                r"(?:(?:workflow|ci|github actions)\s+)?artifacts?\s+provenance", match[0], re.I
            )
        )
        # A qualified property noun is not its own review destination.
        clause = before + ("" if provenance_property else match[0]) + after
        # Keep an introduced proof object available to the shared antecedent
        # resolver only when the next actor actually delivers that pronoun.
        following = re.split(proof_actor_boundary, tail, maxsplit=1, flags=re.I)
        pronoun_delivery = len(following) == 2 and re.search(
            r"\b"
            + shared_proof_delivery_operation
            + r"\s+(?:it|them|this|these|those|both)\s+"
            + destination_preposition
            + review_destination_noun,
            re.split(r"[;\n.!?]", following[1])[0],
            re.I,
        )
        return (
            "evidence"
            if pronoun_delivery
            or re.search(
                r"\b(?:(?:pr|pull request)\s+(?:body|description|comments?)|"
                r"comments?\s+(?:in|on)\s+(?:the\s+)?(?:pr|pull request)|"
                r"(?:workflow|ci|github actions)\s+artifacts?)\b",
                clause,
                re.I,
            )
            else ("provenance" if provenance_property else match[0])
        )

    proof_object_boundary = (
        r"(?:"
        + delivery_governor_auxiliary
        + r"(?=\s+)"
        + r"|"
        + negative_requirement_governor
        + r"(?=\s+)"
        + r"|"
        + destination_preposition_head
        + r"(?=\s+)"
        + r"|"
        + shared_proof_delivery_operation
        + r"(?=\s+"
        + bound_review_destinations
        + r"))\b"
    )
    proof_qualifier_word = r"(?!(?:and|or|but)(?=\s+)|" + proof_object_boundary + r")[\w/-]+"
    proof_qualifier = (
        r"(?:\s+of\s+(?:"
        + proof_qualifier_word
        + r"\s+){0,4}"
        + proof_qualifier_word
        + r"(?=\s+"
        + proof_object_boundary
        + r"))?"
    )
    acceptance = re.sub(
        r"(?P<literal>" + quoted_evidence_literal + r")|"
        r"\b(?:"
        + _EVIDENCE_PROOF_ALIAS_NOUN
        + proof_qualifier
        + r"|recording"
        + proof_qualifier
        + r"(?=\s+(?:of|and|or|"
        + proof_object_boundary
        + r")\b))\b",
        normalize_proof_object,
        acceptance,
        flags=re.I,
    )
    # Normalize equivalent destinations before presence predicates, not after.
    acceptance = re.sub(
        r"\bcomments?\s+(?:on|in)\s+(?:(?:the|an?)\s+)?(?:pr|pull request)\b",
        "PR comment",
        acceptance,
        flags=re.I,
    )
    # Bare negative presence uses the same adjective/modal vocabulary as
    # explicit delivery; a checkbox must not revive its residual nouns.
    acceptance = re.sub(
        r"(?P<literal>" + quoted_evidence_literal + r")|"
        r"(?P<prefix>\b"
        + evidence_modifiers
        + r"(?:evidence|artifacts?|command outputs?|transcripts?)\s+"
        + negative_adjective_governor
        + r")\s+(?="
        + bound_review_destinations
        + r")",
        lambda match: match[0] if match["literal"] else match["prefix"] + " to be recorded ",
        acceptance,
        flags=re.I,
    )
    # Presence predicates use the existing passive-delivery grammar, including
    # governing negation and modality, instead of a second affirmative regex.
    acceptance = re.sub(
        r"(?P<literal>" + quoted_evidence_literal + r")|"
        r"(?P<prefix>\b(?:no\s+|neither\s+"
        + evidence_modifiers
        + r"(?:evidence|artifacts?|command outputs?|transcripts?)\s+nor\s+)?"
        + evidence_modifiers
        + r"(?:evidence|artifacts?|command outputs?|transcripts?)\s+"
        + r"(?:"
        + mandatory_auxiliary
        + r"|"
        + optional_delivery_modal
        + r"|"
        + negative_requirement_governor
        + r")"
        + r"\s+"
        + delivery_adverbs
        + r"(?:not\s+)?)"
        r"(?:appear|be(?:\s+present)?)"
        r"(?:\s+either)?"
        r"(?P<destination>\s+" + bound_review_destinations + r")",
        lambda match: (
            match[0]
            if match["literal"]
            else (
                match["prefix"] + "be recorded" + match["destination"]
                if not re.match(r"(?:no|neither)\s+", match["prefix"], re.I)
                else " "
            )
        ),
        acceptance,
        flags=re.I,
    )
    qualified_delivery_actor = (
        r"(?:(?:the|an?)\s+)?"
        r"(?:(?:assigned|responsible|authorized|experienced|designated|senior|lead|primary|current|CI|API|"
        r"release|security|compliance|quality|platform|infrastructure|deployment|operations|"
        r"finance|data|privacy|audit|risk|project|independent)\s+){0,3}"
        + parenthetical_actor
        + r"\b\s+"
        + delivery_adverbs
    )
    parenthetical_aside = (
        r"(?!(?:(?:and|or)\s+)?"
        + r"(?:"
        + destination_preposition
        + r")?"
        + review_destination_noun
        + r")"
        r"(?:(?!(?:"
        + mandatory_auxiliary
        + r"|must|shall|will|can|could|would|should|may|is|are|was|were|has|have|had|"
        r"required|needed|mandatory|optional|if|when|without|unless|until|not|never|no)\b)"
        r"(?!(?:"
        + delivery_operation
        + "|"
        + "|".join(record_aliases)
        + r")\s+(?:"
        + evidence_modifiers
        + r"(?:evidence|artifacts?|transcripts?|command outputs?)\b|"
        + destination_preposition
        + review_destination_noun
        + r"))"
        r"[\w-]+(?=\s|,)\s*){1,12}"
    )
    acceptance = re.sub(
        r"(?P<literal>"
        + quoted_evidence_literal
        + r")|(?P<actor>"
        + parenthetical_actor
        + r")\s*,\s*"
        + parenthetical_aside
        + r"\s*,\s*",
        lambda match: match[0] if match["literal"] else match["actor"] + " ",
        acceptance,
        flags=re.I,
    )

    # Additive contrast is not negation. Normalize before aliases so finite
    # words such as "just" cannot hide the supply alias's governing auxiliary.
    acceptance = re.sub(
        r"(?P<literal>" + quoted_evidence_literal + r")|"
        r"\bnot\s+"
        + _EVIDENCE_ADDITIVE_CONTRAST
        + r"(?=\s+"
        + delivery_adverbs
        + r"(?:"
        + passive_delivery_prefix
        + r")?"
        + delivery_adverbs
        + r"(?:"
        + delivery_operation
        + "|"
        + "|".join(record_aliases)
        + r"))",
        lambda match: match[0] if match["literal"] else "also",
        acceptance,
        flags=re.I,
    )

    def normalize_record_alias(match: re.Match[str]) -> str:
        """Preserve literals and participial modifiers of a prior governing verb."""
        alias = match["alias"]
        if not alias:
            return match[0]
        if not record_alias_has_delivery_governor(
            alias, acceptance[: match.start()], allow_actor=True
        ):
            return match[0]
        if alias.lower() in {
            "written",
            "pasted",
            "placed",
            "submitted",
            "delivered",
            "supplied",
            "shared",
            "copied",
            "reported",
        }:
            prefix = re.split(
                r"[;,.!?\n]|\b(?:and|or|but|that|which|who|while|after|once|before|when|until|unless|if|since|because|whereas|although)\b",
                acceptance[: match.start()],
                flags=re.I,
            )[-1]
            # Inspect the actor without altering the original checklist semantics.
            prefix = re.sub(
                r"^\s*(?:(?:[-*+]|\d+[.)])\s*(?:\[[ xX]\]\s*)?|\[[ xX]\]\s*)?",
                "",
                prefix,
            )
            active_delivery_subject = (
                alias.lower()
                in {
                    "placed",
                    "submitted",
                    "delivered",
                    "supplied",
                    "shared",
                    "reported",
                    "copied",
                }
                and bool(
                    re.fullmatch(
                        r"\s*" + qualified_delivery_actor + r"\s*",
                        prefix,
                        re.I,
                    )
                )
                and not bool(re.search(response_operation + "|" + delivery_operation, prefix, re.I))
            )
            if not active_delivery_subject and not re.search(
                r"\b(?:" + mandatory_auxiliary + r"|is|are|was|were|be|been|being|has|have|had)\s+"
                r"(?:(?:not|never|no\s+longer|" + delivery_adverb + r")\s+)*$",
                prefix,
                re.I,
            ):
                return match[0]
        if alias.lower() == "put" and re.search(
            r"\b(?:(?:is|are|was|were)(?:n['’]t)?|be|been|being)\s+"
            r"(?:(?:not|never|no\s+longer|" + delivery_adverb + r")\s+)*$",
            acceptance[: match.start()],
            re.I,
        ):
            return "recorded"
        return record_aliases[alias.lower()]

    acceptance = re.sub(
        r"(?P<literal>" + quoted_evidence_literal + r"|"
        r"\b(?:the|an?)\s+(?:write|paste|put|place|submit|deliver|supply|share)\b"
        r"(?:\s+(?!(?:and|or|must|shall|will)\b)[\w-]+){0,6}\s+command\b"
        r"(?=\s+(?:(?:must|shall|will)\s+output|outputs)\b))|"
        r"(?P<alias>\b(?:" + "|".join(record_aliases) + r")\b)"
        r"(?=\s+"
        + r"(?:it|them|this|these|those|both)\s+"
        + bound_review_destinations
        + r"|\s+"
        + evidence_modifiers
        + r"(?:evidence|artifacts?|transcripts?|command outputs?|pr comments?|pull request comments?)\b"
        r"|\s+"
        + destination_preposition
        + r"(?:both\s+)?"
        + delivery_destination_item
        + r"|\s+"
        + product_destination
        + r"\s+by\s+"
        + product_actor
        + r")",
        normalize_record_alias,
        acceptance,
        flags=re.I,
    )
    # Use the same product-response operation vocabulary when coalescing object
    # groups and when excluding response fields from review deliverables.
    response_subject = r"(?:responses?|payloads?|return\s+values?|reports?|exports?)"
    product_auxiliary = (
        r"(?:" + mandatory_auxiliary + r"|will|" + optional_delivery_modal + r"|do|does|did)\s+"
    )
    product_aspect = (
        r"(?:"
        + delivery_governor_auxiliary
        + r"\s+)?"
        + delivery_adverbs
        + r"(?:have\s+)?(?:be\s+|been\s+)?(?:being\s+)?"
        + delivery_adverbs
    )
    product_evidence_object = (
        r"(?:(?:the|an?)\s+)?"
        + evidence_modifiers
        + r"(?:transcripts?|command outputs?|evidence|artifacts?)\s+"
    )
    bound_product_delivery = re.compile(
        r"\b"
        + product_actor
        + r"\s+"
        + product_aspect
        + delivery_operation
        + r"\s+"
        + product_evidence_object
        + product_destination
        + r"(?!"
        + delivery_destination_separator
        + review_destination_noun
        + r")"
        + r"|\b"
        + product_evidence_object
        + product_aspect
        + delivery_operation
        + r"\s+"
        + product_destination
        + r"\s+by\s+"
        + product_actor
        + r"\b(?!"
        + delivery_destination_separator
        + review_destination_noun
        + r")",
        re.I,
    )
    shared_storage_review_destination = re.compile(
        r"(?P<predicate>\b"
        + product_actor
        + r"\s+"
        + product_aspect
        + r"(?P<shared_storage_operation>(?:record|capture|attach|generate)\w*|save|persist|log)\s+"
        + product_evidence_object
        + r")"
        r"(?:in|into|to|as)\s+(?:(?:its|the|an?)\s+)?"
        r"(?:database|audit log|storage|application log)"
        + shared_storage_separator_base
        + r"(?P<preposition>"
        + destination_preposition
        + r")?(?P<destination>"
        + review_destination_noun
        + r")",
        re.I,
    )

    def shared_storage_delivery_predicate(match: re.Match[str]) -> str:
        predicate = match["predicate"]
        if match["shared_storage_operation"].lower() not in {"save", "persist", "log"}:
            return predicate
        # Only this already-bound product storage + review destination becomes
        # review delivery. Do not add unrestricted aliases to the grammar.
        start = match.start("shared_storage_operation") - match.start("predicate")
        end = match.end("shared_storage_operation") - match.start("predicate")
        normalized = predicate[:start] + "record" + predicate[end:]
        # Artifact-valued stored proof is still evidence when this already-bound
        # predicate has an explicit shared review destination. Preserve any
        # object modifiers; only neutralize the terminal object noun locally.
        return re.sub(r"\bartifacts?(?=\s*$)", "evidence", normalized, flags=re.I)

    coordinated_governor = (
        r"(?:"
        + delivery_governor_auxiliary
        + r"\s+)?"
        + delivery_adverbs
        + r"(?:(?:not|never|no\s+longer)\s+)?"
        + delivery_adverbs
        + r"(?:have\s+)?(?:be\s+|been\s+)?(?:being\s+)?"
        + delivery_adverbs
    )
    coordinated_aspect = (
        delivery_adverbs + r"(?:have\s+)?(?:be\s+|been\s+)?(?:being\s+)?" + delivery_adverbs
    )
    coordinated_capability = (
        r"(?:"
        + capability_operation
        + r"\s+"
        + recipient_prefix
        + _EVIDENCE_ACTOR_NOUN
        + r"\b"
        + _EVIDENCE_ACTOR_QUALIFIER
        + r"\s+(?:to\s+)?)?"
    )
    coordinated_operation = (
        coordinated_aspect
        + coordinated_capability
        + delivery_operation
        + r"\s+"
        + product_evidence_object
    )
    component_destination = (
        _EVIDENCE_DESTINATION_PREPOSITION
        + r"\s+(?:(?:the|an?)\s+)?(?:pr|pull request)\s+(?:body|description|comments?)\s+"
        + body_component
    )
    explicit_chain_governor = (
        r"(?:"
        + negative_requirement_governor
        + r"|"
        + mandatory_auxiliary
        + r"|"
        + optional_delivery_modal
        + r"|will|is|are|was|were|do|does|did"
        + r")\s+"
        + delivery_adverbs
        + r"(?:(?:not|never|no\s+longer)\s+)?"
        + delivery_adverbs
    )
    shared_review_tail = r"(?:" + shared_storage_separator + review_destination_noun + r"){0,3}"
    shared_passive_product_review_destination = re.compile(
        r"(?P<predicate>\b"
        + product_evidence_object
        + coordinated_governor
        + r"(?:recorded|captured|attached|generated|returned|displayed|emitted|rendered|exposed|provided)\s+)"
        + product_destination
        + r"\s+by\s+"
        + product_actor
        + shared_storage_separator_base
        + r"(?P<preposition>"
        + destination_preposition
        + r")?"
        + r"(?P<destination>"
        + review_destination_noun
        + r")",
        re.I,
    )
    product_chain_head = re.compile(
        r"\b(?P<actor>"
        + product_actor
        + r")\s+"
        + r"(?P<governor>"
        + r"(?:"
        + negative_requirement_governor
        + r"\s+"
        + delivery_adverbs
        + r"|"
        + coordinated_governor
        + r")"
        + r")"
        + coordinated_operation
        + r"(?P<destinations>(?:"
        + product_destination
        + r"|"
        + component_destination
        + r")"
        + shared_review_tail
        + r")",
        re.I,
    )
    product_chain_member = re.compile(
        r"\s+(?P<conjunction>and|or)\s+(?P<predicate>"
        + r"(?P<explicit_governor>"
        + explicit_chain_governor
        + r")?"
        + coordinated_operation
        + r"(?P<destinations>"
        + r"(?:"
        + product_destination
        + shared_review_tail
        + r"|(?:in|into|to|as)\s+"
        + review_destination_noun
        + r")))",
        re.I,
    )

    def normalize_product_coordination(text: str) -> str:
        """Restore a bounded elided product actor/governor before clause splitting."""
        literals = [match.span() for match in re.finditer(quoted_evidence_literal, text)]
        output: list[str] = []
        consumed = 0
        for head in product_chain_head.finditer(text):
            if head.start() < consumed or any(
                start <= head.start() < end for start, end in literals
            ):
                continue
            cursor = head.end()
            members = []

            def product_only(destinations: str) -> bool:
                # Product components are not valid proof alternatives. A bare
                # review destination in any earlier member retains real OR
                # semantics and prevents this product-only coalescing shortcut.
                return all(
                    re.fullmatch(
                        r"(?:(?:the|an?)\s+)?(?:pr|pull request)\s+"
                        r"(?:body|description|comments?)\s+" + body_component,
                        match[0],
                        re.I,
                    )
                    for match in re.finditer(review_destination_noun, destinations, re.I)
                )

            only_product = product_only(head["destinations"])
            while member := product_chain_member.match(text, cursor):
                if any(start < member.end() and member.start() < end for start, end in literals):
                    break
                member_product = product_only(member["destinations"])
                if member["conjunction"].lower() == "or" and not (only_product or member_product):
                    break
                members.append(member)
                only_product = only_product and member_product
                cursor = member.end()
            output.extend((text[consumed : head.end()],))
            inherited_governor = head["governor"]
            for member in members:
                explicit = member["explicit_governor"] or ""
                predicate = member["predicate"][len(explicit) :]
                governor = explicit or inherited_governor
                aspect = re.match(coordinated_aspect, predicate, re.I)
                if aspect and re.search(r"\b(?:have|be|been|being)\b", aspect[0], re.I):
                    # An explicit repeated aspect replaces the inherited aspect,
                    # but never the head's modality, polarity, or product actor.
                    governor = re.sub(
                        r"(?:have|be|been|being)\s+(?:(?:be|been|being)\s+)*"
                        + delivery_adverbs
                        + r"$",
                        "",
                        governor,
                        flags=re.I,
                    )
                    inherited_governor = governor + aspect[0]
                else:
                    inherited_governor = governor
                # Later elided predicates inherit the most recent explicit
                # governor/aspect, not the original chain head's stale state.
                output.append(
                    "; "
                    + head["actor"]
                    + " "
                    + ("" if explicit else governor)
                    + member["predicate"]
                )
            consumed = cursor
            reset = re.match(
                r"\s+(?:and|or)\s+(?=(?:" + mandatory_auxiliary + r"|will)\s+)",
                text[cursor:],
                re.I,
            )
            if reset:
                # A new explicit governor starts a separate obligation. Do not
                # inherit the preceding product modality or negation into it.
                output.append("; ")
                consumed += reset.end()
        return "".join(output) + text[consumed:] if output else text

    # Positive and negated obligations must recognize the same passive aspects.
    evidence_term = re.compile(
        r"\b(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|"
        r"pr comments?|pull request comments?)\b",
        re.I,
    )
    requirement = re.compile(
        r"\b(?:"
        + mandatory_auxiliary
        + r"|required|mandatory|(?:is|are)\s+needed|must|shall|needs? to|"
        r"publish(?:es|ed)?|upload(?:s|ed)?|send(?:s|ing)?|"
        r"attach(?:es|ed)?|captur(?:e|es|ed)|record(?:s|ed|ing)?|provid(?:e|es|ed)|"
        r"includ(?:e|es|ed)|link(?:s|ed)?|post(?:s|ed)?|"
        r"(?:add(?:s|ed)?|leav(?:e|es)|left)\s+(?:(?:an?|the)\s+)?"
        r"(?:pr|pull request)\s+comments?|"
        r"document(?:s|ed)?|prov(?:e|es|ed)|show(?:s|ed)?)\b",
        re.I,
    )

    attached_object_pattern = re.compile(
        r"\b(?P<object>evidence|artifacts?|transcripts?|command outputs?|pr comments?|pull request comments?)\b",
        re.I,
    )
    attached_delivery_pattern = re.compile(
        r"(?:\s*,\s*(?:that|which)\s+|\s+(?:(?:that|which)\s+)?)"
        r"(?P<actor>(?:(?!(?:and|or|that|which|must|shall|needs?|has|have|is|are)\b)[\w/-]+\s+){0,6})"
        + r"(?P<auxiliary>"
        + r"(?:"
        + mandatory_auxiliary
        + r"|will)"
        + r")\s+"
        + delivery_adverbs
        + r"(?P<aspect>"
        + passive_delivery_prefix
        + r")?"
        + delivery_adverbs
        + r"(?P<operation>"
        + delivery_operation
        + r")",
        re.I,
    )

    def body_occurrences(text: str, gate: bool) -> tuple[list[dict[str, Any]], str]:
        """Classify complete, bounded body predicates before residual evidence gating."""
        body = r"(?:pr|pull request)\s+(?:body|description)\b"
        qualified_object = (
            evidence_modifiers + r"(?:evidence|artifacts?|transcripts?|command outputs?)\b"
        )
        noun = r"(?:(?:the|an?|any|no)\s+)?" + qualified_object
        noun = r"(?:" + noun + r")(?:\s+(?:and|or)\s+(?:" + noun + r")){0,3}"
        noun = r"(?P<body_object>" + noun + r")"
        exclusion_operation = (
            r"(?:exclude\w*|omit\w*|remove\w*|avoid\w*|suppress\w*|leave\s+out|left\s+out)\b"
        )
        operation = (
            r"(?:"
            + exclusion_operation
            + "|"
            + response_operation
            + r"|"
            + delivery_operation
            + r"|left)\b"
        )
        auxiliary = (
            r"(?:"
            + negative_requirement_governor
            + r"|"
            + mandatory_auxiliary
            + r"|is|are|was|were|has|have|had|will|"
            + optional_delivery_modal
            + r")"
        )
        polarity = r"(?:(?:not|never|no\s+longer)\s+)?"
        aspect = (
            delivery_adverbs
            + r"(?:"
            + delivery_action_prefix
            + r"|been\s+"
            + delivery_adverbs
            + r")?"
            + delivery_adverbs
        )
        body_destination = r"(?:(?:the|an?)\s+)?" + body + r"(?:\s+" + body_component + r")?"
        destination_item = delivery_destination_item
        destination_separator = delivery_destination_separator
        destination = (
            destination_preposition + r"(?:(?:both|either)\s+)?"
            r"(?=(?:"
            + destination_item
            + destination_separator
            + r")*"
            + body_destination
            + r")"
            + destination_item
            + r"(?:"
            + destination_separator
            + destination_item
            + r")*"
        )
        families = [
            r"\b"
            + noun
            + r"\s+"
            + destination
            + r"\s+(?:(?:is|are)|"
            + mandatory_auxiliary
            + r")\s+"
            + polarity
            + r"(?:be\s+)?"
            + r"(?:required|needed|mandatory|optional)\b",
            r"\b" + mandatory_auxiliary + r"\s+" + polarity + operation + r"\s+" + destination,
            r"\b"
            + body
            + r"\s+(?:(?:that|which)\s+)?"
            + delivery_adverbs
            + auxiliary
            + r"\s+"
            + polarity
            + operation
            + r"\s+"
            + noun,
            r"\bthere\s+" + auxiliary + r"\s+" + polarity + r"be\s+" + noun + r"\s+" + destination,
            r"\b"
            + noun
            + r"\s+(?:is|are)\s+"
            + polarity
            + r"(?:required|needed|mandatory|optional)\s+"
            + destination,
            r"\b"
            + noun
            + r"\s+"
            + auxiliary
            + r"\s+"
            + polarity
            + aspect
            + operation
            + r"\s+"
            + destination,
            r"\b(?:"
            + auxiliary
            + r"\s+)?"
            + polarity
            + aspect
            + operation
            + r"\s+"
            + noun
            + r"\s+"
            + destination,
            r"\b"
            + body
            + r"\s+(?:is|are)\s+"
            + polarity
            + r"(?:required|needed|mandatory|optional)\b",
        ]
        if gate:
            families.insert(0, r"\b(?:without|unless|until)\s+" + noun + r"\s+" + destination)
        candidates = sorted(
            (match for family in families for match in re.finditer(family, text, re.I)),
            key=lambda match: (match.start(), -len(match[0])),
        )
        records: list[dict[str, Any]] = []
        consumed_end = -1
        residual = list(text)
        for match in candidates:
            independent_relative_presence = re.match(
                body + r"\s+(?:that|which)\s+" + delivery_adverbs + auxiliary + r"\s+",
                match[0],
                re.I,
            )
            if match.start() < consumed_end and not independent_relative_presence:
                continue
            if _bind_attached and match.groupdict().get("body_object") is None:
                # Do not consume an attached predicate without its antecedent.
                # The shared attached-delivery pass must bind and remove the
                # complete object/predicate/destination before product suppression.
                attached_predicates = (
                    attached_delivery_pattern.match(text, obj.end())
                    for obj in attached_object_pattern.finditer(text, 0, match.start())
                )
                if any(
                    predicate and predicate.start() <= match.start() < predicate.end()
                    for predicate in attached_predicates
                ):
                    continue
            clause = match[0]
            # Object qualifiers are not governing polarity/modality predicates.
            # For example, excluded-case or optional-case evidence is still a
            # mandatory deliverable. Keep the predicate and post-object state.
            polarity_clause = clause
            object_prohibited = False
            if match.groupdict().get("body_object") is not None:
                start, end = match.span("body_object")
                polarity_clause = clause[: start - match.start()] + clause[end - match.start() :]
                object_prohibited = bool(
                    re.search(
                        r"\bno\s+"
                        + evidence_modifiers
                        + r"(?:evidence|artifacts?|transcripts?|command outputs?)\b",
                        match["body_object"],
                        re.I,
                    )
                )
            body_match = re.search(body, clause, re.I)
            assert body_match is not None
            if product_comment_object(
                text[: match.start() + body_match.start()],
                "in " + clause[body_match.start() :],
            ):
                # A capability's upload destination remains product behavior.
                # Preserve the full clause for shared product suppression,
                # rather than consuming its body tail as a separate delivery.
                continue
            is_gate = gate and bool(re.match(r"(?:without|unless|until)\b", clause, re.I))
            prohibited = not is_gate and (
                object_prohibited
                or bool(re.search(negative_requirement_governor, polarity_clause, re.I))
                or bool(
                    re.search(
                        r"\b(?:not|never|no\s+longer)\b",
                        polarity_clause,
                        re.I,
                    )
                )
            )
            if not is_gate and re.search(exclusion_operation, polarity_clause, re.I):
                prohibited = not prohibited
            mandatory_optionality = bool(
                re.search(
                    r"\b(?:(?:is|are)|"
                    + mandatory_auxiliary
                    + r")\s+(?:not|never|no\s+longer)\s+(?:be\s+)?optional\b",
                    polarity_clause,
                    re.I,
                )
            )
            if mandatory_optionality:
                prohibited = False
            optional = (
                not is_gate
                and bool(
                    re.search(
                        r"\b(?:optional|" + optional_delivery_modal + r")\b", polarity_clause, re.I
                    )
                    or re.match(r"\s*,?\s*" + conditional_evidence, text[match.end() :], re.I)
                )
                and not mandatory_optionality
            )
            component = re.match(r"\s+" + body_component, clause[body_match.end() :], re.I)
            product = bool(component) and product_comment_object(
                text[: match.start() + body_match.start()], clause[body_match.end() :]
            )
            # A product-owned terminal component noun is structural, not an
            # ever-growing UI suffix allowlist. Human deliveries and a true
            # destination followed by a preposition/governor stay authoritative.
            component_tail = text[match.start() + body_match.end() :]
            structural_component = re.match(
                r"\s+" + body_component,
                component_tail,
                re.I,
            )
            product = (
                product
                or bool(structural_component)
                and product_comment_object(text[: match.start() + body_match.start()], "")
            )
            clause_end = match.end()
            if structural_component:
                coordinated_tail = re.match(
                    r"\s+"
                    + body_component
                    + r"(?:"
                    + destination_separator
                    + destination_item
                    + r")*",
                    component_tail,
                    re.I,
                )
                if coordinated_tail:
                    clause_end = match.start() + body_match.end() + coordinated_tail.end()
                    clause = text[match.start() : clause_end]
                    # Conditional availability belongs to the full coordinated
                    # delivery, including a structurally recognized UI component.
                    if not is_gate and not mandatory_optionality:
                        optional = optional or bool(
                            re.match(r"\s*,?\s*" + conditional_evidence, text[clause_end:], re.I)
                        )
            disposition = (
                "prohibited"
                if prohibited
                else "product" if product else "optional" if optional else "required"
            )
            destinations = set()
            product_surface = False
            for item in re.finditer(
                r"\b(?:pr|pull request)\s+(?P<channel>body|description|comments?)\b"
                r"(?P<component>\s+" + body_component + r")?|"
                r"\b(?P<reviewcomment>" + _EVIDENCE_PR_COMMENT_DESTINATION + r")\b|"
                r"(?P<artifact>" + artifact_destination_object + r")",
                clause,
                re.I,
            ):
                if item["artifact"]:
                    destinations.add("artifacts")
                    continue
                if item["reviewcomment"]:
                    destinations.add("comments")
                    continue
                if item["component"] and product_comment_object(
                    text[: match.start() + item.start()], item["component"]
                ):
                    product_surface = True
                    continue
                destinations.add(
                    "comments" if item["channel"].lower().startswith("comment") else "body"
                )
            if product_surface and not prohibited:
                # Classify each coordinated item, not an entire channel. A
                # structural component cannot consume a bare sibling delivery.
                disposition = (
                    ("optional" if optional else "required") if destinations else "product"
                )
            records.append(
                {
                    "span": (match.start(), clause_end),
                    "disposition": disposition,
                    "destinations": destinations,
                }
            )
            residual[match.start() : clause_end] = " " * len(clause)
            consumed_end = max(consumed_end, clause_end)
        return records, "".join(residual)

    def remaining_delivery(text: str) -> bool:
        # Product object-field nouns are not requests to deliver evidence.
        actions = re.sub(
            r"\bevidence\s+(?:links?|records?)\b"
            r"(?:\s+(?:and|or)\s+(?:links?|records?)\b"
            r"(?=\s*(?:$|[;,.!?]|(?:and|or)\b|(?:to|of|for)\s+evidence\b)))*",
            "evidence",
            text,
            flags=re.I,
        )
        # Adjectives on product subjects/fields are not independent delivery
        # predicates. Preserve a post-object passive requirement instead.
        passive_requirement = re.search(
            r"\b(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|"
            r"pr comments?|pull request comments?)\b(?:\s+(?:links?|records?))?\s+"
            r"(?:(?:is|are)\s+)?(?:required|mandatory|needed)\b",
            text,
            re.I,
        )
        actions = re.sub(r"\b(?:required|mandatory)\b", " ", actions, flags=re.I)
        return bool(
            evidence_term.search(text) and (requirement.search(actions) or passive_requirement)
        )

    def normalize_product_capability(text: str) -> str:
        """Canonicalize product recognition only, not the original obligation text."""
        text = re.sub(
            r"\b(?:won['’]t|can['’]t|couldn['’]t|wouldn['’]t|shouldn['’]t|"
            r"mustn['’]t|shan['’]t|doesn['’]t|don['’]t|didn['’]t)\s+"
            r"(?=" + capability_operation + r"\b)",
            "",
            text,
            flags=re.I,
        )
        text = re.sub(
            r"\b(?:(?P<modal>must|shall|will|should|can|may)\s+(?:not|never)|"
            r"(?:does|do|did)\s+(?:not|never)|cannot)\s+(?=" + capability_operation + r"\b)",
            lambda match: (match["modal"] or "") + " ",
            text,
            flags=re.I,
        )
        return re.sub(
            r"\b(?:(?:is|are|was|were)|(?:has|have|had)\s+(?:(?:not|never)\s+)?been|"
            r"support(?:s|ed|ing)?)\s+"
            r"(?:(?:not|never|now|currently|already|still|[\w-]+ly)\s+){0,3}letting\b",
            "let",
            text,
            flags=re.I,
        )

    def product_comment_object(prefix: str, destination: str) -> bool:
        """Classify the governing operation's subject, not domain words anywhere."""
        # A review-comment UI/API can itself be the product subject. Its
        # component noun and finite operation occur after the channel-shaped
        # name, not before it as they do for an object/destination. Restrict
        # this to a bare qualified subject, preserving earlier deliveries.
        if re.fullmatch(r"\s*" + recipient_prefix, prefix, re.I) and re.match(
            r"\s+" + product_actor + r"\s+" + product_auxiliary + response_operation,
            destination,
            re.I,
        ):
            return True
        prefix = normalize_product_capability(prefix)
        operations = list(
            re.finditer(
                r"\b(?!renderer\b)(?:"
                + response_operation
                + r"|"
                + capability_operation
                + r"|"
                + delivery_operation
                + r"|left)\w*\b",
                prefix,
                re.I,
            )
        )
        if not operations:
            return False
        # Perfect aspect's have is an auxiliary, not a second product
        # operation or a new subject boundary. Possession of an evidence
        # object remains an operation when no following delivery verb exists.
        operations = [
            operation
            for operation in operations
            if not (
                operation[0].lower() == "have"
                and re.match(
                    r"\s+" + delivery_adverbs + r"(?:(?:been|being)\s+)?" + delivery_operation,
                    prefix[operation.end() :],
                    re.I,
                )
            )
        ]
        if not operations:
            return False
        capability = bool(re.fullmatch(capability_operation, operations[0][0], re.I))
        if capability:
            actor = (
                recipient_prefix + r"(?:(?:api|ui)\s+)?"
                r"(?:users?|clients?|consumers?|reviewers?|maintainers?|authors?|operators?)"
                + _EVIDENCE_ACTOR_QUALIFIER
            )
            base_operations = {
                "display",
                "show",
                "store",
                "include",
                "contain",
                "attach",
                "upload",
                "add",
                "leave",
                "post",
                "publish",
                "provide",
                "document",
                "record",
                "copy",
                "capture",
                "generate",
                "prove",
                "return",
                "emit",
                "render",
                "expose",
                "have",
                "link",
            }
            for index, current in enumerate(operations[1:], start=1):
                current_capability = bool(re.fullmatch(capability_operation, current[0], re.I))
                if current[0].lower() not in base_operations and not current_capability:
                    return False
                previous = operations[index - 1]
                between = prefix[previous.end() : current.start()]
                if re.fullmatch(capability_operation, previous[0], re.I):
                    if current_capability:
                        return False
                    complement = (
                        r"\s+"
                        if re.fullmatch(r"let(?:s|ting)?", previous[0], re.I)
                        else r"\s+to\s*"
                    )
                    recognized = re.fullmatch(r"\s*" + actor + complement, between, re.I)
                else:
                    # Consume only an entire recognized preceding object.
                    # An unknown intervening clause may never be skipped or
                    # have capability inheritance restored by a later link.
                    between = re.sub(
                        r"^\s*"
                        + evidence_modifiers
                        + r"(?:evidence|artifacts?|transcripts?|command outputs?|pr comments?|pull request comments?)\b",
                        "",
                        between,
                        count=1,
                        flags=re.I,
                    )
                    between = re.sub(
                        r"^\s*" + bound_review_destinations,
                        "",
                        between,
                        count=1,
                        flags=re.I,
                    )
                    recognized = re.fullmatch(
                        r"\s*,?\s*(?:and|or)\s+"
                        + delivery_adverbs
                        + ("" if current_capability else r"(?:(?:" + actor + r"\s+)?to\s*)?")
                        + r"\s*",
                        between,
                        re.I,
                    )
                if not recognized:
                    # Decline before subject heuristics can rescue an
                    # unrecognized affirmative delivery as product behavior.
                    return False
        operation = operations[0] if capability else operations[-1]
        subject = prefix[: operation.start()]
        if capability:
            subject = re.sub(r"\b(?:does|do|did)\s+not\s*$", "", subject, flags=re.I)
        if not capability and len(operations) > 1:
            between = prefix[operations[-2].end() : operation.start()]
            prior_comments = list(
                re.finditer(r"\b(?:pr|pull request)\s+comments?\b", between, re.I)
            )
            if prior_comments:
                between = between[prior_comments[-1].end() :]
            if not re.fullmatch(r"\s*(?:and|or)\s*", between, re.I):
                # A later delivery has its own subject; do not inherit an
                # earlier UI/API actor across "transcript that must be posted".
                subject = re.split(
                    r"\b(?:and|or|that|which|who|while|after|once|before|when|until|unless|if|since|because|whereas)\b",
                    between,
                    flags=re.I,
                )[-1]
        nested_subject = re.search(
            r"\b(?:(?P<explicit>that|whether)|(?P<implicit>"
            + product_auxiliary
            + r"(?:verify|check|assert))(?!\s+(?:that|whether)\b))"
            r"\s+(?P<subject>(?:(?:the|an?)\s+)?"
            r"(?:[\w-]+\s+)*?(?:ui|api|application|interface|service|cli|endpoint|renderer|"
            r"reviewers?|maintainers?|authors?|operators?))\s+(?P<nested_aux>"
            + product_auxiliary
            + r")?\s*$",
            subject,
            re.I,
        )
        if (
            nested_subject
            and nested_subject["implicit"]
            and (
                nested_subject["nested_aux"]
                or re.search(r"\b(?:who|which|that)\b", subject[: nested_subject.start()], re.I)
            )
        ):
            # A check predicate inside a relative qualifier cannot supply
            # the outer delivery's actor. Decline ambiguous attachment.
            nested_subject = None
        if nested_subject:
            # A direct nested clause's actor governs this operation, not a
            # reviewer merely asked to verify that product behavior. An outer
            # relative clause with another verb cannot match this boundary.
            subject = nested_subject["subject"]
        subject = re.split(product_auxiliary, subject, maxsplit=1, flags=re.I)[0]
        plain_subject = re.sub(r"^\s*(?:[-*]\s*(?:\[[ xX]\]\s*)?)?", "", subject)
        if re.match(
            r"(?:for|when|while|during|after|before|if|once|under|with|without|upon)\b",
            plain_subject,
            re.I,
        ):
            fronted = re.match(
                r"(?P<adjunct>.*?)\s+(?P<subject>(?:the|an?)\s+.+)$", plain_subject, re.I
            )
            supported_adjunct = (
                r"for reviewers? access|for backward compatibility|under reviewers? supervision|"
                r"when reviewers? requests? access|"
                r"(?:when|while) (?:using|testing|accessing|operating) [\w-]+"
            )
            if not fronted or not re.fullmatch(supported_adjunct, fronted["adjunct"], re.I):
                # A partial grammar must decline unknown attachments. In
                # particular, never consume "maintainers of" or an unknown
                # human role to reach a product noun in its modifier.
                return False
            subject = fronted["subject"]
        actor_head = re.search(
            r"\b(?:(?:api|ui)\s+)?(?:reviewers?|maintainers?|authors?|operators?)\b"
            r"|\b" + _EVIDENCE_PRODUCT_ACTOR_NOUN + r"\b",
            subject,
            re.I,
        )
        if actor_head and re.search(
            r"\b(?:reviewers?|maintainers?|authors?|operators?)\b", actor_head[0], re.I
        ):
            # Preserve the initial human head regardless of later modifiers;
            # a product noun inside that modifier cannot change the actor.
            return False
        # A participial modifier can qualify an already named actor, but an
        # introductory "When using OAuth" precedes the actual actor. Never
        # discard a later subject merely because the introduction uses a verb.
        for qualifier in re.finditer(r"\b(?:using|testing|accessing|operating)\b", subject, re.I):
            if re.search(
                r"\b(?:reviewers?|maintainers?|authors?|operators?|"
                + _EVIDENCE_PRODUCT_ACTOR_NOUN
                + r")\b",
                subject[: qualifier.start()],
                re.I,
            ):
                subject = subject[: qualifier.start()]
                break
        # Relative/prepositional modifiers do not change the subject head:
        # "reviewer of the endpoint" is human; "endpoint used by reviewers"
        # is a product. Introductory words need no arbitrary length ceiling.
        subject = re.split(
            r"\b(?:of|that|which|who|" r"(?:used|operated|provided|managed)\s+by)\b",
            subject,
            maxsplit=1,
            flags=re.I,
        )[0]
        words = re.findall(r"[\w-]+", subject.lower())
        product_destination = bool(
            re.search(
                r"^\s*(?:in|into|to|as)\s+(?:(?:its|the|an?)\s+)?"
                r"(?:(?:json|api|audit|output)\s+)*"
                r"(?:responses?|payloads?|outputs?|fields?|records?|storage|data)\b"
                r"|^\s*(?:fields?|metadata)\b|^\s+" + body_component,
                destination,
                re.I,
            )
        )
        field_operation = bool(
            re.fullmatch(
                r"(?:include|contain|display|show|store|return|emit|render|expose|link)\w*",
                operation[0],
                re.I,
            )
        )
        review_destination = bool(
            re.search(
                r"\b(?:with|containing|including)\s+(?:[\w-]+\s+)*?"
                r"(?:results?|evidence|transcripts?|command outputs?)\b"
                r"|\b(?:on|in|to)\s+(?:(?:the|this|reviewing)\s+)?(?:pr|pull request)\b",
                destination,
                re.I,
            )
            or (
                re.fullmatch(
                    r"\s*"
                    + evidence_modifiers
                    + r"(?:evidence|artifacts?|transcripts?|command outputs?)\s+"
                    + destination_preposition_head
                    + r"\s+(?:(?:the|an?)\s+)?",
                    prefix[operation.end() :],
                    re.I,
                )
                and not re.match(r"\s+" + body_component, destination, re.I)
            )
        )
        return bool(
            words
            and words[-1] in _EVIDENCE_PRODUCT_ACTOR_WORDS
            and (capability or product_destination or (field_operation and not review_destination))
        )

    perfect_delivery_prohibition = re.compile(
        r"\b(?:has|have|had|will)\s+"
        + delivery_adverbs
        + r"(?:not|never|no\s+longer)\s+"
        + delivery_adverbs
        + r"(?:have\s+"
        + delivery_adverbs
        + r")?"
        + r"(?:been\s+(?:being\s+)?"
        + delivery_adverbs
        + r")?"
        + delivery_operation,
        re.I,
    )
    progressive_delivery_prohibition = (
        r"\b(?:is|are|was|were|will|must|shall)\s+"
        + delivery_adverbs
        + r"(?:not|never|no\s+longer)\s+"
        + delivery_adverbs
        + r"(?:be\s+|been\s+)?(?:being\s+)?"
        + delivery_adverbs
        + r"(?=\w*ing\b)"
        + delivery_operation
    )
    aspect_delivery_prohibition = re.compile(
        perfect_delivery_prohibition.pattern
        + "|"
        + progressive_delivery_prohibition
        + r"|\b(?:is|are|was|were)\s+"
        + delivery_adverbs
        + r"(?:not|never|no\s+longer)\s+"
        + delivery_adverbs
        + r"(?:being\s+)?"
        + delivery_adverbs
        + _EVIDENCE_DELIVERY_PARTICIPLE_START
        + delivery_operation,
        re.I,
    )
    negative_requirement_action = (
        r"\b"
        + negative_requirement_governor
        + r"\s+"
        + delivery_adverbs
        + r"(?:"
        + delivery_action_prefix
        + r")?"
        + delivery_adverbs
        + delivery_operation
    )
    evidence_prohibition = re.compile(
        negative_requirement_action + r"|" + aspect_delivery_prohibition.pattern + r"|"
        r"\b"
        + negative_requirement_governor
        + r"\s+"
        + delivery_adverbs
        + r"be\s+(?="
        + destination_preposition
        + delivery_destination_item
        + r")|"
        r"\b(?:(?:do|does|did)\s+not|never|no\s+longer)\s+"
        + mandatory_auxiliary
        + r"\s+"
        + delivery_adverbs
        + r"(?:"
        + passive_delivery_prefix
        + r")?"
        + delivery_adverbs
        + delivery_operation
        + r"(?:\s+"
        + evidence_modifiers
        + r"(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|pr comments?|pull request comments?))?|"
        r"\b(?:(?:do|does|did)\s+not|never|no\s+longer)\s+"
        + mandatory_auxiliary
        + r"\s+be\s+(?="
        + destination_preposition
        + delivery_destination_item
        + r")|"
        r"\b(?:never|no\s+longer)\s+" + delivery_adverbs + delivery_operation + r"|"
        r"\b(?:"
        + delivery_governor_auxiliary
        + r")\s+"
        + delivery_adverbs
        + r"(?:not|never|no\s+longer)\s+"
        + delivery_adverbs
        + r"(?:"
        + passive_delivery_prefix
        + r")?"
        + delivery_adverbs
        + delivery_operation
        + r"(?:\s+"
        + evidence_modifiers
        + r"(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|pr comments?|pull request comments?))?"
        + r"|"
        r"\b(?:must|shall|may|should|can|do|does|did|will)\s+"
        + r"(?=(?:(?:not|never|be|have|been|being)\s+){0,5}"
        + r"(?:also|now|still|already|[\w-]+ly)\s+)"
        + delivery_adverbs
        + r"(?:not|never)\s+"
        + delivery_adverbs
        + r"(?:"
        + passive_delivery_prefix
        + r")?"
        + delivery_adverbs
        + delivery_operation
        + r"(?:\s+"
        + evidence_modifiers
        + r"(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|pr comments?|pull request comments?))?"
        + r"|"
        r"\b(?:evidence|artifacts?|transcripts?|command outputs?)\s+"
        r"(?:has|have|had|can|could|would|will|should|may|must|shall)\s+(?:not|never)\s+"
        r"(?:been|be)\s+(?:(?:being|\w+ly)\s+)*" + delivery_operation + r"|"
        r"\b(?:"
        + mandatory_auxiliary
        + r"|may|should|can|do|does|did)\s+(?:not|never)\s+(?:be\s+)?"
        + response_operation
        + r"(?:\s+(?:[\w/-]+\s+){0,4}(?:evidence|artifacts?|transcripts?|command outputs?|pr comments?|pull request comments?)\b)?|"
        r"\b(?:evidence|artifacts?|transcripts?|command outputs?)\s+"
        r"(?:does|do|did)\s+(?:not|never)\s+(?:need|have)\s+to\s+"
        + passive_delivery_prefix
        + response_operation
        + r"|"
        r"\bnever\s+(?:upload|attach|provide|publish|post|record|capture|include|document|generate|link|add|leave)\w*\b|"
        r"\b(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|"
        r"pr comments?|pull request comments?)\s+(?:is|are|was|were)\s+"
        r"(?:not|never|no\s+longer)\s+(?:being\s+)?"
        r"(?:uploaded|attached|provided|published|posted|recorded|captured|included|documented|generated|linked)\b|"
        r"\b(?:(?:is|are|was|were)\s+(?:not|never|no\s+longer)\s+"
        r"(?:required|needed|mandated|expected|supposed|obliged|allowed|permitted)\s+to|"
        r"(?:does|do|did)\s+not\s+(?:need|have)\s+to|needs?\s+not)\s+"
        + r"(?:"
        + passive_delivery_prefix
        + r")?"
        + delivery_operation
        + r"|"
        r"\bno\s+(?:\w+\s+){0,3}(?:evidence|artifacts?|transcripts?|command outputs?|"
        r"workflow runs?|pr comments?|pull request comments?)"
        r"\s+(?:is|are)\s+(?:required|needed|mandatory)\b"
        r"|\b(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|"
        r"pr comments?|pull request comments?)"
        r"\s+(?:is|are)\s+not\s+(?:required|needed|mandatory)\b"
        r"(?:\s+to\s+(?:" + delivery_action_prefix + r")?" + delivery_operation + r")?"
        r"|\b(?:must|shall|may|should|can|do|does|did)\s+not\s+"
        r"(?:upload|attach|provide|publish|post|record|capture|include|document|generate|link|add|leave)\b"
        r"(?:\s+(?:the\s+|an?\s+|any\s+)?(?:[\w-]+\s+){0,4}"
        r"(?:evidence|artifacts?|transcripts?|"
        r"command outputs?|workflow runs?|pr comments?|pull request comments?))?"
        r"|\b(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|"
        r"pr comments?|pull request comments?)\s+"
        r"(?:must|shall|may|should)\s+not\s+be\s+"
        r"(?:uploaded|attached|provided|published|posted|recorded|captured|"
        r"included|documented|generated|linked)\b"
        r"|\bneither\s+"
        + evidence_modifiers
        + r"(?:evidence|artifacts?|transcripts?|command outputs?|"
        r"workflow runs?|pr comments?|pull request comments?)\s+nor\s+"
        + evidence_modifiers
        + r"(?:evidence|artifacts?|transcripts?|command outputs?|"
        r"workflow runs?|pr comments?|pull request comments?)\s+"
        r"(?:is|are)\s+(?:required|needed|mandatory)\b"
        r"|\bno\s+(?:\w+\s+){0,4}(?:evidence|artifacts?|transcripts?|command outputs?|"
        r"workflow runs?|pr comments?|pull request comments?)\s+"
        r"(?:(?:must|shall|may|should)\s+(?:not\s+)?be|was|were|is|are)\s+"
        r"(?:left|added)\b"
        r"|\bno\s+(?:\w+\s+){0,4}(?:evidence|artifacts?|transcripts?|command outputs?|"
        r"workflow runs?|pr comments?|pull request comments?)\s+"
        r"(?:must|shall|may|should)\s+(?:not\s+)?(?:be\s+)?"
        r"(?:uploaded|attached|provided|published|posted|recorded|captured|"
        r"included|documented)\b"
        r"|\b(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|"
        r"pr comments?|pull request comments?)\s+need\s+not\s+(?:be\s+)?"
        r"(?:uploaded|attached|provided|published|posted|recorded|captured|"
        r"included|documented)\b"
        r"|\bno\s+(?:\w+\s+){0,4}(?:evidence|artifacts?|transcripts?|command outputs?|"
        r"workflow runs?|pr comments?|pull request comments?)\s+is\s+generated\b"
        r"|\b(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|"
        r"pr comments?|pull request comments?)\s+(?:does|do)\s+not\s+need\s+(?:to\s+be\s+)?"
        r"(?:uploaded|attached|provided|published|posted|recorded|captured|"
        r"included|documented|generated)\b"
        r"|\bno\s+(?:\w+\s+){0,4}(?:evidence|artifacts?|transcripts?|command outputs?|"
        r"workflow runs?|pr comments?|pull request comments?)\s+needs?\s+to\s+be\s+"
        r"(?:uploaded|attached|provided|published|posted|recorded|captured|"
        r"included|documented|generated)\b",
        re.I,
    )
    negative_gate = re.compile(
        r"(?:\b(?:must\s+not|shall\s+not|may\s+not|can\s+not|cannot|can't|"
        r"do\s+not|does\s+not|no|never)\s+"
        r"(?:\w+\s+){0,3}(?:proceed\w*|merge\w*|ship\w*|release\w*|complete\w*|pass\w*)\b"
        r"|\bnever\s+(?:\w+\s+){0,5}proceed\w*\b)"
        r".{0,160}\b(?:without|unless|until)\b.{0,160}"
        r"\b(?:attach\w*|upload\w*|evidence|artifacts?|transcripts?|"
        r"command outputs?|workflow runs?|pr comments?|pull request comments?)\b",
        re.I,
    )
    criteria: list[str] = []
    paragraph_break = False
    # A literal may contain apparent list items and blank paragraphs. Keep it
    # intact until the literal-aware removal below; only unquoted newlines may
    # split criteria. Do not change the original text used by other guards.
    criterion_input = re.sub(
        quoted_evidence_literal,
        lambda match: re.sub(r"\r\n|\r|\n", " ", match[0]),
        acceptance,
    )
    for raw_line in criterion_input.splitlines():
        line = raw_line.strip()
        if not line:
            paragraph_break = True
            continue
        if criteria and not paragraph_break and not re.match(r"^(?:[-*+]|\d+[.)])\s+", line):
            criteria[-1] += " " + line
        else:
            criteria.append(line)
        paragraph_break = False
    for criterion in criteria:
        # Canonicalize supported list markers once so every downstream negation,
        # product-output and checklist guard uses the same established syntax.
        criterion = re.sub(r"^\s*(?:[-*+]|\d+[.)])(?=\s)", "-", criterion)
        criterion = re.sub(r"\bcannot\b", "can not", criterion, flags=re.I)
        criterion = re.sub(r"\bwon['’]t\b", "will not", criterion, flags=re.I)
        criterion_checklist = bool(re.match(r"^\s*(?:[-*+]|\d+[.)])\s*\[[ xX]\]", criterion))
        criterion_bullet = bool(re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", criterion))
        # Quoted parser inputs are examples, including their verbs and clause
        # delimiters. Remove only the literal following the parser operation;
        # an actual delivery instruction after the example still applies.
        criterion = re.sub(
            r"\bquot(?:e|es|ed|ing)\s+(?:the\s+(?:phrase|string|text)\s+)?"
            r"(?P<example>" + quoted_evidence_literal + r")",
            lambda match: match.group(0)[: match.start("example") - match.start()] + " ",
            criterion,
            flags=re.I,
        )
        criterion = re.sub(
            r"\b(?:parser|verifier|code|script|implementation)\b.{0,80}?"
            r"\b(?:recogniz|pars|detect|classif|match|identif|support|handl|validat)\w*\b\s*"
            r"(?:(?:the|a|an|phrase|syntax|example|literal|string|text|quoted|following)\b\s*){0,4}"
            r"(?::\s*)?"
            r"(?P<example>" + quoted_evidence_literal + r")",
            lambda match: match.group(0)[: match.start("example") - match.start()] + " ",
            criterion,
            flags=re.I,
        )
        # Exact quoted destination names remain destinations. Parser examples
        # were removed above; longer quoted labels/instructions stay opaque so
        # their verbs and conjunctions cannot create delivery obligations.
        criterion = re.sub(
            quoted_evidence_literal,
            lambda match: (
                match[0][1:-1]
                if re.fullmatch(review_destination_noun, match[0][1:-1], re.I)
                else " " * len(match[0])
            ),
            criterion,
        )
        criterion = normalize_product_coordination(criterion)
        # A bare review channel's relative presence predicate has its own
        # governor. Separate it before enclosing prohibitions/alternatives can
        # consume its antecedent; named product components and availability
        # qualifiers are not presence deliveries. Quoted examples are already
        # protected above. Keep the destination in the enclosing clause too.
        criterion = _resolve_symbol("_normalize_relative_review_presence")(criterion)
        criterion = shared_passive_product_review_destination.sub(
            lambda match: (
                match["predicate"] + (match["preposition"] or "in ") + match["destination"]
            ),
            criterion,
        )
        # Shared destinations retain their predicate after actor inheritance.
        criterion = shared_storage_review_destination.sub(
            lambda match: (
                shared_storage_delivery_predicate(match)
                + (match["preposition"] or "in ")
                + match["destination"]
            ),
            criterion,
        )
        # Split independent mandatory clauses after optional evidence, including
        # named actors and modified subjects. Extra noun modifiers need a modal
        # so adjective lists such as "failing and restored passing transcript"
        # stay attached to their delivery verb.
        named_actor_delivery_predicate = (
            r"(?:(?!(?:and|or|but|while|whereas)\b)[\w-]+\s+){1,6}(?="
            + delivery_governor_auxiliary
            + r"\s+)"
            + coordinated_governor
            + delivery_operation
            + r"|"
            + qualified_delivery_actor
            + r"(?:(?:not|never|no\s+longer)\s+"
            + delivery_adverbs
            + r")?"
            + delivery_operation
        )
        elided_review_delivery_predicate = (
            delivery_adverbs
            + passive_delivery_prefix
            + delivery_adverbs
            + delivery_operation
            + r"\s+"
            + bound_review_destinations
            + r"|"
            + delivery_adverbs
            + r"have\s+"
            + delivery_adverbs
            + _EVIDENCE_DELIVERY_PARTICIPLE_START
            + delivery_operation
            + r"\s+"
            + evidence_modifiers
            + r"(?:evidence|artifacts?|transcripts?|command outputs?)\s+"
            + bound_review_destinations
        )
        clause_boundary = (
            # A mandate in a later sentence cannot govern a descriptive evidence
            # noun in the preceding one. Retain pronoun delivery inheritance via
            # the existing antecedent binding below; quoted literals are inert.
            r"[.!?]\s+(?=(?-i:[A-Z]))|"
            r"\s*;\s*|,?\s+(?:but|whereas)\s+|"
            r"(?:,?\s+(?:and|or)\s+)(?=(?:" + elided_review_delivery_predicate + r"))|"
            r"(?:,?\s+(?:and|while)\s+)(?="
            + delivery_governor_auxiliary
            + r"\s+)(?="
            + coordinated_governor
            + delivery_operation
            + r")|"
            r"(?:,?\s+(?:and|while)\s+)(?="
            + review_destination_noun
            + r"\s+"
            + independent_review_predicate
            + r")|"
            r"(?:,?\s+(?:and|while)\s+|[,.!?]\s+)(?="
            r"(?:optionally\s+)?(?:"
            r"(?:an?\s+|the\s+)?(?:validation\s+|exact-head\s+)?"
            r"(?:evidence|artifacts?|transcripts?|command outputs?|"
            r"workflow runs?|pr comments?|pull request comments?)|"
            r"(?:an?\s+|the\s+)?(?:[\w-]+\s+){1,4}?"
            r"(?:evidence|artifacts?|transcripts?|command outputs?|"
            r"workflow runs?|pr comments?|pull request comments?)\s+"
            r"(?:must|shall|needs?\s+to|(?:is|are)\s+(?:required|mandatory|needed))\b|"
            + named_actor_delivery_predicate
            + r"|"
            r"(?:publish|upload|attach|capture|record|provide|include|post|document|prove|show|link|add|leave)\b"
            r"))"
        )
        clause_evidence_antecedent: str | None = None
        proof_pronoun_delivery = re.compile(
            r"\b"
            + _EVIDENCE_DELIVERY_OPERATION
            + r".{0,40}\b(?:it|them|this|they|these|those|both)\b.{0,40}\b(?:pr|pull request|(?:(?:workflow|ci|github actions)\s+)?artifacts?)\b"
            r"|\b(?:it|them|this|they|these|those|both)\b.{0,40}"
            r"\b(?:attached|uploaded|published|posted|recorded|captured|provided|"
            r"included|documented|linked)\b.{0,40}\b(?:pr|pull request|(?:(?:workflow|ci|github actions)\s+)?artifacts?)\b",
            re.I,
        )
        fragments = []
        # Shared-predicate destination lists are not independent clauses.
        # Preserve their original text and delimiters using recognized spans,
        # rather than making later noun-only fragments infer a missing verb.
        criterion_body_records, _ = body_occurrences(
            criterion, bool(negative_gate.search(criterion))
        )
        split_parts = []
        split_start = 0
        review_destination_spans = [
            match.span() for match in re.finditer(bound_review_destinations, criterion, re.I)
        ]
        for boundary_match in re.finditer(clause_boundary, criterion, re.I):
            # A period in an abbreviation/initialism is not a new sentence.
            # Literal/member/URL interiors were protected above or contain no
            # intervening whitespace. Keep the original governing operation.
            if boundary_match[0].startswith(".") and re.search(
                r"\b(?:(?:[a-z]\.){2,}|(?-i:[A-Z])\.|(?:etc|vs|dr|mr|mrs|prof|no|fig)\.)$",
                criterion[: boundary_match.start() + 1],
                re.I,
            ):
                continue
            if re.fullmatch(r",\s+", boundary_match[0]) and re.match(
                r"(?:that|which)\b", criterion[boundary_match.end() :], re.I
            ):
                # A punctuated relative predicate still belongs to its noun.
                continue
            independent_predicate = re.match(
                r"(?:"
                + review_destination_noun
                + r"\s+"
                + independent_review_predicate
                + r"|"
                + named_actor_delivery_predicate
                + r"|"
                + elided_review_delivery_predicate
                + r"|"
                + delivery_governor_auxiliary
                + r"\s+)",
                criterion[boundary_match.end() :],
                re.I,
            )
            if not independent_predicate and (
                any(
                    record["span"][0] <= boundary_match.start()
                    and boundary_match.end() <= record["span"][1]
                    for record in criterion_body_records
                )
                or any(
                    start <= boundary_match.start() and boundary_match.end() <= end
                    for start, end in review_destination_spans
                )
            ):
                continue
            split_parts.extend((criterion[split_start : boundary_match.start()], boundary_match[0]))
            split_start = boundary_match.end()
        split_parts.append(criterion[split_start:])
        for part_index in range(0, len(split_parts), 2):
            fragment = split_parts[part_index]
            boundary = split_parts[part_index - 1] if part_index else ""
            if (
                fragments
                and re.fullmatch(r"\s*,?\s*(?:and|or|but)\s+", boundary, re.I)
                and re.fullmatch(
                    r"\s*(?:" + elided_review_delivery_predicate + r")\s*[.!]?\s*",
                    fragment,
                    re.I,
                )
            ):
                prior_passive = re.search(
                    r"(?P<object>\b"
                    + evidence_modifiers
                    + r"(?:evidence|artifacts?|transcripts?|command outputs?))\s+"
                    + r"(?P<governor>"
                    + r"(?:"
                    + negative_requirement_governor
                    + r"|"
                    + delivery_governor_auxiliary
                    + r")"
                    + r"\s+"
                    + delivery_adverbs
                    + r"(?:(?:not|never|no\s+longer)\s+)?"
                    + delivery_adverbs
                    + r")"
                    + passive_delivery_prefix
                    + delivery_adverbs
                    + delivery_operation
                    + r"\s+"
                    + bound_review_destinations,
                    fragments[-1],
                    re.I,
                )
                prior_active = re.search(
                    r"(?P<actor>"
                    + qualified_delivery_actor
                    + r")"
                    + r"(?P<governor>(?:"
                    + negative_requirement_governor
                    + r"|"
                    + delivery_governor_auxiliary
                    + r")\s+"
                    + delivery_adverbs
                    + r"(?:(?:not|never|no\s+longer)\s+)?"
                    + delivery_adverbs
                    + r")"
                    + r"have\s+"
                    + delivery_adverbs
                    + _EVIDENCE_DELIVERY_PARTICIPLE_START
                    + delivery_operation
                    + r"\s+"
                    + evidence_modifiers
                    + r"(?:evidence|artifacts?|transcripts?|command outputs?)\s+"
                    + bound_review_destinations,
                    fragments[-1],
                    re.I,
                )
                prior_delivery = prior_passive or prior_active
                if prior_delivery:
                    # Elided review delivery retains its passive object or
                    # bounded active actor and governor, never product storage.
                    governor = prior_delivery["governor"]
                    if re.fullmatch(r"\s*,?\s*but\s+", boundary, re.I):
                        # Contrast starts a positive delivery, not a second
                        # prohibition. Preserve the modality, not its negation.
                        governor = re.sub(
                            r"\b(?:not|never|no\s+longer)\s+", "", governor, flags=re.I
                        )
                        governor = re.sub(r"\bdoes\s+need\s+to\b", "needs to", governor, flags=re.I)
                    subject = (
                        prior_passive["object"] + " " if prior_passive else prior_active["actor"]
                    )
                    fragment = subject + governor + fragment.lstrip()
            if (
                fragments
                and re.fullmatch(r"\s*,?\s*and\s+", boundary, re.I)
                and not re.match(r"\s*" + delivery_governor_auxiliary + r"\s+", fragment, re.I)
                and not re.match(r"\s*" + delivery_operation, fragment, re.I)
                and re.fullmatch(
                    r"\s*(?:(?!(?:and|or|but|must|shall|is|are|not|never)\b)[\w/-]+\s+){0,4}"
                    r"(?:evidence|artifacts?|transcripts?|command outputs?)\s+"
                    + bound_review_destinations
                    + r"\s*[.!]?\s*",
                    fragment,
                    re.I,
                )
            ):
                predicates = list(
                    re.finditer(
                        r"\b(?P<predicate>(?:"
                        + mandatory_auxiliary
                        + r"\s+)?(?:(?:not|never)\s+)?"
                        + delivery_operation
                        + r")\s+",
                        fragments[-1],
                        re.I,
                    )
                )
                if predicates:
                    fragment = predicates[-1]["predicate"] + " " + fragment.lstrip()
            if (
                fragments
                and re.fullmatch(r"\s*(?:,\s*(?:(?:and|or)\s*)?|(?:and|or)\s*)", boundary, re.I)
                and re.fullmatch(
                    r"\s*(?:(?:the|an?)\s+)?(?:pr comments?|pull request comments?|workflow artifacts?)"
                    r"(?:\s*,\s*(?:(?:and|or)\s+)?(?:(?:the|an?)\s+)?"
                    r"(?:pr comments?|pull request comments?|workflow artifacts?))*\s*",
                    fragment,
                    re.I,
                )
                and body_occurrences(fragments[-1] + boundary + fragment, False)[0]
            ):
                fragments[-1] += boundary + fragment
                continue
            if (
                fragments
                and re.fullmatch(r"\s*,?\s*(?:and|or)\s+", boundary, re.I)
                and re.search(r"\b" + capability_operation + r"\b", fragments[-1], re.I)
            ):
                combined = fragments[-1] + boundary + fragment
                capability_objects = list(
                    re.finditer(
                        r"\b(?:evidence|artifacts?|transcripts?|command outputs?|pr comments?|pull request comments?)\b",
                        combined,
                        re.I,
                    )
                )
                if capability_objects:
                    last_object = capability_objects[-1]
                    if last_object.start() >= len(
                        fragments[-1] + boundary
                    ) and product_comment_object(
                        combined[: last_object.start()], combined[last_object.end() :]
                    ):
                        # Only positive whole-chain recognition can preserve
                        # bare shared verbs across a coordination boundary.
                        # Semicolons and unknown/finite clauses stay separate.
                        fragments[-1] = combined
                        continue
            noun_only = re.fullmatch(
                r"\s*(?:(?:an?|the|validation|workflow|exact-head|evidence)\s+)*"
                r"(?:artifacts?|command outputs?|transcripts?|evidence\s+(?:links?|records?))\s*",
                fragment,
                re.I,
            )
            prior_product = fragments and re.search(
                r"\b"
                + response_subject
                + r"\s+"
                + "(?:"
                + product_auxiliary
                + ")?"
                + response_operation
                + r"|\b(?:[\w-]+\s+){1,6}"
                + product_auxiliary
                + r"(?:return|display|emit|render|expose)\w*\b",
                fragments[-1],
                re.I,
            )
            if noun_only and prior_product:
                fragments[-1] += " and " + fragment
            else:
                fragments.append(fragment)
        for line in fragments:
            # Destination nouns do not replace the proof antecedent. This keeps
            # an independent "record it in an artifact" bound to prior proof.
            object_line = re.sub(
                destination_preposition
                + r"(?:"
                + review_destination_noun
                + r"|(?:(?:the|an?)\s+)?artifacts?\b)",
                lambda match: " " * len(match[0]),
                line,
                flags=re.I,
            )
            objects = [
                m.group(0)
                for m in evidence_term.finditer(object_line)
                if not re.search(r"(?:pr|pull request) comments?", m.group(0), re.I)
            ]
            if objects:
                clause_evidence_antecedent = " and ".join(objects)
            resolved_antecedent = None
            working_line = line
            if clause_evidence_antecedent and not objects and proof_pronoun_delivery.search(line):
                working_line = re.sub(
                    r"\b(?:it|them|this|they|these|those|both)\b",
                    clause_evidence_antecedent,
                    line,
                    count=1,
                    flags=re.I,
                )
                resolved_antecedent = clause_evidence_antecedent
                working_line = _resolve_symbol("_normalize_plain_artifact_destinations")(
                    working_line
                )
                working_line = _resolve_symbol("_normalize_bare_artifact_destinations")(
                    working_line
                )
            # Excluded destinations are not delivery targets. Keep the
            # generic evidence object and other independent deliveries.
            # Optional inspection of a possession noun is not a delivery.
            # Match only the bounded subordinate supply noun clause so a
            # separate positive reviewer requirement remains authoritative.
            working_line = re.sub(
                qualified_delivery_actor
                + optional_delivery_modal
                + r"\s+"
                + delivery_adverbs
                + r"(?:inspect|review|check)\s+whether\s+"
                + product_actor
                + r"\s+"
                + possession_modifiers
                + r"(?:has|have|had)\s+"
                + possession_modifiers
                + r"(?:supply|supplies)\s+"
                + evidence_modifiers
                + r"(?:evidence|artifacts?|transcripts?|command outputs?)\s+"
                + bound_review_destinations,
                " ",
                working_line,
                flags=re.I,
            )
            working_line = re.sub(
                r"\b(?:outside|rather\s+than|instead\s+of)\s+"
                r"(?:(?:the|an?)\s+)?(?:pr|pull request)\s+comments?\b",
                "excluded destination",
                working_line,
                flags=re.I,
            )
            gate = bool(negative_gate.search(working_line))
            requirement_text = working_line if gate else evidence_prohibition.sub(" ", working_line)
            body_records, body_residual = body_occurrences(working_line, gate)
            # An optional evidence noun can be the object of a mandatory
            # explanation (for example, "a PR comment must explain why
            # artifacts are optional"). Remove only that optional subject;
            # do not discard a separate required channel in the same clause.
            # Destination-governed tails keep their polarity so checklist
            # phrasing such as "Validation output in a PR comment is optional"
            # cannot collapse into residual overall after the noun rewrite.
            requirement_text = re.sub(
                r"(?P<destination_optional>"
                + bound_review_destinations
                + r"\s+(?:is|are)\s+optional\b)|"
                r"\b(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|"
                r"pr comments?|pull request comments?)(?:\s+(?:upload|attachment|publication|"
                r"posting|capture|recording|generation))?\s+(?:is|are)\s+optional\b",
                lambda match: match["destination_optional"] or " ",
                requirement_text,
                flags=re.I,
            )
            if not evidence_term.search(requirement_text) and not body_records:
                continue
            checklist = criterion_checklist
            bullet = criterion_bullet
            # Object adjectives do not make their governing delivery optional.
            # Keep pre-operation modals and post-object conditions untouched.
            optional_requirement_text = re.sub(
                r"(?P<operation>\b"
                + mandatory_auxiliary
                + r"\s+"
                + delivery_adverbs
                + r"(?:"
                + passive_delivery_prefix
                + r")?"
                + delivery_adverbs
                + delivery_operation
                + r"\s+)"
                + evidence_modifiers
                + r"(?:evidence|artifacts?|transcripts?|command outputs?)\b",
                lambda match: match["operation"] + "evidence",
                requirement_text,
                flags=re.I,
            )
            optional_evidence = bool(
                re.search(
                    r"\boptional(?:ly)?\b(?![-/])|"
                    r"\b(?:artifacts?|pr comments?|pull request comments?)\s*,?\s+"
                    r"which\s+(?:may|can|could|would|should)\s+be\s+"
                    r"(?:skipped|omitted)\s*[.!]?\s*$|"
                    r"\b"
                    + optional_delivery_modal
                    + r"\s+"
                    + delivery_adverbs
                    + r"(?:(?:not|never|no\s+longer)\s+)?"
                    + delivery_adverbs
                    + r"(?:"
                    + passive_delivery_prefix
                    + r")?"
                    + delivery_adverbs
                    + delivery_operation
                    + r"|"
                    + conditional_evidence,
                    optional_requirement_text,
                    re.I,
                )
            )
            explanatory_comment = bool(
                re.search(
                    r"\b(?:pr comments?|pull request comments?)\b.{0,80}"
                    r"\b(?:explain|document)\w*\b.{0,80}\boptional\b",
                    requirement_text,
                    re.I,
                )
            )
            # Optional/conditional evidence clauses never create a hard floor,
            # whether or not the source used checklist syntax. Clause splitting
            # preserves a separate required comment/transcript on the same item.
            if (
                optional_evidence
                and not explanatory_comment
                and not any(record["disposition"] == "required" for record in body_records)
            ):
                continue
            meta_behavior = bool(
                re.search(
                    r"\b(?:parser|verifier|code|script|implementation)\b.{0,80}"
                    r"\b(?:recogniz|pars|detect|classif|match|identif|support|handl|validat)\w*\b"
                    r".{0,80}\b(?:evidence|artifacts?|transcripts?|command outputs?|"
                    r"workflow runs?|pr comments?|pull request comments?)\b",
                    requirement_text,
                    re.I,
                )
                or re.search(
                    r"\b(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|"
                    r"pr comments?|pull request comments?)\b.{0,40}"
                    r"\b(?:parser|verifier|code|script|implementation)\b.{0,80}"
                    r"\b(?:recogniz|pars|detect|classif|match|identif|support|handl|validat)\w*\b",
                    requirement_text,
                    re.I,
                )
                or re.search(
                    r"\b(?:parser|verifier|code|script|implementation)\b.{0,40}"
                    r"\b(?:evidence|artifacts?|transcripts?|command outputs?|workflow runs?|"
                    r"pr comments?|pull request comments?)\b.{0,80}"
                    r"\b(?:recogniz|pars|detect|classif|match|identif|support|handl|validat)\w*\b",
                    requirement_text,
                    re.I,
                )
            )
            # Requirements about understanding evidence syntax are software
            # behavior, not evidence-delivery requirements. Nominal upload
            # nouns (for example, "supports artifact uploads") are not delivery
            # verbs unless the criterion explicitly mandates upload/attach/etc.
            if meta_behavior:
                explicit_delivery = bool(
                    re.search(
                        r"\b(?:must|shall|required|needs? to)\s+(?:\w+\s+){0,4}"
                        r"(?:upload|attach|publish|post|record|capture|provide|include|document)\b",
                        requirement_text,
                        re.I,
                    )
                )
                if not explicit_delivery:
                    continue
            checklist_deliverable = bool(
                checklist
                # Removing a complete negative action leaves its object nouns.
                # A checkbox cannot turn those residual nouns into an obligation.
                # Explicit positive predicates and body records still gate below.
                and (gate or not evidence_prohibition.search(working_line))
                and evidence_term.search(requirement_text)
                # A checkbox around an investigative/software activity is not
                # itself a nominal evidence deliverable. Explicit delivery and
                # mandatory predicates below still apply to the same full text.
                and not re.match(
                    r"^\s*[-*]\s*\[[ xX]\]\s*(?:investigate|review|inspect|"
                    r"analy[sz]e|assess|audit|explore|compare|consider|evaluate|research|"
                    r"implement|support|test|validate)\b",
                    requirement_text,
                    re.I,
                )
                and not re.match(r"^\s*[-*]\s*\[[ xX]\]\s*no\s", requirement_text, re.I)
            )
            if not (
                gate
                or any(record["disposition"] == "required" for record in body_records)
                or checklist_deliverable
                or (checklist and requirement.search(requirement_text))
                or (bullet and requirement.search(requirement_text))
                or requirement.search(requirement_text)
            ):
                continue
            if body_records:
                for record in body_records:
                    if record["disposition"] == "required":
                        channels.update(record["destinations"])
                requirement_text = (
                    body_residual if gate else evidence_prohibition.sub(" ", body_residual)
                )
                if optional_evidence and not explanatory_comment:
                    continue
                if not evidence_term.search(requirement_text):
                    continue
            # Remove only a delivery object governed by a recognized product
            # capability. Qualifiers such as "validation" do not turn that
            # product input into workflow evidence. Classify the residual so
            # a separate reviewer obligation retains its own destination.
            bound_spans = []
            bound_end = -1
            for attached_object in (
                attached_object_pattern.finditer(requirement_text)
                if _bind_attached and not resolved_antecedent
                else ()
            ):
                if attached_object.start() < bound_end:
                    continue
                attached_delivery = attached_delivery_pattern.match(
                    requirement_text[attached_object.end() :]
                )
                if attached_delivery and evidence_term.fullmatch(
                    attached_delivery["actor"].strip()
                ):
                    # A noun qualifier is not a second actor/antecedent.
                    continue
                bound_destination = (
                    re.match(
                        r"\s+(?P<destination>" + bound_review_destinations + r")",
                        requirement_text[attached_object.end() + attached_delivery.end() :],
                        re.I,
                    )
                    if attached_delivery
                    else None
                )
                if attached_delivery and bound_destination:
                    # Bind the antecedent, mandatory predicate and destination
                    # before capability suppression. Reuse the same classifier
                    # on this isolated obligation, without inventing an actor
                    # or maintaining an artifact-only destination grammar.
                    # Actor qualifiers identify who delivers, not what is
                    # delivered. Keep only the bound object/predicate in the
                    # classifier input so "artifact reviewer" cannot replace
                    # a transcript or evidence object with an artifact channel.
                    predicate = " ".join(
                        part.strip()
                        for part in (
                            attached_delivery["auxiliary"],
                            attached_delivery["aspect"] or "",
                            attached_delivery["operation"],
                        )
                        if part.strip()
                    )
                    obligation = (
                        f"{attached_object['object']} {predicate}"
                        if attached_delivery["aspect"]
                        else f"{predicate} {attached_object['object']}"
                    )
                    destination = bound_destination["destination"]
                    destination_channels = set()
                    if re.search(
                        r"\b(?:pr|pull request)\s+(?:body|description)\b", destination, re.I
                    ):
                        destination_channels.add("body")
                    if re.search(
                        r"\b" + _EVIDENCE_PR_COMMENT_DESTINATION + r"\b", destination, re.I
                    ):
                        destination_channels.add("comments")
                    if re.search(artifact_destination_object, destination, re.I):
                        destination_channels.add("artifacts")
                    bare_pr = bool(
                        re.search(
                            r"\b(?:pr|pull request)\b(?!\s+(?:body|description|comments?)\b)",
                            destination,
                            re.I,
                        )
                    )
                    # A named destination selects its channel; an artifact
                    # antecedent is not a second upload obligation. A generic
                    # PR destination still needs object-specific classification.
                    if bare_pr or not destination_channels:
                        destination_channels.update(
                            _resolve_symbol("_required_evidence_channels")(
                                f"{obligation} {destination}", _bind_attached=False
                            )
                        )
                    channels.update(destination_channels)
                    bound_end = (
                        attached_object.end() + attached_delivery.end() + bound_destination.end()
                    )
                    bound_spans.append(
                        (
                            attached_object.start(),
                            bound_end,
                            " ",
                        )
                    )
                    continue
            for start, end, replacement in reversed(bound_spans):
                requirement_text = requirement_text[:start] + replacement + requirement_text[end:]
            product_spans = []
            for product_delivery in re.finditer(
                r"\b(?P<operation>"
                + delivery_operation
                + r")\s+(?P<object>"
                + evidence_modifiers
                + r"(?:evidence|artifacts?|transcripts?|command outputs?|pr comments?|pull request comments?)\b)",
                requirement_text,
                re.I,
            ):
                prefix = requirement_text[: product_delivery.end()]
                if re.search(capability_operation, prefix, re.I) and product_comment_object(
                    requirement_text[: product_delivery.start()] + product_delivery["operation"],
                    requirement_text[product_delivery.end() :],
                ):
                    attached_delivery = attached_delivery_pattern.match(
                        requirement_text[product_delivery.end() :]
                    )
                    product_spans.append(
                        (
                            *product_delivery.span(),
                            product_delivery["object"] if attached_delivery else " ",
                        )
                    )
            for start, end, replacement in reversed(product_spans):
                requirement_text = requirement_text[:start] + replacement + requirement_text[end:]
            if (bound_spans or product_spans) and not remaining_delivery(requirement_text):
                continue
            lower = requirement_text.lower()
            delivery_object = r"(?:command outputs?|transcripts?|artifacts?|evidence)\b"
            # Bind the destination to the immediate positive delivery object,
            # not a later prohibited pronoun clause such as 'do not attach it'.
            explicit_review_destination = bool(
                re.search(
                    r"\b" + _EVIDENCE_ACTIVE_DELIVERY_OPERATION + r"\s+"
                    r"(?:(?:the|an?|any)\s+)?" + artifact_destination_object + "|"
                    r"\b" + delivery_operation + r"\s+"
                    r"(?:(?!(?:and|or|but|must|shall|is|are|not|never)\b)[\w/-]+\s+){0,4}"
                    + delivery_object
                    + r"\s+"
                    + bound_review_destinations
                    + "|"
                    + delivery_object
                    + r"\s+(?:"
                    + delivery_governor_auxiliary
                    + r"\s+"
                    + delivery_adverbs
                    + passive_delivery_prefix
                    + delivery_adverbs
                    + r")?"
                    + delivery_operation
                    + r"\s+"
                    + bound_review_destinations,
                    requirement_text,
                    re.I,
                )
            )
            response_prefix = re.compile(
                r"\b(?:" + response_subject + r"|(?:command[- ]?outputs?|transcripts?)\s+api"
                r"|api\s+(?:command[- ]?outputs?|transcripts?)(?:\s+\w+){0,3}"
                r")\b\s+" + "(?:" + product_auxiliary + ")?" + response_operation,
                re.I,
            )
            response_match = response_prefix.search(requirement_text)
            if response_match and not explicit_review_destination:
                # Only the immediate object of this product operation is a
                # field noun. A later reviewer predicate must remain gating.
                response_object = requirement_text[response_match.end() :]
                # Normalize only bounded object nouns, never a later finite
                # predicate such as "records evidence in a PR comment".
                field_noun = (
                    r"(?:(?:links?|records?)(?:\s+(?:and|or)\s+(?:links?|records?))*"
                    r"\s+(?:to|of|for)\s+(?:(?:the|an?)\s+)?"
                    r"(?:(?:supporting|execution|validation|test|review|collected|recorded)\s+){0,3}evidence\b"
                    r"|(?:links?|records?)\s+as\s+fields?\b"
                    r"|evidence\s+(?:links?|records?)\b"
                    r"|(?:links?|records?)\b(?=\s*(?:$|[;,.!?]|(?:and|or)\b)))"
                )
                response_object = re.sub(
                    r"^\s+(?:(?:the|a|an)\s+)?"
                    + field_noun
                    + r"(?:\s*(?:,\s*(?:(?:and|or)\s+)?|(?:and|or)\s+)"
                    + r"(?:(?:the|a|an)\s+)?"
                    + field_noun
                    + r")*",
                    " evidence",
                    response_object,
                    count=1,
                    flags=re.I,
                )
                delivery_text = requirement_text[: response_match.start()] + response_object
                if not remaining_delivery(delivery_text):
                    continue
                requirement_text = delivery_text
                lower = requirement_text.lower()
            response_destination = re.search(
                r"\b(?:transcripts?|command outputs?)\b.{0,40}"
                r"\b(?:in|into|to)\b.{0,30}"
                r"\b(?:responses?|payloads?|return\s+values?)\b",
                requirement_text,
                re.I,
            )
            review_delivery = re.search(
                r"\b"
                + _EVIDENCE_ACTIVE_DELIVERY_OPERATION
                + r".{0,80}\b(?:in|into|to)\s+(?:the\s+)?(?:pr|pull request)\b",
                requirement_text,
                re.I,
            )
            if response_destination and not review_delivery:
                continue
            line_channels: set[str] = set()
            # Artifact domain nouns in product acceptance (UI, storage, icons)
            # are not workflow evidence deliverables. An explicit delivery into
            # PR content wins even when an API is the actor; otherwise a product
            # actor or product destination is application behavior, not evidence.
            if re.search(r"\b(?:workflow\s+)?artifacts?\b", lower):
                active_as_artifact_match = re.search(
                    _EVIDENCE_ACTIVE_AS_ARTIFACT_DELIVERY, requirement_text, re.I
                )
                active_as_artifact_delivery = bool(
                    active_as_artifact_match
                    and not re.search(
                        rf"\b(?:{optional_delivery_modal})\s+(?:\w+\s+){{0,8}}$",
                        requirement_text[: active_as_artifact_match.start()],
                        re.I,
                    )
                    and not re.search(
                        r"\b(?:may|can|could|would|should)\s+(?:be\s+)?"
                        r"(?:skipped|omitted|optional)\b",
                        requirement_text[active_as_artifact_match.end() :],
                        re.I,
                    )
                )
                explicit_artifact_delivery = bool(
                    active_as_artifact_delivery
                    or re.search(
                        r"\b"
                        + _EVIDENCE_ACTIVE_DELIVERY_OPERATION
                        + r"\s+(?:(?:an?|the|any|workflow|validation|exact-head|evidence)\s+){0,4}"
                        r"artifacts?\b",
                        requirement_text,
                        re.I,
                    )
                    or re.search(
                        r"\b"
                        + delivery_operation
                        + r"\s+"
                        + evidence_modifiers
                        + r"(?:evidence|command outputs?|transcripts?|coverage reports?|"
                        + _EVIDENCE_PROOF_ALIAS_NOUN
                        + r")\s+as\s+(?:(?:an?|the)\s+)?"
                        r"(?:(?:workflow|validation|exact-head|evidence)\s+)?artifacts?\b",
                        requirement_text,
                        re.I,
                    )
                    or re.search(
                        r"\b"
                        + mandatory_auxiliary
                        + r"\s+"
                        + passive_delivery_prefix
                        + r"(?:uploaded|attached|published|posted|recorded|captured|provided|"
                        r"included|documented)\s+as\s+(?:(?:an?|the)\s+)?"
                        r"(?:(?:workflow|validation|exact-head|evidence)\s+)?artifacts?\b",
                        requirement_text,
                        re.I,
                    )
                    or re.search(
                        r"\bartifacts?\b.{0,60}\b(?:must|shall|is|required|needs? to)"
                        r"(?:\s+\w+){0,3}\s+be\s+"
                        r"(?:uploaded|attached|published|posted|recorded|captured|provided|"
                        r"included|documented)\b",
                        requirement_text,
                        re.I,
                    )
                )
                product_artifact_destination = bool(
                    re.search(r"\bproduct\s+(?:upload|artifacts?)\b", lower)
                    or re.search(
                        r"\b(?:upload|attach|publish|post|record|capture|provide|include|document)"
                        r"\w*\b.{0,40}\bartifacts?\b"
                        r".{0,30}\b(?:through|to|into|in|via)\b.{0,30}"
                        r"\b(?:storage|database|data\s+store|object\s+store|bucket|"
                        r"filesystem|file\s+system|ui|interface|application|users?|"
                        r"responses?|payloads?|return\s+values?)\b",
                        requirement_text,
                        re.I,
                    )
                    or re.search(
                        r"\bartifacts?\b.{0,60}\b(?:uploaded|attached|published|posted|"
                        r"recorded|captured|provided|included|documented)\b.{0,40}"
                        r"\b(?:by|through|to|into|in|via)\b.{0,30}"
                        r"\b(?:storage|database|data\s+store|object\s+store|bucket|"
                        r"filesystem|file\s+system|ui|interface|application|users?|"
                        r"responses?|payloads?|return\s+values?)\b",
                        requirement_text,
                        re.I,
                    )
                )
                artifact_delivery_into_pr = bool(
                    re.search(
                        r"\b(?:upload|attach|publish|post|record|capture|provide|include|document)"
                        r"\w*\b.{0,60}\bartifacts?\b.{0,40}"
                        r"\b(?:to|into|in)\s+(?:the\s+)?(?:pr|pull request)\b",
                        requirement_text,
                        re.I,
                    )
                    or re.search(
                        r"\b(?:pr|pull request)\b.{0,40}"
                        r"\b(?:must\s+)?(?:include|contain|have)\b.{0,40}\bartifacts?\b",
                        requirement_text,
                        re.I,
                    )
                    or re.search(
                        r"\bartifacts?\b\s+(?:"
                        + mandatory_auxiliary
                        + r"|is|are|will)\s+(?:"
                        + passive_delivery_prefix
                        + r")?"
                        + delivery_operation
                        + r"\s+"
                        + bound_review_destinations,
                        requirement_text,
                        re.I,
                    )
                    or (
                        gate
                        and bool(re.search(r"\bartifacts?\b", lower))
                        and bool(re.search(r"\b(?:pr|pull request)\b", lower))
                    )
                )
                product_artifact_actor_match = re.search(
                    r"\b(?:ui|api|application|interface|service|worker|cli|database|"
                    r"users?|endpoint|renderer)\b\s+"
                    + "(?:"
                    + product_auxiliary
                    + r"|(?:is|are)\s+"
                    + delivery_adverbs
                    + ")?"
                    + r"(?:(?:"
                    + capability_operation
                    + r")\s+(?:"
                    + recipient_noun
                    + r"\s+(?:to\s+)?)?)?"
                    + delivery_operation
                    + r".{0,60}\bartifacts?\b",
                    normalize_product_capability(requirement_text),
                    re.I,
                )
                product_artifact_actor = bool(product_artifact_actor_match)
                product_artifact_review_delivery = bool(
                    re.search(
                        r"\b(?:pr|pull request)\s+(?:body|description)\b.{0,100}"
                        r"\b(?:workflow|ci|github actions)\s+artifacts?\b"
                        r"|\b(?:pr|pull request)\s+comments?\b.{0,100}"
                        r"\b(?:workflow|ci|github actions)\s+artifacts?\b"
                        r"|\b"
                        + product_evidence_object
                        + r"\b.{0,80}(?:\b(?:and|or)\s+|,\s*)"
                        + r"(?:in\s+)?(?:(?:the|an?)\s+)?"
                        + r"(?:workflow|ci|github actions)\s+artifacts?\b"
                        r"|\b"
                        + delivery_operation
                        + r"\s+"
                        + evidence_modifiers
                        + r"(?:evidence|command outputs?|transcripts?|coverage reports?|"
                        + _EVIDENCE_PROOF_ALIAS_NOUN
                        + r")\b.{0,60}\b(?:in|into|to)\s+"
                        + r"(?:(?:the|an?)\s+)?(?:workflow|ci|github actions)\s+artifacts?\b"
                        r"|\b"
                        + _EVIDENCE_ACTIVE_DELIVERY_OPERATION
                        + r"\s+(?:(?:the|an?)\s+)?(?:workflow|ci|github actions)\s+artifacts?\b",
                        requirement_text,
                        re.I,
                    )
                )
                passive_product_capability = bool(
                    re.search(
                        r"\b"
                        + product_actor
                        + r"\s+(?:"
                        + product_auxiliary
                        + r")?"
                        + capability_operation
                        + r"\s+"
                        + product_evidence_object
                        + r"to\s+"
                        + passive_delivery_prefix
                        + delivery_operation,
                        normalize_product_capability(requirement_text),
                        re.I,
                    )
                )
                product_artifact_actor = product_artifact_actor or passive_product_capability
                evidence_named_artifact = bool(
                    re.search(artifact_destination_object, lower)
                    or re.search(
                        r"\b(?:failing and passing |validation |exact-head |workflow |ci |build )artifacts?\b",
                        lower,
                    )
                    or re.search(r"\bvalidation artifacts?\b", lower)
                    or re.search(r"\brequired\s+evidence\s+artifacts?\b", lower)
                    or re.search(r"\bevidence\s+artifacts?\s*:", lower)
                    or re.search(
                        r"\bevidence\s+artifacts?\s+(?:is|are)\s+"
                        r"(?:required|mandatory|needed)\b",
                        lower,
                    )
                    or re.search(
                        r"\b(?:evidence\s+)?artifacts?\s+"
                        r"(?:upload|attachment|publication|posting|capture|recording|generation)"
                        r"\s+(?:is|are)\s+(?:required|mandatory|needed)\b",
                        lower,
                    )
                    or re.search(
                        r"\b(?:upload|attachment|publication|posting|capture|recording|generation)"
                        r"\s+of\s+(?:(?:an?|the|any|evidence|validation|workflow)\s+){0,4}"
                        r"artifacts?\s+(?:is|are)\s+(?:required|mandatory|needed)\b",
                        lower,
                    )
                )
                # A passive capability governs its complete destination list,
                # including mixed artifact/PR alternatives. A PR-shaped member
                # must not override that actor boundary as an artifact delivery.
                artifact_delivery_into_pr = (
                    artifact_delivery_into_pr and not passive_product_capability
                )
                evidence_named_artifact = evidence_named_artifact and not (
                    passive_product_capability
                    or (product_artifact_actor and not product_artifact_review_delivery)
                )
                if (
                    artifact_delivery_into_pr
                    or evidence_named_artifact
                    or (
                        explicit_artifact_delivery
                        and not (product_artifact_actor or product_artifact_destination)
                    )
                ):
                    artifact_description = bool(
                        re.search(
                            r"\bartifacts?\s+(?:metadata|preview|icon|schema|parser)\b", lower
                        )
                    )
                    if not artifact_description and (
                        artifact_delivery_into_pr
                        or evidence_named_artifact
                        or not (product_artifact_actor or product_artifact_destination)
                    ):
                        line_channels.add("artifacts")
                    elif not re.search(r"\b(?:pr comments?|pull request comments?)\b", lower):
                        continue
                elif not re.search(r"\b(?:pr comments?|pull request comments?)\b", lower):
                    continue
            comment_objects = list(
                re.finditer(
                    r"\b" + _EVIDENCE_PR_COMMENT_DESTINATION + r"\b",
                    requirement_text,
                    re.I,
                )
            )
            # Union delivery occurrences: a product object cannot erase an
            # earlier mandatory comment, and unresolved subjects keep the floor.
            product_comment_behavior = bool(comment_objects) and all(
                product_comment_object(
                    requirement_text[: item.start()],
                    requirement_text[
                        item.end() : (
                            comment_objects[index + 1].start()
                            if index + 1 < len(comment_objects)
                            else len(requirement_text)
                        )
                    ],
                )
                for index, item in enumerate(comment_objects)
            )
            explicit_comment_delivery = bool(
                (
                    explicit_review_destination
                    and re.search(
                        r"\b" + _EVIDENCE_PR_COMMENT_DESTINATION + r"\b", requirement_text, re.I
                    )
                )
                or re.search(
                    r"\b(?:" + _EVIDENCE_ACTIVE_DELIVERY_OPERATION + r"|add|leave|left|link)\w*\b"
                    r"(?:\s+\w+){0,10}\s+\b" + _EVIDENCE_PR_COMMENT_DESTINATION + r"\b",
                    requirement_text,
                    re.I,
                )
                or re.search(
                    r"\b" + _EVIDENCE_PR_COMMENT_DESTINATION + r"\b.{0,40}"
                    r"\b(?:(?:is|are)\s+(?:required|mandatory|needed)|"
                    + mandatory_auxiliary
                    + r"\b|"
                    r"(?:is|are|must|shall|needs? to)\s+(?:be\s+)?(?:posted|published)\b)",
                    requirement_text,
                    re.I,
                )
                or re.search(
                    r"\b(?:must|shall)\s+be\s+posted\s+in\s+(?:an?\s+|the\s+)?"
                    + _EVIDENCE_PR_COMMENT_DESTINATION
                    + r"\b",
                    requirement_text,
                    re.I,
                )
                or re.search(
                    r"\b(?:evidence|command outputs?|transcripts?)\b.{0,40}"
                    r"\b(?:(?:is|are)\s+(?:required|mandatory|needed)|"
                    + mandatory_auxiliary
                    + r"\s+"
                    + passive_delivery_prefix
                    + r"(?:provided|posted|published|recorded|captured|returned|displayed))"
                    r"\s+in\s+(?:an?\s+|the\s+)?" + _EVIDENCE_PR_COMMENT_DESTINATION + r"\b",
                    requirement_text,
                    re.I,
                )
                or re.search(
                    r"\b(?:evidence|command outputs?|transcripts?)\b.{0,40}\b"
                    + mandatory_auxiliary
                    + r"\s+be\s+in\s+(?:an?\s+|the\s+)?"
                    + _EVIDENCE_PR_COMMENT_DESTINATION
                    + r"\b",
                    requirement_text,
                    re.I,
                )
                or re.search(
                    r"\bexact-head\s+" + _EVIDENCE_PR_COMMENT_DESTINATION + r"\b",
                    requirement_text,
                    re.I,
                )
                or (
                    gate
                    and bool(re.search(r"\b" + _EVIDENCE_PR_COMMENT_DESTINATION + r"\b", lower))
                )
                or re.search(
                    r"\bthere\s+"
                    + mandatory_auxiliary
                    + r"\s+be\s+(?:(?:an?|the)\s+)?"
                    + _EVIDENCE_PR_COMMENT_DESTINATION
                    + r"\b",
                    requirement_text,
                    re.I,
                )
            )
            # Consume one product persistence operation and its immediate
            # storage destination, not later reviewer delivery predicates.
            if bound_product_delivery.search(requirement_text):
                delivery_text = bound_product_delivery.sub(" ", requirement_text, count=1)
                if not remaining_delivery(delivery_text):
                    continue
                requirement_text = delivery_text
                lower = requirement_text.lower()
            storage_operation = re.compile(
                r"\b(?:(?:the|an?)\s+)?(?:application|app|service|api|endpoint)\s+"
                + "(?:"
                + product_auxiliary
                + r"|(?:has|have|had|(?:will|won['’]t)\s+(?:(?:not|never|no\s+longer|"
                + delivery_adverb
                + r")\s+)*have)\s+(?:(?:not|never|no\s+longer|"
                + delivery_adverb
                + r")\s+)*)?"
                + r"(?:have\s+"
                + delivery_adverbs
                + r")?"
                + r"(?:"
                + passive_delivery_prefix
                + r")?"
                + delivery_adverbs
                + r"(?:(?:record|capture|attach|generate)\w*|save|persist|log)\s+"
                + r"(?:(?:the|an?)\s+)?"
                + evidence_modifiers
                + r"(?:transcripts?|command outputs?|evidence|artifacts?)\s+"
                r"(?:in|into|to|as)\s+(?:(?:its|the|an?)\s+)?"
                r"(?:database|audit log|storage|application log)\b"
                + r"(?!\s+(?:and|or)\s+(?:(?:in|into|to|for|as)\b|"
                + review_destination_noun
                + r"))",
                re.I,
            )
            if storage_operation.search(requirement_text):
                delivery_text = storage_operation.sub(" ", requirement_text, count=1)
                if not remaining_delivery(delivery_text):
                    continue
                requirement_text = delivery_text
                lower = requirement_text.lower()
            # Record aliases are product output only with an immediate bounded
            # product recipient, never merely because the actor is a service.
            product_output_operation = (
                response_operation + "|"
                r"record\w*\b(?=\s+(?:(?:the|an?)\s+)?"
                + evidence_modifiers
                + r"(?:command outputs?|transcripts?|evidence)\s+"
                + product_recipient
                + ")"
            )
            product_output_prefix = re.compile(
                r"^\s*(?:[-*]\s*(?:\[[ xX]\]\s*)?)?"
                r"(?!(?:[\w-]+\s+){0,5}(?:reviewers?|authors?|maintainers?|operators?|"
                r"validation|evidence)\b)"
                r"(?:[\w-]+\s+){1,6}"
                + product_auxiliary
                + r"(?:return|display|emit|render|expose)\w*\b|"
                r"\b(?:ui|api|application|interface|service|cli|endpoint|renderer)\b\s+"
                + "(?:"
                + product_auxiliary
                + ")?"
                + "(?:"
                + product_output_operation
                + ")",
                re.I,
            )
            product_output_match = product_output_prefix.search(requirement_text)
            reverse_product_output = bool(
                re.search(
                    r"\b(?:command outputs?|transcripts?)\b.{0,60}"
                    + "(?:"
                    + product_output_operation
                    + r"|record\w*\b(?=\s+"
                    + product_recipient
                    + ")"
                    + ")"
                    + r".{0,60}"
                    r"\b(?:ui|api|application|interface|service|cli|endpoint|renderer)\b",
                    requirement_text,
                    re.I,
                )
            )
            preserve_explicit_comment_delivery = bool(
                explicit_comment_delivery and not product_comment_behavior
            )
            if (
                product_output_match
                and not preserve_explicit_comment_delivery
                and not explicit_review_destination
            ):
                delivery_text = product_output_prefix.sub(" ", requirement_text, count=1)
                if not remaining_delivery(delivery_text):
                    continue
                requirement_text = delivery_text
                lower = requirement_text.lower()
            elif (
                reverse_product_output
                and not line_channels
                and not preserve_explicit_comment_delivery
                and not explicit_review_destination
            ):
                continue
            if re.search(r"\b" + _EVIDENCE_PR_COMMENT_DESTINATION + r"\b", lower):
                if explicit_comment_delivery and not product_comment_behavior:
                    line_channels.add("comments")
                elif not line_channels:
                    continue
            if not line_channels:
                # The capability normalizer leaves this internal marker as an
                # antecedent for a later independent pronoun delivery.  Alone,
                # it must not become an overall evidence floor.
                marker_stripped = re.sub(r"\bproduct capability evidence\b", " ", lower)
                if re.fullmatch(
                    r"[^;.!?\n]*\bproduct capability evidence\s*", lower
                ) and not remaining_delivery(marker_stripped):
                    continue
                command_behavior = bool(
                    re.search(
                        r"\b(?:cli\s+)?command\b\s+(?:(?:must|shall|will)\s+output|outputs)\b",
                        requirement_text,
                        re.I,
                    )
                )
                if command_behavior and not explicit_review_destination:
                    # A command that outputs JSON describes product behavior;
                    # it is not itself a request to deliver command output.
                    # Preserve a separate downstream evidence requirement.
                    delivery_text = re.sub(
                        r"\b(?:cli\s+)?command\b\s+(?:(?:must|shall|will)\s+output|outputs)\b",
                        " ",
                        requirement_text,
                        count=1,
                        flags=re.I,
                    )
                    if not remaining_delivery(delivery_text):
                        continue
                if re.search(r"\bworkflow runs?\b", lower):
                    without_workflow_run = re.sub(r"\bworkflow runs?\b", " ", lower)
                    workflow_status_only = bool(
                        re.fullmatch(
                            r"\s*(?:[-*]\s*(?:\[[ x]\]\s*)?)?"
                            r"(?:[\w-]+\s+){0,5}workflow runs?\s+"
                            r"(?:(?:must|shall|should|will)\s+(?:pass|succeed|finish|complete|"
                            r"be\s+(?:green|successful|passing|complete))|"
                            r"(?:is|are)\s+(?:required|needed|successful|passing|complete))"
                            r"(?:\s+[\w-]+)*\s*[.!]?\s*",
                            lower,
                        )
                        and not re.search(
                            r"\b(?:link\w*|urls?|provide\w*|include\w*|attach\w*|"
                            r"upload\w*|publish\w*|post\w*|record\w*|capture\w*)\b",
                            lower,
                        )
                    )
                    if workflow_status_only and not evidence_term.search(without_workflow_run):
                        # CI/workflow success belongs in the CI section, not
                        # artifact retrieval. Preserve a transcript/output named
                        # in the same clause rather than discarding the clause.
                        continue
                line_channels.add("overall")
            if (
                resolved_antecedent
                and "artifacts" in line_channels
                and re.search(r"\b(?:command outputs?|transcripts?)\b", resolved_antecedent, re.I)
                and not re.search(r"\b(?:pr comments?|pull request comments?)\b", lower)
            ):
                line_channels.add("overall")
            channels.update(line_channels)
    return channels


# Grammar classification is pure within this module. Retain only small criteria;
# every caller receives fresh mutable containers, never the cached values.
_EVIDENCE_CACHE_MAX_CHARS = 8192


@lru_cache(maxsize=512)
def _cached_evidence_channels(acceptance: str, bind_attached: bool) -> frozenset[str]:
    return frozenset(
        _resolve_symbol("_classify_evidence_channels")(acceptance, _bind_attached=bind_attached)
    )


def _required_evidence_channels(acceptance: str, *, _bind_attached: bool = True) -> set[str]:
    if len(acceptance) > _resolve_symbol("_EVIDENCE_CACHE_MAX_CHARS"):
        return _resolve_symbol("_classify_evidence_channels")(
            acceptance, _bind_attached=_bind_attached
        )
    return set(_resolve_symbol("_cached_evidence_channels")(acceptance, _bind_attached))


def _normalize_standalone_review_comment_alternatives(acceptance: str) -> str:
    """Express a counted standalone comment duty as a destination DNF list."""
    return re.sub(
        r"(?P<literal>" + _QUOTED_EVIDENCE_LITERAL + r")|"
        r"(?:\b(?:one|two|\d+)ormore\s+)?(?:the\s+|an?\s+)?"
        r"pr comments?\s+(?:is|are)\s+(?:required|needed|mandatory)\s+or\s+"
        r"evidence\s+(?P<governor>must|shall)\s+(?:be\s+)?"
        r"(?:posted|recorded|uploaded|attached|provided|published)\s+"
        r"(?P<preposition>in|into|to|as)\s+"
        r"(?P<destination>(?:(?:an?|the)\s+)?(?:(?:workflow|ci|github actions)\s+)?artifacts?)\b",
        lambda match: (
            match[0]
            if match["literal"]
            else "Evidence "
            + match["governor"]
            + " be posted in PR comment or "
            + match["preposition"]
            + " "
            + match["destination"]
        ),
        acceptance,
        flags=re.I,
    )


def _classify_evidence_options(acceptance: str) -> list[set[str]]:
    """Bounded destination ORs; every variant retains all independent clauses.

    Expand only concrete destination lists outside literals, then use the same
    actor/polarity/modality grammar for every complete acceptance variant. This
    is DNF (OR of AND channel sets), not a global any-channel presence shortcut.
    Ambiguous mixed conjunctions or excessive expansion retain the strict legacy
    requirement rather than dropping an obligation.
    """
    sections = _resolve_symbol("_requirement_sections")(acceptance)
    if sections != [acceptance]:
        # Each section's alternatives are independent duties (AND of DNF).
        # Deduplication bounds the result by the finite channel power set.
        classify_options = _resolve_symbol("_classify_evidence_options")
        options: set[frozenset[str]] = {frozenset()}
        for section in sections:
            options = {
                left | frozenset(right) for left in options for right in classify_options(section)
            }
        return [set(option) for option in sorted(options, key=lambda value: sorted(value))]
    acceptance = _resolve_symbol("_normalize_evidence_acceptance")(acceptance)
    acceptance = _resolve_symbol("_normalize_standalone_review_comment_alternatives")(acceptance)
    preposition = _EVIDENCE_DESTINATION_PREPOSITION
    destination = (
        r"(?:(?:the|an?)\s+)?(?:(?:pr|pull request)\s+(?:(?:body|description)\b"
        r"(?:\s+" + _REVIEW_BODY_COMPONENT + r")?|comments?\b"
        r"(?:\s+" + _REVIEW_BODY_COMPONENT + r")?)|"
        r"(?:(?:workflow|ci|github actions)\s+)?artifacts?\b)"
    )
    member = r"(?:" + preposition + r"\s+)?" + destination
    destination_list = re.compile(
        r"\b(?P<prep>"
        + preposition
        + r")\s+(?:either\s+)?(?P<items>"
        + destination
        + r"(?:(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)"
        + r"(?!"
        + member
        + r"\s+"
        + _INDEPENDENT_REVIEW_CLAUSE
        + r")"
        + member
        + r")+)",
        re.I,
    )
    masked = re.sub(_QUOTED_EVIDENCE_LITERAL, lambda m: " " * len(m[0]), acceptance)
    variants = [acceptance]
    # Right-to-left replacement keeps all original offsets valid.
    for match in reversed(list(destination_list.finditer(masked))):
        items = match["items"]
        if re.search(r"\band\b", items, re.I):
            continue
        # A comma-only list has no explicit alternative semantics.
        if not re.search(r"\bor\b", items, re.I):
            continue
        alternatives = re.split(r"\s*,\s*(?:or\s+)?|\s+or\s+", items, flags=re.I)
        # Product components are not alternative evidence deliveries. Classify
        # each bounded member with its original governing prefix before adding
        # independent trailing duties; those duties must not make a product
        # alternative appear nonempty and thereby waive its bare sibling.
        clause_start = (
            max(masked.rfind(";", 0, match.start()), masked.rfind("\n", 0, match.start())) + 1
        )
        governing_prefix = acceptance[clause_start : match.start()]

        def destination_member(item: str, inherited: str = match["prep"]) -> str:
            # An explicit member preposition is semantic (as an artifact vs
            # in PR content), not decoration inherited from the first member.
            return (
                item
                if re.match(r"^" + preposition + r"\s+", item, re.I)
                else inherited + " " + item
            )

        deliveries = []
        for item in alternatives:
            component = re.search(
                r"\b(?:pr|pull request)\s+(?P<channel>body|description|comments?)\b"
                r"\s+" + _REVIEW_BODY_COMPONENT,
                item,
                re.I,
            )
            if component:
                channel = (
                    "comments" if component["channel"].lower().startswith("comment") else "body"
                )
                isolated = governing_prefix + destination_member(item)
                if channel not in _resolve_symbol("_required_evidence_channels")(isolated):
                    continue
            deliveries.append(item)
        if deliveries:
            alternatives = deliveries
        if len(variants) * len(alternatives) > 32:
            return [_resolve_symbol("_required_evidence_channels")(acceptance)]
        variants = [
            variant[: match.start()] + destination_member(item) + variant[match.end() :]
            for variant in variants
            for item in alternatives
        ]
    required_channels = _resolve_symbol("_required_evidence_channels")
    options = []
    for variant in variants:
        channels = required_channels(variant)
        if channels not in options:
            options.append(channels)
    if not all(options):
        # Partial recognition is ambiguous, never permission to drop all
        # evidence. Retain original requirements, plus recognized obligations.
        return [required_channels(acceptance) | set().union(*options)]
    # Splitting a product component away from its coordinated review delivery
    # may suppress that delivery in every variant. Independent obligations can
    # make every variant nonempty, so the empty-option guard alone is insufficient.
    # Preserve original obligations absent from the union of recognized options.
    unrepresented = required_channels(acceptance) - set().union(*options)
    return [option | unrepresented for option in options]


@lru_cache(maxsize=512)
def _cached_evidence_options(
    acceptance: str,
    classifier: Callable[..., set[str]],  # noqa: ARG001 - cache key identity
) -> tuple[frozenset[str], ...]:
    # The classifier identity invalidates results if a caller substitutes it.
    return tuple(
        frozenset(option) for option in _resolve_symbol("_classify_evidence_options")(acceptance)
    )


def _required_evidence_options(acceptance: str) -> list[set[str]]:
    if len(acceptance) > _resolve_symbol("_EVIDENCE_CACHE_MAX_CHARS"):
        return _resolve_symbol("_classify_evidence_options")(acceptance)
    return [
        set(option)
        for option in _resolve_symbol("_cached_evidence_options")(
            acceptance, _resolve_symbol("_required_evidence_channels")
        )
    ]


__all__ = [
    "_QUOTED_EVIDENCE_LITERAL",
    "_MANDATORY_EVIDENCE_AUXILIARY",
    "_EVIDENCE_DELIVERY_ADVERB",
    "_EVIDENCE_DELIVERY_ADVERBS",
    "_EVIDENCE_DELIVERY_OPERATION",
    "_EVIDENCE_ACTIVE_DELIVERY_OPERATION",
    "_EVIDENCE_DELIVERY_PARTICIPLE_START",
    "_EVIDENCE_DELIVERY_IRREGULAR_STATE",
    "_EVIDENCE_PASSIVE_DELIVERY_OPERATION",
    "_EVIDENCE_OBJECT_MODIFIER_WORD",
    "_EVIDENCE_OBJECT_MODIFIERS",
    "_EVIDENCE_COUNT_MODIFIER",
    "_EVIDENCE_OBJECT_COUNTED_MODIFIERS",
    "_EVIDENCE_RECIPIENT_PREFIX",
    "_EVIDENCE_ACTOR_NOUN",
    "_EVIDENCE_DELIVERY_ACTOR_NOUN",
    "_EVIDENCE_PRODUCT_ACTOR_WORDS",
    "_EVIDENCE_PRODUCT_ACTOR_NOUN",
    "_EVIDENCE_ACTOR_QUALIFIER",
    "_EVIDENCE_DELIVERY_ACTOR_RELATIVE_QUALIFIER",
    "_is_evidence_delivery_actor_subject",
    "_EVIDENCE_PROOF_ALIAS_NOUN",
    "_EVIDENCE_OPTIONAL_MODAL",
    "_EVIDENCE_PASSIVE_PREFIX",
    "_EVIDENCE_COORDINATED_DELIVERY_PREDICATE",
    "_EVIDENCE_ADDITIVE_CONTRAST",
    "_NEGATIVE_EVIDENCE_ADJECTIVE_TAIL",
    "_NEGATIVE_EVIDENCE_ADJECTIVE_GOVERNOR",
    "_NEGATIVE_EVIDENCE_REQUIREMENT_GOVERNOR",
    "_INDEPENDENT_REVIEW_PREDICATE",
    "_ATTACHED_REVIEW_AVAILABILITY",
    "_INDEPENDENT_REVIEW_CLAUSE",
    "_EVIDENCE_DESTINATION_PREPOSITION",
    "_EVIDENCE_TEMPORAL_TAIL",
    "_REVIEW_BODY_COMPONENT_TEMPORAL",
    "_REVIEW_CONTENT_PARTICIPLE",
    "_REVIEW_CONTENT_PREPOSITION",
    "_REVIEW_BODY_COMPONENT_CONTENT",
    "_REVIEW_BODY_COMPONENT_WORD",
    "_REVIEW_BODY_COMPONENT",
    "_EVIDENCE_REVIEW_COMMENT_DESTINATION",
    "_DELIVERED_EVIDENCE_OBJECT_END",
    "_normalize_evidence_count_modifiers",
    "_normalize_review_comment_destinations",
    "_normalize_destination_first_checklist",
    "_normalize_passive_product_capabilities",
    "_normalize_plain_artifact_destinations",
    "_normalize_product_destination_lists",
    "_EVIDENCE_ARTIFACT_DESTINATION",
    "_EVIDENCE_PR_COMMENT_DESTINATION",
    "_EVIDENCE_ACTIVE_AS_ARTIFACT_DELIVERY",
    "_EVIDENCE_REVIEW_DESTINATION",
    "_EVIDENCE_DESTINATION_SEPARATOR_BASE",
    "_normalize_capability_deliveries",
    "_normalize_leading_review_destination_quantifier",
    "_EVIDENCE_PRODUCT_ACTOR",
    "_EVIDENCE_PRODUCT_RECIPIENT",
    "_EVIDENCE_PRODUCT_STORAGE",
    "_EVIDENCE_PRODUCT_DESTINATION",
    "_EVIDENCE_CONDITIONAL",
    "_EVIDENCE_RECORD_ALIASES",
    "_RELATIVE_REVIEW_PRESENCE_PREDICATE",
    "_normalize_passive_review_agents",
    "_normalize_relative_review_presence",
    "_normalize_bare_artifact_destinations",
    "_normalize_evidence_source_filename_qualifiers",
    "_normalize_review_content_qualifiers",
    "_requirement_sections",
    "_cached_evidence_normalization",
    "_normalize_evidence_acceptance",
    "_classify_evidence_channels",
    "_cached_normalized_evidence_channels",
    "_classify_normalized_evidence_channels",
    "_EVIDENCE_CACHE_MAX_CHARS",
    "_cached_evidence_channels",
    "_required_evidence_channels",
    "_normalize_standalone_review_comment_alternatives",
    "_classify_evidence_options",
    "_cached_evidence_options",
    "_required_evidence_options",
]

_DEFAULT_SYMBOLS: dict[str, Any] = {name: globals()[name] for name in __all__}
