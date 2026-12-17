<?php
/** Bounded HTTPS transport, pinned DNS and repository checks on every redirect. */
 function fcc_ip_public($ip) {
   return filter_var($ip,FILTER_VALIDATE_IP, FILTER_FLAG_NO_PRIV_RANGE|FILTER_FLAG_NO_RES_RANGE)!==false;
 }
 function fcc_resolve_https($url) {
   fcc_store_assert(is_string($url) && strlen($url)>10 && strlen($url)<=1800, 'Недопустимая ссылка');
   fcc_github_url($url);
   $p=parse_url($url);
   fcc_store_assert(is_array($p) && strtolower($p['scheme']??'')==='https', 'Только HTTPS-ссылки');
   fcc_store_assert(empty($p['user']) && empty($p['pass']) && empty($p['fragment']) && (!isset($p['port']) || $p['port']===443), 'Недопустимая ссылка');
   $host=strtolower((string)($p['host']??''));
   fcc_store_assert(strlen($host)<=253 && preg_match('~\A[a-z0-9](?:[a-z0-9.-]*[a-z0-9])\z~D',$host) && strpos($host,'.')!==false, 'Необходимо доменное имя');
   fcc_store_assert(filter_var($host,FILTER_VALIDATE_IP)===false && !str_ends_with($host,'.local') && !str_ends_with($host,'.internal'), 'IP и внутренние имена запрещены');
   $records=@gethostbynamel($host);
   fcc_store_assert(is_array($records) && count($records)>0, 'Не удалось определить публичный адрес сервера обновлений');
   foreach($records as $ip) fcc_store_assert(fcc_ip_public($ip), 'DNS указывает на частный или служебный адрес');
   // Pin a validated IPv4 to prevent DNS rebinding between validation and TLS connection.
   return [$host,$records[0]];
 }
 function fcc_follow_url($base,$location) {
   fcc_store_assert(is_string($location) && strlen($location)<=1800 && strlen($location)>0, 'Неверный редирект');
   if(preg_match('~\Ahttps://~i',$location))return $location;
   fcc_store_assert(!preg_match('~\A[a-z][a-z0-9+.-]*:~i',$location) && !str_starts_with($location,'//'), 'Запрещённый редирект');
   $p=parse_url($base);
   if(str_starts_with($location,'/')) return 'https://'.$p['host'].$location;
   $path=$p['path']??'/';$dir=substr($path,0,(strrpos($path,'/')?:0)+1);
   return 'https://'.$p['host'].$dir.$location;
 }
 function fcc_download($url,$destination,$maxBytes=31457280) {
   fcc_store_assert(function_exists('curl_init'),'На сервере нужен PHP cURL');
   for($hops=0;$hops<4;$hops++) {
     [$host,$ip]=fcc_resolve_https($url);
     $fp=fopen($destination,'wb'); fcc_store_assert($fp!==false,'Не удаётся создать временный архив');
     $bytes=0;$location='';$overflow=false;
     $c=curl_init($url);
     curl_setopt_array($c,[
       CURLOPT_FOLLOWLOCATION=>false, CURLOPT_RETURNTRANSFER=>false,
       CURLOPT_SSL_VERIFYPEER=>true, CURLOPT_SSL_VERIFYHOST=>2,
       CURLOPT_CONNECTTIMEOUT=>8, CURLOPT_TIMEOUT=>60,
       CURLOPT_HTTPGET=>true, CURLOPT_USERAGENT=>'FELICE-Control/'.FCC_VERSION,
       CURLOPT_PROXY=>'', CURLOPT_RESOLVE=>["$host:443:$ip"],
       CURLOPT_PROTOCOLS=>CURLPROTO_HTTPS,
       CURLOPT_HEADERFUNCTION=>function($c,$line)use(&$location){
         if(preg_match('/^Location:\s*(.*?)\s*$/i',$line,$m))$location=$m[1];
         return strlen($line);
       },
       CURLOPT_WRITEFUNCTION=>function($c,$part)use($fp,$maxBytes,&$bytes,&$overflow){
         $n=strlen($part);$bytes+=$n;
         if($bytes>$maxBytes){$overflow=true;return 0;}
         return fwrite($fp,$part);
       }
     ]);
     $ok=curl_exec($c);$code=(int)curl_getinfo($c,CURLINFO_RESPONSE_CODE);$err=curl_error($c);
     curl_close($c);fclose($fp);
     if($overflow)throw new RuntimeException('Слишком большой файл обновлений');
     if($ok===false)throw new RuntimeException('Не удалось скачать архив по HTTPS: '.substr($err,0,180));
     if($code===200) {fcc_store_assert($bytes>30,'Пустой архив');return $bytes;}
     if(in_array($code,[301,302,303,307,308],true) && $location!=='') {$url=fcc_follow_url($url,$location);continue;}
     throw new RuntimeException('Сервер обновлений вернул HTTP '.$code);
   }
   throw new RuntimeException('Слишком много перенаправлений');
 }
