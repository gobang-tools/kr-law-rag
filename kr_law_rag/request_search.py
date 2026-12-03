"""Read-only aggregation of per-request candidates. Never resolves legal claims."""
import os
import re
from copy import deepcopy
from dataclasses import asdict
from types import SimpleNamespace
from kr_law_rag.bank_search import CONTRACT_FAMILY, search_unit
from kr_law_rag.packs import is_reference_source

LABELS={'agency':'기관 규정 · 합성','public':'공개 법령·행정규칙·자치법규',
        'forms':'등록 서식 · 합성','notices':'지자체 공고 · 합성','local_templates':'로컬 승인 서식'}


# A synthetic agency rule leads only a question about that agency's own work (2026-11-08): on a contract
# question the public statutes come first and the travel rule moves behind them, never dropped. The subject
# words are the agency workflow's own (출장·여비…), so a travel question keeps the rule first.
_WORKFLOW_SUBJECTS={'출장 업무':re.compile(r'출장|여비|외근|외부\s*업무|일비|숙박비|교통비|운임')}


def _subject_order(refs,pack,text):
    subject=_WORKFLOW_SUBJECTS.get(pack.get('workflow'))
    families={r['family'] for r in refs}
    if not subject or subject.search(text) or not {'agency','public'}<=families:
        return refs
    return [r for r in refs if r['family']!='agency']+[r for r in refs if r['family']=='agency']


def _identity(family,source):
    return (family,source.get('pack_id',source.get('template_bank_id',source.get('municipality_id'))),source.get('kind') if family=='forms' else source.get('id'),source.get('revision',source.get('version')))


def merge_requirement_sources(rows):
    """First source metadata stays intact; all requirement roles remain explicit."""
    result=[];seen={}
    for row in rows:
        family,rid,source=row['family'],row['requirement_id'],row['source']
        key=_identity(family,source)
        if key not in seen:
            item=deepcopy(source);item['supporting_requirement_ids']=[];item['requirement_matches']=[]
            seen[key]=item;result.append(item)
        item=seen[key]
        stable=('quote','title','version','effective_from','effective_to','approval_status','rights_status','scope','template_sha256')
        if any(item.get(field)!=source.get(field) for field in stable):
            raise ValueError('source metadata conflict')
        if rid not in item['supporting_requirement_ids']:item['supporting_requirement_ids'].append(rid)
        relation=source.get('relation_kind') or ('DELEGATED' if source.get('related_context_pack_id') else 'CONTEXT' if source.get('related_context_of') else 'DIRECT')
        match={'requirement_id':rid,'match_kind':source.get('match_kind'), 'relation_kind':relation,
               'related_context_of':source.get('related_context_of'), 'related_context_pack_id':source.get('related_context_pack_id')}
        if match not in item['requirement_matches']:item['requirement_matches'].append(match)
    return result


def _status(groups):
    states=[g['status'] for g in groups.values()]
    if any(g.get('unavailable') for g in groups.values()) or 'PARTIAL' in states:return 'PARTIAL'
    if 'CANDIDATES' in states:
        return 'PARTIAL' if any(s in {'SOURCE_CONFLICT','SCOPE_REQUIRED'} for s in states) else 'CANDIDATES'
    if 'SOURCE_CONFLICT' in states:return 'SOURCE_CONFLICT'
    if 'SCOPE_REQUIRED' in states:return 'SCOPE_REQUIRED'
    if all(s=='NOT_SEARCHED' for s in states):return 'NOT_SEARCHED'
    return 'NO_MATCH'


def search_requirements(analysis,context,packs,municipal,question_vector, *, unit_search=None):
    groups={k:{'label':v,'status':'NOT_SEARCHED','items':[]} for k,v in LABELS.items()}
    result={'groups':groups,'requirements':[],'semantic_search':'NOT_USED'}
    if analysis.status!='READY':
        result['requirements']=[{**asdict(u),'status':'UNSUPPORTED' if u.kind=='EXAMPLE' else 'NOT_SEARCHED','groups':deepcopy(groups),'candidate_refs':[],'semantic_search':'NOT_USED'} for u in analysis.units]
        if analysis.status=='CASE_FACT_REQUIRED':
            for entry in result['requirements']:entry.pop('query_text',None)
        return result
    cache={};batches=[]
    def vector(query):
        if query not in cache:
            try:cache[query]=question_vector(query)
            except (TimeoutError,ConnectionError,OSError):cache[query]=(None,'UNAVAILABLE')
        return cache[query]
    for unit in analysis.units:
        entry={**asdict(unit),'status':'UNSUPPORTED','groups':{},'candidate_refs':[], 'semantic_search':'NOT_USED'}
        if unit.kind=='EXAMPLE':result['requirements'].append(entry);continue
        search_text=unit.query_text
        if 'CLOCK_NOTATION' in unit.facets and 'DURATION' not in unit.facets:
            search_text=re.sub(r'(?<![가-힣])시간', '시각', search_text)
            search_text=re.sub(r'(?<![가-힣])공문', '문서', search_text)
            if '표기' not in search_text:search_text+=' 표기'
        if 'ATTACHMENT_LABEL' in unit.facets:
            search_text=search_text.replace('이름','명칭').replace('개수','수량')
        request=SimpleNamespace(pack_id=context['pack_id'],q=search_text,as_of=context['as_of'],
                                department=context.get('department'),municipality_id=context.get('municipality_id'),families=unit.families)
        row=(unit_search or search_unit)(request,packs,municipal,vector)
        entry['semantic_search']=row['semantic_search'];entry['groups']=deepcopy(row['groups'])
        entry['status']=_status(row['groups'])
        for family,g in row['groups'].items():
            target=groups[family]
            for key,value in g.items():
                if key not in {'items','status','unavailable'}:target.setdefault(key,deepcopy(value))
            if g.get('unavailable'):
                target.setdefault('unavailable',[])
                for value in g['unavailable']:
                    if value not in target['unavailable']:target['unavailable'].append(deepcopy(value))
            target['status']=g['status'] if target['status']=='NOT_SEARCHED' else target['status']
            if g['items']:target['status']='CANDIDATES'
            if target.get('unavailable'):target['status']='PARTIAL'
            for source in g['items']:
                batches.append(dict(family=family,requirement_id=unit.id,source=source))
                identity=_identity(family,source)
                entry['candidate_refs'].append(dict(family=family,pack_id=identity[1],id=identity[2],revision=identity[3]))
        entry['candidate_refs']=_subject_order(entry['candidate_refs'],packs.get(context['pack_id']) or {},unit.query_text)
        result['requirements'].append(entry)
    for family in groups:
        try:
            groups[family]['items']=merge_requirement_sources([b for b in batches if b['family']==family])
        except ValueError:
            groups[family].update(status='SOURCE_CONFLICT',items=[],conflict_reason='CROSS_REQUEST_METADATA')
            for entry in result['requirements']:
                if family not in entry['groups']:continue
                entry['groups'][family].update(status='SOURCE_CONFLICT',items=[],conflict_reason='CROSS_REQUEST_METADATA')
                entry['candidate_refs']=[ref for ref in entry['candidate_refs'] if ref['family']!=family]
                entry['status']=_status(entry['groups'])
    states=[r['semantic_search'] for r in result['requirements'] if r['semantic_search']!='NOT_USED']
    result['semantic_search']=states[0] if states and len(set(states))==1 else 'MIXED' if states else 'NOT_USED'
    return result


LOW_CONFIDENCE_HINT='어느 쟁점을 찾으시는지 한 줄 더 적어 주세요. 가까운 조문: {nearest}. 그 조문이 맞으면 그대로 말씀해 주셔도 됩니다.'
LOW_CONFIDENCE_QUESTION='질문과 꼭 맞는 조문을 확신 있게 찾지 못했습니다. 가까운 조문: {nearest}. 어느 법령·어느 쟁점인지 한 줄 더 적어 주시면 다시 찾겠습니다. 가까운 조문이 맞으면 그대로 말씀해 주셔도 됩니다.'


def confidence_scope():
    """Which questions the confidence gate may hold (design 2026-11-08-confidence-all-design.md).

    'contract' (default): released titles, and any question whose first public-law card is a contract-family statute
    found with semantic search on (LIVE) — below the line such cards were right first 14% of the time on the pooled
    development sets. 'title': the set-10 state, titles only. Read at call time so a judgment run can switch it.
    """
    value=os.getenv('KR_LAW_RAG_CONFIDENCE_SCOPE','contract').strip().lower()
    return value if value in {'contract','title'} else 'contract'


def _holdable(unit):
    """'title' | 'contract' when this RULE unit may be held, else None. Policy lives here only; bank_search gives signals."""
    public=(unit.get('groups') or {}).get('public') or {}
    if public.get('confidence')!='LOW':return None
    if 'TITLE_RELEASE' in (unit.get('facets') or ()):return 'title'
    if confidence_scope()!='contract':return None
    items=public.get('items') or []
    # OFF has no similarity term in the score, so the line calibrated on LIVE is not applied to it (design §1). The
    # unit's state comes from main.question_vector: 'USED' when the question was embedded, else 'OFF'/'UNAVAILABLE'.
    if not items or unit.get('semantic_search')!='USED':return None
    return 'contract' if items[0].get('pack_id') in CONTRACT_FAMILY else None


# ---------- hint buttons (design 2026-11-09-hint-buttons-design.md §3.1) ----------
_ARTICLE_UNIT=re.compile(r'제\d+조(?:의\d+)?')
_RULE_PREFIX=re.compile(r'^\([^)]*\)')
HINT_LABEL_MAX=60          # the typed follow-up rule (chat-flow.js FOLLOW_UP_MAX): no button may send what typing could not
HINT_TEXT_BUDGET=8000      # article text stored per hold in the tab store (design §3.4); the result cards carry the rest
HINT_COUNT=3


def pack_display_name(pack):
    """What a person types for a statute: the 법제처 short name, else the name without its bracketed kind ("(계약예규) …")."""
    pack=pack or {}
    return pack.get('short_name') or _RULE_PREFIX.sub('',pack.get('name') or '').strip()


def article_unit(clause):
    match=_ARTICLE_UNIT.match(clause or '')
    return match[0] if match else None


def hint_label(pack,clause,public_packs):
    """'<display name> <제N조[의M]>' only when app.search.cited_articles reads that label as exactly this article, else None."""
    from kr_law_rag.search import cited_articles
    unit=article_unit(clause)
    if not unit or not pack or pack.get('kind')!='public_law':return None
    name=pack_display_name(pack)
    if not name:return None
    label=f'{name} {unit}'
    if len(label)>HINT_LABEL_MAX:return None
    return label if cited_articles(label,public_packs)==[(pack.get('id'),unit)] else None


def article_heading(clause):
    """The article title in the first balanced bracket pair after the unit ("제65조(계약보증금의 납부(면제) 등)" -> "계약보증금의 납부(면제) 등")."""
    text=clause or ''
    match=_ARTICLE_UNIT.match(text)
    if not match:return None
    start=None
    for i in range(match.end(),len(text)):
        if text[i] in '(（':start=i;break
        if text[i] not in ' 제0123456789항호의':break
    if start is None:return None
    depth=0
    for j in range(start,len(text)):
        if text[j] in '(（':depth+=1
        elif text[j] in ')）':
            depth-=1
            if depth==0:
                title=text[start+1:j].strip()
                return title or None
    return None


def article_hints(refs,packs):
    """Button hints for a hold: nearest refs collapsed to articles within HINT_TEXT_BUDGET."""
    public={k:v for k,v in (packs or {}).items() if (v or {}).get('kind')=='public_law'}
    hints=[];seen=set()
    for ref in refs or []:
        pack_id=ref.get('pack_id');unit=article_unit(ref.get('clause'))
        key=(pack_id,unit) if unit else (pack_id,ref.get('id'))
        if key in seen:continue
        seen.add(key)
        pack=public.get(pack_id)
        if pack and unit:
            paragraphs=[s for s in pack.get('sources') or [] if article_unit(s.get('clause'))==unit]
        elif pack:
            paragraphs=[s for s in pack.get('sources') or [] if s.get('id')==ref.get('id')]
        else:
            paragraphs=[]
        if not paragraphs:
            paragraphs=[{'id':ref.get('id'),'clause':ref.get('clause') or '','quote':ref.get('quote') or '','effective_from':ref.get('effective_from')}]
        hints.append({'pack_id':pack_id,'unit':unit,'label':hint_label(pack,ref.get('clause'),public) if pack else None,
                      'heading':article_heading(ref.get('clause')),
                      'paragraphs':[{'id':s.get('id'),'clause':s.get('clause') or '','quote':str(s.get('quote') or '')} for s in paragraphs],
                      'partial':False,'effective_from':paragraphs[0].get('effective_from')})
        if len(hints)==HINT_COUNT:break
    budget=HINT_TEXT_BUDGET
    for hint in hints:
        kept=[]
        for p in hint['paragraphs']:
            if budget<=0:hint['partial']=True;break
            if len(p['quote'])>budget:
                kept.append({**p,'quote':p['quote'][:budget]});budget=0;hint['partial']=True;break
            kept.append(p);budget-=len(p['quote'])
        hint['paragraphs']=kept
    return hints


def confidence_gate(result,analysis,packs=None,follow_up=False,release_enabled=True):
    """Hold a request whose every RULE unit may be held (weak best match on a title, or on a contract card found LIVE)."""
    if analysis.status!='READY':return {**result,**analysis_fields(analysis)}
    rules=[u for u in result.get('requirements',[]) if u.get('kind')=='RULE']
    kinds=[_holdable(u) for u in rules]
    if not rules or not all(kinds):return {**result,**analysis_fields(analysis)}
    nearest=[];refs=[];seen=set()
    for u in rules:
        for item in ((u.get('groups') or {}).get('public') or {}).get('items') or []:
            key=(item.get('pack_id'),item.get('id'))
            if key in seen:continue
            seen.add(key)
            nearest.append(f"{item.get('title') or item.get('name') or item.get('pack_id')} {item.get('clause') or ''}".strip())
            refs.append({'pack_id':item.get('pack_id'),'id':item.get('id'),'clause':item.get('clause') or ''})
    hints=article_hints(refs,packs) if packs else []
    nearest=nearest[:3];refs=refs[:3]
    held=[u if u.get('kind')=='EXAMPLE' else {**u,'candidate_refs':[],'status':'NOT_SEARCHED'} for u in result.get('requirements',[])]
    title_only=all(k=='title' for k in kinds)
    reason='LOW_CONFIDENCE_TITLE' if title_only else 'LOW_CONFIDENCE'
    if follow_up and release_enabled:
        return {**result,'analysis_version':analysis.version,'analysis_status':'READY','clarification':None,
                'confidence_release':{'trigger':'FOLLOW_UP','kind':reason,'units':[u.get('id') for u in rules],
                                      'nearest':nearest,'nearest_refs':refs,'article_hints':hints}}
    text=(LOW_CONFIDENCE_HINT if title_only else LOW_CONFIDENCE_QUESTION).format(nearest=' · '.join(nearest) or '없음')
    clarification={'reason':reason,'question':text,'nearest':nearest,'nearest_refs':refs,'article_hints':hints}
    out={**result,'requirements':held,'analysis_version':analysis.version,'analysis_status':'CLARIFICATION_REQUIRED','clarification':clarification}
    if follow_up:out['confidence_release']={'trigger':'SWITCH_OFF'}
    return out


def analysis_fields(analysis):
    return {'analysis_version':analysis.version,'analysis_status':analysis.status,
            'clarification':analysis.clarification}


def search_pack_requirements(analysis, context, packs, question_vector):
    """Pack endpoints retain their source-only surface and existing pack scope."""
    from kr_law_rag.search import search_sources
    def lookup(request,packs,municipal,vector):
        groups={k:{'label':v,'status':'NOT_SEARCHED','items':[]} for k,v in LABELS.items()}
        if not set(request.families) & {'public','agency'}:
            return {'groups':groups,'semantic_search':'NOT_USED'}
        embedding,state=vector(request.q)
        items=search_sources(request.q,request.pack_id,request.as_of,packs,
              scope_context={'department':request.department} if request.department is not None else None,query_vector=embedding)
        for family in ('agency','public'):
            rows=[s for s in items if ('public' if is_reference_source(s) else 'agency')==family]
            groups[family].update(status='CANDIDATES' if rows else 'NO_MATCH',items=rows)
        return {'groups':groups,'semantic_search':state}
    result=search_requirements(analysis,context,packs,None,question_vector,unit_search=lookup)
    # Preserve source ordering as produced for each request, agency then public.
    result['items']=[s for family in ('agency','public') for s in result['groups'][family]['items']]
    return result
