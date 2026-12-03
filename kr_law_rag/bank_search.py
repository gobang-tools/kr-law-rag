"""Single-unit local bank search, shared by legacy and request-scoped callers.
No HTTP, DB, network or model imports. Callers validate context and privacy first.
"""
import re

# National-contract statutes and their local counterparts (2026-11-08). A question with no local marker is a
# national-contract question: the local packs leave the candidate search, and with them the delegation
# children that hang off a found local statute (delegation_context attaches a decree article to its parent
# law item only).
NATIONAL_CONTRACT_PACKS=('law-national-contract','decree-national-contract','rule-national-contract')
# The contract family (2026-11-08 night, lever G): a 계약예규 answering at stage one must not keep a contract
# statute's whole text closed — the 예규's hand-picked provisions do not replace the statute (retired 8A: 29 of the
# 52 never-opened statutes lost to a sibling 예규). A statute outside the family still blocks as before.
CONTRACT_FAMILY=frozenset(NATIONAL_CONTRACT_PACKS)|frozenset(('rule-contract-execution','rule-service-contract-terms',
                                                                'rule-contract-negotiation','rule-public-enterprise-contract'))
# Below this merged top score a released title shows a wrong article 9 times in 10 (retired 7A/8A, LIVE); the
# score is a ranking input, not a probability — it only tells the evidence search when not to look confident.
LOW_CONFIDENCE_SCORE=8.0


def confidence_of(batches):
    """('top_score', 'LOW'|'OK') of the merged stage-one/stage-two rows; a cited article (inf) is always OK."""
    scores=[score for batch in batches for score,source in batch if 'related_context_of' not in source]
    if not scores:return 0.0,'LOW'
    finite=[s for s in scores if s!=float('inf')]
    if len(finite)<len(scores):   # a cited article was found: confident, and keep the JSON finite
        return (round(float(max(finite)),2) if finite else 0.0),'OK'
    top=max(finite)
    return round(float(top),2),('LOW' if top<LOW_CONFIDENCE_SCORE else 'OK')


def _family(ref):
    return 'contract' if ref in CONTRACT_FAMILY else ref


def _semantic_only(rows):
    """True for stage-one rows that all matched by meaning alone (none shares an asked word)."""
    return bool(rows) and all(source.get('match_kind')=='semantic' for _,source in rows)


def blocked_by_another_family(ref,primary):
    """True when a pack outside ``ref``'s family answered at stage one (``primary``: pack -> stage-one rows)."""
    return any(rows for other,rows in primary.items() if _family(other)!=_family(ref))
LOCAL_CONTRACT_PACKS=('law-local-contract','decree-local-contract','rule-local-contract')
LOCAL_CONTRACT_MARK=re.compile(r'지방|자치\s*단체|지자체|시청|구청|군청|도청|교육청|공유\s*재산|(?:시|군|구|도)\s*(?:의회|발주)')

search_local_templates = lambda _query: []
from kr_law_rag.packs import is_reference_pack, public_form
from kr_law_rag.rerank import rerank_bundles
from kr_law_rag.search import cited_articles, named_public_scope, delegation_context, form_matches_query, names_full_article_domain, primary_view, ranked_sources, search_sources, source_identity_conflict

def group(label,status='NOT_SEARCHED',items=None,**extra):
    return {'label':label,'status':status,'items':items or [],**extra}


def merge_public_results(batches):
    """Sort existing per-pack candidates, keeping definition context attached."""
    return [source for sources in merge_public_bundles(batches) for source in sources]


def merge_public_bundles(batches):
    """The merged order as [provision, *its definition context] bundles."""
    bundles=[]
    for batch in batches:
        parents={}
        for score,source in batch:
            if 'related_context_of' not in source:
                bundle=(score,source,[source]);bundles.append(bundle)
                parents[(source['pack_id'],source['id'])]=bundle
        for score,source in batch:
            if 'related_context_of' in source:
                parent=parents.get((source['pack_id'],source['related_context_of']))
                if parent is not None:parent[2].append(source)
                else:bundles.append((score,source,[source]))
    bundles.sort(key=lambda b:(-b[0],b[1]['pack_id'],b[1]['id']))
    return [sources for _,_,sources in bundles]


def empty_review(request,packs):
    pack=packs[request.pack_id]
    groups={'agency':group('기관 규정 · 합성'), 'public':group('공개 법령·행정규칙·자치법규'),
            'forms':group('등록 서식 · 합성'), 'notices':group('지자체 공고 · 합성'),
            'local_templates':group('로컬 승인 서식')}
    scoped=any(s.get('applies_to',{}).get('department') not in (None,'*') for s in pack['sources'])
    groups['agency'].update(scope_status='SELECTED' if request.department else 'COMMON_ONLY' if scoped else 'COMMON',
                           note=f'선택 소속: {request.department}' if request.department else '소속 미선택: 공통 근거만 조회합니다. 소속별 규정은 제외됩니다.' if scoped else '등록 공통 범위에서 조회합니다.')
    base={'groups':groups,'as_of':request.as_of,'pack_id':request.pack_id,
          'review_state':'HUMAN_REVIEW_REQUIRED','stored':False,'semantic_search':'NOT_USED',
          'warning':'등록 자료의 후보입니다. 기관 적용·현행성·질문에 필요한 근거가 모두 갖춰졌는지는 담당자 확인이 필요합니다.'}
    return base


def search_unit(request,packs,municipal,question_vector):
    pack=packs[request.pack_id]
    base=empty_review(request,packs)
    groups=base["groups"]
    families=set(getattr(request,'families',groups))
    templates=search_local_templates(request.q) if 'local_templates' in families else []
    if 'local_templates' in families:
        groups['local_templates'].update(status='CANDIDATES' if templates else 'NO_MATCH',items=templates)
    vector,semantic=question_vector(request.q) if families & {'agency','public'} else (None,'NOT_USED')
    base['semantic_search']=semantic
    context={'department':request.department} if request.department else None
    # Own rules and public references have separate lists and ranking budgets.
    # An affiliation pack's own trip guidance backs its drafts, not rule answers (artifacts/affiliation-20261103).
    if 'agency' in families and pack.get('show_own_rules') is False:
        groups['agency']['status']='NOT_SEARCHED'
    elif 'agency' in families:
        own={**pack,'reference_packs':[]}
        if source_identity_conflict(own,request.pack_id):
            groups['agency']['status']='SOURCE_CONFLICT'
        else:
            rows=search_sources(request.q,request.pack_id,request.as_of,{request.pack_id:own},
                                scope_context=context,query_vector=vector)
            groups['agency'].update(status='CANDIDATES' if rows else 'NO_MATCH',items=rows)
    if 'public' in families:
        searchable=[];unavailable=[];registered=[]
        named_scope=named_public_scope(request.q,packs)
        for ref in dict.fromkeys(pack.get('reference_packs',[])):
            law=packs.get(ref)
            if not is_reference_pack(law):
                unavailable.append({'pack_id':ref,'reason':'NOT_REGISTERED'});continue
            registered.append(ref)
            if named_scope is not None and ref not in named_scope:continue
            if source_identity_conflict(law,ref):
                unavailable.append({'pack_id':ref,'reason':'SOURCE_CONFLICT'});continue
            searchable.append(ref)
        # Hand-picked provisions first. Only when none of them answers does the search open the
        # rest of each full-article statute (behind its topic gate), so an answer found before stays.
        if any(r in searchable for r in NATIONAL_CONTRACT_PACKS) and not LOCAL_CONTRACT_MARK.search(request.q):
            searchable=[r for r in searchable if r not in LOCAL_CONTRACT_PACKS]
        # An article cited right after its pack's name is always reachable (design 2026-11-09 hint buttons, §5 exception ①):
        # seven registered names (three contract 예규 among them) do not narrow named_public_scope, so a question that names
        # another statute and cites such a pack would drop the cited pack from the scope. The cited pack comes back; the
        # ranking is unchanged. Only packs this agency registers, never a conflicting source.
        if named_scope is not None:
            for ref,_unit in cited_articles(request.q,{r:packs[r] for r in registered}):
                if ref not in searchable and ref not in named_scope and not source_identity_conflict(packs[ref],ref):
                    searchable.append(ref)
        coverage='SELECTED'
        primary={ref:ranked_sources(request.q,ref,request.as_of,{ref:{**packs[ref],'reference_packs':[]}},
                                    query_vector=vector,limit=5,tier='primary') for ref in searchable}
        # A statute whose business the question names is opened whole when its own hand-picked
        # provisions found nothing, even if another statute's did; with nothing found at all,
        # every full-article statute is opened (each still behind its topic gate). The national-contract
        # statutes are opened whole whenever the question names contract business, even when their
        # hand-picked provisions answered: 55 of 113 development questions cite only articles outside them.
        full=[ref for ref in searchable if packs[ref].get('primary_source_ids')
              and (not primary[ref] or (ref in NATIONAL_CONTRACT_PACKS and names_full_article_domain(ref,request.q)))
              and (not blocked_by_another_family(ref,primary) or names_full_article_domain(ref,request.q))]
        # A statute whose hand-picked provisions matched by meaning only (no asked word) is also opened, under the
        # same family gate; its whole text replaces them only when a provision there matches by word. Golden G3
        # (2026-11-08) lost the operating-hours article to a weak semantic hit among the hand-picked provisions.
        # The contract statutes keep their own opening levers (C3, C4, G above): opening it here moved development answers.
        weak=[ref for ref in searchable if ref not in full and ref not in CONTRACT_FAMILY and ref not in LOCAL_CONTRACT_PACKS and packs[ref].get('primary_source_ids') and _semantic_only(primary[ref])
              and (not blocked_by_another_family(ref,primary) or names_full_article_domain(ref,request.q))]
        opened=[]
        for ref in full+weak:
            rows=ranked_sources(request.q,ref,request.as_of,{ref:{**packs[ref],'reference_packs':[]}},
                                query_vector=vector,limit=5,tier='full')
            if rows and (ref not in weak or not _semantic_only(rows)):
                primary[ref]=rows;opened.append(ref)
        # An article cited right after a statute name ('국가계약법 시행규칙 제74조') comes first, even when the
        # hand-picked provisions shown first leave it out (2026-11-03).
        cited=[]
        for ref,unit in cited_articles(request.q,{r:packs[r] for r in searchable}):
            rows=[(float('inf'),source) for source in packs[ref]['sources']
                  if (m:=re.match(r'제\d+조(?:의\d+)?',source.get('clause') or '')) and m[0]==unit]
            if rows:
                cited.append(rows)
                if ref not in opened:opened.append(ref)
        batches=cited+list(primary.values())
        if opened:
            coverage='FULL_ARTICLES' if all(ref in opened for ref,rows in primary.items() if rows) else 'SELECTED_AND_FULL'
        scope={**primary_view(packs,registered),**{ref:packs[ref] for ref in opened}}
        # The optional local reranker may reorder the merged provisions; it adds and drops nothing.
        top_score,confidence=confidence_of(batches)
        bundles,rerank_state=rerank_bundles(request.q,merge_public_bundles(batches))
        merged=[source for sources in bundles for source in sources]
        public=delegation_context(request.q,request.as_of,merged,{ref:scope[ref] for ref in registered})
        groups['public'].update(status='PARTIAL' if unavailable else 'CANDIDATES' if public else 'NO_MATCH',
                                items=public,pack_ids=registered,unavailable=unavailable,rerank=rerank_state,
                                coverage=coverage,full_article_packs=opened,top_score=top_score,confidence=confidence,
                                # What this unit actually searched, and whether a statute name in the question narrowed it: the
                                # chat shows a scope line from these facts only, never from a label (eng rerun 2026-11-09 M1).
                                searched_pack_ids=list(searchable),named_scope_applied=named_scope is not None,
                                named_scope_pack_ids=[r for r in registered if named_scope is not None and r in named_scope])
    if 'forms' in families:
        form_rows=[]
        for form in pack.get('forms',[]):
            if form_matches_query(request.q,form):
                form_rows.append({**public_form(form),'pack_id':request.pack_id,
                                  'application_status':'UNVERIFIED','effective_period_status':'UNVERIFIED',
                                  'rights_status':'SYNTHETIC_DEMO_ONLY'})
        groups['forms'].update(status='CANDIDATES' if form_rows else 'NO_MATCH',items=form_rows,
                               note='등록 서식의 제목·항목 일치 후보입니다. 법적 의무나 질문의 사실 답변이 아니며 적용·시행기간 확인이 필요합니다.')
    if 'notices' in families:
        if request.municipality_id is None:
            groups['notices']['status']='SCOPE_REQUIRED'
        elif municipal.has_duplicate_ids(request.municipality_id):
            groups['notices']['status']='SOURCE_CONFLICT'
        else:
            rows=municipal.search(request.q,request.municipality_id,request.as_of)
            groups['notices'].update(status='CANDIDATES' if rows else 'NO_MATCH',items=rows,
                                     municipality_id=request.municipality_id)
    return {**base,'status':'REVIEW_REQUIRED'}

