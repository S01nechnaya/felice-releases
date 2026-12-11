<?php
declare(strict_types=1);
require_once __DIR__.'/../overlay/felice_hub/classes/hub_v100/provider_preflight.php';
function check(bool $c,string $message):void {if(!$c)throw new RuntimeException('HUB1 preflight failed: '.$message);}
function plan():array {return [
 'schema'=>'felice.hub1.execution.intent.v1','source'=>'yandex_direct',
 'operation'=>'yandex_direct.add_exact_negative_phrase','object_id'=>'321789',
 'account_id'=>7,'account_external_id'=>'direct-7','before'=>['negative_keywords'=>['установка','окна']],
 'after'=>['negative_keywords'=>['установка','окна','петли для мебели']],
 'single_added_phrase'=>'петли для мебели','approval_audit_id'=>14,
 'preparation_audit_id'=>15,'observation_audit_id'=>16,
 'execution_enabled'=>false,'external_writes_performed'=>false,
 'live_version_required'=>true,'provider_preflight_required'=>true,
 ];}
function reply($list=null,string $type='UNIFIED_CAMPAIGN'):array {return ['result'=>['Campaigns'=>[
 ['Id'=>321789,'Type'=>$type,'NegativeKeywords'=>$list===null?null:['Items'=>$list]]]]];}
$plan=plan();
$read=FeliceHub1ProviderPreflight::readRequest($plan);
check($read['state']==='read_request_prepared','request permitted for one negative phrase');
check($read['read_request']['api_method']==='get','only a read method');
check($read['read_request']['json_body']['params']['SelectionCriteria']['Ids']===[321789],'exact campaign');
check($read['read_request']['json_body']['params']['FieldNames']===['Id','Type','NegativeKeywords'],'minimum fields');
check($read['can_execute']===false&&!$read['external_writes_performed'],'no execution');
$out=FeliceHub1ProviderPreflight::inspectGetResponse($plan,reply(['окна','установка']));
check($out['state']==='candidate'&&$out['candidate_diff_valid']===true&&$out['ready_for_final_review']===false,'shape matches but fixture cannot grant live review');
check($out['provider_live_read_verified']===false&&$out['execution_authorized']===false,'fixtures do not grant live approval');
$update=$out['update_payload_preview'];
check($update['method']==='update','update draft');
check(count($update['params']['Campaigns'])===1,'one campaign');
check(array_keys($update['params']['Campaigns'][0])===['Id','NegativeKeywords'],'do not change bids or budgets');
check($update['params']['Campaigns'][0]['NegativeKeywords']['Items']===['окна','установка','петли для мебели'],'all existing entries preserved');
$done=FeliceHub1ProviderPreflight::inspectGetResponse($plan,reply(['окна','петли для мебели','установка']));
check($done['state']==='already_applied','do not repeat already-applied change');
$stale=FeliceHub1ProviderPreflight::inspectGetResponse($plan,reply(['установка','окна','доставка']));
check($stale['reason']==='current_campaign_differs_from_approved_before'&&!$stale['ready_for_final_review'],'stale change rejected');
check(FeliceHub1ProviderPreflight::inspectGetResponse($plan,reply(['установка','окна'],'CPM_BANNER_CAMPAIGN'))['state']==='blocked','unsupported campaign type');
$wrong=reply(['установка','окна']);$wrong['result']['Campaigns'][0]['Id']=321790;
check(FeliceHub1ProviderPreflight::inspectGetResponse($plan,$wrong)['reason']==='provider_campaign_id_mismatch','wrong campaign');
$missing=reply(['установка','окна']);unset($missing['result']['Campaigns'][0]['NegativeKeywords']);
check(FeliceHub1ProviderPreflight::inspectGetResponse($plan,$missing)['reason']==='negative_keywords_field_missing','missing not empty');
$dupe=reply(['установка','установка']);
check(FeliceHub1ProviderPreflight::inspectGetResponse($plan,$dupe)['state']==='blocked','duplicates denied');
$many=reply(['установка','окна']);$many['result']['Campaigns'][]=$many['result']['Campaigns'][0];
check(FeliceHub1ProviderPreflight::inspectGetResponse($plan,$many)['reason']==='provider_campaign_not_unique','multiple campaigns denied');
check(FeliceHub1ProviderPreflight::inspectGetResponse($plan,['error'=>['error_code'=>500]])['state']==='blocked','API errors not accepted');
$broken=$plan;$broken['after']['negative_keywords']=['петли для мебели'];
check(FeliceHub1ProviderPreflight::readRequest($broken)['state']==='blocked','cannot drop existing negatives');
$broken=$plan;$broken['after']['negative_keywords'][]='производство окон';
check(FeliceHub1ProviderPreflight::readRequest($broken)['state']==='blocked','no multi-phrase update');
$broken=$plan;$broken['single_added_phrase']='не тот запрос';
check(FeliceHub1ProviderPreflight::readRequest($broken)['state']==='blocked','tampered added phrase');
$broken=$plan;$broken['operation']='yandex_direct.change_budget';
check(FeliceHub1ProviderPreflight::readRequest($broken)['state']==='blocked','no budgets');
$broken=$plan;$broken['source']='avito';$broken['operation']='avito.listing_title_replace_exact';
check(FeliceHub1ProviderPreflight::readRequest($broken)['reason']==='avito_title_requires_autoload_workflow','no invented avito title REST');
$broken=$plan;$broken['account_id']=null;
check(FeliceHub1ProviderPreflight::readRequest($broken)['state']==='blocked','account missing');
$broken=$plan;$broken['after']['negative_keywords'][2]=str_repeat('a',36);
check(FeliceHub1ProviderPreflight::readRequest($broken)['state']==='blocked','35-char keyword word max');
$broken=$plan;$broken['after']['negative_keywords'][2]='a b c d e f g h';
check(FeliceHub1ProviderPreflight::readRequest($broken)['state']==='blocked','7-word negative keyword max');
$src=file_get_contents(__DIR__.'/../overlay/felice_hub/classes/hub_v100/provider_preflight.php');
check(!str_contains($src,'curl_exec')&&!str_contains($src,'file_get_contents(')&&!str_contains($src,'->request('),'no network or arbitrary transport');
$ui=file_get_contents(__DIR__.'/../overlay/felice_hub/modules/agent/views/hub1_project_cards.php');
check(str_contains($ui,'Согласовать предложение'),'one understandable approval');
check(!str_contains($ui,"require __DIR__.'/hub1_project_progress.php'"),'hide internal approval preparation steps');
check(!str_contains($ui,'Согласовать подготовку'),'obsolete label removed');
check(str_contains($ui,'data-hub1-review-form'),'keep original decision scope');
check(str_contains($ui,'name="hub1_payload_hash"'),'exact object remains hashed');
echo "Provider API shape + simplified proposal UI: OK (read-only GET, one Direct change, no Avito title REST, no external writes)\n";