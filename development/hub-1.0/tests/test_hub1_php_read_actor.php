<?php
declare(strict_types=1);

function actor_check(bool $ok,string $why):void {
    if(!$ok)throw new RuntimeException('HUB1 current actor check: '.$why);
}

$source=__DIR__.'/../overlay/felice_hub/modules/agent/cli_read_actor.php';
$base=sys_get_temp_dir().'/felice_hub1_actor_'.bin2hex(random_bytes(6));
$agent=$base.'/site/plugins/felice_hub/modules/agent';
$sales=dirname($agent).'/sales';
mkdir($agent,0700,true);mkdir($sales,0700,true);
copy($source,$agent.'/cli_read_actor.php');
// The installed script is tested unchanged. Only its installed CRM runtime is
// replaced in this isolated directory; there is no fixture switch in production.
$stub= <<<'PHP'
<?php
final class FeliceHubSalesCliRuntime {
    public static array $fixture=[];
    public static function connectCrm(string $siteRoot):void {
        self::$fixture=json_decode(file_get_contents(__DIR__.'/fixture.json'),true,32,JSON_THROW_ON_ERROR);
        if($siteRoot!==dirname(__DIR__,4))throw new RuntimeException('wrong native site root');
        echo 'untrusted runtime output secret-token';
        if(!empty(self::$fixture['throw']))throw new RuntimeException('secret-password SQL /private/config/database.php');
    }
    public static function query(string $sql) {
        if($sql!=='SELECT id,field_5 active,field_6 group_id FROM app_entity_1 WHERE id=3 LIMIT 1')
            throw new RuntimeException('unexpected query');
        file_put_contents(__DIR__.'/query.txt',$sql);
        return true;
    }
    public static function fetch($result){return self::$fixture['row']??null;}
    public static function close():void {echo 'close output secret-token';}
}
PHP;
file_put_contents($sales.'/cli_runtime.php',$stub);

function actor_run(string $agent,string $sales,array $fixture,array $args=['--user-id','3']):array {
    file_put_contents($sales.'/fixture.json',json_encode($fixture,JSON_THROW_ON_ERROR));
    if(is_file($sales.'/query.txt'))unlink($sales.'/query.txt');
    $command=array_merge([PHP_BINARY,'-n',$agent.'/cli_read_actor.php'],$args);
    $process=proc_open($command,[0=>['pipe','r'],1=>['pipe','w'],2=>['pipe','w']],$pipes);
    actor_check(is_resource($process),'CLI started');fclose($pipes[0]);
    $output=stream_get_contents($pipes[1]);$errors=stream_get_contents($pipes[2]);
    fclose($pipes[1]);fclose($pipes[2]);$code=proc_close($process);
    actor_check(is_string($output)&&strlen($output)<512,'bounded output');
    actor_check($errors==='','no error output or raw details');
    $data=json_decode($output,true,8,JSON_THROW_ON_ERROR);
    actor_check(array_keys($data)===['schema','user_id','allowed','reason'],'only the small contract leaves the process');
    actor_check($data['schema']==='felice.hub1.read_actor.v1'&&is_int($data['user_id'])&&is_bool($data['allowed']),'typed response');
    actor_check(!str_contains($output,'secret')&&!str_contains($output,'SQL')&&!str_contains($output,'/private/'),'no secret or configuration leakage');
    return [$data,$code,is_file($sales.'/query.txt')];
}

try {
    foreach([['id'=>3,'active'=>1,'group_id'=>0],['id'=>'3','active'=>'1','group_id'=>'0']] as $row){
        [$v,$code,$queried]=actor_run($agent,$sales,['row'=>$row]);
        actor_check($v['allowed']&&$v['user_id']===3&&$v['reason']==='current_admin_confirmed'&&$code===0&&$queried,'current active native administrator');
    }
    foreach([null,['id'=>4,'active'=>1,'group_id'=>0],['id'=>3,'active'=>0,'group_id'=>0],
             ['id'=>3,'active'=>1,'group_id'=>2],['id'=>3,'active'=>true,'group_id'=>0],
             ['id'=>3,'active'=>1,'group_id'=>false],['id'=>3,'active'=>1],
             ['id'=>'03','active'=>1,'group_id'=>0]] as $row){
        [$v,$code,$queried]=actor_run($agent,$sales,['row'=>$row]);
        actor_check(!$v['allowed']&&$v['reason']==='actor_not_active_admin'&&$code===2&&$queried,'revoked, missing, foreign or malformed actor denied');
    }
    foreach([[],['--user-id','0'],['--user-id','-3'],['--user-id','03'],['--user-id','3 OR 1=1'],
             ['--user-id','10000000000000000'],['--other','3'],['--user-id','3','extra']] as $args){
        [$v,$code,$queried]=actor_run($agent,$sales,[],$args);
        actor_check(!$v['allowed']&&$v['user_id']===0&&$v['reason']==='invalid_arguments'&&$code===2&&!$queried,'bad args rejected before CRM runtime');
    }
    [$v,$code,$queried]=actor_run($agent,$sales,['throw'=>true]);
    actor_check(!$v['allowed']&&$v['user_id']===3&&$v['reason']==='crm_unavailable'&&$code===2&&!$queried,'CRM errors fail closed');
    unlink($sales.'/cli_runtime.php');
    [$v,$code,$queried]=actor_run($agent,$sales,[]);
    actor_check(!$v['allowed']&&$v['reason']==='crm_unavailable'&&$code===2&&!$queried,'missing installed runtime fails closed');
    echo "Current CRM read actor: OK (active admin, revoked/missing actor, fixed query, CLI validation, safe output)\n";
} finally {
    $iterator=new RecursiveIteratorIterator(new RecursiveDirectoryIterator($base,FilesystemIterator::SKIP_DOTS),RecursiveIteratorIterator::CHILD_FIRST);
    foreach($iterator as $entry){if($entry->isDir())rmdir($entry->getPathname());else unlink($entry->getPathname());}
    rmdir($base);
}
