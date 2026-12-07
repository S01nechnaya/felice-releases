"""Regression hotfix 0.9.83.1: verified cross-source route and publication.

Development source template. Installed by reproducible delta builder only.
"""
from datetime import date
import re
import agent_business_cross as cross
import agent_contracts
import agent_management_readers as readers
import agent_tool_adapters as adapters

def validate_route(u, actor):
    """Keep the original multi-source permission and evidence boundaries."""
    if not isinstance(u,dict) or u.get('skill')!='business_cross' or u.get('domain')!='business_cross':
        raise ValueError('Cross-source route identity lost')
    if u.get('route_task')!='business_cross_review' or u.get('intent')!='management_insight':
        raise ValueError('Cross-source handler changed')
    if u.get('saved_only') is not True or u.get('read_only') is not True or u.get('external_writes') is not False:
        raise ValueError('Cross-source route must remain read-only')
    if not isinstance(actor,dict) or type(actor.get('user_id')) is not int or actor['user_id']<=0:
        raise ValueError('Cross-source user not verified')
    original=str(u.get('original_task_text') or '')
    domains=cross.requested_domains(original)
    if len(domains)<2 or domains!=list(u.get('cross_domains') or []):
        raise ValueError('Cross-source domain list changed')
    sources=['avito' if d=='avito' else 'yandex_direct' if d=='direct' else 'sales' for d in domains]
    if 'direct' in domains and re.search(r'\bметрик\w*\b',agent_contracts.positive_request(original)):
        sources.append('yandex_metrica')
    if sources!=list(u.get('sources') or []) or len(set(sources))!=len(sources):
        raise ValueError('Cross-source requested sources changed')
    pin=u.get('cross_pin')
    if (not isinstance(pin,dict) or pin.get('schema')!=cross.SCHEMA
        or u.get('cross_scope_schema')!=cross.SCHEMA
        or cross._hash(pin)!=u.get('cross_pin_sha256')
        or pin.get('domains')!=domains or pin.get('sources')!=sources
        or pin.get('accounts')!=u.get('cross_accounts')):
        raise ValueError('Cross-source question scope changed after interpretation')
    periods=pin.get('periods')
    if not isinstance(periods,list) or not 1<=len(periods)<=2 or periods!=u.get('cross_periods'):
        raise ValueError('Cross-source period list changed')
    try:
        assert all(isinstance(p,dict) and set(p)=={'from','to'} for p in periods)
        dates=[(date.fromisoformat(p['from']),date.fromisoformat(p['to'])) for p in periods]
        assert all(a<=b and (b-a).days<=92 and b<=date.today() for a,b in dates)
        assert len(dates)!=2 or dates[0][1]<dates[1][0]
    except (ValueError,TypeError,AssertionError) as error:
        raise ValueError('Cross-source period invalid') from error
    if (u.get('period_from'),u.get('period_to'))!=(periods[-1]['from'],periods[-1]['to']):
        raise ValueError('Cross-source current period changed')
    if len(periods)==2 and (u.get('comparison_period_from'),u.get('comparison_period_to'))!=(periods[0]['from'],periods[0]['to']):
        raise ValueError('Cross-source comparison period changed')
    if not isinstance(pin.get('accounts'),dict) or set(pin['accounts'])!=set(domains):
        raise ValueError('Cross-source account list changed')
    for src in sources:
        if not adapters.source_allowed(actor,src):
            raise readers.ReadFailure('denied','cross_source_rights_revoked','Нет права на обязательный источник сквозного анализа.')
    for domain in domains:
        item=pin['accounts'][domain]
        if not isinstance(item,dict):
            raise ValueError('Cross-source account invalid')
        if domain=='sales':
            if item.get('dataset')!=cross.PRESERVED_SALES_DATASET:
                raise ValueError('Cross-source sales dataset changed')
            allowed=actor.get('allowed_datasets') if 'allowed_datasets' in actor else None
            if allowed is not None and (not isinstance(allowed,dict)
                 or cross.PRESERVED_SALES_DATASET not in allowed.get('sales',[])):
                raise readers.ReadFailure('denied','cross_sales_dataset_denied','Нет права на набор продаж.')
        else:
            source='avito' if domain=='avito' else 'yandex_direct'
            aid,ext=item.get('account_id'),item.get('account_external_id')
            if type(aid) is not int or aid<=0 or not isinstance(ext,str) or not ext:
                raise ValueError('Cross-source account ID pair invalid')
            named=cross._name_in_text(original,domain)
            if named and str(item.get('account_name') or '').strip().casefold()!=named:
                raise ValueError('Cross-source account name changed')
            allowed_pairs=cross._acl_pairs(actor,source)
            if allowed_pairs is not None and (aid,ext) not in allowed_pairs:
                raise readers.ReadFailure('denied','cross_account_denied','Нет доступа к выбранному аккаунту.')
            if domain=='avito' and not adapters.account_allowed(actor,aid,ext):
                raise readers.ReadFailure('denied','cross_avito_denied','Нет права на аккаунт Авито.')
    return {'ok':True,'checks':['cross_route_locked','cross_signed_scope_verified',
        'cross_domains_and_sources_preserved','cross_accounts_and_dates_preserved',
        'cross_independent_source_acl_verified','cross_saved_only_no_external_writes']}

def validate_publication(u,result,meta):
    """Verify signed child evidence and never convert projects into actions."""
    if not isinstance(meta,dict) or meta.get('handler')!='management_cross_source':
        raise ValueError('Cross-source handler missing or replaced')
    if meta.get('skill')!='business_cross' or meta.get('source')!='multi_source' or meta.get('cross_source_verified') is not True:
        raise ValueError('Cross-source verified source/skill absent')
    if any(meta.get(k) is not False for k in ('new_api_requests','external_write_performed',
            'crm_write_performed','business_write_performed','internal_write_performed')):
        raise ValueError('Cross-source external action not permitted')
    payload=meta.get('cross_source_review')
    if not isinstance(payload,dict) or payload.get('schema')!=cross.SCHEMA:
        raise ValueError('Cross-source evidence absent')
    if cross._hash({k:v for k,v in payload.items() if k!='sha256'})!=payload.get('sha256'):
        raise ValueError('Cross-source evidence digest changed')
    if (payload.get('scope')!=u.get('cross_pin') or payload.get('policy')!='saved_only'
         or payload.get('new_api_requests')!=0 or payload.get('external_writes') is not False):
        raise ValueError('Cross-source evidence scope changed')
    execution=meta.get('management_execution')
    policy=execution.get('read_policy') if isinstance(execution,dict) else None
    if (not isinstance(policy,dict) or policy.get('mode')!='saved_only'
        or policy.get('allow_api') is not False or policy.get('external_writes') is not False
        or execution.get('new_api_requests')!=0 or execution.get('request_scope')!=u.get('cross_pin')):
        raise ValueError('Cross-source execution policy changed')
    domains=list(u['cross_pin']['domains'])
    cards=payload.get('results')
    proposals=payload.get('proposals')
    if (not isinstance(cards,list) or len(cards)!=len(domains)
            or not isinstance(proposals,list) or len(proposals)>3
            or not isinstance(meta.get('management_proposal'),dict)
            or meta['management_proposal'].get('priorities')!=proposals):
        raise ValueError('Cross-source result/proposal list changed')
    for domain,card in zip(domains,cards):
        if not isinstance(card,dict) or card.get('domain')!=domain:
            raise ValueError('Cross-source child read missing')
        scoped=card.get('scope')
        expected=u['cross_pin']['accounts'][domain]
        if not isinstance(scoped,dict) or scoped.get('periods')!=u['cross_pin']['periods']:
            raise ValueError('Cross-source returned wrong period')
        if domain=='sales':
            if scoped.get('dataset')!=expected.get('dataset'):
                raise ValueError('Cross-source dataset differs')
        elif (scoped.get('account_id')!=expected.get('account_id')
              or scoped.get('account_external_id')!=expected.get('account_external_id')):
            raise ValueError('Cross-source account differs')
        for field in ('execution_digest','evidence_digest'):
            if not isinstance(card.get(field),str) or len(card[field])!=64:
                raise ValueError('Cross-source child evidence digest absent')
    for project in proposals:
        if not isinstance(project,dict) or project.get('domain') not in domains:
            raise ValueError('Cross-source project domain invalid')
        card=cards[domains.index(project['domain'])]
        if (project.get('mode')!='draft_only' or project.get('execution_state')!='not_executed'
                or project.get('external_writes_enabled') is not False
                or project.get('evidence_digest')!=card['evidence_digest']
                or project.get('scope')!=card['scope']):
            raise ValueError('Cross-source project modified evidence or execution rights')
    if not set(meta.get('queried_sources') or []).issubset(set(u['cross_pin']['sources'])):
        raise ValueError('Cross-source reader used unexpected source')
    if not isinstance(result,str) or not result.startswith('Сквозной управленческий анализ FELICE'):
        raise ValueError('Cross-source management conclusion absent')
    if 'Внешние действия не выполнены' not in result:
        raise ValueError('Cross-source no-write disclosure absent')
    return ('cross_source_pinned_provenance','cross_verified_source_child_reads',
            'cross_no_unapproved_api_or_writes','cross_proposals_evidence_and_scopes',
            'cross_visible_manager_result_checked')
