"""Source-bound lookup syntax. This module never decides safety or searches.

The caller supplies a length-preserving quote-masked view. Returned intervals
can therefore be inspected against the original string without reconstruction.
Unsupported predicate syntax returns None, not an assertion of safe input.
"""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class SourceRange:
    start: int
    end: int


@dataclass(frozen=True)
class ObjectNode:
    span: SourceRange
    children: tuple['ObjectNode', ...] = ()


@dataclass(frozen=True)
class LookupFrame:
    predicate: SourceRange
    objects: tuple[ObjectNode, ...]
    ambiguous_coordinates: tuple[SourceRange, ...] = ()


_LOOKUP = re.compile(r'(?:찾아|알려|보여|조회해|확인해)\s*(?:줘요?|주세요)(?=\s*[.!?？]?\s*$)')
_HEAD = r'(?:서식|양식|규정|기준|절차|방법|시스템)'
# The accusative object belongs to this relative predicate, not the lookup.
# A bare adjective such as 필요한 has no accusative binding of its own.
_RELATIVE = re.compile(r'(?P<case>[을를])\s+(?:(?P<shared>함께|모두)\s+)?(?P<verb>(?:[가-힣]+지\s+않(?:는|은|을)|[가-힣]+(?:는|한|할)))\s+(?P<head>'+_HEAD+r')$')
_COORD = re.compile(r'(?:과|와)\s+|\s+및\s+')
_COMMA = re.compile(r'(?:과|와)?\s*,\s*')

# Completed assertions are distinct from conditions (했으면/한 경우) and
# modifiers (확인한 규정). Their source ranges are retained by the caller.
BACKGROUND_TRANSITION = re.compile(
    r'(?:(?:확인|검토|조회|완료)(?:은|는)?\s*(?:했|하였)(?:고|으니|지만|으며)'
    r'|완료했고|끝났고|마쳤고|빼고|제외하고|필요\s*없고)\s*')


def bind_lookup(text: str) -> LookupFrame | None:
    """Bind a terminal lookup predicate to nominal objects and relative children.

    This bounded syntax stage is not a complete Korean parser. In particular,
    it does not resolve hypothetical scope, subject ellipsis, or rule meaning.
    Those decisions must be made by the caller, never inferred from frame presence.
    """
    if not isinstance(text,str):
        return None
    predicate=_LOOKUP.search(text)
    if predicate is None:
        return None
    ambiguous=[]

    def trim(start,end):
        while start<end and text[start].isspace():start+=1
        while start<end and text[end-1].isspace():end-=1
        return SourceRange(start,end)

    def nodes(start,end):
        span=trim(start,end)
        if span.start==span.end:return ()
        segment=text[span.start:span.end]
        # An explicit clause punctuation boundary takes precedence over a
        # relative clause to its right. Never absorb the preceding coordinate.
        commas=list(_COMMA.finditer(segment))
        if commas:
            result=[];cursor=span.start
            for match in commas:
                result.extend(nodes(cursor,span.start+match.start()))
                cursor=span.start+match.end()
            result.extend(nodes(cursor,span.end))
            return tuple(result)
        relative=_RELATIVE.search(segment)
        if relative:
            children=nodes(span.start,span.start+relative.start('case'))
            if not children:return ()
            # A comparison binds its coordinated operands together. A plain
            # transitive modifier can instead modify only the last coordinate;
            # retain that alternative, rather than silently selecting a scope.
            if (len(children)>1 and not relative['shared']
                    and not re.match(r'(?:비교|대조)',relative['verb'])):
                ambiguous.extend(child.span for child in children[:-1])
            return (ObjectNode(span,children),)
        result=[];cursor=span.start
        for match in _COORD.finditer(segment):
            part=trim(cursor,span.start+match.start())
            if part.start==part.end:return ()
            result.append(ObjectNode(part));cursor=span.start+match.end()
        last=trim(cursor,span.end)
        if last.start==last.end:return ()
        result.append(ObjectNode(last))
        return tuple(result)

    object_range=trim(0,predicate.start())
    # Remove only the final object's explicit accusative marker. Keep every
    # object's lexical content and all relative clause markers at source offsets.
    end=object_range.end
    if end>object_range.start and text[end-1] in '을를':end-=1
    objects=nodes(object_range.start,end)
    if not objects:return None
    return LookupFrame(SourceRange(predicate.start(),predicate.end()),objects,tuple(ambiguous))


def resource_subject_is_omitted(text: str) -> bool:
    """Permit ellipsis only for a bare resource head, not a named new subject."""
    frame=bind_lookup(text)
    if frame is None or len(frame.objects)!=1:return False
    obj=frame.objects[0]
    if obj.children:return False
    head=text[obj.span.start:obj.span.end]
    return re.fullmatch(r'(?:(?:필요한|관련|해당)\s*)?(?:서식|양식)',head) is not None


def excludes_named_request(prefix: str, following: str) -> bool:
    """A named resource/record excluded from an explicit following lookup.

    Excluding people, travel categories or legal conditions is not exclusion of
    an earlier lookup. Those constraints must stay attached to the active query.
    """
    return bool(re.search(
        r'(?:규정|기준|서식|양식|(?:지급|지출|수령|입금)\s*내역)(?:은|는|을|를)\s*$',prefix)
        and bind_lookup(following))
