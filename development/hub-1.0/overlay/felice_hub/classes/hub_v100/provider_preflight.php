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
final class FeliceHub1ProviderPreflight
{
    public const SCHEMA='felice.hub1.provider_preflight.v1';
    public const DIRECT_ENDPOINT='https://api.direct.yandex.com/json/v5/campaigns';

    private static function status(string $state,string $reason,?array $request=null):array {
        return ['schema'=>self::SCHEMA,'state'=>$state,'reason'=>$reason,
            'ready_for_final_review'=>false,'provider_live_read_verified'=>false,
            'execution_authorized'=>false,'can_execute'=>false,
            'external_writes_performed'=>false,'read_request'=>$request];
    }
    private static function normalize(string $text):string {
        $text=trim($text);
        return function_exists('mb_strtolower') ? mb_strtolower($text,'UTF-8') : strtolower($text);
    }
    private static function terms($raw):?array {
        if(!is_array($raw)||!array_is_list($raw)||count($raw)>400)return null;
        $byName=[];$count=0;
        foreach($raw as $word){
            if(!is_string($word)||($word=trim($word))===''||strlen($word)>200||
               preg_match('/[\x00-\x1f<>]/u',$word))return null;
            $parts=preg_split('/\s+/u',$word,-1,PREG_SPLIT_NO_EMPTY);
            if(!is_array($parts)||count($parts)<1||count($parts)>7)return null;
            foreach($parts as $part){
                $length=preg_match_all('/./us',$part);
                if($length===false||$length>35)return null;
                $count+=$length;
            }
            $key=self::normalize($word);
            if(isset($byName[$key]))return null;
            $byName[$key]=$word;
        }
        if($count>20000)return null;
        return $byName;
    }
    private static function checked(array $intent):array {
        // Request is only an immutable descriptor from a previously saved intent.
        if(($intent['schema']??null)!=='felice.hub1.execution.intent.v1'||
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
        $o=self::terms($old);$n=self::terms($new);
        if($o===null||$n===null||count($n)!==count($o)+1||
           array_diff_key($o,$n)||count(array_diff_key($n,$o))!==1)return ['reason'=>'not_one_safe_negative_phrase'];
        $onlyNew=array_values(array_diff_key($n,$o))[0];
        if(($intent['single_added_phrase']??null)!==$onlyNew)return ['reason'=>'new_phrase_mismatch'];
        $external=$intent['account_external_id']??null;
        $account=$intent['account_id']??null;
        if(!is_string($external)||trim($external)===''||
           !is_int($account)||$account<1)return ['reason'=>'account_identity_required'];
        if(($intent['approval_audit_id']??null)===null||
           ($intent['preparation_audit_id']??null)===null||
           ($intent['observation_audit_id']??null)===null)return ['reason'=>'approval_history_missing'];
        return ['reason'=>'ok','campaign_id'=>(int)$id,'old'=>$o,'new'=>$n,'added'=>$onlyNew];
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
           !array_diff_key($live,$expected['new'])&&!array_diff_key($expected['new'],$live))
            return self::status('already_applied','target_already_matches',$request['read_request']);
        if(count($live)!==count($expected['old'])||
           array_diff_key($live,$expected['old'])||array_diff_key($expected['old'],$live))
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