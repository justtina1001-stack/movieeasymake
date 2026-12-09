const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/images.js'), 'utf8');
const loraSource = fs.readFileSync(path.join(__dirname, '../static/lora-help.js'), 'utf8');
const a='a'.repeat(32), b='b'.repeat(32), c='c'.repeat(32);
const variants = (standard=true, turbo=true) => ({model_variant_supported:true, variants:[
  {id:'standard',label:'原版',ready:standard,steps:25,model_filename:'standard.safetensors',error:standard ? '' : '原版模型尚未安裝'},
  {id:'turbo',label:'官方 Turbo',ready:turbo,steps:8,model_filename:'turbo.safetensors',error:turbo ? '' : 'Turbo 模型尚未安裝'},
]});
const fluxVariants = (flux=true, standard=true, turbo=true) => {
  const status=variants(standard,turbo);
  status.variants.push({id:'flux3',label:'FLUX 3 Image Klein',ready:flux,steps:16,modes:['generate','edit'],mode_ready:{generate:flux,edit:flux},generation_max_pixels:1048576,reference_limit:1,transparent_supported:false,lora_supported:false,error:flux?'':'FLUX 3 模型尚未安裝'});
  return status;
};
const negativePrompt = 'worst quality, low quality, score_1, score_2, score_3, blurry, jpeg artifacts';
const animaVariants = (ready=true) => {
  const status=fluxVariants();
  status.variants.push({id:'anima_rgba',ready,modes:['generate'],mode_ready:{generate:ready,edit:false},native_alpha:true,fixed_steps:30,generation_min_dimension:512,generation_max_dimension:1536,generation_dimension_step:64,generation_max_pixels:2359296,reference_limit:0,lora_supported:false,error:ready?'':'Anima RGBA 模型尚未安裝'});
  return status;
};
const h3ImageVariants = (ready=true) => {
  const status=animaVariants();
  status.variants.push({id:'h3_image',label:'MiniMax H3 Image',ready,steps:6,fixed_steps:6,modes:['generate','edit'],mode_ready:{generate:ready,edit:ready},generation_min_dimension:256,generation_max_dimension:2048,generation_dimension_step:32,generation_max_pixels:4194304,reference_limit:10,transparent_supported:false,lora_supported:false,error:ready?'':'H3 Image 模型尚未安裝'});
  return status;
};
const imageJob = extra => ({id:a,name:'來源圖片',mode:'generate',status:'completed',width:1024,height:1024,steps:25,seed:42,prompt:'來源描述',transparent:false,reference_resolution:1024,image_asset_ids:[],...extra});
function deferred() { let resolve; const promise=new Promise(done=>{resolve=done;}); return {promise,resolve}; }

async function fixture({draft={}, status={}, jobs=[], deleteError=false, upscaleStatus={}, referenceWait=null}={}) {
  const elements = new Map(), calls=[], timeouts=new Map(), intervals=[], docEvents=new Map(), winEvents=new Map();
  let timerSerial=0, fetchOverride=null;
  let stored = JSON.stringify(draft);
  const defaults={imageMode:'generate',imageModel:'standard',imageNegativePrompt:negativePrompt,imageWidth:'1024',imageHeight:'1024',imageSteps:'25',imageSeed:'42',referenceResolution:'1024',imageLoraStrength:'1'};
  function el(id) {
    const classes=new Set();
    if(!elements.has(id)) elements.set(id, {
      value:defaults[id] || '', type:['imageSeedAuto','imageTransparent'].includes(id)?'checkbox':'text', checked:id==='imageSeedAuto',
      innerHTML:'',textContent:'',disabled:false,listeners:{},dataset:{},
      classList:{toggle(name,force){const enabled=force===undefined?!classes.has(name):force;if(enabled) classes.add(name);else classes.delete(name);},add(name){classes.add(name);},remove(name){classes.delete(name);},contains(name){return classes.has(name);}},focus(){},querySelectorAll(){return [];},
      addEventListener(type,handler){this.listeners[type]=handler;},showModal(){this.open=true;},close(){this.open=false;}
    });
    return elements.get(id);
  }
  let statusError = false, statusData = status, jobsData = jobs;
  const context=vm.createContext({document:{getElementById:el,hidden:false,addEventListener:(name,fn)=>docEvents.set(name,fn)},window:{addEventListener:(name,fn)=>winEvents.set(name,fn)},localStorage:{getItem:()=>stored,setItem:(_,s)=>stored=s},
    setInterval(fn,delay){intervals.push({fn,delay});},setTimeout(fn,delay){const id=++timerSerial;timeouts.set(id,{fn,delay});return id;},clearTimeout(id){timeouts.delete(id);},AbortController,FormData,URL,
    async fetch(url,options) {
      calls.push({url,options});
      if(fetchOverride) {const result=fetchOverride(url,options);if(result!==undefined) return result;}
      if (url === '/api/images/status' && statusError) throw new Error('連線失敗');
      if(options?.method === 'DELETE') return {ok:!deleteError,json:async()=>deleteError?{error:'刪除失敗'}:{deleted:true}};
      if(url.endsWith('/reference') && referenceWait) return {ok:true,json:async()=>referenceWait};
      const data = url === '/api/images/status' ? {ready:true,lora_supported:true,loras:[],...statusData} :
        url === '/api/images/upscale/status' ? {ready:true,models:[{id:'general',installed:true},{id:'anime',installed:true}],...upscaleStatus} :
        url.startsWith('/api/images/jobs?page=') ? {items:jobsData,page:1,total_pages:1} :
        url === '/api/queue' ? {available:true,jobs:{},running_count:0,pending_count:0,local_waiting_count:0} :
        url.endsWith('/reference') ? {id:c} : {seed:17,id:'job'};
      return {ok:true,json:async()=>data};
    }
  });
  vm.runInContext(loraSource,context);
  vm.runInContext(source,context);
  await new Promise(setImmediate);
  const fire=async(id,type,event={})=>{await el(id).listeners[type]({preventDefault(){},...event});};
  const click=(id,dataset)=>fire(id,'click',{target:{closest:()=>({dataset,disabled:false})}});
  return {el,fire,click,calls,context,intervals,timeouts,docEvents,winEvents,draft:()=>JSON.parse(stored),setFetch:value=>{fetchOverride=value;},setStatusError:()=>{statusError=true;},setStatus:value=>{statusData=value;statusError=false;},setJobs:value=>{jobsData=value;}};
}

test('image status recovers automatically on resume and keeps the selected model and unsaved prompt',async()=>{
  const f=await fixture({status:fluxVariants(),draft:{imageModel:'flux3',imagePrompt:'保留這份原稿',imageSeed:'321'}});
  f.setStatusError(); await f.fire('refreshStatus','click');
  assert.equal(f.el('generateImage').disabled,true);
  assert.equal(f.el('imageModel').value,'flux3');
  f.el('imagePrompt').value='尚未儲存的描述';
  f.setStatus(fluxVariants());
  assert.equal(typeof f.docEvents.get('visibilitychange'),'function');
  await f.docEvents.get('visibilitychange')(); await new Promise(setImmediate);
  assert.equal(f.el('generateImage').disabled,false);
  assert.equal(f.el('imageModel').value,'flux3'); assert.equal(f.el('imagePrompt').value,'尚未儲存的描述');
  assert.equal(f.calls.some(call=>call.options?.method==='POST'),false);
  for(const event of ['online','pageshow']) assert.equal(typeof f.winEvents.get(event),'function');
});

test('periodic image status refresh retries a temporary unavailable probe without submitting work',async()=>{
  const f=await fixture({status:variants()});
  f.setStatusError(); await f.fire('refreshStatus','click');
  assert.equal(f.el('generateImage').disabled,true);
  f.setStatus(variants());
  const retry=f.intervals.find(item=>item.delay===15000);
  assert.ok(retry,'a bounded status retry interval exists');
  await retry.fn(); await new Promise(setImmediate);
  assert.equal(f.el('generateImage').disabled,false);
  assert.equal(f.calls.some(call=>call.options?.method==='POST'),false);
});

test('stalled image job polling times out, releases its guard and resumes without duplicate reads',async()=>{
  const f=await fixture({status:variants()});
  f.setFetch((url,options)=>url.startsWith('/api/images/jobs?page=') ? new Promise((resolve,reject)=>options?.signal?.addEventListener('abort',()=>reject(new Error('aborted')),{once:true})) : undefined);
  const before=f.calls.length, pending=f.fire('refreshJobs','click');
  f.intervals.find(item=>item.delay===4000).fn();
  assert.equal(f.calls.length-before,2);
  assert.ok(f.timeouts.size>0,'polling reads have a deadline');
  for(const timer of [...f.timeouts.values()]) timer.fn();
  await pending;
  f.setFetch(null); await f.fire('refreshJobs','click');
  assert.equal(f.calls.length-before,4);
  assert.equal(f.timeouts.size,0);
});

test('image pagination during an in-flight poll follows the newest page without restoring stale rows',async()=>{
  const f=await fixture({status:variants()});
  const reply=data=>({ok:true,json:async()=>data});
  f.setFetch(url=>url.startsWith('/api/images/jobs?page=')?reply({items:[],page:1,total_pages:3}):undefined);
  await f.fire('refreshJobs','click');
  const reads=[];
  f.setFetch(url=>{if(!url.startsWith('/api/images/jobs?page='))return;const wait=deferred();reads.push({url,...wait});return wait.promise;});
  const first=f.fire('refreshJobs','click');
  const latest=f.fire('nextPage','click'); assert.equal(reads.length,1);
  reads[0].resolve(reply({items:[imageJob({name:'過時第一頁'})],page:1,total_pages:3}));
  await new Promise(setImmediate);
  assert.equal(reads.length,2);assert.match(reads[1].url,/page=2/);
  assert.doesNotMatch(f.el('imageJobs').innerHTML,/過時第一頁/);
  reads[1].resolve(reply({items:[imageJob({name:'最新第二頁'})],page:2,total_pages:3}));
  await Promise.all([first,latest]);
  assert.match(f.el('pageLabel').textContent,/第 2 \/ 3 頁/);assert.match(f.el('imageJobs').innerHTML,/最新第二頁/);
});

test('manual image refresh while a poll is pending waits for one fresh follow-up response',async()=>{
  const f=await fixture({status:variants()}),reads=[];
  const reply=data=>({ok:true,json:async()=>data});
  f.setFetch(url=>{if(!url.startsWith('/api/images/jobs?page='))return;const wait=deferred();reads.push({url,...wait});return wait.promise;});
  const first=f.fire('refreshJobs','click');
  let done=false;const latest=f.fire('refreshJobs','click').then(()=>{done=true;});
  reads[0].resolve(reply({items:[],page:1,total_pages:1}));await new Promise(setImmediate);
  assert.equal(reads.length,2);assert.equal(done,false);
  reads[1].resolve(reply({items:[imageJob({name:'最新工作'})],page:1,total_pages:1}));
  await Promise.all([first,latest]);assert.equal(done,true);assert.match(f.el('imageJobs').innerHTML,/最新工作/);
});

test('a malformed image history response cannot permanently lock out later polling',async()=>{
  const f=await fixture({status:variants(),jobs:[imageJob({})]});
  f.setJobs(null);
  await f.fire('refreshJobs','click').catch(()=>{});
  const before=f.calls.length;
  f.setJobs([imageJob({name:'恢復讀取'})]); await f.fire('refreshJobs','click');
  assert.equal(f.calls.length-before,2);
  assert.match(f.el('imageJobs').innerHTML,/恢復讀取/);
});

test('legacy drafts and jobs select standard while an old backend blocks Turbo without changing the draft',async()=>{
  const f=await fixture({draft:{imagePrompt:'舊稿',imageSteps:'33'},jobs:[imageJob({})]});
  assert.equal(f.el('imageModel').value,'standard'); assert.equal(f.el('imageSteps').value,'33'); assert.equal(f.el('generateImage').disabled,false);
  await f.fire('imageForm','submit');
  const legacy=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body);
  assert.equal(legacy.model_variant,undefined); assert.equal(legacy.steps,33);
  f.el('imageModel').value='turbo'; await f.fire('imageModel','input');
  assert.equal(f.el('generateImage').disabled,true); assert.match(f.el('imageModelStatus').textContent,/重新啟動 Studio/);
  const before=f.draft(); await f.fire('imageForm','submit'); assert.deepEqual(f.draft(),before);
  assert.equal(f.calls.filter(call=>call.url==='/api/images/jobs').length,1);
  await f.click('imageJobs',{reuse:a}); assert.equal(f.el('imageModel').value,'standard'); assert.equal(f.el('imageSteps').value,'25');
});

test('Turbo submits fixed eight steps without LoRA and restores standard steps and LoRA across switching and draft reload',async()=>{
  const name='qwen_image_2_1/style.safetensors',status={...variants(),loras:[name]};
  const f=await fixture({status,draft:{imagePrompt:'原稿',imageSteps:'37',imageLora:name,imageLoraStrength:'0.65'}});
  f.el('imageModel').value='turbo'; await f.fire('imageModel','input');
  assert.equal(f.el('imageSteps').value,'8'); assert.equal(f.el('imageSteps').disabled,true); assert.equal(f.el('imageLora').disabled,true); assert.equal(f.el('imageLoraStrength').disabled,true);
  assert.match(f.el('loraStatus').textContent,/Turbo 已含加速，回原版可使用 LoRA/);
  assert.equal(f.draft().imageModel,'turbo'); assert.equal(f.draft().standardImageSteps,'37'); assert.equal(f.draft().imageLora,name); assert.equal(f.draft().imageLoraStrength,'0.65');
  f.el('imageSteps').value='50'; await f.fire('imageForm','submit');
  const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body);
  assert.equal(payload.model_variant,'turbo'); assert.equal(payload.steps,8); assert.equal(payload.lora_name,''); assert.equal(payload.lora_strength,0);
  const saved=f.draft(); await f.fire('refreshStatus','click'); assert.deepEqual(f.draft(),saved); assert.equal(f.el('imageModel').value,'turbo');
  const restored=await fixture({draft:saved,status}); assert.equal(restored.el('imageModel').value,'turbo'); assert.equal(restored.el('imageSteps').value,'8');
  restored.el('imageModel').value='standard'; await restored.fire('imageModel','input');
  assert.equal(restored.el('imageSteps').value,'37'); assert.equal(restored.el('imageSteps').disabled,false); assert.equal(restored.el('imageLora').value,name); assert.equal(restored.el('imageLoraStrength').value,'0.65');
  await restored.fire('imageForm','submit'); const original=JSON.parse(restored.calls.find(call=>call.url==='/api/images/jobs').options.body);
  assert.equal(original.model_variant,'standard'); assert.equal(original.steps,37); assert.equal(original.lora_name,name); assert.equal(original.lora_strength,0.65);
});

test('overall ready cannot submit an unavailable selected profile or a missing profile inventory',async()=>{
  for(const config of [
    {status:variants(false,true),draft:{imageModel:'standard'},error:/原版模型尚未安裝/},
    {status:variants(true,false),draft:{imageModel:'turbo'},error:/Turbo 模型尚未安裝/},
    {status:{model_variant_supported:true,variants:[]},draft:{imageModel:'standard'},error:/尚未就緒/},
  ]) {
    const f=await fixture(config); assert.equal(f.el('generateImage').disabled,true); assert.match(f.el('imageModelStatus').textContent,config.error);
    await f.fire('imageForm','submit'); assert.equal(f.calls.some(call=>call.url==='/api/images/jobs'),false);
  }
  const f=await fixture({status:variants(false,true)}); f.el('imageModel').value='turbo'; await f.fire('imageModel','input');
  assert.equal(f.el('generateImage').disabled,false); await f.fire('imageForm','submit');
  assert.equal(JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body).model_variant,'turbo');
});

test('refreshing profile readiness never resets the selected model steps or saved standard LoRA',async()=>{
  const name='qwen_image_2_1/not-installed.safetensors';
  const f=await fixture({status:variants(),draft:{imageModel:'turbo',imageSteps:'8',standardImageSteps:'41',imageLora:name,imageLoraStrength:'0.8'}});
  assert.equal(f.el('generateImage').disabled,false); const saved=f.draft();
  for(const status of [variants(true,false),{model_variant_supported:false},variants(false,true)]) {
    f.setStatus(status); await f.fire('refreshStatus','click'); assert.equal(f.el('imageModel').value,'turbo'); assert.equal(f.el('imageSteps').value,'8'); assert.deepEqual(f.draft(),saved);
  }
  assert.equal(f.el('generateImage').disabled,false);
  f.el('imageModel').value='standard'; await f.fire('imageModel','input'); assert.equal(f.el('imageSteps').value,'41'); assert.equal(f.el('imageLora').value,name); assert.equal(f.el('generateImage').disabled,true);
});

test('continue and reuse explicitly restore the source generation model instead of the current selector',async()=>{
  const name='qwen_image_2_1/style.safetensors';
  for(const action of ['continue','reuse']) {
    const turbo=await fixture({status:{...variants(),loras:[name]},draft:{imageSteps:'31',imageLora:name,imageLoraStrength:'0.6'},jobs:[imageJob({model_variant:'turbo',steps:8})]});
    await turbo.click('imageJobs',{[action]:a}); assert.equal(turbo.el('imageModel').value,'turbo'); assert.equal(turbo.el('imageSteps').value,'8'); assert.equal(turbo.draft().standardImageSteps,'31'); assert.equal(turbo.draft().imageLora,name);
    await turbo.fire('imageForm','submit'); const fast=JSON.parse(turbo.calls.find(call=>call.url==='/api/images/jobs').options.body); assert.equal(fast.model_variant,'turbo'); assert.equal(fast.lora_strength,0);
    const standard=await fixture({status:{...variants(),loras:[name]},draft:{imageModel:'turbo',imageSteps:'8',standardImageSteps:'38'},jobs:[imageJob({steps:40,lora_name:name,lora_strength:0.55})]});
    await standard.click('imageJobs',{[action]:a}); assert.equal(standard.el('imageModel').value,'standard'); assert.equal(standard.el('imageSteps').value,'40'); assert.equal(standard.el('imageLora').value,name);
    await standard.fire('imageForm','submit'); const original=JSON.parse(standard.calls.find(call=>call.url==='/api/images/jobs').options.body); assert.equal(original.model_variant,'standard'); assert.equal(original.steps,40); assert.equal(original.lora_strength,0.55);
  }
});

test('continue keeps the clicked source model and metadata when job polling replaces the page during reference import',async()=>{
  const name='qwen_image_2_1/style.safetensors';
  for(const config of [
    {job:imageJob({model_variant:'turbo',steps:8}),selected:'standard',expected:'turbo',replacement:[]},
    {job:imageJob({steps:40,lora_name:name,lora_strength:0.55}),selected:'turbo',expected:'standard',replacement:[]},
    {job:imageJob({mode:'upscale',source_model_variant:'turbo',steps:null,seed:null}),selected:'standard',expected:'turbo',replacement:[imageJob({model_variant:'standard',name:'已替換的來源'})]},
  ]) {
    const pending=deferred(), job={...config.job,name:'點選時的圖片',transparent:true,reference_resolution:512};
    const f=await fixture({status:{...variants(),loras:[name]},draft:{imageModel:config.selected,standardImageSteps:'31',imageSteps:config.selected === 'turbo' ? '8' : '31'},jobs:[job],referenceWait:pending.promise});
    const importing=f.click('imageJobs',{continue:a}); assert.equal(f.calls.some(call=>call.url===`/api/images/jobs/${a}/reference`),true);
    f.setJobs(config.replacement); await f.fire('refreshJobs','click');
    pending.resolve({id:c}); await importing;
    assert.equal(f.el('imageModel').value,config.expected); assert.equal(f.el('imageName').value,'點選時的圖片 · 編輯');
    assert.equal(f.el('imageTransparent').checked,true); assert.equal(f.el('referenceResolution').value,512); assert.deepEqual(f.draft().refs,[{id:c}]);
    if(config.expected === 'standard') { assert.equal(f.el('imageSteps').value,'40'); assert.equal(f.el('imageLora').value,name); }
    else assert.equal(f.el('imageSteps').value,'8');
    await f.fire('imageForm','submit'); const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body);
    assert.equal(payload.model_variant,config.expected); assert.equal(payload.reference_resolution,512); assert.equal(payload.transparent,true);
    if(config.expected === 'standard') { assert.equal(payload.lora_name,name); assert.equal(payload.lora_strength,0.55); }
  }
});

test('upscale results use their recorded source variant for editing and never treat the upscale model as a generation profile',async()=>{
  for(const [source,expected] of [[undefined,'standard'],['turbo','turbo'],['standard','standard']]) {
    const f=await fixture({status:variants(),draft:{imageModel:expected === 'turbo' ? 'standard' : 'turbo'},jobs:[imageJob({mode:'upscale',model:'turbo',source_model_variant:source,steps:null,seed:null,scale:2})]});
    assert.match(f.el('imageJobs').innerHTML,/模型：Real-ESRGAN/);
    await f.click('imageJobs',{continue:a}); assert.equal(f.el('imageModel').value,expected);
    await f.fire('imageForm','submit'); assert.equal(JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body).model_variant,expected);
  }
});

test('result cards and details distinguish Qwen models legacy and Real-ESRGAN models',async()=>{
  const f=await fixture({jobs:[imageJob({model_variant:'turbo'}),imageJob({id:b}),imageJob({id:c,mode:'upscale',scale:2,source_model_variant:'turbo'})]});
  assert.match(f.el('imageJobs').innerHTML,/模型：Qwen 官方 Turbo · 快速 8 步/); assert.match(f.el('imageJobs').innerHTML,/模型：Qwen 原版 · 精細生成/); assert.match(f.el('imageJobs').innerHTML,/模型：Real-ESRGAN · 增強放大/);
  const html=fs.readFileSync(path.join(__dirname,'../static/images.html'),'utf8'); assert.match(html,/id="imageModel"/); assert.match(html,/images.js\?v=20261113-h3-image/); assert.match(html,/<option value="flux3">FLUX 3 Image Klein/);
});

test('FLUX edit selection preserves Qwen options across reload and submits only its fixed edit settings',async()=>{
  const name='qwen_image_2_1/style.safetensors';
  const f=await fixture({status:{...fluxVariants(),loras:[name]},draft:{imagePrompt:'只改杯色',imageName:'比較圖',imageMode:'edit',imageSteps:'37',imageTransparent:true,referenceResolution:'512',imageLora:name,imageLoraStrength:'0.65',editTemplate:'cutout',refs:[{id:a}]}});
  f.el('imageModel').value='flux3'; await f.fire('imageModel','input');
  assert.equal(f.el('imageMode').value,'edit'); assert.equal(f.el('imageMode').disabled,false); assert.equal(f.el('imageSteps').value,'16'); assert.equal(f.el('imageSteps').disabled,true);
  assert.equal(f.el('imageTransparent').checked,false); assert.equal(f.el('imageTransparent').disabled,true); assert.equal(f.el('imageLora').disabled,true); assert.equal(f.el('referenceResolution').disabled,true);
  assert.equal(f.el('editTemplate').value,''); assert.equal(f.el('editStyleOption').disabled,true); assert.equal(f.el('editCutoutOption').disabled,true);
  assert.equal(f.el('imagePrompt').value,'只改杯色'); assert.equal(f.el('imageName').value,'比較圖'); assert.deepEqual(f.draft().refs,[{id:a}]);
  assert.match(f.el('imageLicenseText').textContent,/Kommunity/); assert.match(f.el('imageLicenseLink').href,/flux-3-image-klein/);
  const saved=f.draft(); assert.equal(saved.qwenModelSettings.mode,'edit'); assert.equal(saved.qwenModelSettings.transparent,true); assert.equal(saved.qwenModelSettings.referenceResolution,'512');
  await f.fire('refreshStatus','click'); assert.deepEqual(f.draft(),saved); assert.equal(f.el('imageModel').value,'flux3');
  f.setStatus(fluxVariants(false)); await f.fire('refreshStatus','click'); assert.equal(f.el('generateImage').disabled,true); assert.deepEqual(f.draft(),saved);
  f.setStatus(fluxVariants()); await f.fire('refreshStatus','click'); assert.equal(f.el('generateImage').disabled,false); assert.equal(f.el('imageModel').value,'flux3');
  f.el('imageSteps').value='50'; f.el('imageTransparent').checked=true; f.el('referenceResolution').value='2048';
  await f.fire('imageForm','submit');
  const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body);
  assert.equal(payload.model_variant,'flux3'); assert.equal(payload.mode,'edit'); assert.equal(payload.steps,16); assert.equal(payload.transparent,false); assert.equal(payload.lora_name,''); assert.equal(payload.lora_strength,0); assert.equal(payload.reference_resolution,1024); assert.equal(payload.width,1024); assert.equal(payload.height,1024); assert.deepEqual(payload.image_asset_ids,[a]);
  const restored=await fixture({status:{...fluxVariants(),loras:[name]},draft:saved});
  assert.equal(restored.el('imageModel').value,'flux3'); assert.equal(restored.el('imageMode').value,'edit');
  restored.el('imageModel').value='standard'; await restored.fire('imageModel','input');
  assert.equal(restored.el('imageMode').value,'edit'); assert.equal(restored.el('imageMode').disabled,false); assert.equal(restored.el('imageSteps').value,'37'); assert.equal(restored.el('imageTransparent').checked,true);
  assert.equal(restored.el('referenceResolution').value,'512'); assert.equal(restored.el('imageLora').value,name); assert.equal(restored.el('imageLoraStrength').value,'0.65'); assert.equal(restored.el('editTemplate').value,'cutout');
  assert.match(restored.el('imageLicenseText').textContent,/Qwen/); assert.match(restored.el('imageLicenseLink').href,/Qwen-Image-2.1/);
});

test('FLUX readiness is separate from Qwen and an old or unavailable backend cannot send it as standard',async()=>{
  for(const status of [fluxVariants(false),variants(),{ready:true,model_variant_supported:false}]) {
    const f=await fixture({status,draft:{imageModel:'flux3',imageMode:'edit',imagePrompt:'改圖',refs:[{id:a}]}});
    assert.equal(f.el('generateImage').disabled,true); assert.match(f.el('imageModelStatus').textContent,/FLUX 3/);
    await f.fire('imageForm','submit'); assert.equal(f.calls.some(call=>call.url==='/api/images/jobs'),false);
  }
  const f=await fixture({status:{...fluxVariants(true,false,false),lora_supported:false},draft:{imageModel:'flux3',imageMode:'edit',refs:[{id:a}]}});
  assert.equal(f.el('generateImage').disabled,false); await f.fire('imageForm','submit');
  assert.equal(JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body).model_variant,'flux3');
});

test('switching a multi-reference Qwen draft to FLUX retains every reference and blocks submission until one is chosen',async()=>{
  const f=await fixture({status:fluxVariants(),draft:{imageMode:'edit',imagePrompt:'保留原稿',refs:[{id:a},{id:b}]}});
  f.el('imageModel').value='flux3'; await f.fire('imageModel','input');
  assert.deepEqual(f.draft().refs,[{id:a},{id:b}]); assert.equal(f.el('generateImage').disabled,true); assert.match(f.el('referenceStatus').textContent,/目前保留 2 張/);
  await f.fire('imageForm','submit'); assert.equal(f.calls.some(call=>call.url==='/api/images/jobs'),false);
  f.el('imageModel').value='standard'; await f.fire('imageModel','input'); assert.equal(f.el('generateImage').disabled,false); assert.deepEqual(f.draft().refs,[{id:a},{id:b}]);
  f.el('imageModel').value='flux3'; await f.fire('imageModel','input'); await f.click('referenceList',{remove:'1'});
  assert.equal(f.el('generateImage').disabled,false); assert.equal(f.el('imagePrompt').value,'保留原稿');
  await f.fire('imageForm','submit'); assert.deepEqual(JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body).image_asset_ids,[a]);
});

test('FLUX upload and template limits reject unsupported actions without erasing the current draft',async()=>{
  const f=await fixture({status:fluxVariants(),draft:{imageModel:'flux3',imageMode:'edit',imagePrompt:'原始修改',refs:[{id:a}]}});
  await f.fire('referenceDrop','drop',{dataTransfer:{files:[{name:'extra.png'}]}});
  assert.equal(f.calls.some(call=>call.url==='/api/assets'),false); assert.match(f.el('formMessage').textContent,/只支援 1 張/); assert.deepEqual(f.draft().refs,[{id:a}]);
  await f.click('imageJobs',{reference:'job'}); assert.equal(f.calls.some(call=>call.url.endsWith('/reference')),false);
  for(const key of ['style','cutout']) { f.el('editTemplate').value=key; await f.fire('insertTemplate','click'); assert.equal(f.el('imagePrompt').value,'原始修改'); assert.equal(f.el('imageTransparent').checked,false); }
});

test('FLUX history retains model identity for reuse continue editing and upscale sources',async()=>{
  for(const action of ['reuse','continue']) {
    const f=await fixture({status:fluxVariants(),draft:{imageMode:'generate',imageTransparent:true,imageSteps:'34',imageWidth:'640',imageHeight:'960'},jobs:[imageJob({model_variant:'flux3',mode:'edit',steps:16,image_asset_ids:[a],original_prompt:'把杯子改藍色'})]});
    assert.match(f.el('imageJobs').innerHTML,/模型：FLUX 3 Image Klein/);
    await f.click('imageJobs',{[action]:a}); assert.equal(f.el('imageModel').value,'flux3'); assert.equal(f.el('imageMode').value,'edit'); assert.equal(f.el('imageSteps').value,'16');
    assert.equal(f.el('imageTransparent').checked,false); assert.equal(f.draft().qwenModelSettings.mode,'generate'); assert.equal(f.draft().qwenModelSettings.transparent,true);
    assert.equal(f.el('imagePrompt').value,action==='reuse'?'把杯子改藍色':''); await f.fire('imageForm','submit'); assert.equal(JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body).model_variant,'flux3');
    f.el('imageModel').value='standard'; await f.fire('imageModel','input'); assert.equal(f.el('imageWidth').value,'640'); assert.equal(f.el('imageHeight').value,'960');
  }
  const f=await fixture({status:fluxVariants(),jobs:[imageJob({mode:'upscale',source_model_variant:'flux3',steps:null,seed:null})]});
  await f.click('imageJobs',{continue:a}); assert.equal(f.el('imageModel').value,'flux3'); assert.equal(f.el('imageMode').value,'edit');
});

test('FLUX selected against an older two-model backend requests a Studio restart',async()=>{
  const f=await fixture({status:variants(),draft:{imageModel:'flux3',imageMode:'edit',imagePrompt:'改成藍色',refs:[{id:a}]}});
  assert.equal(f.el('generateImage').disabled,true);
  assert.match(f.el('imageModelStatus').textContent,/重新啟動 Studio/);
  assert.doesNotMatch(f.el('imageModelStatus').textContent,/請確認已安裝此模型/);
  await f.fire('imageForm','submit');
  assert.equal(f.calls.some(call=>call.url==='/api/images/jobs'),false);
});

test('FLUX text-to-image submits the chosen dimensions and no hidden references while retaining Qwen options',async()=>{
  const name='qwen_image_2_1/style.safetensors';
  const f=await fixture({status:{...fluxVariants(),loras:[name]},draft:{imageMode:'generate',imagePrompt:'窗邊的藍色陶杯',imageWidth:'1344',imageHeight:'768',imageSteps:'39',imageTransparent:true,imageLora:name,imageLoraStrength:'0.6',refs:[{id:a},{id:b}]}});
  f.el('imageModel').value='flux3'; await f.fire('imageModel','input');
  assert.equal(f.el('imageMode').value,'generate'); assert.equal(f.el('imageMode').disabled,false); assert.equal(f.el('imageGenerateOption').disabled,false);
  assert.equal(f.el('generationSize').classList.contains('hidden'),false); assert.equal(f.el('referenceSection').classList.contains('hidden'),true);
  assert.equal(f.el('imageWidth').disabled,false); assert.equal(f.el('imageHeight').disabled,false); assert.equal(f.el('generateImage').disabled,false);
  assert.match(f.el('generationSizeHint').textContent,/1,048,576/); assert.match(f.el('generationSizeHint').textContent,/不使用參考圖/);
  assert.deepEqual(f.draft().refs,[{id:a},{id:b}]);
  await f.fire('imageForm','submit');
  const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body);
  assert.equal(payload.model_variant,'flux3'); assert.equal(payload.mode,'generate'); assert.equal(payload.width,1344); assert.equal(payload.height,768); assert.equal(payload.steps,16);
  assert.equal(payload.prompt,'窗邊的藍色陶杯'); assert.equal(payload.transparent,false); assert.equal(payload.lora_name,''); assert.equal(payload.lora_strength,0); assert.deepEqual(payload.image_asset_ids,[]);
  assert.deepEqual(f.draft().refs,[{id:a},{id:b}]);
  f.el('imageModel').value='standard'; await f.fire('imageModel','input');
  assert.equal(f.el('imageMode').value,'generate'); assert.equal(f.el('imageSteps').value,'39'); assert.equal(f.el('imageTransparent').checked,true); assert.equal(f.el('imageLora').value,name); assert.equal(f.el('imageLoraStrength').value,'0.6');
});

test('FLUX and Qwen remember their separate modes across switching and draft reload',async()=>{
  const f=await fixture({status:fluxVariants(),draft:{imageMode:'edit',imageTransparent:true,referenceResolution:'512',refs:[{id:a}]}});
  f.el('imageModel').value='flux3'; await f.fire('imageModel','input'); assert.equal(f.el('imageMode').value,'edit');
  f.el('imageMode').value='generate'; await f.fire('imageMode','input'); assert.equal(f.draft().fluxImageMode,'generate');
  f.el('imageModel').value='turbo'; await f.fire('imageModel','input');
  assert.equal(f.el('imageMode').value,'edit'); assert.equal(f.el('imageTransparent').checked,true); assert.equal(f.el('referenceResolution').value,'512');
  f.el('imageModel').value='flux3'; await f.fire('imageModel','input'); assert.equal(f.el('imageMode').value,'generate');
  const restored=await fixture({status:fluxVariants(),draft:f.draft()});
  assert.equal(restored.el('imageMode').value,'generate'); assert.equal(restored.el('generateImage').disabled,false);
  assert.deepEqual(restored.draft().refs,[{id:a}]); assert.equal(restored.draft().qwenModelSettings.mode,'edit');
  restored.el('imageMode').value='edit'; await restored.fire('imageMode','input');
  assert.equal(restored.el('referenceSection').classList.contains('hidden'),false); assert.equal(restored.el('generationSize').classList.contains('hidden'),true);
  restored.el('imageModel').value='standard'; await restored.fire('imageModel','input');
  assert.equal(restored.el('imageMode').value,'edit'); assert.equal(restored.el('imageTransparent').checked,true);
  restored.el('imageModel').value='flux3'; await restored.fire('imageModel','input'); assert.equal(restored.el('imageMode').value,'edit');
});

test('FLUX generation size validation preserves the requested values and leaves Qwen size limits unchanged',async()=>{
  for(const [width,height] of [[1024,1024],[1344,768],[768,1344],[2048,512],[512,512]]) {
    const f=await fixture({status:fluxVariants(),draft:{imageModel:'flux3',imageMode:'generate',imageWidth:String(width),imageHeight:String(height)}});
    assert.equal(f.el('generateImage').disabled,false); assert.equal(f.el('generationSizeStatus').textContent,'');
    await f.fire('imageForm','submit'); const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body);
    assert.equal(payload.width,width); assert.equal(payload.height,height);
  }
  for(const [width,height] of [[2048,2048],[1344,1024],[257,1024],[255,512],[1024.5,512]]) {
    const f=await fixture({status:fluxVariants(),draft:{imageModel:'flux3',imageMode:'generate',imageWidth:String(width),imageHeight:String(height)}});
    assert.equal(f.el('generateImage').disabled,true); assert.match(f.el('generationSizeStatus').textContent,/最多|32 的倍數/);
    assert.equal(f.el('imageWidth').value,String(width)); assert.equal(f.el('imageHeight').value,String(height));
    await f.fire('imageForm','submit'); assert.equal(f.calls.some(call=>call.url==='/api/images/jobs'),false);
    f.el('imageWidth').value='512'; f.el('imageHeight').value='512'; await f.fire('imageWidth','input');
    assert.equal(f.el('generateImage').disabled,false); assert.equal(f.el('generationSizeStatus').textContent,'');
  }
  const f=await fixture({status:fluxVariants(),draft:{imageMode:'generate',imageWidth:'2048',imageHeight:'2048'}});
  assert.equal(f.el('generateImage').disabled,false); f.el('imageModel').value='flux3'; await f.fire('imageModel','input');
  assert.equal(f.el('generateImage').disabled,true); assert.equal(f.el('imageWidth').value,'2048'); assert.equal(f.el('imageHeight').value,'2048');
  f.el('imageModel').value='standard'; await f.fire('imageModel','input'); assert.equal(f.el('generateImage').disabled,false);
});

test('an edit-only FLUX backend blocks a saved generation request and still permits existing edit jobs',async()=>{
  const status=fluxVariants(); const profile=status.variants.find(item=>item.id==='flux3'); profile.modes=['edit']; delete profile.mode_ready;
  const f=await fixture({status,draft:{imageModel:'flux3',imageMode:'generate',refs:[{id:a}]}});
  assert.equal(f.el('imageMode').value,'generate'); assert.equal(f.el('imageGenerateOption').disabled,true); assert.equal(f.el('generateImage').disabled,true);
  assert.match(f.el('imageModelStatus').textContent,/文生圖.*更新並重新啟動/);
  await f.fire('imageForm','submit'); assert.equal(f.calls.some(call=>call.url==='/api/images/jobs'),false);
  f.el('imageMode').value='edit'; await f.fire('imageMode','input'); assert.equal(f.el('generateImage').disabled,false);
  await f.fire('imageForm','submit'); assert.equal(JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body).mode,'edit');
  f.setStatus(fluxVariants()); await f.fire('refreshStatus','click'); assert.equal(f.el('imageGenerateOption').disabled,false);
  f.el('imageMode').value='generate'; await f.fire('imageMode','input'); assert.equal(f.el('generateImage').disabled,false);
});

test('FLUX readiness follows the selected mode when only one native workflow is available',async()=>{
  for(const unavailable of ['generate','edit']) {
    const status=fluxVariants(), profile=status.variants.find(item=>item.id==='flux3');
    profile.mode_ready[unavailable]=false; profile.mode_errors={[unavailable]:'此模式缺少相容的節點'};
    const f=await fixture({status,draft:{imageModel:'flux3',imageMode:unavailable,refs:[{id:a}]}});
    assert.equal(f.el('generateImage').disabled,true); assert.match(f.el('imageModelStatus').textContent,/缺少相容的節點/);
    await f.fire('imageForm','submit'); assert.equal(f.calls.some(call=>call.url==='/api/images/jobs'),false);
    f.el('imageMode').value=unavailable==='edit'?'generate':'edit'; await f.fire('imageMode','input');
    assert.equal(f.el('generateImage').disabled,false); await f.fire('imageForm','submit');
    assert.notEqual(JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body).mode,unavailable);
  }
});

test('FLUX generated history reuses generation dimensions and continues as a single-reference edit',async()=>{
  const job=imageJob({model_variant:'flux3',mode:'generate',width:1344,height:768,steps:16,original_prompt:'湖邊的山屋'});
  const f=await fixture({status:fluxVariants(),draft:{imageMode:'edit',imageWidth:'512',imageHeight:'512',imageTransparent:true,refs:[{id:b}]},jobs:[job]});
  await f.click('imageJobs',{reuse:a});
  assert.equal(f.el('imageModel').value,'flux3'); assert.equal(f.el('imageMode').value,'generate'); assert.equal(f.el('imageWidth').value,1344); assert.equal(f.el('imageHeight').value,768);
  assert.deepEqual(f.draft().refs,[]); assert.equal(f.el('imagePrompt').value,'湖邊的山屋');
  await f.fire('imageForm','submit'); const generated=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body);
  assert.equal(generated.mode,'generate'); assert.deepEqual(generated.image_asset_ids,[]); assert.equal(generated.width,1344); assert.equal(generated.height,768);
  await f.click('imageJobs',{continue:a});
  assert.equal(f.el('imageModel').value,'flux3'); assert.equal(f.el('imageMode').value,'edit'); assert.equal(f.el('imagePrompt').value,''); assert.deepEqual(f.draft().refs,[{id:c}]);
  await f.fire('imageForm','submit'); const edited=JSON.parse(f.calls.filter(call=>call.url==='/api/images/jobs').at(-1).options.body);
  assert.equal(edited.mode,'edit'); assert.deepEqual(edited.image_asset_ids,[c]); assert.equal(edited.width,1024); assert.equal(edited.height,1024);
  const html=fs.readFileSync(path.join(__dirname,'../static/images.html'),'utf8');
  for(const id of ['imageGenerateOption','generationSizeHint','generationSizeStatus']) assert.match(html,new RegExp(`id="${id}"`));
});

test('promoting a reference changes submitted order and preserves the prompt',async()=>{
  const f=await fixture({draft:{imageMode:'edit',imagePrompt:'保留圖 1',refs:[{id:a},{id:b}]}});
  await f.click('referenceList',{primary:'1'});
  assert.deepEqual(f.draft().refs.map(r=>r.id),[b,a]);
  await f.fire('imageForm','submit');
  const payload=JSON.parse(f.calls.find(c=>c.url==='/api/images/jobs').options.body);
  assert.deepEqual(payload.image_asset_ids,[b,a]);
  assert.equal(payload.prompt,'保留圖 1');
});

test('continue editing replaces the old references and clears the previous edit instruction',async()=>{
  const f=await fixture({draft:{imageMode:'edit',imagePrompt:'舊指令',refs:[{id:a},{id:b}]},jobs:[{id:'job',name:'完成圖',status:'completed',reference_resolution:512}]});
  await f.click('imageJobs',{continue:'job'});
  assert.deepEqual(f.draft().refs,[{id:c}]);
  assert.equal(f.el('imagePrompt').value,'');
  assert.equal(f.el('imageMode').value,'edit');
  assert.equal(f.el('imageSeedAuto').checked,true);
  assert.equal(f.el('referenceResolution').value,512);
});

test('adding a secondary reference preserves the existing main image and prompt',async()=>{
  const f=await fixture({draft:{imagePrompt:'下一步',refs:[{id:a}]}});
  await f.click('imageJobs',{reference:'job'});
  assert.deepEqual(f.draft().refs.map(r=>r.id),[a,c]);
  assert.equal(f.el('imagePrompt').value,'下一步');
});

test('comparison uses the job source, not the currently selected draft reference',async()=>{
  const f=await fixture({draft:{refs:[{id:b}]},jobs:[{id:'job',name:'Edit',image_asset_ids:[a]}]});
  await f.click('imageJobs',{compare:'job'});
  assert.equal(f.el('compareBefore').src,`/api/assets/${a}`);
  assert.equal(f.el('compareAfter').src,'/api/images/jobs/job/image');
  assert.equal(f.el('imageCompare').open,true);
});

test('missing adapter and old backend block submission instead of silently dropping LoRA',async()=>{
  for(const status of [{lora_supported:false},{loras:[]}]) {
    const f=await fixture({draft:{imageLora:'qwen_image_2_1/style.safetensors'},status});
    assert.equal(f.el('generateImage').disabled,true);
    await f.fire('imageForm','submit');
    assert.equal(f.calls.some(c=>c.url==='/api/images/jobs'),false);
  }
});

test('selected engine adapter and strength are included in the job',async()=>{
  const name='qwen_image_2_1\\角色.safetensors';
  const f=await fixture({draft:{imagePrompt:'角色',imageLora:name,imageLoraStrength:'0.65'},status:{loras:[name]}});
  await f.fire('imageForm','submit');
  const payload=JSON.parse(f.calls.find(c=>c.url==='/api/images/jobs').options.body);
  assert.equal(payload.lora_name,name);assert.equal(payload.lora_strength,0.65);
});

test('image LoRA metadata shows all purposes without changing selected adapter or draft',async()=>{
  const name='qwen_image_2_1/style.safetensors',other='qwen_image_2_1/unknown.safetensors';
  const draft={imagePrompt:'保留原稿',imageLora:name,imageLoraStrength:'0.65'};
  const f=await fixture({draft,status:{loras:[name,other],lora_items:[{name,title:'水彩風格',purpose:'柔和水彩',known:true,family:'qwen-image-2.1',trigger:'',usage:'依作者設定',limits:'須相容Qwen',source_url:'https://example.org/model'}]}});
  assert.equal(f.el('imageLora').value,name);assert.equal(f.el('imageLoraStrength').value,'0.65');
  assert.match(f.el('imageLoraHelp').innerHTML,/柔和水彩/);
  assert.match(f.el('imageLoraCatalog').innerHTML,/尚未登錄/);
  assert.match(f.el('imageLoraHelp').innerHTML,/noopener noreferrer/);
  for (const [field,value] of Object.entries(draft)) assert.equal(f.draft()[field],value);
  const saved=f.draft();await f.fire('refreshStatus','click');assert.deepEqual(f.draft(),saved);
});

test('legacy image adapters get unknown help and unavailable old selection stays intact',async()=>{
  const name='qwen_image_2_1/old.safetensors',other='qwen_image_2_1/new.safetensors';
  const f=await fixture({draft:{imageLora:name,imageLoraStrength:'0.4',imagePrompt:'原稿'},status:{loras:[other]}});
  assert.equal(f.el('imageLora').value,name);
  assert.match(f.el('imageLoraHelp').innerHTML,/用途尚未登錄/);
  assert.match(f.el('loraStatus').textContent,/不在目前引擎/);
  assert.equal(f.el('generateImage').disabled,true);
});

test('failed image inventory refresh preserves metadata selection and draft',async()=>{
  const name='qwen_image_2_1/style.safetensors',draft={imageLora:name,imageLoraStrength:'0.7',imagePrompt:'原稿'};
  const f=await fixture({draft,status:{loras:[name],lora_items:[{name,title:'已讀風格',purpose:'已讀用途',known:true}]}});
  const help=f.el('imageLoraHelp').innerHTML;
  const saved=f.draft();
  f.setStatusError();await f.fire('refreshStatus','click');
  assert.equal(f.el('imageLoraHelp').innerHTML,help);
  assert.equal(f.el('imageLora').value,name);assert.equal(f.el('imageLoraStrength').value,'0.7');
  assert.deepEqual(f.draft(),saved);
  assert.equal(f.el('generateImage').disabled,true);
});

test('unsafe image LoRA metadata cannot inject markup or an executable source link',async()=>{
  const name='qwen_image_2_1/unsafe.safetensors';
  const f=await fixture({draft:{imageLora:name},status:{loras:[name],lora_items:[{name,known:true,title:'<img src=x>',purpose:'<script>alert(1)</script>',source_url:'javascript:alert(1)'}]}});
  assert.doesNotMatch(f.el('imageLoraHelp').innerHTML,/<img|<script|href=/);
  assert.match(f.el('imageLoraHelp').innerHTML,/&lt;img/);
});

test('edit templates append without erasing text and style template requires a second image',async()=>{
  const f=await fixture({draft:{imagePrompt:'原始內容',refs:[{id:a}]}});
  f.el('editTemplate').value='style';await f.fire('insertTemplate','click');
  assert.equal(f.el('imagePrompt').value,'原始內容');
  assert.match(f.el('formMessage').textContent,/需要圖 1/);
  f.el('editTemplate').value='cutout';await f.fire('insertTemplate','click');
  assert.match(f.el('imagePrompt').value,/原始內容\n擷取/);
  assert.equal(f.el('imageTransparent').checked,true);
});

test('oversized dropped batch is rejected before upload',async()=>{
  const f=await fixture({draft:{refs:[{id:a}]}});
  await f.fire('referenceDrop','drop',{dataTransfer:{files:Array.from({length:10},()=>({name:'test.png'}))}});
  assert.match(f.el('formMessage').textContent,/10 張/);
  assert.equal(f.calls.some(c=>c.url==='/api/assets'),false);
});


test('delete cancellation sends no request and preserves the card',async()=>{
  const f=await fixture({jobs:[{id:a,status:'completed',name:'圖片'}]});
  await f.click('imageJobs',{delete:a});
  assert.equal(f.el('deleteImageDialog').open,true);
  await f.fire('cancelImageDelete','click');
  assert.equal(f.calls.some(c=>c.options?.method==='DELETE'),false);
  assert.match(f.el('imageJobs').innerHTML,/刪除圖片/);
});

test('delete targets the chosen job and stale polling cannot resurrect it or alter references',async()=>{
  const f=await fixture({jobs:[{id:a,status:'completed',name:'圖片'},{id:b,status:'completed',name:'其他圖片'}],draft:{refs:[{id:c}]}});
  await f.click('imageJobs',{delete:a});
  await f.fire('confirmImageDelete','click');
  const calls=f.calls.filter(c=>c.options?.method==='DELETE');
  assert.equal(calls.length,1);assert.equal(calls[0].url,`/api/images/jobs/${a}`);
  assert.equal(f.el('imageJobs').innerHTML.includes(`data-job-id="${a}"`),false);
  assert.equal(f.el('imageJobs').innerHTML.includes(`data-job-id="${b}"`),true);
  assert.deepEqual(f.draft().refs,[{id:c}]);
});

test('failed deletion leaves the card visible and reports error',async()=>{
  const f=await fixture({jobs:[{id:a,status:'completed',name:'圖片'}],deleteError:true});
  await f.click('imageJobs',{delete:a});
  await f.fire('confirmImageDelete','click');
  assert.match(f.el('deleteImageError').textContent,/刪除失敗/);
  assert.equal(f.el('deleteImageDialog').open,true);
  assert.equal(f.el('imageJobs').innerHTML.includes(`data-job-id="${a}"`),true);
});

test('active image jobs show cancel but not delete',async()=>{
  const f=await fixture({jobs:[{id:a,status:'running',name:'圖片'}]});
  assert.equal(f.el('imageJobs').innerHTML.includes('data-delete'),false);
  assert.equal(f.el('imageJobs').innerHTML.includes('data-cancel'),true);
});


test('upscale preview shows exact dimensions and submits a separate job without changing the draft',async()=>{
  const f=await fixture({jobs:[{id:a,name:'測試',status:'completed',width:512,height:768}],draft:{imagePrompt:'保留原提示'}});
  await f.click('imageJobs',{upscale:a});
  assert.equal(f.el('upscaleDialog').open,true);
  assert.match(f.el('upscaleSize').textContent,/512 × 768 → 1024 × 1536/);
  assert.equal(f.el('submitUpscale').disabled,false);
  f.el('upscaleScale').value='4';await f.fire('upscaleScale','input');
  await f.fire('submitUpscale','click');
  const call=f.calls.find(c=>c.url===`/api/images/jobs/${a}/upscale`);
  assert.deepEqual(JSON.parse(call.options.body),{scale:4,model:'general'});
  assert.equal(f.el('imagePrompt').value,'保留原提示');
});

test('upscaling a standard source never copies the current Turbo selection into its separate upscale request',async()=>{
  const f=await fixture({status:variants(),jobs:[imageJob({width:512,height:512,model_variant:'standard'})],draft:{imageModel:'turbo',standardImageSteps:'36',imagePrompt:'保留Turbo草稿'}});
  const before=f.draft(); await f.click('imageJobs',{upscale:a}); await f.fire('submitUpscale','click');
  const call=f.calls.find(item=>item.url===`/api/images/jobs/${a}/upscale`); assert.deepEqual(JSON.parse(call.options.body),{scale:2,model:'general'});
  assert.deepEqual(f.draft(),before); assert.equal(f.el('imageModel').value,'turbo');
});

test('oversized upscale and missing model block submission',async()=>{
  for(const config of [{jobs:[{id:a,width:3000,height:2000}]},{jobs:[{id:a,width:512,height:512}],upscaleStatus:{ready:false,error:'後端尚未更新'}}]) {
    const f=await fixture(config);await f.click('imageJobs',{upscale:a});
    assert.equal(f.el('submitUpscale').disabled,true);
    await f.fire('submitUpscale','click');
    assert.equal(f.calls.some(c=>c.url.endsWith('/upscale')),false);
  }
});

test('upscale results expose compare and further editing without invalid seed reuse',async()=>{
  const f=await fixture({jobs:[{id:a,mode:'upscale',scale:2,status:'completed',image_asset_ids:[b]}]});
  const html=f.el('imageJobs').innerHTML;
  assert.match(html,/2 倍增強放大/);assert.match(html,/data-compare/);assert.match(html,/data-continue/);
  assert.equal(html.includes('data-reuse'),false);assert.equal(html.includes('Seed null'),false);
});

test('Anima sends native transparent text generation without translating the draft or mixing Qwen references and LoRA',async()=>{
  const name='qwen_image_2_1/style.safetensors',prompt='九尾狐, red dress, full body';
  const f=await fixture({status:{...animaVariants(),loras:[name]},draft:{imageMode:'edit',imagePrompt:prompt,imageName:'原始工作',imageSteps:'37',imageTransparent:false,referenceResolution:'512',editTemplate:'style',imageLora:name,imageLoraStrength:'0.65',refs:[{id:a},{id:b}]}});
  f.el('imageModel').value='anima_rgba'; await f.fire('imageModel','input');
  assert.equal(f.el('imageMode').value,'generate'); assert.equal(f.el('imageEditOption').disabled,true); assert.equal(f.el('imageMode').disabled,true);
  assert.equal(f.el('imageTransparent').checked,true); assert.equal(f.el('imageTransparent').disabled,true);
  assert.equal(f.el('referenceSection').classList.contains('hidden'),true); assert.equal(f.el('referenceFiles').disabled,true); assert.equal(f.el('imageLoraSection').classList.contains('hidden'),true);
  assert.equal(f.el('imageSteps').value,'30'); assert.equal(f.el('imageSteps').disabled,true); assert.equal(f.el('imageNegativePrompt').disabled,false);
  assert.match(f.el('imageTransparentHint').textContent,/無法替既有圖片去背/); assert.match(f.el('imagePrompt').placeholder,/Danbooru/);
  f.el('imageSteps').value='1'; f.el('imageTransparent').checked=false;
  await f.fire('imageForm','submit');
  const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body);
  assert.equal(payload.model_variant,'anima_rgba'); assert.equal(payload.mode,'generate'); assert.equal(payload.steps,30); assert.equal(payload.transparent,true);
  assert.equal(payload.prompt,prompt); assert.equal(payload.negative_prompt,negativePrompt); assert.deepEqual(payload.image_asset_ids,[]); assert.equal(payload.lora_name,''); assert.equal(payload.lora_strength,0);
  assert.deepEqual(f.draft().refs,[{id:a},{id:b}]); assert.equal(f.draft().imageLora,name); assert.equal(f.draft().standardImageSteps,'37'); assert.equal(f.el('imageName').value,'原始工作');
  assert.equal(f.calls.some(call=>/translate|rewrite|expand/.test(call.url)),false);
});

test('leaving Anima restores original Qwen controls dimensions transparency and references after draft reload',async()=>{
  for (const transparent of [false,true]) {
    const f=await fixture({status:animaVariants(),draft:{imageMode:'edit',imagePrompt:'保留原文',imageWidth:'1280',imageHeight:'736',imageSteps:'39',imageTransparent:transparent,referenceResolution:'2048',editTemplate:'cutout',refs:[{id:a},{id:b}]}});
    f.el('imageModel').value='anima_rgba'; await f.fire('imageModel','input');
    assert.equal(f.el('imageWidth').value,'1280'); assert.equal(f.el('imageHeight').value,'736'); assert.match(f.el('generationSizeStatus').textContent,/原尺寸已保留/);
    f.el('imageWidth').value='768'; f.el('imageHeight').value='1024'; f.el('imageNegativePrompt').value=''; await f.fire('imageNegativePrompt','input');
    const saved=f.draft(), restored=await fixture({status:animaVariants(),draft:saved});
    assert.equal(restored.el('imageModel').value,'anima_rgba'); assert.equal(restored.el('imageSteps').value,'30'); assert.equal(restored.el('imageNegativePrompt').value,''); assert.equal(restored.el('imageTransparent').checked,true);
    restored.el('imageModel').value='standard'; await restored.fire('imageModel','input');
    assert.equal(restored.el('imageWidth').value,'1280'); assert.equal(restored.el('imageHeight').value,'736'); assert.equal(restored.el('imageSteps').value,'39'); assert.equal(restored.el('imageMode').value,'edit');
    assert.equal(restored.el('imageTransparent').checked,transparent); assert.equal(restored.el('imageTransparent').disabled,false); assert.equal(restored.el('referenceResolution').value,'2048'); assert.equal(restored.el('editTemplate').value,'cutout');
    assert.equal(restored.el('imageEditOption').disabled,false); assert.equal(restored.el('imageNegativePrompt').disabled,true); assert.equal(restored.el('imagePrompt').value,'保留原文'); assert.deepEqual(restored.draft().refs,[{id:a},{id:b}]);
  }
});

test('Qwen and FLUX modes remain separate through Anima switching and returning to Turbo restores native eight steps',async()=>{
  const f=await fixture({status:animaVariants(),draft:{imageMode:'edit',imageTransparent:true,referenceResolution:'512',imageSteps:'40',refs:[{id:a}]}});
  for(const variant of ['flux3','anima_rgba','flux3']) { f.el('imageModel').value=variant; await f.fire('imageModel','input'); }
  assert.equal(f.el('imageMode').value,'edit'); assert.equal(f.el('imageSteps').value,'16'); assert.equal(f.el('imageTransparent').checked,false);
  for(const variant of ['anima_rgba','turbo']) { f.el('imageModel').value=variant; await f.fire('imageModel','input'); }
  assert.equal(f.el('imageSteps').value,'8'); assert.equal(f.el('imageMode').value,'edit'); assert.equal(f.el('imageTransparent').checked,true); assert.equal(f.el('referenceResolution').value,'512');
  f.el('imageModel').value='standard'; await f.fire('imageModel','input'); assert.equal(f.el('imageSteps').value,'40');
});

test('Anima rejects incompatible sizes without replacing user values and accepts both supported bounds',async()=>{
  for(const [width,height] of [[256,1024],[1025,1024],[1024,1537],[2048,1024],[1024,736]]) {
    const f=await fixture({status:animaVariants(),draft:{imageModel:'anima_rgba',imageWidth:String(width),imageHeight:String(height)}});
    assert.equal(f.el('imageWidth').value,String(width)); assert.equal(f.el('imageHeight').value,String(height)); assert.equal(f.el('generateImage').disabled,true); assert.match(f.el('generationSizeStatus').textContent,/512～1536.*64/);
    await f.fire('imageForm','submit'); assert.equal(f.calls.some(call=>call.url==='/api/images/jobs'),false);
  }
  for(const size of [512,1536]) {
    const f=await fixture({status:animaVariants(),draft:{imageModel:'anima_rgba',imageWidth:String(size),imageHeight:String(size)}});
    assert.equal(f.el('imageWidth').min,'512'); assert.equal(f.el('imageWidth').max,'1536'); assert.equal(f.el('imageWidth').step,'64'); assert.equal(f.el('generateImage').disabled,false);
    await f.fire('imageForm','submit'); const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body); assert.equal(payload.width,size); assert.equal(payload.height,size);
  }
});

test('unavailable or unsupported Anima capabilities never silently submit a Qwen request',async()=>{
  const wrongMode=animaVariants(); wrongMode.variants.at(-1).mode_ready.generate=false; wrongMode.variants.at(-1).mode_errors={generate:'透明節點尚未安裝'};
  for(const status of [animaVariants(false),variants(),{},wrongMode]) {
    const f=await fixture({status,draft:{imageModel:'anima_rgba',imagePrompt:'原稿'}});
    assert.equal(f.el('imageModel').value,'anima_rgba'); assert.equal(f.el('generateImage').disabled,true);
    await f.fire('imageForm','submit'); assert.equal(f.calls.some(call=>call.url==='/api/images/jobs'),false); assert.equal(f.el('imagePrompt').value,'原稿');
  }
});

test('Anima rejects reference drops reference actions and edit templates before changing the existing draft',async()=>{
  const f=await fixture({status:animaVariants(),draft:{imageModel:'anima_rgba',imagePrompt:'原稿',editTemplate:'cutout',refs:[{id:b}]},jobs:[imageJob({model_variant:'anima_rgba',steps:30})]});
  await f.fire('referenceDrop','drop',{dataTransfer:{files:[{name:'test.png'}]}}); await f.fire('insertTemplate','click');
  await f.click('imageJobs',{reference:a}); await f.click('imageJobs',{continue:a});
  assert.match(f.el('formMessage').textContent,/先.*選擇 Qwen 或 FLUX 3/);
  assert.equal(f.calls.some(call=>call.url==='/api/assets' || call.url.endsWith('/reference')),false); assert.equal(f.el('imagePrompt').value,'原稿'); assert.deepEqual(f.draft().refs,[{id:b}]);
});

test('Anima jobs keep model identity actual prompts alpha warnings and empty negative prompt during reuse',async()=>{
  const job=imageJob({model_variant:'anima_rgba',steps:30,transparent:true,rgba:true,original_prompt:'1girl, red dress',prompt:'masterpiece, best quality, newest, safe, 1girl, red dress, transparent background',original_negative_prompt:'',negative_prompt:'',alpha_warning:'透明度未達建議 <check>'});
  const f=await fixture({status:animaVariants(),jobs:[job,imageJob({id:c})],draft:{imagePrompt:'舊稿',refs:[{id:b}]}});
  const markup=f.el('imageJobs').innerHTML;
  assert.match(markup,/Anima RGBA · 動漫透明圖/); assert.match(markup,/實際生成描述與排除內容/); assert.match(markup,/transparent background/); assert.match(markup,/透明度未達建議 &lt;check&gt;/); assert.match(markup,/模型：Qwen 原版/);
  await f.click('imageJobs',{reuse:a}); assert.equal(f.el('imageModel').value,'anima_rgba'); assert.equal(f.el('imagePrompt').value,job.original_prompt); assert.equal(f.el('imageNegativePrompt').value,''); assert.deepEqual(f.draft().refs,[{id:b}]);
  await f.fire('imageForm','submit'); const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body); assert.equal(payload.prompt,job.original_prompt); assert.equal(payload.negative_prompt,''); assert.equal(payload.transparent,true);
});

test('Anima output can explicitly continue in the chosen Qwen or FLUX model without selecting an unsupported edit workflow',async()=>{
  for(const variant of ['standard','flux3']) {
    const f=await fixture({status:animaVariants(),draft:{imageModel:variant,refs:[{id:b}]},jobs:[imageJob({model_variant:'anima_rgba',steps:30,transparent:true})]});
    await f.click('imageJobs',{continue:a}); assert.equal(f.el('imageModel').value,variant); assert.equal(f.el('imageMode').value,'edit'); assert.deepEqual(f.draft().refs,[{id:c}]);
    await f.fire('imageForm','submit'); const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body); assert.equal(payload.model_variant,variant); assert.deepEqual(payload.image_asset_ids,[c]);
  }
});

test('Anima interface explains native transparency author recipe and both licenses while preserving other model help',async()=>{
  const f=await fixture({status:animaVariants(),draft:{imageModel:'anima_rgba'}});
  assert.match(f.el('imageTransparentLabel').textContent,/透明動漫 PNG.*原生 Alpha/); assert.equal(f.el('animaPromptHelp').classList.contains('hidden'),false); assert.equal(f.el('animaBaseLicense').classList.contains('hidden'),false);
  assert.match(f.el('imageLicenseText').textContent,/Apache-2.0.*基礎模型.*生成圖片商用.*付費.*另取得授權/);
  const html=fs.readFileSync(path.join(__dirname,'../static/images.html'),'utf8'); assert.match(html,/<option value="anima_rgba">Anima RGBA · 動漫透明圖/); assert.match(html,/circlestone-labs\/Anima/); assert.match(html,/不經 AI 翻譯或改寫/); assert.match(html,/worst quality, low quality/);
  f.el('imageModel').value='standard'; await f.fire('imageModel','input'); assert.equal(f.el('animaPromptHelp').classList.contains('hidden'),true); assert.equal(f.el('animaBaseLicense').classList.contains('hidden'),true); assert.equal(f.el('imageLoraSection').classList.contains('hidden'),false);
});

test('H3 Image generates with its fixed recipe while preserving unused references and Qwen options',async()=>{
  const name='qwen_image_2_1/style.safetensors',prompt='窗邊深藍陶杯，保留完整描述。';
  const f=await fixture({status:{...h3ImageVariants(),loras:[name]},draft:{imageMode:'edit',imagePrompt:prompt,imageName:'原工作',imageSteps:'37',imageWidth:'1344',imageHeight:'768',imageTransparent:true,referenceResolution:'512',imageLora:name,imageLoraStrength:'0.65',editTemplate:'cutout',refs:[{id:a},{id:b}]}});
  f.el('imageModel').value='h3_image';await f.fire('imageModel','input');
  assert.equal(f.el('imageMode').value,'edit');assert.equal(f.el('imageSteps').value,'6');assert.equal(f.el('imageSteps').disabled,true);
  assert.equal(f.el('imageTransparent').checked,false);assert.equal(f.el('imageTransparent').disabled,true);assert.equal(f.el('referenceResolution').disabled,true);
  assert.equal(f.el('imageLoraSection').classList.contains('hidden'),true);assert.equal(f.el('imageNegativePrompt').disabled,true);assert.equal(f.el('animaNegativePrompt').classList.contains('hidden'),true);
  assert.equal(f.el('editStyleOption').disabled,false);assert.equal(f.el('editCutoutOption').disabled,true);assert.equal(f.el('editTemplate').value,'');
  f.el('imageMode').value='generate';await f.fire('imageMode','input');
  f.el('imageSteps').value='1';f.el('imageTransparent').checked=true;f.el('referenceResolution').value='2048';
  await f.fire('imageForm','submit');
  const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body);
  assert.equal(payload.model_variant,'h3_image');assert.equal(payload.mode,'generate');assert.equal(payload.steps,6);assert.equal(payload.transparent,false);
  assert.equal(payload.width,1344);assert.equal(payload.height,768);assert.equal(payload.reference_resolution,1024);assert.equal(payload.lora_name,'');assert.equal(payload.lora_strength,0);assert.equal(payload.negative_prompt,undefined);assert.deepEqual(payload.image_asset_ids,[]);assert.equal(payload.prompt,prompt);
  assert.deepEqual(f.draft().refs,[{id:a},{id:b}]);assert.equal(f.draft().standardImageSteps,'37');assert.equal(f.draft().imageLora,name);assert.equal(f.draft().qwenModelSettings.transparent,true);assert.equal(f.draft().qwenModelSettings.referenceResolution,'512');assert.equal(f.el('imageName').value,'原工作');
});

test('H3 Image editing sends ordered references and a bounded main-image canvas without rewriting the prompt',async()=>{
  const prompt='保留 <Picture 1> 的姿勢，參考 <Picture 2> 的材質。';
  const f=await fixture({status:h3ImageVariants(),draft:{imageModel:'h3_image',imageMode:'edit',imagePrompt:prompt,imageWidth:'1344',imageHeight:'768',refs:[{id:a},{id:b}]}});
  assert.equal(f.el('referenceFiles').multiple,true);assert.equal(f.el('h3EditingSize').classList.contains('hidden'),false);assert.equal(f.el('qwenEditingSize').classList.contains('hidden'),true);assert.equal(f.el('fluxEditingSize').classList.contains('hidden'),true);
  assert.match(f.el('referenceHint').textContent,/<Picture 1>.*<Picture 2>/);assert.match(f.el('imagePrompt').placeholder,/<Picture 1>/);
  await f.click('referenceList',{primary:'1'});await f.fire('imageForm','submit');
  const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body);
  assert.equal(payload.model_variant,'h3_image');assert.equal(payload.mode,'edit');assert.deepEqual(payload.image_asset_ids,[b,a]);assert.equal(payload.prompt,prompt);assert.equal(payload.width,1024);assert.equal(payload.height,1024);assert.equal(payload.steps,6);assert.equal(payload.reference_resolution,1024);assert.equal(payload.transparent,false);
  assert.equal(f.el('imageWidth').value,'1344');assert.equal(f.el('imageHeight').value,'768');
});

test('H3 Image never falls back to another ready model when its mode or inventory is unavailable',async()=>{
  const noModes=h3ImageVariants();delete noModes.variants.at(-1).modes;
  const generationUnavailable=h3ImageVariants();generationUnavailable.variants.at(-1).mode_ready.generate=false;generationUnavailable.variants.at(-1).mode_errors={generate:'缺少生成節點'};
  const editingUnavailable=h3ImageVariants();editingUnavailable.variants.at(-1).mode_ready.edit=false;editingUnavailable.variants.at(-1).mode_errors={edit:'缺少編輯節點'};
  for(const [status,mode] of [[h3ImageVariants(false),'generate'],[animaVariants(),'generate'],[{},'edit'],[noModes,'edit'],[generationUnavailable,'generate'],[editingUnavailable,'edit']]) {
    const f=await fixture({status,draft:{imageModel:'h3_image',imageMode:mode,imagePrompt:'保留原稿',refs:[{id:a}]}});
    assert.equal(f.el('imageModel').value,'h3_image');assert.equal(f.el('generateImage').disabled,true);
    await f.fire('imageForm','submit');assert.equal(f.calls.some(call=>call.url==='/api/images/jobs'),false);assert.equal(f.el('imagePrompt').value,'保留原稿');assert.deepEqual(f.draft().refs,[{id:a}]);
  }
});

test('Qwen H3 Image FLUX and Anima preserve separate modes and Qwen preferences through reload',async()=>{
  const name='qwen_image_2_1/style.safetensors',status={...h3ImageVariants(),loras:[name]};
  const f=await fixture({status,draft:{imageMode:'edit',imagePrompt:'未送出的原稿',imageWidth:'1280',imageHeight:'736',imageSteps:'39',imageTransparent:true,referenceResolution:'2048',editTemplate:'cutout',imageSeed:'321',imageSeedAuto:false,imageLora:name,imageLoraStrength:'0.65',refs:[{id:a},{id:b}]}});
  f.el('imageModel').value='h3_image';await f.fire('imageModel','input');f.el('imageMode').value='generate';await f.fire('imageMode','input');
  f.el('imageModel').value='flux3';await f.fire('imageModel','input');f.el('imageMode').value='edit';await f.fire('imageMode','input');
  f.el('imageModel').value='anima_rgba';await f.fire('imageModel','input');f.el('imageWidth').value='768';f.el('imageHeight').value='1024';f.el('imageNegativePrompt').value='保留排除內容';await f.fire('imageNegativePrompt','input');
  f.el('imageModel').value='h3_image';await f.fire('imageModel','input');
  assert.equal(f.el('imageMode').value,'generate');assert.equal(f.el('imageWidth').value,'1280');assert.equal(f.el('imageHeight').value,'736');
  const saved=f.draft(), restored=await fixture({status,draft:saved});
  assert.equal(restored.el('imageModel').value,'h3_image');assert.equal(restored.el('imageSteps').value,'6');assert.equal(restored.el('imageMode').value,'generate');assert.equal(restored.el('imageNegativePrompt').value,'保留排除內容');
  restored.el('imageModel').value='standard';await restored.fire('imageModel','input');
  assert.equal(restored.el('imageSteps').value,'39');assert.equal(restored.el('imageMode').value,'edit');assert.equal(restored.el('imageTransparent').checked,true);assert.equal(restored.el('referenceResolution').value,'2048');assert.equal(restored.el('editTemplate').value,'cutout');assert.equal(restored.el('imageLora').value,name);assert.equal(restored.el('imageLoraStrength').value,'0.65');assert.equal(restored.el('imageWidth').value,'1280');assert.equal(restored.el('imageHeight').value,'736');assert.equal(restored.el('imagePrompt').value,'未送出的原稿');assert.equal(restored.el('imageSeed').value,'321');assert.equal(restored.el('imageSeedAuto').checked,false);assert.deepEqual(restored.draft().refs,[{id:a},{id:b}]);
  restored.el('imageModel').value='flux3';await restored.fire('imageModel','input');assert.equal(restored.el('imageMode').value,'edit');assert.equal(restored.el('imageSteps').value,'16');
  restored.el('imageModel').value='h3_image';await restored.fire('imageModel','input');assert.equal(restored.el('imageMode').value,'generate');assert.equal(restored.el('imageSteps').value,'6');
  restored.el('imageModel').value='turbo';await restored.fire('imageModel','input');assert.equal(restored.el('imageSteps').value,'8');assert.equal(restored.el('imageMode').value,'edit');assert.equal(restored.el('imageTransparent').checked,true);
  assert.equal(restored.calls.some(call=>call.url==='/api/images/jobs'),false);
});

test('H3 Image history reuse and continuation retain the source model and fixed editing recipe',async()=>{
  const name='qwen_image_2_1/style.safetensors';
  for(const action of ['reuse','continue']) {
    const job=imageJob({model_variant:'h3_image',mode:'edit',steps:6,width:768,height:1024,image_asset_ids:[b,a],seed:101,original_prompt:'只改外套',prompt:'Actual <Picture 1> edit',transparent:false});
    const f=await fixture({status:{...h3ImageVariants(),loras:[name]},draft:{imageSteps:'38',imageWidth:'1344',imageHeight:'768',imageLora:name,imageLoraStrength:'0.7'},jobs:[job]});
    await f.click('imageJobs',{[action]:a});assert.equal(f.el('imageModel').value,'h3_image');assert.equal(f.el('imageMode').value,'edit');assert.equal(f.el('imageSteps').value,'6');assert.equal(f.el('imageTransparent').checked,false);assert.equal(f.el('imageWidth').value,'1344');assert.equal(f.el('imageHeight').value,'768');
    assert.equal(f.el('imagePrompt').value,action==='reuse'?'只改外套':'');assert.deepEqual(f.draft().refs,action==='reuse'?[{id:b},{id:a}]:[{id:c}]);
    await f.fire('imageForm','submit');const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body);assert.equal(payload.model_variant,'h3_image');assert.equal(payload.steps,6);assert.equal(payload.transparent,false);assert.equal(payload.lora_name,'');assert.equal(payload.width,1024);assert.equal(payload.height,1024);
    f.el('imageModel').value='standard';await f.fire('imageModel','input');assert.equal(f.el('imageSteps').value,'38');assert.equal(f.el('imageLora').value,name);assert.equal(f.el('imageLoraStrength').value,'0.7');
  }
  const f=await fixture({status:h3ImageVariants(),jobs:[imageJob({model_variant:'h3_image',steps:6,width:1536,height:1024})]});
  await f.click('imageJobs',{reuse:a});assert.equal(f.el('imageMode').value,'generate');assert.equal(f.el('imageWidth').value,1536);assert.equal(f.el('imageHeight').value,1024);
});

test('H3 Image size validation preserves invalid dimensions and accepts the tool bounds',async()=>{
  for(const [width,height] of [[255,1024],[1025,1024],[2049,1024],[1024,0]]) {
    const f=await fixture({status:h3ImageVariants(),draft:{imageModel:'h3_image',imageWidth:String(width),imageHeight:String(height)}});
    assert.equal(f.el('imageWidth').value,String(width));assert.equal(f.el('imageHeight').value,String(height));assert.equal(f.el('generateImage').disabled,true);assert.match(f.el('generationSizeStatus').textContent,/256～2048.*32.*原尺寸已保留/);
    await f.fire('imageForm','submit');assert.equal(f.calls.some(call=>call.url==='/api/images/jobs'),false);
  }
  for(const size of [256,2048]) {
    const f=await fixture({status:h3ImageVariants(),draft:{imageModel:'h3_image',imageWidth:String(size),imageHeight:String(size)}});
    assert.equal(f.el('generateImage').disabled,false);await f.fire('imageForm','submit');const payload=JSON.parse(f.calls.find(call=>call.url==='/api/images/jobs').options.body);assert.equal(payload.width,size);assert.equal(payload.height,size);
  }
  const status=h3ImageVariants();status.variants.at(-1).generation_max_pixels=1048576;
  const f=await fixture({status,draft:{imageModel:'h3_image',imageWidth:'1536',imageHeight:'1024'}});assert.equal(f.el('generateImage').disabled,true);assert.match(f.el('generationSizeStatus').textContent,/1,048,576/);assert.equal(f.el('imageWidth').value,'1536');
});

test('H3 Image enforces profile reference limits and only retags the inserted template',async()=>{
  const status=h3ImageVariants();status.variants.at(-1).reference_limit=2;
  const f=await fixture({status,draft:{imageModel:'h3_image',imageMode:'edit',imagePrompt:'原稿保留圖 1。',refs:[{id:a},{id:b},{id:c}]}});
  assert.equal(f.el('generateImage').disabled,true);assert.deepEqual(f.draft().refs,[{id:a},{id:b},{id:c}]);assert.match(f.el('referenceStatus').textContent,/最多可使用 2 張/);
  await f.fire('imageForm','submit');await f.fire('referenceDrop','drop',{dataTransfer:{files:[{name:'extra.png'}]}});assert.equal(f.calls.some(call=>call.url==='/api/images/jobs'||call.url==='/api/assets'),false);
  await f.click('referenceList',{remove:'2'});f.el('editTemplate').value='style';await f.fire('insertTemplate','click');
  assert.match(f.el('imagePrompt').value,/^原稿保留圖 1。\n以<Picture 1>.*<Picture 2>/);assert.equal(f.el('generateImage').disabled,false);
  const before=f.el('imagePrompt').value;f.el('editTemplate').value='cutout';await f.fire('insertTemplate','click');assert.equal(f.el('imagePrompt').value,before);assert.equal(f.el('imageTransparent').checked,false);assert.match(f.el('formMessage').textContent,/不提供透明去背/);
});

test('H3 Image displays its own license fixed recipe and actual prompt without changing other licenses',async()=>{
  const job=imageJob({model_variant:'h3_image',steps:6,original_prompt:'原稿',prompt:'Actual <Picture 1> description'});
  const f=await fixture({status:h3ImageVariants(),draft:{imageModel:'h3_image'},jobs:[job]});
  assert.equal(f.el('imageLicenseBadge').textContent,'商用／服務有條件');assert.match(f.el('imageLicenseText').textContent,/H3 Image Community.*US\$100 萬.*第三方.*書面授權/);assert.match(f.el('imageLicenseLink').href,/MiniMaxAI\/MiniMax-H3-Image\/blob\/main\/LICENSE/);
  assert.match(f.el('imageStepsHint').textContent,/6 步.*強度 1.*PDD/);assert.match(f.el('imageJobs').innerHTML,/MiniMax H3 Image.*固定 6 步/);assert.match(f.el('imageJobs').innerHTML,/實際生成描述.*Actual &lt;Picture 1&gt; description/);
  const html=fs.readFileSync(path.join(__dirname,'../static/images.html'),'utf8');assert.match(html,/<option value="h3_image">MiniMax H3 Image/);assert.match(html,/id="h3EditingSize".*約 1MP.*16 GB/);
  f.el('imageModel').value='standard';await f.fire('imageModel','input');assert.equal(f.el('imageLicenseBadge').textContent,'研究／評估版');assert.match(f.el('imageLicenseLink').href,/Qwen\/Qwen-Image-2.1/);
});
