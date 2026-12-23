<?php
// Lists every static property, function-level static and process-global call. argv: root dirs/files...
$out=[];
$calls=['ini_set','setlocale','set_error_handler','set_exception_handler','restore_error_handler','date_default_timezone_set','register_shutdown_function','spl_autoload_register','stream_wrapper_register','mb_internal_encoding','putenv','chdir','umask','error_reporting','libxml_use_internal_errors','libxml_set_external_entity_loader','ignore_user_abort','set_time_limit','define','mt_srand','srand','locale_set_default','header_register_callback','session_set_save_handler','ob_start','drupal_register_shutdown_function','libxml_disable_entity_loader','assert_options'];
array_shift($argv);
foreach($argv as $root){
 $it=is_dir($root)?new RecursiveIteratorIterator(new RecursiveCallbackFilterIterator(new RecursiveDirectoryIterator($root,FilesystemIterator::SKIP_DOTS),fn($f)=>!($f->isDir()&&in_array(strtolower($f->getFilename()),['tests','test','node_modules','phpstan']))),0):[new SplFileInfo($root)];
 foreach($it as $f){ if(!preg_match('/\.(php|inc|module|theme|engine|install|profile)$/',$f))continue;
  $t=PhpToken::tokenize(file_get_contents($f)); $n=count($t); $class=''; $fn=''; $depth=0;$stk=[];$pend=null;
  for($i=0;$i<$n;$i++){ $k=$t[$i];
   if($k->is([T_CLASS,T_TRAIT,T_INTERFACE,T_ENUM])){ $j=$i+1; while($j<$n&&$t[$j]->is([T_WHITESPACE,T_COMMENT]))$j++; if($t[$j]->is(T_STRING))$pend=['c',$t[$j]->text]; }
   if($k->is(T_FUNCTION)){ $j=$i+1; while($j<$n&&($t[$j]->is([T_WHITESPACE])||$t[$j]->text==='&'))$j++; $pend=['f',$t[$j]->is(T_STRING)?$t[$j]->text:'{closure}']; }
   if($k->text===';'&&$pend&&$pend[0]=='f')$pend=null;
   if($k->text==='{'||$k->is([T_CURLY_OPEN,T_DOLLAR_OPEN_CURLY_BRACES])){ $stk[]=$pend; $pend=null; }
   if($k->text==='}') array_pop($stk);
   $cur=''; $in=null; foreach($stk as $s) if($s){ $cur.=($s[0]=='c'?$s[1].'::':$s[1].'()'); $in=$s[0]; }
   if($k->is(T_STATIC)&&!$pend){ $j=$i+1; $seen='';
     while($j<$n&&($t[$j]->is([T_WHITESPACE,T_STRING,T_ARRAY,T_NAME_QUALIFIED,T_NAME_FULLY_QUALIFIED,T_READONLY,T_PUBLIC,T_PRIVATE,T_PROTECTED,T_CALLABLE])||in_array($t[$j]->text,['?','|'])))$j++;
     if($t[$j]->is(T_VARIABLE)) printf("%s\t%s:%d\t%s%s\n",$in==='f'?'FSTATIC':'PROP',$f,$k->line,$cur,$t[$j]->text);
   }
   if($k->is(T_GLOBAL)||($k->is(T_VARIABLE)&&$k->text==='$GLOBALS')){ $l=''; $j=$i; while($j<$n&&!in_array($t[$j]->text,[';',')','}'])&&$j<$i+8){$l.=$t[$j]->text;$j++;} printf("GLOBAL\t%s:%d\t%s %s\n",$f,$k->line,$cur,preg_replace('/\s+/',' ',$l)); }
   if($k->is([T_STRING,T_NAME_FULLY_QUALIFIED])&&in_array($c=ltrim($k->text,'\\'),$calls)){ $j=$i-1; while($t[$j]->is(T_WHITESPACE))$j--; $nx=$i+1; if(($t[$nx]->text??'')==='('&&!$t[$j]->is([T_OBJECT_OPERATOR,T_DOUBLE_COLON,T_FUNCTION,T_NEW])){ $l='';$j=$i; while($j<$n&&$t[$j]->text!==';'&&$j<$i+14){$l.=$t[$j]->text;$j++;} printf("CALL\t%s:%d\t%s %s\n",$f,$k->line,$cur,preg_replace('/\s+/',' ',$l)); } }
   if($k->is(T_STRING)&&$k->text==='drupal_static'&&$t[$i+1]->text==='('){ $l='';$j=$i; while($t[$j]->text!==';'&&$j<$i+8){$l.=$t[$j]->text;$j++;} printf("DSTATIC\t%s:%d\t%s %s\n",$f,$k->line,$cur,$l); }
  }}}
