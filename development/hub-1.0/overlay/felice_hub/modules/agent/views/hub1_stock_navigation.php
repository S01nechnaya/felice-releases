<?php // Static UI helper for the existing Agent page: no dynamic source HTML. ?>
<script>
(function(){
  'use strict';
  if(window.feliceHub1StockNavigationLoaded)return;
  window.feliceHub1StockNavigationLoaded=true;
  function updatePager(root,page){
    var size=Number(root.getAttribute('data-hub1-size'))||20;
    var rows=root.querySelectorAll('tr[data-hub1-row]');
    var total=Math.max(1,Math.ceil(rows.length/size));
    page=Math.max(0,Math.min(page,total-1));
    root.setAttribute('data-hub1-total',String(total));
    root.setAttribute('data-hub1-page',String(page));
    rows.forEach(function(row,i){row.hidden=Math.floor(i/size)!==page;});
    var label=root.querySelector('[data-hub1-label]');if(label)label.textContent=(page+1)+' / '+total;
    var prev=root.querySelector('[data-hub1-prev]');if(prev)prev.disabled=page===0;
    var next=root.querySelector('[data-hub1-next]');if(next)next.disabled=page===total-1;
  }
  function textCell(row,value){var td=document.createElement('td');td.textContent=value==null?'':String(value);row.appendChild(td);}
  function makeRow(data){
    var tr=document.createElement('tr');tr.setAttribute('data-hub1-row','1');tr.hidden=true;
    textCell(tr,data.date);
    textCell(tr,data.movement_id);
    var prod=(data.product||'')+(data.article?' · '+data.article:'');textCell(tr,prod);
    textCell(tr,(data.kind||'')+(data.operation?' · '+data.operation:''));
    textCell(tr,data.from);textCell(tr,data.to);
    textCell(tr,(data.quantity||'')+(data.unit?' '+data.unit:''));
    var docs=[];
    if(Array.isArray(data.invoices)&&data.invoices.length)docs.push('Накладные: '+data.invoices.join(', '));
    if(Array.isArray(data.orders)&&data.orders.length)docs.push('Заказы: '+data.orders.join(', '));
    textCell(tr,docs.join(' · '));
    return tr;
  }
  document.addEventListener('click',function(ev){
    var button=ev.target.closest('button[data-hub1-load]');if(!button)return;
    var root=button.closest('[data-hub1-history]');if(!root||button.disabled)return;
    var endpoint=root.getAttribute('data-hub1-endpoint');
    var after=root.getAttribute('data-hub1-cursor');
    var proof=root.getAttribute('data-hub1-proof');
    var job=root.getAttribute('data-hub1-job');
    var token=document.querySelector('input[name="felice_agent086_csrf"]');
    var message=root.querySelector('[data-hub1-status]');
    if(!endpoint||!after||!proof||!job||(!token&&!root.getAttribute('data-hub1-csrf'))){if(message)message.textContent='Обновите страницу для продолжения истории.';return;}
    var csrf=token?token.value:root.getAttribute('data-hub1-csrf');
    var payload=new URLSearchParams({agent_action:'hub1_history_page',agent_tab:'questions',job_id:job,
      hub1_after_id:after,hub1_proof:proof,felice_agent086_csrf:csrf});
    button.disabled=true;if(message)message.textContent='Читаем следующую порцию…';
    fetch(endpoint,{method:'POST',credentials:'same-origin',cache:'no-store',
      headers:{'Content-Type':'application/x-www-form-urlencoded;charset=UTF-8','Accept':'application/json','X-Requested-With':'XMLHttpRequest'},
      body:payload.toString()})
    .then(function(res){if(!res.ok)throw new Error('HTTP '+res.status);return res.json();})
    .then(function(data){
      if(!data||data.schema!=='felice.hub1.stock_history_page.v1'||data.read_only!==true||
        String(data.job_id)!==job||!Array.isArray(data.rows)||data.rows.length>50)throw new Error('Неверный ответ.');
      var tbody=root.querySelector('tbody');if(!tbody)throw new Error('Таблица не найдена.');
      var before=tbody.querySelectorAll('tr[data-hub1-row]').length;
      var last=Number(after),ids=new Set();
      data.rows.forEach(function(r){if(!r||!Number.isSafeInteger(r.movement_id)||r.movement_id<=last||ids.has(r.movement_id))
        throw new Error('Нарушена последовательность движений.');ids.add(r.movement_id);last=r.movement_id;});
      if(data.has_more && (!Number.isSafeInteger(data.next_after_id)||data.next_after_id!==last||
          typeof data.next_proof!=='string'||!/^[a-f0-9]{64}$/.test(data.next_proof)))throw new Error('Неверный курсор.');
      var fragment=document.createDocumentFragment();data.rows.forEach(function(r){fragment.appendChild(makeRow(r));});
      tbody.appendChild(fragment);
      if(data.has_more){root.setAttribute('data-hub1-cursor',String(data.next_after_id));root.setAttribute('data-hub1-proof',data.next_proof);button.disabled=false;}
      else{button.remove();}
      updatePager(root,Math.floor(before/(Number(root.getAttribute('data-hub1-size'))||20)));
      if(message)message.textContent=data.rows.length?'Добавлено движений: '+data.rows.length+'.':'Больше движений за выбранный период нет.';
    })
    .catch(function(){button.disabled=false;if(message)message.textContent='Не удалось загрузить страницу. Повторите попытку или обновите страницу.';});
  });
})();
</script>