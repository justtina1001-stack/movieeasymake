const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../static/app.js'), 'utf8');

function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return {promise, resolve, reject};
}

function fixture() {
  const elements = new Map(), prep = deferred(), submission = deferred();
  const element = selector => {
    if (!elements.has(selector)) {
      const classes = new Set(['hidden']), attributes = {}, label = {textContent: '開始生成影片'};
      elements.set(selector, {value: selector === '#videoModel' ? 'h3' : '5', checked: false, disabled: false, textContent: '', innerHTML: '', label,
        classList: {remove: name => classes.delete(name), add: name => classes.add(name), contains: name => classes.has(name), toggle() {}},
        setAttribute: (name, value) => attributes[name] = value, removeAttribute: name => delete attributes[name],
        getAttribute: name => attributes[name] || 'false', querySelector: () => label, scrollIntoView() {}, showModal() { this.open = true; }, close() { this.open = false; } });
    }
    return elements.get(selector);
  };
  const c = vm.createContext({
    $: element, structuredClone, state: {mode:'t2v'}, modeLabels: {t2v:'文字生成'}, generationPreflight: null, generationReview: null,
    videoModelSupported: false, videoModelProfiles: [], expandedJobIds: new Set(), freevideoRefinementRequests: new Set(),
    input: {mode:'t2v', prompt:'A character waves.', seed:1}, calls: [], messages: [], confirmations: [], allowFallback: true,
    collectPayload: () => structuredClone(c.input), currentSettings: () => structuredClone(c.input),
    promptKeywords: () => [], persistForm() {}, saveState() {}, updateSummary() {}, renderLoraPanels() {},
    isReferenceMode: () => c.state.mode === 'r2v',
    confirm(message) { c.confirmations.push(message); return c.allowFallback; },
    toast(message) { c.messages.push(message); }, async loadJobs() { if (c.listFailed) throw new Error('list offline'); },
    async api(url, options) { c.calls.push({url, payload:JSON.parse(options.body)}); return url === '/api/compile' ? prep.promise : submission.promise; },
  });
  const names = ['setButtonBusy','escapeHtml','originalGenerationRequest','validateReplacementSourceCompilation','videoModelSelectionError','freevideoPreviewSelectionError','freevideoFastSelectionError','syncFreevideoFastOption',
    'generationPreflightSignature','showGenerationPreflight','prepareGeneration','showGenerationStage',
    'finishGenerationReview','chooseGenerationOriginal','generationReviewPromptText','requestGenerationReview','compilePreview','renderVideo','restoreForm','changeQualityMode','loadJobRecipe','reviewFreevideoRefinement'];
  for (const name of names) {
    const start = source.search(new RegExp(`(?:async )?function ${name}\\(`));
    assert.notEqual(start, -1, name);
    vm.runInContext(source.slice(start, source.indexOf('\n}',start)+2), c);
  }
  const compiled = status => ({official_mode:'T2VA', actual_duration:5, width:864, height:480, review_receipt:'receipt-one', asset_count:0, mapping:[], warnings:[],
    prompt:'English directions', prepared_payload:{...c.input, h3_translation:{status:status || 'translated'}}});
  return {c, element, prep, submission, compiled, flush:()=>new Promise(resolve=>setImmediate(resolve))};
}

test('preparation pauses on the complete prompt until explicit approval and prevents duplicate requests', async () => {
  const f = fixture();
  const running = f.c.renderVideo();
  assert.match(f.element('#renderButton').label.textContent, /準備影片內容/);
  assert.match(f.element('#generationPreparationStatus').textContent, /還沒進影片佇列/);
  assert.equal(await f.c.renderVideo(), null);
  assert.equal(f.c.calls.length, 1);
  f.prep.resolve(f.compiled()); await f.flush();
  assert.equal(f.c.calls.length, 1); assert.equal(f.element('#generationReviewDialog').open, true);
  assert.equal(f.element('#generationReviewPrompt').textContent, 'English directions');
  assert.match(f.element('#generationPreparationStatus').textContent, /等待你確認/);
  f.c.finishGenerationReview('approve'); await f.flush();
  assert.match(f.element('#renderButton').label.textContent, /送入工作佇列/);
  assert.match(f.element('#generationPreparationStatus').textContent, /正在提交影片工作/);
  assert.equal(f.c.calls[1].url, '/api/render');
  assert.equal(f.c.calls[1].payload.review_receipt, 'receipt-one');
  f.submission.resolve({id:'job-accepted'}); await running;
  assert.match(f.element('#generationPreparationStatus').textContent, /已加入佇列/);
  assert.equal(f.element('#renderButton').disabled, false);
  assert.equal(f.element('#compileButton').disabled, false);
});

test('final review shows server-prepared quality version, step count and exact builtin adapter', () => {
  const {c}=fixture();
  const text=c.generationReviewPromptText({video_model:'h3',quality_mode:'turbo_ref_quality_v11',steps:8,
    turbo_lora:'folder/minimax_h3_ref2v_turbo_8step_v1.1_768p_comfyui_bf16.safetensors',
    width:864,height:480,seed:42,prompt:'Approved direction.'}, {quality_mode:'native',steps:20});
  assert.match(text,/生成品質：Ref Turbo · 8 步 v1\.1/);
  assert.match(text,/採樣步數：8 步/);
  assert.match(text,/內建組件：minimax_h3_ref2v_turbo_8step_v1\.1_768p_comfyui_bf16\.safetensors/);
  assert.doesNotMatch(text,/folder\//);assert.doesNotMatch(text,/採樣步數：20/);
  const pika=c.generationReviewPromptText({video_model:'pika_h3_flex',steps:6,scheduler:'manual',quality_mode:'native',
    model_adapter:'pika_h3_ref2va.safetensors',prompt:'Pika direction.'});
  assert.match(pika,/模型：Pika H3 Flex/);assert.match(pika,/採樣步數：6 步/);
  assert.match(pika,/內建組件：pika_h3_ref2va\.safetensors/);assert.match(pika,/時間表：作者專用設定/);
});

test('edits during slow preparation never submit the previous settings', async () => {
  const f = fixture(), running = f.c.renderVideo();
  f.c.input.prompt = 'A new scene.';
  f.prep.resolve(f.compiled()); await running;
  assert.deepEqual(f.c.calls.map(call=>call.url), ['/api/compile']);
  assert.match(f.element('#generationPreparationStatus').textContent, /設定已變更.*未送出/);
});

test('failed English preparation needs an explicit choice before original text is submitted', async () => {
  const f = fixture(), running = f.c.renderVideo();
  f.c.allowFallback = false;
  const compiled = f.compiled('unavailable'); compiled.prepared_payload.h3_translation.reason_code = 'timeout';
  f.prep.resolve(compiled); await f.flush();
  assert.equal(f.c.confirmations.length, 0);
  assert.match(f.element('#generationReviewLanguageStatus').textContent, /英文整理逾時/);
  assert.equal(f.element('#approveGenerationReview').disabled, true);
  f.c.finishGenerationReview('approve'); await f.flush();
  assert.equal(f.c.calls.some(call=>call.url === '/api/render'), false);
  f.c.finishGenerationReview('cancel'); await running;
  assert.match(f.element('#generationPreparationStatus').textContent, /影片尚未送出/);
  assert.equal(f.element('#renderButton').disabled, false);
});

test('choosing original text uses the same prepared payload rather than a new compilation', async () => {
  const f = fixture(), running = f.c.renderVideo();
  f.prep.resolve(f.compiled('unavailable')); await f.flush();
  f.c.chooseGenerationOriginal(); f.c.finishGenerationReview('approve');
  f.submission.resolve({id:'accepted-original'}); await running;
  assert.deepEqual(f.c.calls.map(call=>call.url), ['/api/compile','/api/render']);
  assert.equal(f.c.calls[1].payload.h3_translation.status, 'unavailable');
});

test('a list error after acceptance reports the submitted job instead of a generation failure', async () => {
  const f = fixture(); f.c.listFailed = true;
  const running = f.c.renderVideo();
  f.prep.resolve(f.compiled()); await f.flush(); f.c.finishGenerationReview('approve'); f.submission.resolve({id:'accepted-job'}); await running;
  assert.match(f.element('#generationPreparationStatus').textContent, /accepted.*已送出.*列表更新失敗/);
  assert.equal(f.c.calls.filter(call=>call.url === '/api/render').length, 1);
});

test('preview retries preparation and preserves a render button disabled for other reasons', async () => {
  const f = fixture(); f.element('#renderButton').disabled = true;
  const first = f.c.compilePreview(); f.prep.resolve(f.compiled('unavailable')); await first;
  assert.equal(f.element('#renderButton').disabled, true);
  await f.c.compilePreview();
  assert.equal(f.c.calls.filter(call=>call.url === '/api/compile').length, 2);
  assert.equal(f.c.calls.some(call=>call.url === '/api/render'), false);
});

test('a cached fallback from a different seed is recompiled so its handoff remains trustworthy', async () => {
  const f = fixture();
  f.c.generationPreflight = {signature:f.c.generationPreflightSignature(f.c.input), compiled:f.compiled('unavailable')};
  f.c.input.seed = 99;
  const ready = f.c.prepareGeneration(f.c.input);
  f.prep.resolve(f.compiled()); await ready;
  assert.equal(f.c.calls.length, 1);
  assert.equal(f.c.calls[0].payload.seed, 99);
});

test('returning from the full prompt keeps inputs and never creates a render', async () => {
  const f = fixture(), running = f.c.renderVideo();
  f.prep.resolve(f.compiled()); await f.flush(); f.c.finishGenerationReview('cancel'); await running;
  assert.deepEqual(f.c.calls.map(call => call.url), ['/api/compile']);
  assert.equal(f.c.input.prompt, 'A character waves.'); assert.equal(f.element('#renderButton').disabled, false);
  assert.match(f.element('#generationPreparationStatus').textContent, /返回修改.*尚未送出/);
});

test('a changed form invalidates approval instead of submitting an unseen prompt', async () => {
  const f = fixture(), running = f.c.renderVideo(); f.prep.resolve(f.compiled()); await f.flush();
  f.c.input.seed = 999; f.c.finishGenerationReview('approve'); await running;
  assert.equal(f.c.calls.length, 1); assert.match(f.element('#generationPreparationStatus').textContent, /確認稿已失效/);
});

test('missing receipt blocks old hosts and does not open an approvable dialog', async () => {
  const f = fixture(), running = f.c.renderVideo(), compiled = f.compiled(); delete compiled.review_receipt;
  f.prep.resolve(compiled); await running;
  assert.equal(f.c.calls.length, 1); assert.match(f.element('#generationPreparationStatus').textContent, /尚未提供稿件確認/);
  assert.notEqual(f.element('#generationReviewDialog').open, true);
});

function chooseFreevideoPreview(f) {
  const model='freevideo_vdn_h3';
  f.element('#videoModel').value=model;
  f.element('#freevideoPreviewFirst').checked=true;
  f.c.videoModelSupported=true;
  f.c.videoModelProfiles=[{id:model,ready:true,modes:['t2v'],freevideo_preview_supported:true}];
  Object.assign(f.c.input,{video_model:model,freevideo_quality:'medium',freevideo_preview_first:true});
}

test('DMAD final review displays the eight-step adapter and approves the text-only job', async () => {
  const f = fixture();
  const model = 'dmad_h3_8step';
  const adapter = 'dmad_minimax_h3_8step_full_critic_comfyui.safetensors';
  f.element('#videoModel').value = model;
  f.c.videoModelSupported = true;
  f.c.videoModelProfiles = [{ id: model, ready: true, modes: ['t2v'] }];
  f.c.input.video_model = model;
  const running = f.c.renderVideo();
  f.prep.resolve({ ...f.compiled(), video_model: model, steps: 8, model_adapter: adapter });
  await f.flush();
  assert.equal(f.c.calls.length, 1);
  const summary = f.element('#generationReviewSummary').textContent;
  assert.match(summary, /模型：DMAD H3 · 8 步/);
  assert.match(summary, /採樣步數：8 步/);
  assert.match(summary, /LCM／simple · CFG 1 · 影片／聲音 Shift 12／2 · FP16/);
  assert.ok(summary.includes(adapter));
  f.c.finishGenerationReview('approve');
  f.submission.resolve({ id: 'dmad-job' });
  await running;
  assert.equal(f.c.calls[1].payload.video_model, model);
  assert.equal(f.c.calls[1].payload.review_receipt, 'receipt-one');
});

test('FreeVideo preview requires the host to confirm the staged request and sends that exact approval', async () => {
  const f=fixture();chooseFreevideoPreview(f);
  const running=f.c.renderVideo();
  f.prep.resolve({...f.compiled(),freevideo_preview_first:true,freevideo_preview_upscale_factor:2});await f.flush();
  assert.equal(f.c.calls.length,1);
  assert.match(f.element('#approveGenerationReview').textContent,/生成預覽/);
  assert.match(f.element('#generationReviewSummary').textContent,/8 步.*第一階段預覽/);
  assert.match(f.element('#generationReviewSummary').textContent,/精修成品尺寸：864 × 480/);
  f.c.finishGenerationReview('approve');f.submission.resolve({id:'preview-one',freevideo_stage:'preview'});await running;
  assert.equal(f.c.calls[1].payload.freevideo_preview_first,true);
  assert.equal(f.c.calls[1].payload.review_receipt,'receipt-one');
  assert.equal(f.c.expandedJobIds.has('preview-one'),true);
  assert.equal(f.element('#renderButton').label.textContent,'開始生成預覽');
});

test('a stale host cannot turn the requested FreeVideo preview into a regular full render', async () => {
  const f=fixture();chooseFreevideoPreview(f);
  const running=f.c.renderVideo();
  f.prep.resolve(f.compiled());await running;
  assert.deepEqual(f.c.calls.map(call=>call.url),['/api/compile']);
  assert.notEqual(f.element('#generationReviewDialog').open,true);
  assert.match(f.element('#generationPreparationStatus').textContent,/尚未提供 FreeVideo 預覽續算/);
});

test('FreeVideo refinement shows the frozen source, waits for confirmation, and submits only once',async()=>{
  const f=fixture(), previewId='a'.repeat(32), childId='b'.repeat(32);
  f.c.api=async (url,options={})=>{
    f.c.calls.push({url,payload:options.body ? JSON.parse(options.body) : null});
    if (url.endsWith('/recipe')) return {compiled_prompt:'The frozen prompt.',request:{seed:321}};
    if (options.method==='POST') return {id:childId,status:'queued'};
    return {id:previewId,status:'completed',video_model:'freevideo_vdn_h3',freevideo_quality:'medium',freevideo_stage:'preview',
      freevideo_can_refine:true,freevideo_preview_width:576,freevideo_preview_height:320,width:864,height:480,duration:5.167};
  };
  const opening=f.c.reviewFreevideoRefinement(previewId);await f.flush();
  assert.equal(await f.c.reviewFreevideoRefinement(previewId),null);
  assert.deepEqual(f.c.calls.map(call=>call.url),[`/api/jobs/${previewId}`,`/api/jobs/${previewId}/recipe`]);
  assert.equal(f.element('#generationReviewPrompt').textContent,'The frozen prompt.');
  assert.match(f.element('#generationReviewSummary').textContent,/Seed：321[\s\S]*576×320/);
  assert.equal(f.element('#approveGenerationReview').textContent,'確認預覽並接續精修');
  f.c.finishGenerationReview('cancel');await opening;
  assert.equal(f.c.calls.length,2);
  const approved=f.c.reviewFreevideoRefinement(previewId);await f.flush();
  f.c.finishGenerationReview('approve');f.c.finishGenerationReview('approve');await approved;
  assert.deepEqual(f.c.calls.filter(call=>call.payload),[{url:`/api/jobs/${previewId}/refine`,payload:{confirmed:true}}]);
  assert.equal(f.c.expandedJobIds.has(childId),true);
  assert.equal(f.c.freevideoRefinementRequests.size,0);
});

test('preview followed by generation keeps the same seed, translation and receipt despite automatic seed mode', async () => {
  const f = fixture(); f.element('#videoSeedAuto').setAttribute('aria-pressed', 'true');
  f.c.randomVideoSeed = () => { throw new Error('must not randomize a prepared preview'); };
  const preview = f.c.compilePreview(); const prepared = f.compiled(); prepared.prepared_payload.prompt = 'Exact translated prompt';
  f.prep.resolve(prepared); await preview;
  const running = f.c.renderVideo(); await f.flush(); f.c.finishGenerationReview('approve'); f.c.finishGenerationReview('approve');
  f.submission.resolve({id:'exact-job'}); await running;
  assert.deepEqual(f.c.calls.map(call => call.url), ['/api/compile', '/api/render']);
  assert.equal(f.c.calls[1].payload.seed, 1); assert.equal(f.c.calls[1].payload.prompt, 'Exact translated prompt');
  assert.equal(f.c.calls[1].payload.review_receipt, 'receipt-one');
});

test('retrying unavailable translation returns to full review and requires a fresh approval', async () => {
  const f = fixture(); let count = 0;
  f.c.api = async (url, options) => { f.c.calls.push({url,payload:JSON.parse(options.body)}); if (url === '/api/render') return {id:'retry-job'}; const result = f.compiled(++count === 1 ? 'unavailable' : 'translated'); result.review_receipt = `receipt-${count}`; return result; };
  const running = f.c.renderVideo(); await f.flush(); assert.equal(f.element('#approveGenerationReview').disabled, true);
  f.c.finishGenerationReview('retry'); await f.flush();
  assert.equal(f.c.calls.filter(call => call.url === '/api/compile').length, 2);
  assert.equal(f.c.calls.some(call => call.url === '/api/render'), false);
  f.c.finishGenerationReview('approve'); await running;
  assert.equal(f.c.calls.at(-1).payload.review_receipt, 'receipt-2');
});

test('review displays the compiled seed and distinguishes a long-replacement plan from its later segment prompts', async () => {
  const f = fixture(), compiled = f.compiled(); compiled.seed = 123;
  const pending = f.c.requestGenerationReview(compiled, {seed:-1}, {replacementPlan:true,title:'長片替換設定確認'});
  assert.match(f.element('#generationReviewSummary').textContent, /Seed：123/);
  assert.equal(f.element('#generationReviewPromptTitle').textContent, '長片替換設定稿');
  assert.match(f.element('#generationReviewLanguageStatus').textContent, /逐段等待確認/);
  assert.equal(f.element('#approveGenerationReview').textContent, '確認設定並準備分段');
  f.c.finishGenerationReview('cancel'); await pending;
});

test('legacy native reference defaults migrate to simple while explicit new drafts retain beta', () => {
  const f = fixture(); f.c.state.mode = 'r2v';
  f.c.state.form = {scheduler:'beta', quality_mode:'native'}; f.c.restoreForm();
  assert.equal(f.element('#scheduler').value, 'simple');
  f.c.state.form.native_scheduler_version = 1; f.c.restoreForm();
  assert.equal(f.element('#scheduler').value, 'beta');
  f.c.state.form = {scheduler:'beta', quality_mode:'turbo'}; f.c.restoreForm();
  assert.equal(f.element('#scheduler').value, 'beta');
});

test('returning from accelerated mode uses the official default while intentional beta remains available', () => {
  const f = fixture(); f.c.state.mode = 'r2v'; f.element('#qualityMode').value = 'native';
  f.c.state.nativeSampling = {steps:20, scheduler:'beta'}; f.c.changeQualityMode();
  assert.equal(f.element('#scheduler').value, 'simple');
  f.c.state.nativeSampling = {steps:20, scheduler:'beta', scheduler_version:1}; f.c.changeQualityMode();
  assert.equal(f.element('#scheduler').value, 'beta');
});
