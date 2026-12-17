<?php
 function fcc_health(){
   $mem=[];if(is_file('/proc/meminfo')){
     foreach((array)@file('/proc/meminfo') as $line){if(preg_match('~^(MemTotal|MemAvailable|SwapFree):\s+(\d+)~',$line,$m))$mem[$m[1]]=round(((int)$m[2])/1024);}
   }
   $status=['at'=>gmdate('c'),'php_version'=>PHP_VERSION,'load_1_5_15'=>function_exists('sys_getloadavg')?sys_getloadavg():null,'memory_mb'=>$mem,'disk'=>[],'database'=>['status'=>'not_available']];
   foreach(['/','/home'] as $mount){$free=@disk_free_space($mount);$total=@disk_total_space($mount);if($free!==false && $total!==false)$status['disk'][$mount]=['free_gb'=>round($free/1073741824,2),'total_gb'=>round($total/1073741824,2)];}
   if(function_exists('db_query')&&function_exists('db_fetch_array')){
     try{
       $q=db_query("SHOW GLOBAL STATUS WHERE Variable_name IN ('Questions','Threads_running','Threads_connected','Uptime','Slow_queries')");
       $stat=[];while($row=db_fetch_array($q)){$stat[(string)$row['Variable_name']]=(int)$row['Value'];}
       if($stat){$status['database']=['status'=>'ok','global'=>$stat];$now=microtime(true);$prev=$_SESSION['fcc_last_db']??null;
          if(is_array($prev)&&$now-($prev['at']??0)>=3&&$now-($prev['at']??0)<=300 && isset($stat['Questions'],$prev['q']))$status['database']['questions_per_second']=round(max(0,$stat['Questions']-$prev['q'])/($now-$prev['at']),1);
          if(isset($stat['Questions']))$_SESSION['fcc_last_db']=['q'=>$stat['Questions'],'at'=>$now];
       }
     }catch(Throwable $e){$status['database']=['status'=>'unavailable'];}
   }
   return $status;
 }
