<?php
declare(strict_types=1);
/**
 * FELICE HUB 1.0 — pure provider-format gate for one exact advertising change.
 *
 * There is NO HTTP client, token, external API call, executor or permission grant.
 * A caller may supply a test fixture or a future authenticated Campaigns.get
 * response. Validating JSON structure is NOT proof that a live API call happened.
 *
 * Official Yandex Direct v5: Campaigns.get and Campaigns.update, NegativeKeywords.
 * Avito item title has no general item REST update; its content workflow needs
 * account-specific autoload/feed validation before implementing an executor.
 */
require_once __DIR__.'/proposal_review.php';

final class FeliceHub1ProviderPreflight
{
    public const SCHEMA='felice.hub1.provider_preflight.v1';
    public const READ_SCHEMA='felice.hub1.provider_read.v1';
    public const DIRECT_ENDPOINT='https://api.direct.yandex.com/json/v5/campaigns';

    private static function status(string $state,string $reason,?array $request=null):array {
        return ['schema'=>self::SCHEMA,'state'=>$state,'reason'=>$reason,
            'ready_for_final_review'=>false,'provider_live_read_verified'=>false,
            'execution_authorized'=>false,'can_execute'=>false,
            'external_writes_performed'=>false,'read_request'=>$request];
    }
    private static function sameTerm(string $a,string $b):bool {
        // PCRE Unicode case comparison also works under php -n, without mbstring.
        // Whitespace is canonical only for comparison; preserve provider spelling.
        $a=preg_replace('/\s+/u',' ',trim($a));
        $b=preg_replace('/\s+/u',' ',trim($b));
        return is_string($a)&&is_string($b)&&preg_match('/\A'.preg_quote($a,'/').'\z/iu',$b)===1;
    }
    private static function difference(array $a,array $b):array {
        return array_values(array_filter($a,static function(string $term)use($b):bool{
            foreach($b as $other)if(self::sameTerm($term,$other))return false;
            return true;
        }));
    }
    private static function terms($raw):?array {
        // 400 is the bounded support of this initial one-change adapter, NOT an
        // advertised Yandex API item limit. Larger lists remain unsupported here.
        if(!is_array($raw)||!array_is_list($raw)||count($raw)>400)return null;
        $byName=[];$count=0;
        foreach($raw as $word){
            if(!is_string($word)||preg_match('//u',$word)!==1||
               preg_match('/[\x00-\x1f<>]/u',$word)||($word=trim($word))===''||strlen($word)>2048)return null;
            $parts=preg_split('/\s+/u',$word,-1,PREG_SPLIT_NO_EMPTY);
            if(!is_array($parts)||count($parts)<1||count($parts)>7)return null;
            foreach($parts as $part){
                $length=preg_match_all('/./us',$part);
                if($length===false||$length>35)return null;
            }
            // Provider's aggregate excludes spaces, hyphens and operators.
            $length=preg_match_all('/[^\s\-!+\[\]"()|]/u',$word);
            if($length===false)return null;
            $count+=$length;
            foreach($byName as $existing)if(self::sameTerm($word,$existing))return null;
            $byName[]=$word;
        }
        if($count>20000)return null;
        return $byName;
    }
    private static function checked(array $intent):array {
        // A descriptor never proves approval, live reading or API permission.
        $schema=$intent['schema']??null;
        if(!in_array($schema,['felice.hub1.execution.intent.v1',self::READ_SCHEMA],true)||
           ($intent['execution_enabled']??null)!==false||
           ($intent['external_writes_performed']??null)!==false||
           ($intent['live_version_required']??null)!==true||
           ($intent['provider_preflight_required']??null)!==true||
           !is_string($intent['source']??null)||
           !is_string($intent['operation']??null)||
           !is_string($intent['object_id']??null))return ['reason'=>'unsupported_intent_contract'];
        if($intent['source']==='avito')return ['reason'=>'avito_title_requires_autoload_workflow'];
        if($intent['source']!=='yandex_direct'||
           $intent['operation']!=='yandex_direct.add_exact_negative_phrase')return ['reason'=>'operation_not_allowed'];
        $id=$intent['object_id'];
        if(!preg_match('/^[1-9][0-9]{0,17}$/D',$id))return ['reason'=>'campaign_id_invalid'];
        $old=$intent['before']['negative_keywords']??null;
        $new=$intent['after']['negative_keywords']??null;
        if(!is_array($intent['before']??null)||array_keys($intent['before'])!==['negative_keywords']||
           !is_array($intent['after']??null)||array_keys($intent['after'])!==['negative_keywords'])
            return ['reason'=>'unsupported_change_fields'];
        $o=self::terms($old);$n=self::terms($new);
        if($o===null||$n===null||count($n)!==count($o)+1||
           self::difference($o,$n)||count(self::difference($n,$o))!==1)return ['reason'=>'not_one_safe_negative_phrase'];
        $onlyNew=self::difference($n,$o)[0];
        if(($intent['single_added_phrase']??null)!==$onlyNew)return ['reason'=>'new_phrase_mismatch'];
        $external=$intent['account_external_id']??null;
        $account=$intent['account_id']??null;
        if(!is_string($external)||trim($external)===''||
           !is_int($account)||$account<1)return ['reason'=>'account_identity_required'];
        if(!felice_hub1_positive_id($intent['approval_audit_id']??null))return ['reason'=>'approval_history_missing'];
        if($schema==='felice.hub1.execution.intent.v1'&&(
           !felice_hub1_positive_id($intent['preparation_audit_id']??null)||
           !felice_hub1_positive_id($intent['observation_audit_id']??null)))return ['reason'=>'approval_history_missing'];
        if($schema===self::READ_SCHEMA){
            foreach(['owner_id','case_id','job_id','approval_audit_id','approval_revision'] as $field)
                if(!is_int($intent[$field]??null)||$intent[$field]<1)return ['reason'=>'approved_project_identity_missing'];
            if(!is_string($intent['proposal_id']??null)||
               !preg_match('/^hp1_[a-f0-9]{20}$/D',$intent['proposal_id'])||
               !is_string($intent['payload_hash']??null)||
               !preg_match('/^[a-f0-9]{64}$/D',$intent['payload_hash']))return ['reason'=>'approved_project_identity_missing'];
        }
        return ['reason'=>'ok','campaign_id'=>(int)$id,'old'=>$o,'new'=>$n,'added'=>$onlyNew];
    }
    /**
     * Current one-button path. Reconstruct the project from the owned case; do
     * not synthesize preparation/observation events from the retired UI flow.
     * Caller supplies current journal state. The live reader MUST re-read it and
     * require a separate trusted read policy, preserving saved_only constraints.
     */
    public static function approvedProjectRequest(array $case,array $project,array $approval,int $jobId):array {
        $owner=$case['baseline']['owner_id']??null;
        $caseId=$case['id']??null;
        if(($case['can_manage']??null)!==true||!is_int($owner)||$owner<1||
           !is_int($caseId)||$caseId<1||$jobId<1||
           ($case['scope']['domain']??null)!=='direct')return self::status('blocked','approved_project_scope_invalid');
        $projects=felice_hub1_case_projects($case);
        $id=$project['proposal_id']??null;
        $stored=is_string($id)?($projects[$id]??null):null;
        if(!is_array($stored)||$stored!==$project||($stored['source']??null)!=='yandex_direct')
            return self::status('blocked','approved_project_changed');
        if(($approval['status']??null)!=='approved_for_preparation'||
           ($approval['actor_user_id']??null)!==$owner||
           !is_int($approval['audit_id']??null)||$approval['audit_id']<1||
           !is_int($approval['revision']??null)||$approval['revision']<1)
            return self::status('blocked','current_proposal_approval_required');
        $before=$stored['before'];$after=$stored['after'];
        $old=self::terms($before['negative_keywords']??null);
        $new=self::terms($after['negative_keywords']??null);
        if($old===null||$new===null||count(self::difference($new,$old))!==1)
            return self::status('blocked','not_one_safe_negative_phrase');
        $descriptor=['schema'=>self::READ_SCHEMA,'owner_id'=>$owner,'case_id'=>$caseId,'job_id'=>$jobId,
            'proposal_id'=>$id,'payload_hash'=>$stored['payload_hash'],'source'=>'yandex_direct',
            'account_id'=>$stored['payload']['account_id'],
            'account_external_id'=>$stored['payload']['account_external_id'],
            'object_id'=>$stored['object_id'],'operation'=>'yandex_direct.add_exact_negative_phrase',
            'before'=>$before,'after'=>$after,'single_added_phrase'=>self::difference($new,$old)[0],
            'approval_audit_id'=>$approval['audit_id'],'approval_revision'=>$approval['revision'],
            'provider_preflight_required'=>true,'live_version_required'=>true,
            'execution_enabled'=>false,'external_writes_performed'=>false];
        $result=self::readRequest($descriptor);
        if($result['state']==='read_request_prepared')$result['read_descriptor']=$descriptor;
        return $result;
    }
    /** Build the *read-only* API get request; does not send it. */
    public static function readRequest(array $intent):array {
        $v=self::checked($intent);
        if(($v['reason']??'')!=='ok')return self::status('blocked',$v['reason']);
        $body=['method'=>'get','params'=>['SelectionCriteria'=>['Ids'=>[$v['campaign_id']]],
            'FieldNames'=>['Id','Type','NegativeKeywords']]];
        $request=['url'=>self::DIRECT_ENDPOINT,'http_method'=>'POST',
            'api_method'=>'get','json_body'=>$body,'outbound_request_performed'=>false,
            'api_token_or_client_login_included'=>false];
        return self::status('read_request_prepared','provider_get_required',$request);
    }
    /**
     * Validate a supplied provider-shaped GET result. This function can NEVER
     * certify that it was obtained live or authorize a subsequent API write.
     * Caller MUST enforce authenticated scope of source client separately.
     */
    public static function inspectGetResponse(array $intent,array $raw):array {
        $request=self::readRequest($intent);
        if($request['state']!=='read_request_prepared')return $request;
        $expected=self::checked($intent);
        if(isset($raw['error'])||isset($raw['error_detail'])||!is_array($raw['result']??null))
            return self::status('blocked','provider_response_error',$request['read_request']);
        $rows=$raw['result']['Campaigns']??null;
        if(!is_array($rows)||!array_is_list($rows)||count($rows)!==1||isset($raw['result']['LimitedBy']))
            return self::status('blocked','provider_campaign_not_unique',$request['read_request']);
        $row=$rows[0];
        if(!is_array($row)||!array_key_exists('Id',$row)||
           !(is_int($row['Id'])||is_string($row['Id']))||
           (string)$row['Id']!==(string)$expected['campaign_id'])
            return self::status('blocked','provider_campaign_id_mismatch',$request['read_request']);
        if(!in_array($row['Type']??null,['TEXT_CAMPAIGN','UNIFIED_CAMPAIGN'],true))
            return self::status('blocked','campaign_type_not_supported',$request['read_request']);
        if(!array_key_exists('NegativeKeywords',$row))
            return self::status('blocked','negative_keywords_field_missing',$request['read_request']);
        $field=$row['NegativeKeywords'];
        $items=$field===null?[]:((is_array($field)&&array_key_exists('Items',$field))?$field['Items']:null);
        $live=self::terms($items);
        if($live===null)return self::status('blocked','provider_negative_keywords_invalid',$request['read_request']);
        // Direct can reorder the list; compare exactly as a normalized SET.
        if(count($live)===count($expected['new'])&&
           !self::difference($live,$expected['new'])&&!self::difference($expected['new'],$live))
            return self::status('already_applied','target_already_matches',$request['read_request']);
        if(count($live)!==count($expected['old'])||
           self::difference($live,$expected['old'])||self::difference($expected['old'],$live))
            return self::status('blocked','current_campaign_differs_from_approved_before',$request['read_request']);
        // Based on the supplied provider-format data, not a live authorization.
        // A real executor MUST reread immediately before calling update.
        $newItems=array_values($live);$newItems[]=$expected['added'];
        $update=['method'=>'update','params'=>['Campaigns'=>[
            ['Id'=>$expected['campaign_id'],'NegativeKeywords'=>['Items'=>$newItems]]]]];
        $result=self::status('candidate','provider_response_matches_before',$request['read_request']);
        $result['update_payload_preview']=$update;
        // A JSON fixture (even provider-shaped) is never an authenticated live read.
        // Only a separately authorized transport can upgrade it to final review.
        $result['candidate_diff_valid']=true;
        $result['ready_for_final_review']=false;
        $result['requires_fresh_provider_read_at_execution']=true;
        $result['final_admin_confirmation_required']=true;
        return $result;
    }
}
