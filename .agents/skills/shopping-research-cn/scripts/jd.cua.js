var captureJD = async (tab,jobs,city) => {
 const p=tab.playwright,start=Date.now(),out=[],m={pages:0,clicks:0,reads:0},ax=()=>tab.getAXState({emit:false});
 const norm=s=>s.normalize('NFC').replace(/\s+/g,' ').trim();
 const click=async t=>{const l=p.getByText(t,{exact:true});if(await l.count()!==1||!await l.isVisible())return false;m.clicks++;try{await l.click({timeoutMs:5000})}finally{await ax()}return true};
 const info=async()=>{m.reads++;return p.evaluate(city=>{
 const all=s=>[...document.querySelectorAll(s)].filter(e=>e.getBoundingClientRect().height),text=s=>all(s).map(e=>e.innerText.trim()).join(' '),eta=text('.logistics-delivery-time'),sel=all('.specification-item-sku--selected'),address=text('.logistics-address-main').replace(/\s/g,'');
 const pos=address.indexOf(city),cityOK=pos>=0&&pos<=5&&!/[市区县镇路街]/.test(address.slice(0,pos));
 return [text('.sku-title-name').slice(0,100),sel.map(e=>e.innerText.trim()),cityOK?city:null,all('.page-right-chooseNumber input')[0]?.value||'',all('.product-price--main').map(e=>e.innerText.trim()),text('.page-right-sticky-floor').replace(/累计评价\s*[\d万+.]+|降价通知/g,'').replace(/\s+/g,' ').slice(0,200),/送达|到达|有货|预计.*达/.test(eta),sel.some(x=>/unavailable/.test(x.className))||/无货|不可售|售罄|不支持配送|无法配送|已下架|暂不配送|暂不发货|售完|缺货/.test(eta+text('.page-right-RightBtns')+text('.logistics-address')+sel.map(e=>e.innerText).join()),(text('.page-right-serviceSupport')+'·'+text('.logistics-address-postage')).split(/[·\n]/).filter(s=>/运费|包邮/.test(s)),/安全验证|请完成验证|访问过于频繁/.test(document.body.innerText.slice(0,400))];},city)};
 const seen=new Set();for(const [sku,version,modes=''] of jobs){if(!/^\d{5,18}$/.test(sku)||typeof sku!=='string'||!city?.trim()||typeof version!=='string'||seen.has(sku))throw Error('check plan');seen.add(sku);
 const url='https://item.jd.com/'+sku+'.html',same=async()=> (await tab.url()).split(/[?#]/)[0]===url,r={sku,counts:[],reviews:[]};out.push(r);
 try{m.pages++;if(await same())await tab.reload();else await tab.goto(url);await ax();
 await p.locator('.logistics-address').filter({hasText:city}).first().waitFor({state:'visible',timeoutMs:2800}).catch(()=>{});
 if(!await same()){r.stop='redirect';break}r.first=await info();r.at=new Date().toISOString();if(r.first[9]){r.stop='block';break}
 if(!r.first[0]||!version||norm(r.first[1].join(' '))!==norm(version))r.issue='check_version';
 else if(modes&&await click('全部评价')){
 const collect=async kind=>{
 const read=async()=>{m.reads++;return p.evaluate(()=>{const text=(e,s)=>e.querySelector(s)?.innerText.trim()||'',root=document.querySelector('[class*="_rateListBox_"]');if(!root)return null;
 return [text(root,'[class*="_tag-active_"] [class*="_tag-name_"]'),!!root.querySelector('[class*="_skuSelect_"][class*="_active_"]'),[...root.querySelectorAll('.jdc-pc-rate-card')].filter(c=>c.getBoundingClientRect().height).map(c=>[text(c,'.info'),text(c,'.date'),text(c,'.jdc-pc-rate-card-main-desc'),text(c,'.jdc-pc-rate-card-after')])]})};
 let d=await read();if(!d?.[2].length){await p.locator('.jdc-pc-rate-card').first().waitFor({state:'visible',timeoutMs:1800}).catch(()=>{});d=await read()}
 if(!d)return 0;const [tag,current,rows]=d,match=rows.filter(x=>norm(x[0])===norm(version));r.counts.push([kind,tag,current,rows.length,match.length]);
 if((kind==='当前商品'&&!current)||(['差评','追评','中评'].includes(kind)&&tag!==kind))return 0;
 for(let [spec,date,body,after] of match){if(/有奖|返现|好评送|免费试用/.test(body+after))continue;
 const clean=s=>s.split(/[，。！？；,;!?\n]|(?=但|不过)/).map(x=>x.trim()).filter(x=>x.length>=2&&!/商家|卖家|客服|店家|店铺|快递|物流|包装|发货|配送|送达|送货|送到|纸盒|踢皮球|解决问题|解决方案|真人回|能退|服务|签收|售后|保价|退换|退款|换货|收货|收到|订单|链接|平台|京东|价格|活动|优惠|好评|默认|未填写|此用户未|微信|电话|\d{7}|@|https?:/.test(x)).join('，').slice(0,240);
 let b=clean(body),a=clean(after);if(!b&&!a)continue;let prev=r.reviews.find(x=>x[0]===spec&&x[1]===date&&x[2]===b&&(!x[3]||!a||x[3]===a));if(prev){if(a)prev[3]=a;prev[4].push(kind)}else r.reviews.push([spec,date,b,a,[kind]]);
 }return match.length};
 let n=await collect('初始');if(n<3&&await click('当前商品'))await collect('当前商品');for(let tag of ['差评','追评','中评'])if(modes.includes(tag)&&await click(tag))await collect(tag);
 }
 }catch(e){r.issue='incomplete'}finally{if(r.first&&!r.stop){let last=await info().catch(()=>null);r.end=new Date().toISOString();if(JSON.stringify(last)!==JSON.stringify(r.first))r.changed=last;if(!await same()||last?.[9]){r.stop='redirect_or_block';r.reviews=[]}else r.actual=sku}}
 if(r.stop||r.issue==='incomplete'||out.length>1&&out.slice(-2).every(x=>!x.first?.[0]))break;
 }return {m,ms:Date.now()-start,out};
};
