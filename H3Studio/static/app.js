const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const defaultState = {
  customLoras: [],
  mode: "t2v",
  firstImage: null,
  lastImage: null,
  references: [],
  popupReferences: [
    { id: "popup-background", alias: "背景圖", type: "background", description: "全程固定不動的遊戲底板環境", images: [], video: null, videoUseAudio: false, audio: null, voiceMode: "timbre" },
    { id: "popup-panel", alias: "面板", type: "object", description: "在背景圖上方進場、表演與退場的彈窗面板", images: [], video: null, videoUseAudio: false, audio: null, voiceMode: "timbre" },
  ],
  popupPanel: { safeDefaultsApplied: false },
  mgReferences: [
    { id: "mg-background", alias: "背景圖", type: "background", description: "MG 底板與場景空間；維持原始構圖與可讀性", images: [], video: null, videoUseAudio: false, audio: null, voiceMode: "timbre" },
    { id: "mg-reels", alias: "轉輪帶", type: "object", description: "可見的轉輪窗、等尺寸停輪格與圖騰配置", images: [], video: null, videoUseAudio: false, audio: null, voiceMode: "timbre" },
    { id: "mg-character", alias: "角色", type: "character", description: "MG 畫面中的主要角色；保持臉部、服裝、比例與身份一致", images: [], video: null, videoUseAudio: false, audio: null, voiceMode: "timbre" },
  ],
  mgAnimation: {
    safeDefaultsApplied: false,
    characterPosition: "right",
    characterPositionDetail: "位於轉輪右側，不遮擋圖騰、標題、分數與 JP 數值",
    characterMotion: "角色先做克制的預備動作；停輪時視線追隨轉輪結果，重心自然轉移；中獎後做一次清楚的開心反應，衣袖與飾品延遲跟隨，最後穩定收勢。",
    reelMotionModel: "continuous",
    reelDirection: "top_down",
    reelStopOrder: "left_right",
    reelStopStagger: 0.18,
    reelMotion: "轉輪先平滑加速，再保持穩定速度；各軸依序減速，停輪時有短促機械回彈，但每格尺寸、中心與遮罩保持一致。",
    symbolPostStopMotion: "所有軸完全停穩後，中獎圖騰才做一次 1.00～1.05 倍的呼吸放大與乾淨高光掃過，隨後回到原本格位中心；其他圖騰保持穩定。",
    backgroundMotionLevel: "subtle",
    backgroundMotion: "遠景只做低對比、低幅度的環境光流動與少量粒子漂移，不與轉輪、角色搶焦，也不改變底板版面。",
    cameraMotion: "static",
    cameraMotionDetail: "固定鏡頭，不推拉、不平移、不晃動，完整保留轉輪窗與角色安全區。",
  },
  storyboards: [],
  replacement: {
    alias: "新角色",
    target: "動態參考影片中的主要角色",
    description: "",
    images: [],
    sourceImages: [],
    video: null,
    videoUseAudio: true,
    videoInfo: null,
    segmentPlan: [],
    autoSplit: true,
    continuity: true,
    splitStrategy: "smart",
    audioMode: "original",
    defaultPrompt: "",
    safeDefaultsApplied: false,
  },
  symbolLoop: {
    sourceAsset: null,
    preparedAsset: null,
    sourceName: "",
    sourceInfo: null,
  },
  continuation: {
    sourceJobId: null,
    sourceAsset: null,
    lastFrame: null,
    sourceName: "",
    sourceInfo: null,
    merge: true,
    audio: "both",
  },
  modePrompts: {},
  promptTemplateSnapshots: {},
};

let state = loadState();
let lastJobsSignature = "";
let jobPage = 1;
let jobTotalPages = 1;
let jobSearch = "";
let lastJobOptionsLoad = 0;
let jobsPoll = null;
let statusLoading = false;
const expandedJobIds = new Set();
let toastTimer;
let engineStartingAt = 0;
let keyframePrepareVersion = 0;
let generationPreflight = null;
let generationReview = null;
const freevideoRefinementRequests = new Set();
const shortFilmReviewCache = new Map();
let connectionSettings = null;
const connectionUrlMemory = H3AudioWorkspace.createConnectionMemory();
let audioWorkspace = null;
let musicPendingSubmission = null;
let sharedGatewayStatus = null;
let sharedQueueData = null;
let sharedQueueLoading = false;
let installerPreflightData = null;
let installerStatusLoading = false;
let lastInstallerStatus = "idle";
let modelUpdateData = null;
let modelUpdateLoading = false;
let lastModelUpdateStatus = "idle";
let modelUpdateDismissedThisSession = false;
let engineModelInventory = {};
let videoModelSupported = false;
let videoModelProfiles = [];
let musicMode = "instrumental";
let musicModelsInstalled = false;
let musicPage = 1;
let musicTotalPages = 1;
let musicFocusedJobId = "";
let lastMusicJobsSignature = "";
let voiceMode = "custom";
const voiceModelSelection = { custom: "custom_1_7b", design: "design", clone: "clone_1_7b" };
const voiceInstructDrafts = { custom: null, design: "年輕而有親和力的中文女聲，音色明亮溫暖、音高中等；帶著期待與喜悅，咬字清楚，節奏明快但不急促。", clone: "" };
let voiceReferenceAsset = null;
let voiceStatusData = null;
let voicePage = 1;
let voiceTotalPages = 1;
let voiceFocusedJobId = "";
let lastVoiceJobsSignature = "";
let studioWorkspace = localStorage.getItem("h3studio-workspace-v1") || "quick";
let shortFilmProjects = [];
let activeShortFilmId = localStorage.getItem("h3studio-shortfilm-active-v1") || "";
const workspaceLink = new URLSearchParams(location.search);
if (workspaceLink.get("workspace") === "shortfilm") {
  studioWorkspace = "shortfilm";
  const linkedProject = workspaceLink.get("project") || "";
  if (/^[a-f0-9]{32}$/.test(linkedProject)) activeShortFilmId = linkedProject;
}
if (workspaceLink.get("workspace") === "quick") studioWorkspace = "quick";
let shortFilmSaveTimer;
let shortFilmSaveCoordinator = null;
let shortFilmRecovering = false;
const shortFilmRecoveries = new Map();
let shortFilmBatchRunning = false;
let shortFilmBatch = null;
let shortFilmBatchLoading = false;
let shortFilmStatusRefreshing = false;
let shortFilmJobPage = 1;
let shortFilmJobTotalPages = 1;
let shortFilmJobSearch = "";
let lastShortFilmJobsSignature = "";
const expandedShortFilmJobIds = new Set();
const shortFilmShotRequests = new Map();

const modeLabels = { t2v: "文生影片", fl2va: "首尾圖片", r2v: "多模態參考", replace: "角色替換", symbol_loop: "圖騰循環", extend: "續接影片", popup_panel: "彈窗面板動畫", mg_animation: "MG 動畫" };
const promptGuideModeAdvice = {
  t2v: ["文生影片 · T2VA", "不使用參考圖片，直接描述完整的畫面、動作、鏡頭、對白與聲音時間線。"],
  r2v: ["多模態參考 · Ref2VA", "在敘述中直接使用素材名稱；工具會自動建立 Subject、Picture、Video 與 Audio 對應。"],
  replace: ["角色替換 · Ref2VA 影片編輯", "說明新角色要接手的原角色位置與表演，保留原場景、鏡頭、道具及其他人物。"],
  symbol_loop: ["圖騰循環 · FL2VA", "同一張擴邊圖片作為首尾錨點；只完成一個動作週期並平順回到起始狀態。"],
  extend: ["續接影片 · I2VA／Ref2VA", "只用尾幀時延續姿勢與動量；保留原影片作參考時則同時描述 video continuation 關係。"],
  popup_panel: ["彈窗面板 · Ref2VA", "背景全程固定，只讓面板、分數、按鈕、壓暗層、裝飾與特效依時間表演。"],
  mg_animation: ["MG 動畫 · Ref2VA", "角色、可見轉輪窗與背景分層描述；先定義空間位置，再安排旋轉、停輪、停輪後圖騰表演與最後收勢。"],
};
const keyframeFitHints = {
  contain: ["完整擴邊", "保留原圖比例，以邊緣顏色補足輸出畫布。"],
  cover: ["置中裁切", "保留原圖比例並填滿畫面，超出輸出比例的部分會被裁切。"],
  stretch: ["強制拉伸", "直接縮放到輸出尺寸，可能讓人物或物件變形。"],
};
const typeLabels = { character: "角色", creature: "動物／怪物", object: "物件", background: "背景", style: "美術風格", motion: "動作／運鏡", effect: "特效表現" };
const motionLabels = { natural: "自然動態", impact: "打擊與碰撞", action: "動作場面", dance: "舞蹈與節奏", chase: "追逐與奔跑", vfx: "特效與能量", none: "不自動強化" };
const motionHints = {
  natural: "自然力學、重心轉移與連續收勢",
  impact: "蓄力、接觸、受力、回彈與短促鏡頭反應",
  action: "連續全身動作、攻防轉換與空間方向",
  dance: "節拍、腳步接觸、軀幹與四肢協調",
  chase: "奔跑週期、速度、視差與追隨運鏡",
  vfx: "啟動、增長、爆發、消散與環境回饋",
  none: "完全依照手動提示詞，不加入動態指令",
};

function loadState() {
  try {
    const saved = JSON.parse(localStorage.getItem("h3studio-state-v1"));
    const restored = { ...structuredClone(defaultState), ...saved };
    restored.references = (restored.references || []).map(item => ({
      images: [], audio: null, video: null, videoUseAudio: false, voiceMode: "timbre", description: "", ...item,
    }));
    restored.popupReferences = (restored.popupReferences || structuredClone(defaultState.popupReferences)).map(item => ({
      images: [], audio: null, video: null, videoUseAudio: false, voiceMode: "timbre", description: "", ...item,
    }));
    restored.popupPanel = { ...structuredClone(defaultState.popupPanel), ...(restored.popupPanel || {}) };
    restored.mgReferences = (restored.mgReferences || structuredClone(defaultState.mgReferences)).map(item => ({
      images: [], audio: null, video: null, videoUseAudio: false, voiceMode: "timbre", description: "", ...item,
    }));
    restored.mgAnimation = { ...structuredClone(defaultState.mgAnimation), ...(restored.mgAnimation || {}) };
    restored.storyboards = (restored.storyboards || []).map(shot => ({ motionBeats: "", effects: "", guideMode: "reference", ...shot }));
    restored.replacement = { ...structuredClone(defaultState.replacement), ...(restored.replacement || {}) };
    restored.symbolLoop = { ...structuredClone(defaultState.symbolLoop), ...(restored.symbolLoop || {}) };
    restored.continuation = { ...structuredClone(defaultState.continuation), ...(restored.continuation || {}) };
    return restored;
  } catch {
    return structuredClone(defaultState);
  }
}

function saveState() {
  localStorage.setItem("h3studio-state-v1", JSON.stringify(state));
}

function escapeHtml(value = "") {
  return String(value).replace(/[&<>'"]/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" })[char]);
}

function uid() {
  return crypto.randomUUID().replaceAll("-", "");
}

function toast(message, isError = false) {
  const element = $("#toast");
  element.textContent = message;
  element.className = "toast";
  void element.offsetWidth;
  element.className = `toast show${isError ? " error" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => element.className = "toast", 3300);
}

function replayAnimation(element, className) {
  if (!element || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  element.classList.remove(className);
  void element.offsetWidth;
  element.classList.add(className);
  element.addEventListener("animationend", () => element.classList.remove(className), { once: true });
}

function setButtonBusy(button, busy) {
  button.disabled = busy;
  if (busy) button.setAttribute("aria-busy", "true");
  else button.removeAttribute("aria-busy");
}

function animateModeInterface(selectedCard) {
  replayAnimation(selectedCard, "mode-selected");
  $$(".editor-column > .panel:not(.hidden)").forEach((panel, index) => {
    panel.style.setProperty("--enter-delay", `${Math.min(index * 34, 136)}ms`);
    replayAnimation(panel, "interface-enter");
  });
}

function installInteractionMotion() {
  document.addEventListener("pointerdown", event => {
    if (event.button !== 0 || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const control = event.target.closest("button:not(:disabled), a.button, .mode-card");
    if (!control) return;
    const bounds = control.getBoundingClientRect();
    const ripple = document.createElement("span");
    ripple.className = "interaction-ripple";
    ripple.style.left = `${event.clientX - bounds.left}px`;
    ripple.style.top = `${event.clientY - bounds.top}px`;
    control.appendChild(ripple);
    ripple.addEventListener("animationend", () => ripple.remove(), { once: true });
  });
  document.addEventListener("click", event => {
    const control = event.target.closest("button:not(:disabled), a.button");
    if (control && !control.classList.contains("mode-card")) replayAnimation(control, "interaction-pop");
  });
  requestAnimationFrame(() => document.body.classList.add("ui-ready"));
}

async function api(url, options = {}) {
  const { readTimeoutMs = 15000, ...requestOptions } = options;
  const read = ["GET", "HEAD"].includes((requestOptions.method || "GET").toUpperCase());
  const controller = read && !requestOptions.signal ? new AbortController() : null;
  const timeout = controller ? setTimeout(() => controller.abort(), readTimeoutMs) : null;
  try {
    const response = await fetch(url, { ...requestOptions, ...(read ? { cache: "no-store" } : {}), ...(controller ? { signal: controller.signal } : {}) });
    const data = await response.json().catch(error => {
      if (controller?.signal.aborted || requestOptions.signal?.aborted || (read && response.ok)) throw error;
      return {};
    });
    if (!response.ok) {
      const error = new Error(data?.error || `HTTP ${response.status}`);
      error.status = response.status;
      error.details = data;
      error.current_revision = data.current_revision;
      throw error;
    }
    return data;
  } catch (error) {
    if (controller?.signal.aborted) throw new Error("讀取狀態逾時，稍後會自動重新連線。");
    throw error;
  } finally {
    if (timeout !== null) clearTimeout(timeout);
  }
}

function connectionPayload() {
  const mode = $("input[name='connectionMode']:checked")?.value || "local";
  return {
    mode,
    base_url: $("#connectionUrl").value.trim(),
    comfy_dir: $("#connectionComfyDir").value.trim(),
    auto_start_local: $("#connectionAutoStart").checked,
    remote_access_token: $("#connectionRemoteToken").value.trim(),
  };
}

function refreshConnectionFields() {
  const selectedMode = $("input[name='connectionMode']:checked")?.value || "local";
  $("#connectionUrl").value = connectionUrlMemory.select(selectedMode, $("#connectionUrl").value);
  const remote = $("input[name='connectionMode']:checked")?.value === "remote";
  $("#comfyDirField").classList.toggle("hidden", remote);
  $("#autoStartField").classList.toggle("hidden", remote);
  $("#remoteTokenField").classList.toggle("hidden", !remote);
  $("#localInstallerSection").classList.toggle("hidden", remote);
  $("#connectionHint").textContent = remote
    ? "請填 GPU 主機管理者提供的 Gateway 網址（預設 8190）與個人金鑰。不要連接或公開原始 ComfyUI 8188 連接埠。"
    : "本機模式會使用這台電腦的模型；開啟自動啟動後，面板可代為啟動指定資料夾內的 ComfyUI。";
}

function applyStudioRole(settings = connectionSettings || {}) {
  const host = settings.studio_role === "host";
  const badge = $("#studioRoleBadge");
  badge.className = `studio-role-badge ${host ? "host" : "client"}`;
  badge.textContent = host ? "管理主機" : "一般使用者";
  $("#openGatewaySettings").classList.toggle("hidden", !host);
  const card = $("#studioRoleCard");
  card.className = `studio-role-card ${host ? "host" : "client"}`;
  $("#studioRoleIcon").textContent = host ? "ADMIN" : "USER";
  $("#studioRoleTitle").textContent = host ? "共享引擎管理主機" : "一般使用者工作站";
  $("#studioRoleDescription").textContent = host
    ? "可以啟用共享 GPU、建立／停用使用者及換發個人金鑰；原始 ComfyUI 仍維持本機封閉。"
    : "只能使用自己的本機引擎，或以個人金鑰連線管理主機；無法建立或管理共享金鑰。";
  if (!host && !$("#gatewayModal").classList.contains("hidden")) closeGatewaySettings();
}

async function loadConnectionSettings(openModal = false) {
  connectionSettings = await api("/api/connection");
  connectionUrlMemory.load(connectionSettings);
  applyStudioRole(connectionSettings);
  const radio = $(`input[name='connectionMode'][value='${connectionSettings.mode}']`);
  if (radio) radio.checked = true;
  $("#connectionUrl").value = connectionSettings.base_url || "http://127.0.0.1:8188";
  $("#connectionComfyDir").value = connectionSettings.comfy_dir || "";
  $("#connectionAutoStart").checked = Boolean(connectionSettings.auto_start_local);
  $("#connectionRemoteToken").value = "";
  $("#connectionRemoteToken").placeholder = connectionSettings.has_remote_access_token
    ? "已儲存金鑰；留白可沿用"
    : "貼上 GPU 主機管理者提供的 h3g_... 金鑰";
  refreshConnectionFields();
  if (openModal) $("#connectionModal").classList.remove("hidden");
  await loadInstallerStatus().catch(error => console.warn(error));
}

function closeConnectionSettings() {
  $("#connectionModal").classList.add("hidden");
}

function renderGatewayStatus(status) {
  sharedGatewayStatus = status;
  $("#gatewayEnabled").checked = Boolean(status.enabled);
  $("#gatewayPort").value = status.port || 8190;
  const runtime = $("#gatewayRuntime");
  runtime.className = `gateway-runtime${status.running ? " running" : status.last_error ? " error" : ""}`;
  runtime.querySelector("strong").textContent = status.running
    ? `Gateway 運作中 · 共用 ComfyUI ${status.upstream_url}`
    : status.last_error || (status.enabled ? "Gateway 啟動失敗" : "Gateway 尚未啟用");
  $("#gatewayUrlList").innerHTML = (status.urls || []).map(url => `
    <div class="gateway-url-item">
      <code>${escapeHtml(url)}</code>
      <button class="button ghost small" type="button" data-gateway-copy-url="${escapeHtml(url)}">複製</button>
    </div>`).join("") || '<div class="gateway-empty">目前沒有可用網址。</div>';
  $("#gatewayUserList").innerHTML = (status.users || []).map(user => `
    <article class="gateway-user${user.enabled ? "" : " disabled"}">
      <div><strong>${escapeHtml(user.name)}</strong><small>ID ${escapeHtml(user.id)} · ${user.enabled ? "可使用" : "已停用"}</small></div>
      <div class="gateway-user-actions">
        <button class="button ghost small" type="button" data-gateway-rotate="${escapeHtml(user.id)}">換發金鑰</button>
        <button class="button ${user.enabled ? "danger" : "secondary"} small" type="button" data-gateway-enable="${escapeHtml(user.id)}" data-enabled="${user.enabled ? "false" : "true"}">${user.enabled ? "停用" : "重新啟用"}</button>
      </div>
    </article>`).join("") || '<div class="gateway-empty">尚未建立使用者。請為每位同事建立獨立帳號。</div>';
}

async function loadGatewayStatus(openModal = false) {
  renderGatewayStatus(await api("/api/gateway/status"));
  if (openModal) {
    $("#gatewayModal").classList.remove("hidden");
    requestAnimationFrame(() => $("#gatewayModal .modal-close").focus());
  }
}

function closeGatewaySettings() {
  $("#gatewayModal").classList.add("hidden");
  $("#gatewayTokenReveal").classList.add("hidden");
}

function revealGatewayToken(result) {
  $("#gatewayTokenTitle").textContent = `${result.user.name} 的個人金鑰（只顯示一次）`;
  $("#gatewayTokenValue").textContent = result.token;
  $("#gatewayTokenReveal").classList.remove("hidden");
  $("#gatewayTokenReveal").scrollIntoView({ behavior: "smooth", block: "center" });
}

function promptGuideAdvice() {
  if (state.mode !== "fl2va") return promptGuideModeAdvice[state.mode] || [modeLabels[state.mode], "依照目前模式描述完整的可見與可聽事件。"];
  if (state.firstImage && state.lastImage) return ["首尾圖片 · FL2VA", "第一張與第二張是精確首尾幀；重點描述中間可觀察的連續變化與最後收斂路徑。"];
  if (state.firstImage) return ["首尾圖片 · I2VA", "第一張是 0.00 秒精確首幀；先保持圖片中的身份、構圖與空間，再描述後續動作。"];
  if (state.lastImage) return ["首尾圖片 · L2VA", "最後一張是精確尾幀；從合理的先前狀態逐步靠近指定姿勢、構圖與光線。"];
  return ["首尾圖片 · I2VA／FL2VA／L2VA", "上傳首圖、尾圖或兩張圖片後，工具會依實際錨點選擇對應的官方提示方式。"];
}

function openPromptGuide() {
  const [title, advice] = promptGuideAdvice();
  $("#guideCurrentMode").textContent = title;
  $("#guideModeAdvice").textContent = advice;
  $("#promptGuideModal").classList.remove("hidden");
  $(".prompt-guide-content").scrollTop = 0;
  $$(".prompt-guide-nav button").forEach((button, index) => button.classList.toggle("active", index === 0));
  requestAnimationFrame(() => $("#promptGuideModal .modal-close").focus());
}

function closePromptGuide() {
  $("#promptGuideModal").classList.add("hidden");
}

function randomMusicSeed() {
  return Math.floor(Math.random() * Number.MAX_SAFE_INTEGER);
}

function setMusicMode(mode) {
  musicMode = mode === "song" ? "song" : "instrumental";
  $$('[data-music-mode]').forEach(button => button.classList.toggle("active", button.dataset.musicMode === musicMode));
  $("#musicVocalsField").classList.toggle("hidden", musicMode !== "song");
  $("#musicLyricsField").classList.toggle("hidden", musicMode !== "song");
}

function openMusicStudio() {
  $("#musicModal").classList.remove("hidden");
  if (!$("#musicSeed").value) $("#musicSeed").value = randomMusicSeed();
  loadMusicStatus().catch(error => toast(error.message, true));
  loadMusicJobs(true).catch(error => toast(error.message, true));
  requestAnimationFrame(() => $("#musicJobName").focus());
}

function closeMusicStudio() {
  $("#musicModal").classList.add("hidden");
  $$("#musicJobList audio").forEach(audio => audio.pause());
}

function randomVoiceSeed() {
  return Math.floor(Math.random() * Number.MAX_SAFE_INTEGER);
}

function voiceModeLabel(mode) {
  return { custom: "內建聲線", design: "聲線設計", clone: "聲線複製" }[mode] || mode;
}

function voiceModelDefinition(modelId) {
  return {
    custom: { mode: "custom", size: "0.6B", repo: "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice" },
    custom_1_7b: { mode: "custom", size: "1.7B", repo: "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice" },
    design: { mode: "design", size: "1.7B", repo: "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign" },
    clone: { mode: "clone", size: "0.6B", repo: "Qwen/Qwen3-TTS-12Hz-0.6B-Base" },
    clone_1_7b: { mode: "clone", size: "1.7B", repo: "Qwen/Qwen3-TTS-12Hz-1.7B-Base" },
  }[modelId];
}

function selectedVoiceModelId() {
  return voiceModelSelection[voiceMode];
}

function voiceModelSupportError(data, modelId = selectedVoiceModelId()) {
  const definition = voiceModelDefinition(modelId);
  if (!definition || definition.mode !== voiceMode) return "請選擇符合目前語音模式的模型。";
  const advanced = modelId.endsWith("_1_7b");
  if (advanced && (data?.capabilities?.model_selection !== true || !data?.models?.[modelId]
    || (modelId === "custom_1_7b" && (data.capabilities.custom_voice_instruct !== true || data.models[modelId].supports_instruct !== true)))) {
    return "目前語音主機尚未支援此 1.7B 模型與指令功能，請更新並重新啟動 Studio；也可手動選擇 0.6B 快速模式。";
  }
  return "";
}

function voiceInstructSupported(data = voiceStatusData) {
  return voiceMode === "design" || (selectedVoiceModelId() === "custom_1_7b" && !voiceModelSupportError(data));
}

function renderVoiceModelControls(data = voiceStatusData) {
  const modelId = selectedVoiceModelId();
  const modelOptions = voiceMode === "design" ? ["design"] : [`${voiceMode}_1_7b`, voiceMode];
  $("#voiceModelChoice").innerHTML = modelOptions.map(id => {
    const definition = voiceModelDefinition(id);
    const unsupported = Boolean(data && voiceModelSupportError(data, id));
    const label = id === "design" ? "1.7B 聲線設計" : definition.size === "1.7B" ? "1.7B 完整模式（建議）" : "0.6B 快速模式";
    return `<option value="${id}"${id === modelId ? " selected" : ""}${unsupported ? " disabled" : ""}>${label}${unsupported ? " · 主機需更新" : ""}</option>`;
  }).join("");
  $("#voiceModelChoice").value = modelId;
  $("#voiceModelChoice").disabled = voiceMode === "design";
  $("#voiceModelChoiceHelp").textContent = `${voiceModelDefinition(modelId).repo} · ${voiceMode === "design" ? "用描述創造聲線。" : modelId === "custom_1_7b" ? "支援情緒、語氣與節奏指令。" : modelId === "custom" ? "九種官方聲線；此快速模型不支援表演指令。" : "以參考音訊複製聲線。"}`;
  const instructSupported = voiceInstructSupported(data);
  $("#voiceInstructField").classList.toggle("hidden", !instructSupported);
  $("#voiceInstruct").disabled = !instructSupported;
  $("#voiceInstruct").required = voiceMode === "design";
  const label = $("#voiceInstructField").firstChild;
  if (label?.nodeType === Node.TEXT_NODE) label.textContent = voiceMode === "design" ? "聲線設計描述（必填）" : "語氣與表演指令（選填）";
  $("#voiceInstructHelp").textContent = voiceMode === "design"
    ? "描述性別／年齡感、音高、音色與人物氣質，例如：溫暖沉穩的中年男聲，音色低沉，語速適中。"
    : "例如：喜悅期待、中文咬字清楚、節奏明快；或溫柔平靜、放慢語速、句尾自然停頓。留白使用預設表現。";
}

function setVoiceModel(modelId) {
  if (voiceModelDefinition(modelId)?.mode !== voiceMode) return;
  voiceModelSelection[voiceMode] = modelId;
  renderVoiceModelControls();
  if (voiceStatusData) renderVoiceStatus(voiceStatusData);
}

function setVoiceMode(mode) {
  voiceInstructDrafts[voiceMode] = $("#voiceInstruct").value;
  voiceMode = ["custom", "design", "clone"].includes(mode) ? mode : "custom";
  $$('[data-voice-mode]').forEach(button => button.classList.toggle("active", button.dataset.voiceMode === voiceMode));
  $("#voiceSpeakerField").classList.toggle("hidden", voiceMode !== "custom");
  $("#voiceCloneFields").classList.toggle("hidden", voiceMode !== "clone");
  $("#voiceInstruct").value = voiceInstructDrafts[voiceMode] || "";
  renderVoiceModelControls();
  if (voiceStatusData) renderVoiceStatus(voiceStatusData);
}

function openVoiceStudio() {
  $("#voiceModal").classList.remove("hidden");
  if (!$("#voiceSeed").value) $("#voiceSeed").value = randomVoiceSeed();
  loadVoiceStatus().catch(error => toast(error.message, true));
  loadVoiceJobs(true).catch(error => toast(error.message, true));
  requestAnimationFrame(() => $("#voiceJobName").focus());
}

function closeVoiceStudio() {
  $("#voiceModal").classList.add("hidden");
  $$("#voiceModal audio").forEach(audio => audio.pause());
}

function renderVoiceStatus(data) {
  voiceStatusData = data;
  renderVoiceModelControls(data);
  const remote = (data.connection_mode || connectionSettings?.mode) === "remote";
  const available = data.available !== false && (!remote || data.connection_mode === "remote");
  const modelId = selectedVoiceModelId();
  const supportError = voiceModelSupportError(data, modelId);
  const canInstall = !remote && available && !supportError && data.can_install !== false;
  const model = data.models?.[modelId] || {};
  const active = Boolean(available && data.active);
  const installed = Boolean(available && !supportError && data.runtime_installed && model.installed);
  const error = data.error || (!available
    ? remote && !data.connection_mode
      ? "目前 Studio 尚未提供遠端語音功能，請更新並重新啟動 Studio。"
      : `無法取得${remote ? "遠端主機" : "本機"}語音狀態，請確認連線後重試。`
    : supportError);
  const modelLabel = model.label || `${voiceModeLabel(voiceMode)} ${voiceModelDefinition(modelId).size}`;
  const engineLabel = remote ? " · 遠端主機" : "";
  $("#voiceEngineLabel").textContent = remote ? "REMOTE OPEN-WEIGHT VOICE" : "LOCAL OPEN-WEIGHT VOICE";
  $("#voiceDescription").textContent = remote
    ? "中文台詞、聲線設計與參考聲線複製；使用遠端 GPU 主機，本機不需安裝語音模型，不使用付費 API。"
    : "中文台詞、聲線設計與參考聲線複製；完全本機執行，不使用付費 API。";
  $("#voiceGenerationNote").textContent = remote
    ? "語音在遠端 GPU 主機生成，完成後自動回存這台電腦；參考音訊會上傳至主機。"
    : "語音、Music 3 與影片共用本機 GPU 工作鎖；語音模型會在每次工作完成後釋放顯存。";
  const dot = $("#voiceStatusDot");
  dot.className = `music-status-dot${installed ? " ready" : active ? " active" : error ? " error" : ""}`;
  $("#voiceModelTitle").textContent = !available
    ? `${remote ? "遠端主機" : "本機"}語音暫時無法使用`
    : supportError ? `${modelLabel}需要主機更新${engineLabel}` : installed ? `${modelLabel}已可使用${engineLabel}`
    : active ? `${data.current || "正在安裝語音模型"}${engineLabel}` : `${modelLabel}尚未安裝${engineLabel}`;
  const installedCount = Object.values(data.models || {}).filter(item => item.installed).length;
  $("#voiceModelDetail").textContent = error || (remote && !installed && !active
    ? `請 GPU 主機管理者在主機的語音工作室安裝${modelLabel}；這台電腦不需安裝語音模型。`
    : active ? `${remote ? "遠端主機" : "本機"}：${data.current || "安裝中"}；大型檔案會自動續傳`
    : `${model.description || "Qwen3-TTS 開源模型"} · ${model.repo || voiceModelDefinition(modelId).repo} · ${remote ? "遠端主機" : "本機"}已安裝 ${installedCount}/${Object.keys(data.models || {}).length} 種`);
  $("#voiceInstallProgress").classList.toggle("hidden", !active && !error);
  $("#voiceInstallProgress").textContent = error || (active
    ? remote ? "主機正在安裝，請等待管理者完成；這台電腦不需下載模型。" : "安裝會在背景繼續；首次建立獨立環境與下載權重需要一些時間。"
    : "");
  $("#installVoiceModel").classList.toggle("hidden", !canInstall || installed);
  $("#installVoiceModel").disabled = !canInstall || active;
  $("#installVoiceModel").textContent = data.runtime_installed ? `安裝${modelLabel}` : `建立語音環境並安裝${modelLabel}`;
  $("#cancelVoiceInstall").classList.toggle("hidden", !canInstall || !active);
  $("#cancelVoiceInstall").disabled = !canInstall || !active;
  $("#generateVoice").disabled = !installed || $("#generateVoice").hasAttribute("aria-busy");
}

async function loadVoiceStatus() {
  try {
    const data = await api("/api/voice/status");
    renderVoiceStatus(data);
    return data;
  } catch (error) {
    const mode = connectionSettings?.mode || voiceStatusData?.connection_mode || "local";
    renderVoiceStatus({
      connection_mode: mode, available: false, can_install: false, models: {},
      error: `無法讀取${mode === "remote" ? "遠端主機" : "本機"}語音狀態：${error.message}`,
    });
    throw error;
  }
}

function renderVoiceReference() {
  const hasReference = Boolean(voiceReferenceAsset);
  $("#voiceReferenceEmpty").classList.toggle("hidden", hasReference);
  $("#voiceReferencePreview").classList.toggle("hidden", !hasReference);
  if (hasReference) {
    $("#voiceReferenceName").textContent = voiceReferenceAsset.name || "參考音訊";
    $("#voiceReferenceAudio").src = voiceReferenceAsset.url;
  } else {
    $("#voiceReferenceName").textContent = "";
    $("#voiceReferenceAudio").removeAttribute("src");
  }
}

async function selectVoiceReference(files) {
  const audioExtensions = [".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg"];
  const file = [...files].find(item => item.type.startsWith("audio/") || audioExtensions.includes(fileExtension(item)));
  if (!file) throw new Error("請選擇 WAV、MP3、FLAC、M4A、AAC 或 OGG 音訊檔。");
  voiceReferenceAsset = await uploadFile(file, "voice-clone-reference");
  renderVoiceReference();
}

function collectVoicePayload() {
  const supportError = voiceModelSupportError(voiceStatusData);
  if (supportError) throw new Error(supportError);
  const payload = {
    job_name: $("#voiceJobName").value.trim(),
    mode: voiceMode,
    model_id: selectedVoiceModelId(),
    text: $("#voiceText").value.trim(),
    language: $("#voiceLanguage").value,
    speaker: $("#voiceSpeaker").value,
    seed: $("#voiceSeed").value.trim(),
    reference_asset_id: voiceReferenceAsset?.id || "",
    reference_text: $("#voiceReferenceText").value.trim(),
    x_vector_only: $("#voiceXVectorOnly").checked,
    voice_authorized: $("#voiceAuthorized").checked,
  };
  if (voiceInstructSupported()) {
    payload.instruct = $("#voiceInstruct").value.trim();
    if (voiceMode === "design" && !payload.instruct) throw new Error("請填寫聲線設計描述。");
  }
  return payload;
}

function collectVoiceInstallPayload() {
  const supportError = voiceModelSupportError(voiceStatusData);
  if (supportError) throw new Error(supportError);
  return { mode: voiceMode, model_id: selectedVoiceModelId() };
}

async function generateVoice() {
  const button = $("#generateVoice");
  if (button.hasAttribute("aria-busy")) return;
  setButtonBusy(button, true);
  button.textContent = "正在加入 GPU 佇列...";
  try {
    const job = await api("/api/voice/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectVoicePayload()),
    });
    toast(`語音工作 ${job.id.slice(0, 8)} 已加入佇列`);
    $("#voiceSeed").value = randomVoiceSeed();
    voicePage = 1;
    await loadVoiceJobs(true);
  } catch (error) {
    toast(error.message, true);
  } finally {
    setButtonBusy(button, false);
    button.textContent = "◉ 產生語音";
    renderVoiceStatus(voiceStatusData || { models: {} });
  }
}

function voiceJobElapsed(job) {
  if (Number.isFinite(Number(job.execution_seconds))) return formatExecutionTime(job.execution_seconds);
  if (["preparing", "running"].includes(job.status) && job.generation_started_at) {
    return formatExecutionTime((Date.now() - new Date(job.generation_started_at).getTime()) / 1000);
  }
  return voiceModeLabel(job.mode);
}

function voiceJobModelLabel(job) {
  const modelId = job.model_id || ({ custom: "custom", design: "design", clone: "clone" }[job.mode] || job.mode);
  const definition = voiceModelDefinition(modelId);
  return definition ? `${voiceModeLabel(definition.mode)} ${definition.size} · ${modelId}` : String(modelId || "未記錄模型");
}

function voiceJobModelRepo(job) {
  return job.model_repo || job.repo || voiceModelDefinition(job.model_id || job.mode)?.repo || "未記錄模型來源";
}

async function loadVoiceJobs(force = false) {
  if ($("#voiceModal").classList.contains("hidden") && !force) return;
  const data = await api(`/api/voice/jobs?page=${voicePage}&page_size=20${voiceFocusedJobId ? `&focus=${encodeURIComponent(voiceFocusedJobId)}` : ""}`);
  voicePage = data.page;
  voiceFocusedJobId = "";
  voiceTotalPages = data.total_pages;
  const signature = JSON.stringify(data.items.map(job => [job.id, job.status, job.progress, job.updated_at, job.name, job.favorite, job.model_id, job.model_repo]));
  if (!force && signature === lastVoiceJobsSignature) return;
  lastVoiceJobsSignature = signature;
  $("#voicePageLabel").textContent = `${voicePage} / ${voiceTotalPages}`;
  $("#previousVoicePage").disabled = voicePage <= 1;
  $("#nextVoicePage").disabled = voicePage >= voiceTotalPages;
  H3AudioWorkspace.rememberJobs("voice", data.items);
  const markup = data.items.length ? data.items.map(job => {
    const active = ["queued", "preparing", "running"].includes(job.status);
    const created = job.created_at ? new Date(job.created_at).toLocaleString("zh-TW", { hour12: false }) : "";
    const recipe = [`模型：${voiceJobModelLabel(job)}\n${voiceJobModelRepo(job)}`, `台詞：${job.text || ""}`, `語言：${job.language || "Auto"}`, job.mode === "custom" ? `聲線：${job.speaker || ""}` : "", job.instruct ? `聲線／表演指令：${job.instruct}` : "", job.reference_text ? `參考逐字稿：${job.reference_text}` : ""].filter(Boolean).join("\n\n");
    return `<article class="music-job${job.favorite ? " favorite" : ""}" data-voice-job="${job.id}">
      <div class="music-job-head"><div class="music-job-title"><strong>${escapeHtml(job.name || `未命名${voiceModeLabel(job.mode)}`)}</strong><small>${created} · ${escapeHtml(voiceJobModelLabel(job))} · Seed ${escapeHtml(job.seed)}</small></div>
      <div class="music-job-controls"><button type="button" data-voice-favorite="${job.id}" data-favorite="${Boolean(job.favorite)}" class="${job.favorite ? "active" : ""}" title="我的最愛">★</button><button type="button" data-voice-rename="${job.id}" data-name="${escapeHtml(job.name || "")}" title="重新命名">✎</button></div></div>
      <div class="music-job-status">${queueJobBadgeHtml(job)}<span>${escapeHtml(active ? "" : job.current_node || voiceJobElapsed(job))}</span></div>
      ${active ? queueJobProgressHtml(job) : ""}
      ${job.status === "completed" ? `<audio controls preload="none" src="/api/voice/jobs/${job.id}/audio"></audio>` : ""}
      ${job.error ? `<div class="music-job-error">${escapeHtml(job.error)}</div>` : ""}
      <div class="music-job-actions">
        ${job.status === "completed" ? `<a class="button secondary" href="/api/voice/jobs/${job.id}/audio?download=1" download>下載 WAV</a>` : ""}
        ${active ? `<button class="button ghost" type="button" data-voice-cancel="${job.id}">取消</button>` : ""}
        ${["failed", "cancelled", "interrupted"].includes(job.status) ? `<button class="button secondary" type="button" data-voice-resume="${job.id}">重新送出</button>` : ""}
        <button class="button ghost" type="button" data-voice-recipe="${job.id}">查看台詞與設定</button>
      </div>
      <pre class="job-recipe hidden" data-voice-recipe-panel="${job.id}">${escapeHtml(recipe)}</pre>
    </article>`;
  }).join("") : '<div class="empty-state">尚無語音工作</div>';
  H3AudioWorkspace.patchHistory($("#voiceJobList"), markup, "voice");
}

function humanBytes(value) {
  const bytes = Number(value) || 0;
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${Math.round(bytes / 1024)} KB`;
}

function renderMusicStatus(data) {
  musicModelsInstalled = H3AudioWorkspace.renderMusicStatus(document, data, connectionSettings?.mode, humanBytes).installed;
}

async function loadMusicStatus() {
  try {
    const data = await api("/api/music/status"); renderMusicStatus(data); return data;
  } catch (error) {
    renderMusicStatus({ installed: false, available: false, error_code: "connection", error: `無法讀取音樂狀態：${error.message}`, connection_mode: connectionSettings?.mode || "local" });
    throw error;
  }
}

function collectMusicPayload() {
  return {
    job_name: $("#musicJobName").value.trim(),
    mode: musicMode,
    use_case: $("#musicUseCase").value.trim(),
    genre: $("#musicGenre").value.trim(),
    mood: $("#musicMood").value.trim(),
    bpm: $("#musicBpm").value,
    key: $("#musicKey").value.trim(),
    duration: Number($("#musicDuration").value),
    instruments: $("#musicInstruments").value.trim(),
    structure: $("#musicStructure").value.trim(),
    vocals: $("#musicVocals").value.trim(),
    lyrics: $("#musicLyrics").value.trim(),
    production: $("#musicProduction").value.trim(),
    avoid: $("#musicAvoid").value.trim(),
    details: $("#musicDetails").value.trim(),
    seed: $("#musicSeed").value.trim(),
    format: $("#musicFormat").value,
    tiled_decode: $("#musicTiledDecode").checked,
  };
}

async function generateMusic() {
  const button = $("#generateMusic");
  if (button.hasAttribute("aria-busy")) return;
  setButtonBusy(button, true);
  button.textContent = "正在加入 GPU 佇列...";
  try {
    const payload = collectMusicPayload();
    const signature = JSON.stringify(payload);
    if (!musicPendingSubmission || musicPendingSubmission.signature !== signature) musicPendingSubmission = { signature, request_id: uid() };
    payload.request_id = musicPendingSubmission.request_id;
    const job = await api("/api/music/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    musicPendingSubmission = null;
    toast(`音樂工作 ${job.id.slice(0, 8)} 已加入佇列`);
    $("#musicSeed").value = randomMusicSeed();
    musicPage = 1;
    await loadMusicJobs(true);
  } catch (error) {
    if (error.status >= 400 && error.status < 500) musicPendingSubmission = null;
    toast(error.message, true);
  } finally {
    setButtonBusy(button, false);
    button.textContent = "♫ 產生音樂";
    button.disabled = !musicModelsInstalled;
  }
}

function musicJobElapsed(job) {
  if (Number.isFinite(Number(job.execution_seconds))) return formatExecutionTime(job.execution_seconds);
  if (["preparing", "running"].includes(job.status) && job.generation_started_at) {
    return formatExecutionTime((Date.now() - new Date(job.generation_started_at).getTime()) / 1000);
  }
  return `${Number(job.duration || 0)} 秒`;
}

async function loadMusicJobs(force = false) {
  if ($("#musicModal").classList.contains("hidden") && !force) return;
  const data = await api(`/api/music/jobs?page=${musicPage}&page_size=20${musicFocusedJobId ? `&focus=${encodeURIComponent(musicFocusedJobId)}` : ""}`);
  musicPage = data.page;
  musicFocusedJobId = "";
  musicTotalPages = data.total_pages;
  const signature = JSON.stringify(data.items.map(job => [job.id, job.status, job.progress, job.updated_at, job.name, job.favorite]));
  if (!force && signature === lastMusicJobsSignature) return;
  lastMusicJobsSignature = signature;
  $("#musicPageLabel").textContent = `${musicPage} / ${musicTotalPages}`;
  $("#previousMusicPage").disabled = musicPage <= 1;
  $("#nextMusicPage").disabled = musicPage >= musicTotalPages;
  H3AudioWorkspace.rememberJobs("music", data.items);
  const markup = data.items.length ? data.items.map(job => {
    const active = ["queued", "preparing", "running"].includes(job.status);
    const created = job.created_at ? new Date(job.created_at).toLocaleString("zh-TW", { hour12: false }) : "";
    return `<article class="music-job${job.favorite ? " favorite" : ""}" data-music-job="${job.id}">
      <div class="music-job-head"><div class="music-job-title"><strong>${escapeHtml(job.name || (job.mode === "song" ? "未命名歌曲" : "未命名純音樂"))}</strong><small>${created} · ${escapeHtml(job.format || "mp3").toUpperCase()} · Seed ${escapeHtml(job.seed)}</small></div>
      <div class="music-job-controls"><button type="button" data-music-favorite="${job.id}" data-favorite="${Boolean(job.favorite)}" class="${job.favorite ? "active" : ""}" title="我的最愛">★</button><button type="button" data-music-rename="${job.id}" data-name="${escapeHtml(job.name || "")}" title="重新命名">✎</button></div></div>
      <div class="music-job-status">${queueJobBadgeHtml(job)}<span>${escapeHtml(active ? "" : job.current_node || musicJobElapsed(job))}</span></div>
      ${active ? queueJobProgressHtml(job) : ""}
      ${job.status === "completed" ? `<audio controls preload="none" src="/api/music/jobs/${job.id}/audio"></audio>` : ""}
      ${job.error ? `<div class="music-job-error">${escapeHtml(job.error)}</div>` : ""}
      <div class="music-job-actions">
        ${job.status === "completed" ? `<a class="button secondary" href="/api/music/jobs/${job.id}/audio?download=1" download>下載</a>` : ""}
        ${active ? `<button class="button ghost" type="button" data-music-cancel="${job.id}">取消</button>` : ""}
        ${["failed", "cancelled", "interrupted"].includes(job.status) ? `<button class="button secondary" type="button" data-music-resume="${job.id}">重新送出</button>` : ""}
        <button class="button ghost" type="button" data-music-caption="${job.id}">查看提示詞</button>
      </div>
      <pre class="job-recipe hidden" data-music-caption-panel="${job.id}">${escapeHtml(job.caption || "")}${job.mode === "song" ? `\n\nLyrics:\n${escapeHtml(job.lyrics || "")}` : ""}</pre>
    </article>`;
  }).join("") : '<div class="empty-state">尚無音樂工作</div>';
  H3AudioWorkspace.patchHistory($("#musicJobList"), markup, "music");
}

async function copyGuideCode(key) {
  const target = { base_schema: "guideCodeBase", camera_example: "guideCodeCamera", dialogue_example: "guideCodeDialogue" }[key.replaceAll("-", "_")];
  if (!target) return;
  await navigator.clipboard.writeText($(`#${target}`).textContent);
  toast("指南範例已複製");
}

function updateInstallerButton() {
  const accepted = $("#acceptH3License").checked && $("#confirmH3Territory").checked;
  const active = ["starting", "running", "cancelling"].includes(lastInstallerStatus);
  const ready = Boolean(installerPreflightData?.ready_to_install);
  $("#installLocalEngine").disabled = !accepted || !ready || active;
  $("#installLocalEngine").textContent = installerPreflightData?.installed
    ? "套用此本機引擎"
    : installerPreflightData?.environment_repair_required ? "修復這台電腦的引擎環境" : "開始一鍵安裝";
}

function renderInstallerPreflight(data) {
  installerPreflightData = data;
  const panel = $("#installerPreflight");
  const lines = [];
  lines.push(`GPU：${data.gpu ? `${data.gpu.name} · ${data.gpu.vram_gb} GB VRAM` : "未偵測到 NVIDIA GPU"}`);
  lines.push(`記憶體：${data.ram_gb ?? "未知"} GB · 可用磁碟：${data.disk_free_gb} GiB`);
  const customNodes = data.custom_nodes || [];
  lines.push(`本次還需要：約 ${data.required_gb} GiB · 模型完成：${data.models.filter(item => item.ready).length} / ${data.models.length} · 加速節點：${customNodes.filter(item => item.ready).length} / ${customNodes.length}`);
  if (data.environment?.ready) lines.push(`✓ Python 環境可在這台電腦執行：${data.environment.executable}`);
  else if (data.environment_repair_required) lines.push("需要修復：偵測到從其他電腦複製來的 Python 環境；只會重建 .venv，不會刪除模型或生成檔。");
  if (data.installed) lines.push("✓ 這個資料夾已具備完整的 H3 本機引擎，可直接套用。");
  for (const warning of data.warnings || []) lines.push(`注意：${warning}`);
  for (const issue of data.issues || []) lines.push(`錯誤：${issue}`);
  panel.textContent = lines.join("\n");
  panel.className = `installer-preflight ${data.issues?.length ? "error" : "ready"}`;
  updateInstallerButton();
}

async function runInstallerPreflight() {
  const button = $("#checkLocalEngine");
  button.disabled = true;
  button.textContent = "檢查中...";
  try {
    const target = $("#connectionComfyDir").value.trim();
    const data = await api(`/api/engine-installer/preflight?comfy_dir=${encodeURIComponent(target)}`);
    renderInstallerPreflight(data);
    return data;
  } catch (error) {
    installerPreflightData = null;
    $("#installerPreflight").textContent = error.message;
    $("#installerPreflight").className = "installer-preflight error";
    updateInstallerButton();
    throw error;
  } finally {
    button.disabled = false;
    button.textContent = "檢查這台電腦";
  }
}

function renderInstallerStatus(data) {
  const previous = lastInstallerStatus;
  lastInstallerStatus = data.status || "idle";
  const active = ["starting", "running", "cancelling"].includes(lastInstallerStatus);
  const showProgress = lastInstallerStatus !== "idle";
  $("#installerProgress").classList.toggle("hidden", !showProgress);
  $("#installerStep").textContent = data.step || "準備安裝";
  const progress = Math.max(0, Math.min(100, Number(data.progress) || 0));
  $("#installerPercent").textContent = `${progress}%`;
  $("#installerProgressBar").style.width = `${progress}%`;
  $("#installerError").textContent = data.error || "";
  $("#installerError").classList.toggle("hidden", !data.error);
  $("#installerLogs").textContent = (data.logs || []).join("\n");
  $("#cancelLocalEngine").classList.toggle("hidden", !active);
  $("#connectionComfyDir").disabled = active;
  updateInstallerButton();
  if (lastInstallerStatus === "completed" && previous !== "completed") {
    toast("本機引擎已安裝完成並套用");
    loadConnectionSettings().then(checkStatus).catch(error => console.warn(error));
  }
}

async function loadInstallerStatus() {
  if (installerStatusLoading) return;
  installerStatusLoading = true;
  try {
    const data = await api("/api/engine-installer/status");
    renderInstallerStatus(data);
    return data;
  } finally { installerStatusLoading = false; }
}

function closeModelUpdates() {
  modelUpdateDismissedThisSession = true;
  $("#modelUpdateModal").classList.add("hidden");
}

function renderModelUpdate(data, autoPrompt = false) {
  modelUpdateData = data;
  const installer = data.installer || {};
  const currentStatus = installer.status || "idle";
  const active = ["starting", "running", "cancelling"].includes(currentStatus);
  const failed = currentStatus === "failed";
  const state = $("#modelUpdateState");
  let stateClass = "ready";
  let icon = "✓";
  let title = "模型已是目前版本";
  let detail = data.version ? `版本 ${data.version}` : "沒有待處理的模型更新";
  if (!data.supported) {
    stateClass = "unavailable";
    icon = "!";
    title = "這台工作站無法直接更新模型";
    detail = data.unavailable_reason || "請先設定本機 ComfyUI。";
  } else if (active) {
    stateClass = "available";
    icon = "↓";
    title = "模型正在更新";
    detail = installer.step || `正在安裝版本 ${data.version}`;
  } else if (failed) {
    stateClass = "failed";
    icon = "!";
    title = "模型更新未完成";
    detail = installer.error || "可查看紀錄後重新執行更新。";
  } else if (data.update_available) {
    stateClass = "available";
    icon = "↑";
    title = data.skipped ? "這個版本已設為略過" : data.deferred ? "這個版本已延後提醒" : "發現可用的模型更新";
    detail = data.skipped
      ? "仍可在這裡手動立即更新。"
      : data.deferred ? `下次提醒：${new Date(data.remind_after).toLocaleString("zh-TW")}` : "由你決定是否下載；不會強制更新。";
  }
  state.className = `model-update-state ${stateClass}`;
  $(".model-update-icon", state).textContent = icon;
  $("#modelUpdateStateTitle").textContent = title;
  $("#modelUpdateStateDetail").textContent = detail;

  $("#modelUpdateToolbarDot").classList.toggle("hidden", !data.update_available);
  $("#modelUpdateToolbarText").textContent = data.update_available ? "有模型更新" : "模型版本";
  $("#modelUpdateRelease").classList.toggle("hidden", !data.version);
  $("#modelUpdateChannel").textContent = String(data.channel || "stable").toUpperCase();
  $("#modelUpdateReleaseTitle").textContent = data.title || "MiniMax H3 模型";
  $("#modelUpdateVersion").textContent = data.version || "—";
  $("#modelUpdatePublished").textContent = data.published_at ? `發布：${data.published_at}` : "";
  $("#modelUpdateSummary").textContent = data.summary || "";
  $("#modelUpdateChanges").innerHTML = (data.changes || []).map(item => `<li>${escapeHtml(item)}</li>`).join("");
  $("#modelUpdateDownloadSize").textContent = data.update_available ? `${data.required_gb} GiB` : "0 GiB";
  $("#modelUpdateDiskFree").textContent = data.disk_free_gb == null ? "遠端管理" : `${data.disk_free_gb} GiB`;
  const modelCount = data.total_files ? `${data.ready_files} / ${data.total_files}` : "—";
  const nodeCount = data.total_custom_nodes ? ` · 節點 ${data.ready_custom_nodes} / ${data.total_custom_nodes}` : "";
  $("#modelUpdateFileCount").textContent = modelCount + nodeCount;
  $("#modelUpdateVram").textContent = data.recommended_vram_gb ? `${data.recommended_vram_gb} GB` : "依版本說明";

  const showProgress = active || ["completed", "failed", "cancelled", "interrupted"].includes(currentStatus);
  $("#modelUpdateProgress").classList.toggle("hidden", !showProgress);
  const progress = Math.max(0, Math.min(100, Number(installer.progress) || 0));
  $("#modelUpdateStep").textContent = installer.step || "準備更新";
  $("#modelUpdatePercent").textContent = `${progress}%`;
  $("#modelUpdateProgressBar").style.width = `${progress}%`;
  $("#modelUpdateError").textContent = installer.error || "";
  $("#modelUpdateError").classList.toggle("hidden", !installer.error);
  $("#modelUpdateLogs").textContent = (installer.logs || []).join("\n");

  $("#cancelModelUpdate").classList.toggle("hidden", !active);
  $("#startModelUpdate").classList.toggle("hidden", !data.supported || !data.update_available || active);
  $("#skipModelUpdate").classList.toggle("hidden", !data.supported || !data.update_available || active);
  $("#remindModelUpdate").classList.toggle("hidden", !data.supported || !data.update_available || active);
  if (currentStatus === "completed" && lastModelUpdateStatus !== "completed") {
    toast(`模型 ${data.version} 更新完成`);
    checkStatus().catch(error => console.warn(error));
  }
  lastModelUpdateStatus = currentStatus;
  if (autoPrompt && data.should_prompt && !modelUpdateDismissedThisSession) {
    $("#modelUpdateModal").classList.remove("hidden");
  }
}

async function loadModelUpdateStatus(autoPrompt = false) {
  if (modelUpdateLoading) return;
  modelUpdateLoading = true;
  try {
    const data = await api("/api/model-updates");
    renderModelUpdate(data, autoPrompt);
    return data;
  } finally { modelUpdateLoading = false; }
}

async function openModelUpdates() {
  modelUpdateDismissedThisSession = false;
  $("#modelUpdateModal").classList.remove("hidden");
  $("#modelUpdateState").className = "model-update-state checking";
  $("#modelUpdateStateTitle").textContent = "正在檢查模型版本...";
  $("#modelUpdateStateDetail").textContent = "比對版本清單與本機檔案";
  await loadModelUpdateStatus(false);
}

async function setModelUpdatePreference(action) {
  const data = await api("/api/model-updates/preference", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, hours: 24 }),
  });
  renderModelUpdate(data);
  closeModelUpdates();
  toast(action === "skip" ? `已略過模型版本 ${data.version}` : "將於明天再次提醒");
}

function chooseFiles(accept, multiple = false) {
  return new Promise(resolve => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = accept;
    input.multiple = multiple;
    input.addEventListener("change", () => resolve([...input.files]));
    input.click();
  });
}

async function uploadFile(file, kind) {
  const form = new FormData();
  form.append("kind", kind);
  form.append("file", file);
  toast(`正在匯入 ${file.name}...`);
  const asset = await api("/api/assets", { method: "POST", body: form });
  if (asset.transparency_filled) toast(`${file.name} 的透明區域已自動填入螢光綠。`);
  return asset;
}

function fileExtension(file) {
  const name = String(file?.name || "").toLowerCase();
  return name.includes(".") ? name.slice(name.lastIndexOf(".")) : "";
}

function acceptsReferenceFile(file, kind) {
  const extension = fileExtension(file);
  if (kind === "images") return file.type.startsWith("image/") || [".png", ".jpg", ".jpeg", ".webp", ".bmp"].includes(extension);
  if (kind === "video") return file.type.startsWith("video/") || [".mp4", ".mov", ".webm", ".mkv", ".avi"].includes(extension);
  return file.type.startsWith("audio/") || file.type.startsWith("video/") || [".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".mp4", ".mov", ".webm"].includes(extension);
}

async function addReferenceFiles(item, kind, files) {
  const accepted = [...files].filter(file => acceptsReferenceFile(file, kind));
  if (!accepted.length) throw new Error(kind === "images" ? "請拖入圖片檔案。" : kind === "video" ? "請拖入影片檔案。" : "請拖入聲音或含聲音的影片檔案。");
  if (kind === "images") {
    if ((state.mode === "popup_panel" && item.id === "popup-background") || (state.mode === "mg_animation" && item.id === "mg-background")) {
      item.images = [await uploadFile(accepted[0], "popup-panel-image")];
      return;
    }
    const remaining = Math.max(0, 9 - item.images.length);
    if (!remaining) throw new Error("這組素材已經有 9 張圖片。")
    for (const file of accepted.slice(0, remaining)) item.images.push(await uploadFile(file, "reference-image"));
    if (accepted.length > remaining) toast(`只加入前 ${remaining} 張；每組素材最多 9 張圖片。`, true);
  } else if (kind === "video") {
    item.video = await uploadFile(accepted[0], "reference-video");
  } else {
    item.audio = await uploadFile(accepted[0], "reference-audio");
  }
}

let loraCatalog = null;
let loraCatalogMessage = "先把 H3 相容的 .safetensors 放入運算引擎的 models/loras/h3studio_custom 資料夾（可自行建立），再按重新掃描。";
const loraPickers = {quick: "", sf: ""};

function loraItems(scope) {
  if (scope === "sf") {
    const project = activeShortFilmProject();
    if (!project) return [];
    return project.custom_loras ||= [];
  }
  return state.customLoras ||= [];
}

function loraSelectionContext(scope) {
  return {family:scope === "sf" ? "ref2va" : state.mode ? ["r2v", "replace", "popup_panel", "mg_animation"].includes(state.mode) ? "ref2va" : "fl2va" : null, sourceVideo:scope === "quick" && state.mode === "replace"};
}

function loraUnavailableReason(scope, name) {
  return H3LoraHelp.selectionReason(H3LoraHelp.item(loraCatalog, name), loraSelectionContext(scope));
}

function renderLoraPanels() {
  for (const [scope, id] of [["quick", "quickLoraPanel"], ["sf", "sfLoraPanel"]]) {
    const panel = $(`#${id}`);
    if (!panel) continue;
    const model = scope === "sf" ? activeShortFilmProject()?.video_model : $("#videoModel")?.value;
    if (["fasth3_omni_nvfp4", "pika_h3_flex", "h3_ref_patch", "freevideo_vdn_h3", "dmad_h3_8step"].includes(model)) {
      panel.innerHTML = '<p class="field-help">所選模型使用專用生成流程，暫不疊加自訂 LoRA；原本選擇已保留，切回 H3 可繼續使用。</p>';
      continue;
    }
    const open = $("details", panel)?.open || false;
    const rows = loraItems(scope);
    const choices = H3LoraHelp.choices(loraCatalog);
    const unusedNames = choices.map(item => item.name).filter(name => !rows.some(row => row.name === name));
    const option = (name, selected) => { const item = H3LoraHelp.item(loraCatalog, name), reason = loraUnavailableReason(scope, name); return `<option value="${escapeHtml(name)}" ${selected ? "selected" : ""} ${reason ? "disabled" : ""}>${escapeHtml(H3LoraHelp.label(item))}${reason ? `（${escapeHtml(reason)}）` : ""}</option>`; };
    panel.innerHTML = `<details class="advanced" ${open ? "open" : ""}>
      <summary>自訂 LoRA · ${rows.filter(row => row.enabled !== false && Number(row.strength) !== 0).length} 個啟用${scope === "sf" ? " · 全片共用" : ""}</summary>
      <p class="field-help">${escapeHtml(loraCatalogMessage)}</p>
      <p class="field-help">FL2VA 用於文生／首尾；Ref2VA 用於多模態／角色替換。選擇已登錄模型時會填入適用類型，作者未明確區分的項目請自行確認。已啟用且必需的觸發詞會於生成時加入；選用的創作要求可自行填寫。內建加速 LoRA 由「生成品質」管理。</p>
      ${rows.map((row, index) => {
        const names = [...new Set([row.name, ...choices.map(item => item.name)].filter(Boolean))];
        return `<div class="form-grid three" data-lora-row="${index}">
          <label>LoRA 檔案<select data-lora-field="name">${names.map(name => option(name, row.name === name)).join("")}</select></label>
          <label>強度（0＝略過）<input data-lora-field="strength" type="number" min="0" max="2" step="0.05" value="${escapeHtml(row.strength ?? 0.5)}"></label>
          <label>適用模型<select data-lora-field="family">${[["both","FL2VA + Ref2VA"],["fl2va","僅 FL2VA"],["ref2va","僅 Ref2VA"]].map(([value,label]) => `<option value="${value}" ${(row.family || "both") === value ? "selected" : ""}>${label}</option>`).join("")}</select></label>
          <label class="check-option"><input data-lora-field="enabled" type="checkbox" ${row.enabled !== false ? "checked" : ""}>啟用</label>
          <button type="button" class="secondary-button" data-lora-remove="${index}">移除設定</button>
          <div class="lora-selection-help">${H3LoraHelp.html(H3LoraHelp.item(loraCatalog, row.name))}</div>
          ${loraCatalog && row.enabled !== false && Number(row.strength) > 0 && loraUnavailableReason(scope, row.name) ? `<p class="lora-selection-help field-help error">${escapeHtml(loraUnavailableReason(scope, row.name))} 已保留設定，可自行停用或移除。</p>` : ""}
        </div>`;
      }).join("")}
      <div class="lora-picker-row"><label>選擇要加入的 LoRA<select data-lora-picker><option value="">請選擇 LoRA</option>${unusedNames.map(name=>option(name, loraPickers[scope] === name)).join("")}</select></label>
      <button type="button" class="secondary-button" data-lora-add ${rows.length >= 4 || !unusedNames.includes(loraPickers[scope]) || loraUnavailableReason(scope, loraPickers[scope]) ? "disabled" : ""}>＋ 加入所選 LoRA（最多 4 個）</button><button type="button" class="secondary-button" data-lora-refresh>重新掃描引擎 LoRA</button></div>
      ${choices.length ? `<details class="lora-catalog"><summary>查看全部 ${choices.length} 個 LoRA 的用途、安裝狀態與來源</summary><p class="field-help">推薦項目未安裝時會保留在選單；請查看來源，安裝到運算引擎後重新掃描。新加入的項目使用初始強度，可自由調整。</p><div class="lora-catalog-list">${choices.map(item=>H3LoraHelp.html(item)).join("")}</div></details>` : ""}
      <p class="field-help">預設不載入自訂 LoRA。依清單順序疊加；強度與疊加效果需小片段實測。遠端模式的檔案須由 GPU 主機管理者放置，這裡不會把本機檔案傳到遠端。</p>
    </details>`;
  }
  renderBuiltinLoraHelp();
}

function renderBuiltinLoraHelp() {
  for (const id of ["qualityBuiltinLoraHelp", "sfBuiltinLoraHelp"]) {
    const container = $(`#${id}`);
    if (!container) continue;
    const model = id === "sfBuiltinLoraHelp" ? activeShortFilmProject()?.video_model : $("#videoModel")?.value;
    if (["fasth3_omni_nvfp4", "pika_h3_flex", "h3_ref_patch", "freevideo_vdn_h3", "dmad_h3_8step"].includes(model)) { container.innerHTML = "所選模型使用專用生成流程，不另載入 H3 Turbo LoRA。"; continue; }
    const items = loraCatalog?.builtin_items || [];
    container.innerHTML = items.length
      ? `<details class="lora-catalog"><summary>生成品質的內建加速 LoRA · ${items.length} 個版本</summary><p>由「生成品質」選項管理，無須在自訂 LoRA 重複加入。</p><div class="lora-catalog-list">${items.map(item=>H3LoraHelp.html(item)).join("")}</div></details>`
      : "內建加速 LoRA 由生成品質管理；在自訂 LoRA 按「重新掃描」可查看各版本的用途與來源。";
  }
}

function bindLoraPanels() {
  for (const [scope, id] of [["quick", "quickLoraPanel"], ["sf", "sfLoraPanel"]]) {
    const panel = $(`#${id}`);
    const save = () => {
      if (scope === "sf") {
        const project = activeShortFilmProject();
        if (project?.scenes) invalidateShortFilmRenders(project);
        scheduleShortFilmSave();
      }
      else persistForm();
    };
    panel.addEventListener("change", event => {
      if (event.target.hasAttribute("data-lora-picker")) {
        loraPickers[scope] = event.target.value;
        renderLoraPanels();
        return;
      }
      const field = event.target.dataset.loraField;
      if (!field) return;
      const row = loraItems(scope)[Number(event.target.closest("[data-lora-row]").dataset.loraRow)];
      if (!row) return;
      if (field === "name" && loraItems(scope).some(other => other !== row && other.name === event.target.value)) {
        toast("同一個 LoRA 不可重複加入。", true);
        renderLoraPanels();
        return;
      }
      if (field === "name" && event.target.value !== row.name && loraUnavailableReason(scope, event.target.value)) {
        toast(loraUnavailableReason(scope, event.target.value), true);
        renderLoraPanels();
        return;
      }
      row[field] = field === "enabled" ? event.target.checked : field === "strength" ? Number(event.target.value) : event.target.value;
      if (field === "name") {
        const family = H3LoraHelp.family(H3LoraHelp.item(loraCatalog, row.name));
        if (family) row.family = family;
      }
      save();
      renderLoraPanels();
    });
    panel.addEventListener("click", async event => {
      const button = event.target.closest("button");
      if (!button) return;
      if (button.hasAttribute("data-lora-refresh")) {
        button.disabled = true;
        try {
          loraCatalog = H3LoraHelp.catalog(await api("/api/loras"));
          loraCatalogMessage = `${loraCatalog.mode === "remote" ? "遠端引擎" : "本機引擎"} · ${loraCatalog.folder} · 找到 ${loraCatalog.names.length} 個非內建 Turbo 檔案。`;
        } catch (error) {
          loraCatalogMessage = error.message;
        }
      } else if (button.hasAttribute("data-lora-add")) {
        const name = loraPickers[scope];
        if (name && (loraCatalog?.names || []).includes(name) && !loraUnavailableReason(scope, name) && !loraItems(scope).some(row => row.name === name) && loraItems(scope).length < 4) {
          const metadata = H3LoraHelp.item(loraCatalog, name);
          loraItems(scope).push({name, strength: metadata.default_strength, family: H3LoraHelp.family(metadata) || loraSelectionContext(scope).family || "both", enabled: true});
          loraPickers[scope] = "";
          save();
        }
      } else if (button.hasAttribute("data-lora-remove")) {
        loraItems(scope).splice(Number(button.dataset.loraRemove), 1);
        save();
      }
      renderLoraPanels();
    });
  }
}

function randomVideoSeed(previous = null) {
  const seed = Math.floor(Math.random() * Number.MAX_SAFE_INTEGER);
  return previous !== null && seed === Number(previous) ? (seed + 1) % Number.MAX_SAFE_INTEGER : seed;
}

function setVideoSeedAuto(enabled, persist = true) {
  $("#videoSeedAuto").setAttribute("aria-pressed", String(enabled));
  $("#seed").readOnly = enabled;
  $("#randomSeed").disabled = enabled;
  $("#videoSeedHelp").textContent = enabled
    ? "每次生成前自動換新 Seed，欄位保留本次使用值。"
    : "每次沿用此 Seed；可手動輸入或按 ↻ 更換。";
  if (persist) localStorage.setItem("h3studio-video-seed-auto-v1", String(enabled));
}

function currentSettings() {
  const model = $("#videoModel")?.value || "h3";
  const freevideoQuality = $("#freevideoQuality")?.value || "medium";
  const fixed = { fasth3_omni_nvfp4: { steps: 8, scheduler: "simple" }, pika_h3_flex: { steps: 6, scheduler: "manual" }, h3_ref_patch: { steps: 20, scheduler: "simple" }, freevideo_vdn_h3: { steps: ({ fast: 2, light: 8, medium: 8, high: 16, max: 20 })[freevideoQuality] || 8, scheduler: "simple" }, dmad_h3_8step: { steps: 8, scheduler: "simple" } }[model];
  return {
    video_model: model,
    freevideo_quality: freevideoQuality,
    ...(model === "freevideo_vdn_h3" && $("#freevideoPreviewFirst")?.checked === true ? { freevideo_preview_first: true } : {}),
    custom_loras: fixed ? [] : state.customLoras || [],
    aspect_ratio: $("#aspectRatio").value,
    megapixels: Number($("#megapixels").value),
    duration: Number($("#duration").value),
    retime_duration: $("#retimeEnabled").checked ? Number($("#retimeDuration").value) : null,
    export_frames: $("#exportFrames").checked,
    seed: Number($("#seed").value),
    steps: fixed ? fixed.steps : Number($("#steps").value),
    scheduler: fixed ? fixed.scheduler : $("#scheduler").value,
    ref_image_size: fixed ? "match" : $("#refImageSize").value,
    quality_mode: fixed ? "native" : $("#qualityMode").value,
    video_vae: ["freevideo_vdn_h3", "dmad_h3_8step"].includes(model) ? "auto" : $("#videoVae").value || "auto",
    memory_optimization: fixed ? false : $("#memoryOptimization").checked,
    keyframe_fit: $("#keyframeFit").value,
    motion_profile: $("#motionProfile").value,
    motion_intensity: Number($("#motionIntensity").value),
    physics_style: $("#physicsStyle").value,
    camera_response: $("#cameraResponse").value,
    prompt: $("#prompt").value.trim(),
    translate_directions: $("#translateDirections").checked !== false,
    job_name: $("#jobName").value.trim(),
  };
}

function persistForm() {
  state.form = { ...currentSettings(), freevideo_preview_first: $("#freevideoPreviewFirst")?.checked === true, native_scheduler_version: 1 };
  saveState();
}

function restoreForm() {
  const form = state.form || {};
  state.customLoras = structuredClone(form.custom_loras || []);
  renderLoraPanels();
  for (const [id, value] of Object.entries({
    videoModel: form.video_model || "h3",
    aspectRatio: form.aspect_ratio,
    megapixels: form.megapixels,
    duration: form.duration,
    seed: form.seed,
    steps: form.steps,
    scheduler: form.scheduler === "beta" && !form.native_scheduler_version
      && (form.quality_mode || "native") === "native" && isReferenceMode() ? "simple" : form.scheduler,
    refImageSize: form.ref_image_size,
    qualityMode: form.quality_mode || "native",
    freevideoQuality: form.freevideo_quality || "medium",
    videoVae: ["auto", "int8", "fp16"].includes(form.video_vae) ? form.video_vae : "auto",
    keyframeFit: form.keyframe_fit || "contain",
    motionProfile: form.motion_profile,
    motionIntensity: form.motion_intensity,
    physicsStyle: form.physics_style,
    cameraResponse: form.camera_response,
    prompt: form.prompt,
    jobName: form.job_name,
  })) {
    if (id === "videoModel" && !["h3", "fasth3_omni_nvfp4", "pika_h3_flex", "h3_ref_patch", "freevideo_vdn_h3", "dmad_h3_8step"].includes(value) && !Array.from($("#videoModel").options).some(option => option.value === String(value))) {
      $("#videoModel").add(new Option(`不支援的影片模型：${String(value)}`, String(value)));
    }
    if (value !== undefined && $(`#${id}`)) $(`#${id}`).value = value;
  }
  const hasRetime = Number.isFinite(Number(form.retime_duration)) && Number(form.retime_duration) > 0;
  $("#translateDirections").checked = form.translate_directions !== false;
  $("#retimeEnabled").checked = hasRetime;
  if (hasRetime) $("#retimeDuration").value = form.retime_duration;
  $("#retimeDuration").disabled = !hasRetime;
  $("#exportFrames").checked = form.export_frames === true;
  if ($("#freevideoPreviewFirst")) $("#freevideoPreviewFirst").checked = form.freevideo_preview_first === true;
  // Existing drafts retain their old graph; only a fresh form opts in by default.
  $("#memoryOptimization").checked = state.form ? form.memory_optimization === true : true;
}

function dimensions(megapixels = $("#megapixels").value, aspectRatio = $("#aspectRatio").value) {
  const presets = { "0.4": [864, 480], "0.7": [1152, 640], "0.9": [1280, 736], "0.98": [1344, 768] };
  const preset = presets[megapixels];
  if (preset && aspectRatio === "16:9") return preset;
  if (preset && aspectRatio === "9:16") return [preset[1], preset[0]];
  const [left, right] = aspectRatio.split(":").map(Number);
  const ratio = left / right;
  const pixels = Number(megapixels) * 1_000_000;
  const rawWidth = Math.sqrt(pixels * ratio);
  const rawHeight = pixels / rawWidth;
  return [Math.max(32, Math.round(rawWidth / 32) * 32), Math.max(32, Math.round(rawHeight / 32) * 32)];
}

function updateKeyframeLayout() {
  const [width, height] = dimensions();
  const pair = $("#keyframePanel .upload-pair");
  pair.style.setProperty("--keyframe-aspect", `${width} / ${height}`);
  pair.classList.toggle("portrait", height > width);
  const [title, description] = keyframeFitHints[$("#keyframeFit").value] || keyframeFitHints.contain;
  $("#keyframeFitHint").innerHTML = `<strong>${title}</strong><span>${description}</span>`;
}

function actualDuration() {
  let frames = Math.max(5, Math.round(Math.max(5, Math.min(15, Number($("#duration").value) || 5)) * 24));
  while (frames % 17 !== 5) frames += 1;
  return frames / 24;
}

function isReferenceMode(mode = state.mode) {
  return ["r2v", "replace", "popup_panel", "mg_animation"].includes(mode);
}

const flOnlyQualityModes = new Set(["turbo_fast", "turbo_quality", "turbo_audio", "turbo_sla", "sparse_experimental", "turbo_fast_v13", "turbo_quality_v11"]);
const refOnlyQualityModes = new Set(["turbo_ref_quality", "turbo_ref_fast_v10", "turbo_ref_quality_v11"]);

function qualityModeCompatible(qualityMode, referenceMode) {
  return !(referenceMode ? flOnlyQualityModes : refOnlyQualityModes).has(qualityMode);
}

function videoModelSelectionError(selection, mode = null, freevideoQuality = null) {
  selection ||= "h3";
  if (!["h3", "fasth3_omni_nvfp4", "pika_h3_flex", "h3_ref_patch", "freevideo_vdn_h3", "dmad_h3_8step"].includes(selection)) return "這份設定使用尚未支援的影片模型；原模型選擇已保留，請明確選擇清單中的模型後再生成。";
  if (selection === "dmad_h3_8step" && mode) {
    if (mode !== "t2v") return "DMAD H3 僅支援文字生影片。請切換生成方式或選擇支援目前素材的模型。";
    if ((state.storyboards || []).some(shot => shot.image)) return "DMAD H3 支援文字分鏡。這份分鏡有圖片，請移除分鏡圖或切換影片模型。";
  }
  if (selection === "h3_ref_patch" && mode && !["r2v", "replace", "popup_panel", "mg_animation"].includes(mode)) return "Ref Patch 僅支援多模態參考、角色替換、面板與 MG；原選擇已保留，請切換生成方式或影片模型。";
  if (selection === "freevideo_vdn_h3" && mode) {
    const referenceImagesAllowed = ["r2v", "mg_animation"].includes(mode);
    const unsupported = (state.storyboards || []).some(shot => shot.image && (!referenceImagesAllowed || shot.guideMode === "exact"));
    if (unsupported) return "FreeVideo 不支援分鏡圖片精確錨定；原分鏡設定已保留。請切回 H3，或在多模態參考模式將圖片用途改為構圖參考後重新檢查。";
  }
  if (!videoModelSupported) return selection === "h3" ? "" : "所選模型需要新版 Studio；請等工作完成後重新啟動 Studio，再重新檢查。";
  const profile = videoModelProfiles.find(item => item.id === selection);
  if (!profile) return "目前主機未提供所選影片模型；選擇已保留，請檢查模型設定。";
  if (!profile.ready) return profile.error || "所選影片模型尚未就緒，請先在 GPU 主機安裝模型並確認顯卡支援。";
  if (selection === "freevideo_vdn_h3" && (freevideoQuality ?? (mode && $("#freevideoQuality")?.value)) === "fast" && profile.freevideo_fast_supported !== true) return freevideoFastSelectionError("fast");
  if (selection === "dmad_h3_8step" && mode === "t2v" && Math.round(Number($("#duration").value) * 24) > 124 && profile.dmad_h3_long_duration_supported !== true) return "目前引擎的 DMAD H3 支援 5 秒；更長的影片需要作者的記憶體最佳化節點。請將原片長度調為 5 秒或切換影片模型。";
  if (mode && profile.mode_ready && profile.mode_ready[mode] !== true) return profile.error || "所選影片模型的此生成方式尚未就緒。";
  if (mode && Array.isArray(profile.modes) && !profile.modes.includes(mode)) return "所選影片模型尚未驗證此生成方式，請切換 H3。";
  return "";
}

function videoModelHint(selection) {
  const error = videoModelSelectionError(selection);
  if (!error && selection === "freevideo_vdn_h3") return "FreeVideo／VDN-H3 已就緒；自動管理顯存與解碼。多模態參考仍屬實驗，角色外觀、聲線與嘴型需檢查生成結果。";
  if (!error && selection === "dmad_h3_8step") return "DMAD H3 已就緒。支援文字生影片，採用固定 8 步與 FP16 解碼。";
  return error || ({ h3: "使用原有 H3，可選擇原生品質或 Turbo；各項 H3 設定會保留。", fasth3_omni_nvfp4: "FastH3-Omni NVFP4 已就緒 · 試用；固定 8 步，不疊加 H3 Turbo、額外 LoRA 或 H3 省顯存。速度與畫質依鏡頭而定。", pika_h3_flex: "Pika H3 Flex 已就緒；固定 6 步及作者專用時間表，不疊加其他 LoRA 或省顯存 patch。建議先以短片比較人物與動作。", h3_ref_patch: "實驗性 FL2VA + Ref Patch 已就緒；限多模態參考方式，固定原生 20 步，暫不疊加 Turbo、自訂 LoRA 或省顯存 patch。" }[selection || "h3"] || "");
}

function syncVideoModelStatus() {
  if ($("#videoModelHint")) $("#videoModelHint").textContent = videoModelSelectionError($("#videoModel")?.value || "h3", state.mode) || videoModelHint($("#videoModel")?.value || "h3");
  const project = activeShortFilmProject();
  if (project && $("#sfVideoModelHint")) $("#sfVideoModelHint").textContent = videoModelSelectionError(project.video_model || "h3", null, project.freevideo_quality) || videoModelHint(project.video_model || "h3");
}

function rememberH3ModelSettings() {
  state.h3ModelSettings = { quality_mode: $("#qualityMode").value, steps: Number($("#steps").value),
    scheduler: $("#scheduler").value, ref_image_size: $("#refImageSize").value,
    video_vae: $("#videoVae").value || "auto",
    memory_optimization: $("#memoryOptimization").checked, custom_loras: structuredClone(state.customLoras || []) };
}

function changeVideoModel() {
  const selected = $("#videoModel").value || "h3";
  const previous = state.form?.video_model || "h3";
  if (previous === "h3" && selected !== "h3") {
    rememberH3ModelSettings();
  } else if (selected === "h3" && previous !== "h3") {
    const saved = state.h3ModelSettings || {};
    $("#qualityMode").value = saved.quality_mode || "native";
    $("#steps").value = saved.steps || 20;
    $("#scheduler").value = saved.scheduler || "simple";
    $("#refImageSize").value = saved.ref_image_size || "match";
    $("#videoVae").value = saved.video_vae || "auto";
    $("#memoryOptimization").checked = saved.memory_optimization === true;
    state.customLoras = structuredClone(saved.custom_loras || state.customLoras || []);
  }
  syncVideoModelStatus();
  renderLoraPanels();
  renderStoryboards();
  updateSummary();
}

function referenceTurboResolutionWarning(width, height) {
  return width * height > 960 * 544
    ? `目前 ${width} × ${height} 的像素量高於作者 960 × 544 範例；建議先以 0.4MP、5 秒確認動態品質。`
    : "";
}

function turboProfile(width, height, qualityMode = $("#qualityMode").value, referenceMode = isReferenceMode()) {
  const updated = {
    turbo_fast_v13: { key: "fl2v_768_fast_v13", steps: 4, title: "FL2VA Turbo v1.3 768p · 4 steps", hint: "FL2VA 新版 4 步權重；鎖定 Euler、simple、Shift 6/3。新版畫質與動態仍需依鏡頭比較。" },
    turbo_quality_v11: { key: "fl2v_768_quality_v11", steps: 8, title: "FL2VA Turbo v1.1 768p · 8 steps", hint: "FL2VA 新版 8 步權重；鎖定 Euler、simple、Shift 6/3。保留舊版可切換比較。" },
    turbo_ref_fast_v10: { key: "ref2v_768_fast_v10", steps: 4, title: "Ref2VA Turbo v1.0 768p · 4 steps", hint: "僅限 Ref2VA 參考生成；鎖定 Euler、simple、Shift 12/3、match 與 LoRA 強度 1.0。建議先以短片確認動態。" },
    turbo_ref_quality_v11: { key: "ref2v_768_quality_v11", steps: 8, title: "Ref2VA Turbo v1.1 768p · 8 steps", hint: "僅限 Ref2VA 參考生成；鎖定 Euler、simple、Shift 12/3、match 與 LoRA 強度 1.0。新版不保證改善所有臉部或畫風。" },
  }[qualityMode];
  if (updated) return updated;
  if (qualityMode === "turbo_ref_quality") return {
    key: "ref2v_768_quality_v10",
    steps: 8,
    title: "Ref2VA Turbo v1.0 · 8 steps 品質比較",
    hint: "僅限多模態／角色替換等 Ref2VA 鏡頭。用於比較參考品質，並非比現有 4 步更快；鎖定 Euler、simple、Shift 12/3、match 與 LoRA 強度 1.0。",
  };
  if (qualityMode === "turbo_audio") return {
    key: "fl2v_768_audio_v12",
    steps: 4,
    title: "FL2VA Turbo v1.2 768p · 4 steps 聲音改善",
    hint: "僅限 FL2VA；主要改善聲音穩定度，步數相同不代表更快。鎖定 Euler、simple 與 Shift 6/3。",
  };
  if (qualityMode === "turbo_sla") return {
    key: "fl2v_768_sla",
    steps: 4,
    title: "實驗性 Turbo-SLA · 4 steps",
    hint: "僅限 FL2VA，使用 SLA 專用 LoRA、原生稀疏注意力 keep 15% 與 Shift 6/3；不疊加原版稀疏節點。建議先用首尾幀、5 秒比較速度與畫質；可能改變動態與細節，不保證加速。",
  };
  if (referenceMode) return {
    key: "ref2v_544",
    steps: 4,
    title: "Ref2VA Turbo v0.1 · 4 步快速預覽",
    hint: "使用 544p（約 0.5MP）訓練的 4 步預覽模型；細密動態可能出現重影或雜點。鎖定 Euler、simple、Shift 12/3、match 與 LoRA 強度 1.0。" + referenceTurboResolutionWarning(width, height),
  };
  if (qualityMode === "turbo_fast" || qualityMode === "sparse_experimental") return {
    key: "fl2v_768_fast_v11",
    steps: 4,
    title: qualityMode === "sparse_experimental" ? "實驗性稀疏加速 · 4 steps" : "FL2VA Turbo v1.1 768p · 4 steps",
    hint: qualityMode === "sparse_experimental"
      ? "使用 v1.1 768p LoRA、H3 記憶體最佳化與 30% 稀疏注意力；速度與品質會依顯卡及鏡頭而變化。"
      : "新版快速 LoRA；鎖定 Euler、simple 與 Shift 6/3。以 0.9～0.98MP 最符合 768p 訓練尺寸。",
  };
  if (qualityMode === "turbo_quality") return {
    key: "fl2v_768_quality_v10",
    steps: 8,
    title: "FL2VA Turbo 高品質 768p · 8 steps",
    hint: "LightX2V Studio 採用的高品質版本；鎖定 Euler、simple 與 Shift 6/3，重視畫面和音訊穩定度。",
  };
  if (width === 1344 && height === 768) return {
    key: "fl2v_768",
    steps: 4,
    title: "FL2VA Turbo 768p · 4 steps",
    hint: "針對 1344 × 768 訓練；鎖定 Euler、simple 與 Shift 6/3。",
  };
  return {
    key: "fl2v_544",
    steps: 8,
    title: "FL2VA Turbo · 8 steps",
    hint: "適用文生、首尾、循環與續接預覽；鎖定 Euler、simple 與 Shift 12/3。",
  };
}

function freevideoPreviewSelectionError(quality, mode) {
  if (!["light", "medium"].includes(quality)) return "請選 Light 或 Medium 使用兩階段預覽。";
  if (!["t2v", "fl2va", "r2v"].includes(mode)) return "目前支援文字、首尾幀與多模態參考生成。";
  if (videoModelProfiles.find(item => item.id === "freevideo_vdn_h3")?.freevideo_preview_supported !== true) return "目前引擎未提供預覽續算。請檢查 FreeVideo 版本和連線。";
  return "";
}

function freevideoFastSelectionError(quality) {
  if (quality === "fast" && videoModelProfiles.find(item => item.id === "freevideo_vdn_h3")?.freevideo_fast_supported !== true) {
    return "Fast 極速檔尚未就緒；請在 GPU 主機更新 FreeVideo 並執行 setup_freevideo.bat --install-fast。";
  }
  return "";
}

function syncFreevideoFastOption(id) {
  const option = Array.from($(id)?.options || []).find(item => item.value === "fast");
  if (option) option.disabled = Boolean(freevideoFastSelectionError("fast"));
}

function syncQualityMode(width, height) {
  const select = $("#qualityMode");
  const referenceMode = isReferenceMode();
  const model = $("#videoModel")?.value || "h3";
  const freevideo = model === "freevideo_vdn_h3";
  const dmad = model === "dmad_h3_8step";
  $("#freevideoQualityWrap")?.classList?.toggle("hidden", !freevideo);
  $("#freevideoPreviewFirstWrap")?.classList?.toggle("hidden", !freevideo);
  for (const id of ["h3QualityWrap", "qualityBuiltinLoraHelp"]) $(`#${id}`)?.classList?.toggle("hidden", freevideo);
  for (const id of ["nativeSamplingWrap", "videoVaeWrap", "memoryOptimizationWrap"]) $(`#${id}`)?.classList?.toggle("hidden", freevideo || dmad);
  $("#videoVae").disabled = freevideo || dmad;
  if (freevideo) {
    select.disabled = true;
    select.value = "native";
    for (const id of ["steps", "scheduler", "refImageSize", "memoryOptimization"]) $(`#${id}`).disabled = true;
    $("#memoryOptimization").checked = false;
    syncFreevideoFastOption("#freevideoQuality");
    const quality = $("#freevideoQuality")?.value || "medium";
    const preview = $("#freevideoPreviewFirst");
    if (preview) {
      const reason = freevideoPreviewSelectionError(quality, state.mode);
      preview.disabled = Boolean(reason) && !preview.checked;
      $("#freevideoPreviewFirstHint").textContent = reason
        ? `${reason}${preview.checked ? " 若要直接生成，請取消勾選。" : ""}`
        : "Light 與 Medium 的預覽續算共用兩階段設定。滿意後從工作卡接續精修，沿用這次的稿件、素材與 Seed。";
    }
    $("#freevideoQualityHint").textContent = ({ fast: "Fast 極速：單階段 2 步、直接像素輸出（實驗）；高動態細節可能閃爍，不提供預覽精修。", light: "Light：兩階段 8＋3 步，適合先確認構圖與動態；小尺寸時可能與 Medium 使用相同實際計畫。", medium: "Medium：兩階段 8＋3 步，要求較大的第一階段；小尺寸時可能與 Light 相同，不保證更多細節或更慢，以作者實際計畫為準。", high: "High：單階段 16 步，搭配作者的音畫快取；適合比較細節與動態。", max: "Max：單階段 20 步，搭配作者的音畫快取；通常需要較長時間。" })[quality] || "請選擇 FreeVideo 品質，送出前會顯示實際生成設定。";
    if (freevideoFastSelectionError("fast")) $("#freevideoQualityHint").textContent += " " + freevideoFastSelectionError("fast");
    $("#qualityModeTitle").textContent = "FreeVideo 專用生成設定";
    $("#qualityModeHint").textContent = $("#freevideoQualityHint").textContent;
    $("#memoryOptimizationHint").textContent = "FreeVideo 自動管理顯存，原本 H3 的解碼與省顯存設定已保留。";
    return;
  }
  const fixed = { fasth3_omni_nvfp4: { steps: 8, scheduler: "simple", title: "FastH3-Omni · 固定 8 步" }, pika_h3_flex: { steps: 6, scheduler: "manual", title: "Pika H3 Flex · 固定 6 步" }, h3_ref_patch: { steps: 20, scheduler: "simple", title: "FL2VA + Ref Patch · 原生 20 步" }, dmad_h3_8step: { steps: 8, scheduler: "simple", title: "DMAD H3 · 固定 8 步" } }[model];
  select.disabled = Boolean(fixed);
  if (fixed) {
    select.value = "native";
    $("#steps").value = fixed.steps;
    $("#scheduler").value = fixed.scheduler;
    $("#refImageSize").value = "match";
    for (const id of ["steps", "scheduler", "refImageSize", "memoryOptimization"]) $(`#${id}`).disabled = true;
    $("#memoryOptimization").checked = false;
    $("#qualityModeTitle").textContent = fixed.title;
    $("#qualityModeHint").textContent = dmad ? "使用作者的 8 步蒸餾權重、LCM／simple、CFG 1、影片／聲音 Shift 12／2 與 FP16 解碼。" : model === "pika_h3_flex" ? "使用作者專用的 LCM 六步時間表與對應參考／首尾模型；原本 H3 品質與採樣設定已保留。" : model === "h3_ref_patch" ? "實驗性參考流程：FL2VA 底模搭配 Ref Patch，僅支援多模態參考類型；原本 H3 設定已保留。" : "使用 FastH3 的固定生成設定；原本 H3 品質與採樣設定已保留。";
    $("#memoryOptimizationHint").textContent = "此專用流程暫不疊加 H3 記憶體最佳化；原本 H3 設定已保留。";
    return;
  }
  [...select.options].forEach(option => { option.disabled = !qualityModeCompatible(option.value, referenceMode); });
  // Preserve the requested mode when switching workflows; report incompatibility
  // instead of silently substituting a different model or acceleration method.
  const compatible = qualityModeCompatible(select.value, referenceMode);
  const qualityMode = select.value;
  $("#memoryOptimization").disabled = qualityMode === "turbo_sla";
  if (qualityMode === "turbo_sla") $("#memoryOptimization").checked = false;
  const accelerated = qualityMode !== "native";
  const profile = turboProfile(width, height, qualityMode, referenceMode && !flOnlyQualityModes.has(qualityMode));
  $("#steps").disabled = accelerated;
  $("#scheduler").disabled = accelerated;
  $("#refImageSize").disabled = accelerated && referenceMode;
  if (accelerated) {
    $("#steps").value = profile.steps;
    $("#scheduler").value = "simple";
    if (referenceMode) $("#refImageSize").value = "match";
    $("#qualityModeTitle").textContent = profile.title;
    $("#qualityModeHint").textContent = (compatible ? "" : "此生成方式與所選品質不相容，請重新選擇生成品質；不會自動換用其他 LoRA。 ") + profile.hint + accelerationAvailabilityNote(qualityMode, profile);
  } else {
    $("#qualityModeTitle").textContent = "原生品質模式";
    $("#qualityModeHint").textContent = "使用 res_multistep，保留目前步數與 Scheduler；不載入 Turbo LoRA。";
  }
  $("#memoryOptimizationHint").textContent = memoryOptimizationHint($("#memoryOptimization").checked, qualityMode);
}

function capabilityNote(key, label) {
  const available = engineModelInventory[key];
  if (available === true) return ` ${label}已就緒。`;
  if (available === false && key === "h3_sla_attention") return ` 目前引擎缺少${label}；請更新目前運算引擎的 ComfyUI 核心至 0.35.0 以上及配套依賴，再重啟；模型更新只會補模型／自訂節點。送出時不會自動改用其他方案。`;
  if (available === false) return ` 目前引擎缺少${label}；請在模型更新中安裝對應項目並重啟引擎，送出時不會自動改用其他方案。`;
  return ` 尚未確認${label}，請先連線引擎檢查；送出時不會自動改用其他方案。`;
}

function accelerationAvailabilityNote(qualityMode, profile) {
  let note = capabilityNote(`turbo_${profile.key}`, "此 Turbo LoRA");
  if (qualityMode === "turbo_sla") note += capabilityNote("h3_sla_attention", "原生 SLA 節點（ComfyUI 0.35.0+）");
  if (qualityMode === "sparse_experimental") note += capabilityNote("h3_optimizations", "原版 H3 稀疏節點");
  return note;
}

function memoryOptimizationHint(enabled, qualityMode) {
  if (qualityMode === "turbo_sla") return "SLA 已使用內建分塊 QKV，額外省顯存暫不可併用，避免節點衝突；切換其他品質後可重新勾選。";
  const description = "獨立於生成品質，減少運算暫存峰值；不保證更快，也不保證完全避免記憶體不足。";
  if (qualityMode === "sparse_experimental") return description + " 原版稀疏模式為保留舊工作流，仍會使用省顯存節點；若要完全停用，請切換其他生成品質。" + capabilityNote("h3_memory_optimization", "H3 記憶體最佳化節點");
  return description + (enabled ? capabilityNote("h3_memory_optimization", "H3 記憶體最佳化節點") : " 目前未啟用，可隨時勾選測試。");
}

function videoVaeBackendIsStale() {
  const inventory = engineModelInventory || {};
  return typeof inventory.video_vae === "boolean" && ["video_vae_int8", "video_vae_fp16", "video_vae_int8_supported"].every(key => !(key in inventory));
}

function videoVaeHint(selection) {
  if (videoVaeBackendIsStale()) return "Studio 待重啟：等目前工作完成後重新啟動 Studio，才能使用影片解碼選項；只重新整理網頁不會更新後端。";
  const inventory = engineModelInventory || {};
  const int8Ready = inventory.video_vae_int8 === true && inventory.video_vae_int8_supported === true;
  const known = ["video_vae_int8", "video_vae_fp16", "video_vae_int8_supported"].every(key => typeof inventory[key] === "boolean");
  if (selection === "int8") {
    return (int8Ready ? "目前引擎可使用 INT8。" : known ? "目前引擎缺少 INT8 模型或支援；請補齊後再生成，或改選自動。" : "生成前會確認 INT8 模型與引擎支援。") + " 主要加速解碼、降低記憶體占用；手動指定時不會自動換用 FP16。";
  }
  if (selection === "fp16") {
    return (inventory.video_vae_fp16 === true ? "目前引擎可使用 FP16。" : known ? "目前引擎缺少 FP16 模型，請補齊後再生成。" : "生成前會確認 FP16 模型。") + " 使用相容解碼模式；手動指定時不會自動換用 INT8。";
  }
  const status = int8Ready ? "目前引擎會優先使用 INT8。" : known && inventory.video_vae_fp16 ? "目前引擎會使用 FP16。" : known ? "目前引擎沒有可用的影片解碼模型，請先補齊模型。" : "自動優先使用 INT8；引擎不支援或缺少模型時使用 FP16。";
  return status + " 主要加速解碼、降低記憶體占用；整體生成時間仍依鏡頭而定。";
}

function syncVideoVaeHints() {
  const stale = videoVaeBackendIsStale();
  $("#videoVae").disabled = stale;
  $("#sfVideoVae").disabled = stale;
  $("#videoVaeHint").textContent = videoVaeHint($("#videoVae").value);
  const project = activeShortFilmProject();
  if (project) $("#sfVideoVaeHint").textContent = videoVaeHint(project.video_vae || "auto");
}

function changeQualityMode() {
  const accelerated = $("#qualityMode").value !== "native";
  if (accelerated && !state.nativeSampling) {
    state.nativeSampling = {
      steps: Number($("#steps").value) || 20,
      scheduler: $("#scheduler").value,
      scheduler_version: 1,
      refImageSize: $("#refImageSize").value,
    };
  } else if (!accelerated) {
    const saved = state.nativeSampling || {};
    $("#steps").value = saved.steps || 20;
    $("#scheduler").value = saved.scheduler === "beta" && !saved.scheduler_version && isReferenceMode()
      ? "simple" : saved.scheduler || "simple";
    $("#refImageSize").value = saved.refImageSize || "match";
    state.nativeSampling = null;
  }
  updateSummary();
}

function activeReferences() {
  if (state.mode === "popup_panel") return state.popupReferences;
  if (state.mode === "mg_animation") return state.mgReferences;
  return state.references;
}

function lockedReferenceIds() {
  if (state.mode === "popup_panel") return new Set(["popup-background", "popup-panel"]);
  if (state.mode === "mg_animation") return new Set(["mg-background", "mg-reels", "mg-character"]);
  return new Set();
}

function assetCount() {
  if (state.mode === "t2v" && $("#videoModel")?.value === "dmad_h3_8step") return state.storyboards.filter(shot => shot.image).length;
  if (state.mode === "replace") return state.replacement.images.length + state.replacement.sourceImages.length + (state.replacement.video ? 1 : 0);
  if (state.mode === "symbol_loop") return state.symbolLoop.preparedAsset ? 1 : 0;
  let count = 0;
  if (state.firstImage) count++;
  if (state.lastImage) count++;
  if (["extend", "r2v"].includes(state.mode) && state.continuation.lastFrame) count++;
  activeReferences().forEach(item => count += item.images.length + (item.video ? 1 : 0) + (item.audio ? 1 : 0));
  state.storyboards.forEach(shot => count += shot.image ? 1 : 0);
  return count;
}

function filenameStemPreview(value) {
  let stem = String(value || "").trim().replace(/[<>:"/\\|?*\x00-\x1f]/g, "_").replace(/[. ]+$/g, "");
  if (/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(stem)) stem = `_${stem}`;
  return stem;
}

function updateSummary() {
  const [width, height] = dimensions();
  syncQualityMode(width, height);
  if (typeof syncVideoModelStatus === "function") syncVideoModelStatus();
  syncVideoVaeHints();
  updateKeyframeLayout();
  const longReplacement = state.mode === "replace" && state.replacement.autoSplit && Number(state.replacement.videoInfo?.duration) > 15;
  const displayDuration = longReplacement ? Number(state.replacement.videoInfo.duration) : actualDuration();
  const segmentSuffix = longReplacement ? ` · 自動 ${state.replacement.segmentPlan.length} 段` : "";
  const retimeEnabled = $("#retimeEnabled").checked;
  const retimeDuration = Number($("#retimeDuration").value);
  const validRetime = retimeEnabled && Number.isFinite(retimeDuration) && retimeDuration >= 0.5 && retimeDuration <= 60;
  const retimeSuffix = validRetime ? ` → 節奏版 ${retimeDuration.toFixed(2)} 秒` : "";
  const frameSuffix = $("#exportFrames").checked ? " · 自動輸出 PNG 連續圖" : "";
  $("#dimensionPreview").textContent = `預計輸出 ${width} × ${height} · 24 FPS · 約 ${displayDuration.toFixed(2)} 秒${segmentSuffix}${retimeSuffix}${frameSuffix}`;
  const renderButton = $("#renderButton");
  if (renderButton?.getAttribute?.("aria-busy") !== "true") {
    const label = renderButton?.querySelector?.("span");
    if (label) label.textContent = $("#videoModel")?.value === "freevideo_vdn_h3" && $("#freevideoPreviewFirst")?.checked ? "開始生成預覽" : "開始生成影片";
  }
  $("#summaryMode").textContent = modeLabels[state.mode];
  $("#summarySize").textContent = `${width} × ${height}`;
  $("#summaryDuration").textContent = validRetime ? `原始 ${displayDuration.toFixed(2)} 秒 → 節奏 ${retimeDuration.toFixed(2)} 秒` : `約 ${displayDuration.toFixed(2)} 秒${segmentSuffix}`;
  $("#retimeSummary").textContent = validRetime
    ? `${displayDuration.toFixed(2)} 秒 → ${retimeDuration.toFixed(2)} 秒 · ${retimeDuration < displayDuration ? "加速" : "慢放"} ${(displayDuration / retimeDuration).toFixed(2)}×`
    : retimeEnabled ? "請輸入 0.5～60 秒" : "目前不調整速度";
  const motionProfile = $("#motionProfile").value;
  $("#summaryMotion").textContent = `${motionLabels[motionProfile]} · ${$("#motionIntensity").value}`;
  $("#motionPresetHint").textContent = motionHints[motionProfile];
  $("#summaryAssets").textContent = `${assetCount()} 個`;
  $("#promptCount").textContent = `${$("#prompt").value.length} 字`;
  renderPromptKeywords();
  const filenameStem = filenameStemPreview($("#jobName").value);
  $("#filenamePreview").textContent = filenameStem ? `${filenameStem}_00001.mp4` : "未命名時：年-月-日_時-分-秒_微秒_00001.mp4";
  persistForm();
}

function setMode(mode) {
  const previousMode = state.mode;
  state.modePrompts ||= {};
  state.promptTemplateSnapshots ||= {};
  if (previousMode !== mode) {
    state.modePrompts[previousMode] = $("#prompt").value;
  }
  state.mode = mode;
  if (previousMode !== mode) {
    const savedPrompt = state.modePrompts[mode];
    if (savedPrompt !== undefined) {
      $("#prompt").value = savedPrompt;
    } else {
      applyPromptTemplate(mode);
    }
  }
  if (["extend", "r2v"].includes(mode)) $("#referencePanel").before($("#continuationPanel"));
  $$(".mode-card").forEach(card => card.classList.toggle("active", card.dataset.mode === mode));
  $("#keyframePanel").classList.toggle("hidden", mode !== "fl2va");
  $("#referencePanel").classList.toggle("hidden", !["r2v", "popup_panel", "mg_animation"].includes(mode));
  $("#mgDirectorPanel").classList.toggle("hidden", mode !== "mg_animation");
  $("#replacementPanel").classList.toggle("hidden", mode !== "replace");
  $("#symbolLoopPanel").classList.toggle("hidden", mode !== "symbol_loop");
  $("#continuationPanel").classList.toggle("hidden", !["extend", "r2v"].includes(mode));
  $("#refSizeWrap").classList.toggle("hidden", !["r2v", "replace", "popup_panel", "mg_animation"].includes(mode));
  $("#promptStep").textContent = mode === "t2v" ? "03" : mode === "mg_animation" ? "05" : "04";
  $("#storyboardStep").textContent = mode === "mg_animation" ? "06" : "05";
  $("#storyboardHint").textContent = $("#videoModel")?.value === "freevideo_vdn_h3"
    ? "FreeVideo 文字分鏡可用；多模態模式的圖片只作構圖參考。需要精確錨定畫面時請切回 H3。"
    : ["r2v", "mg_animation"].includes(mode)
    ? "圖片可選柔性構圖參考，或用官方 Guide 精確錨定在本段開始"
    : "分鏡圖片會用官方 Guide 精確錨定在本段開始時間";
  if (mode === "replace" && !state.replacement.safeDefaultsApplied) {
    $("#megapixels").value = "0.4";
    $("#duration").value = "5";
    $("#motionIntensity").value = "2";
    $("#cameraResponse").value = "stable";
    state.replacement.safeDefaultsApplied = true;
  }
  if (mode === "popup_panel" && !state.popupPanel.safeDefaultsApplied) {
    $("#duration").value = "5";
    $("#motionProfile").value = "none";
    $("#motionIntensity").value = "2";
    $("#cameraResponse").value = "stable";
    state.popupPanel.safeDefaultsApplied = true;
  }
  if (mode === "mg_animation" && !state.mgAnimation.safeDefaultsApplied) {
    $("#duration").value = "5";
    $("#motionProfile").value = "none";
    $("#motionIntensity").value = "2";
    $("#cameraResponse").value = "stable";
    state.mgAnimation.safeDefaultsApplied = true;
  }
  if (!$("#prompt").value.trim()) applyPromptTemplate(mode);
  const popupMode = mode === "popup_panel";
  const mgMode = mode === "mg_animation";
  $("#promptPanelTitle").textContent = mgMode ? "整體情境補充（選填）" : "影片敘述";
  $("#promptPanelDescription").textContent = mgMode
    ? "上方三層動態會自動整合；這裡只補充跨圖層事件、故事與聲音"
    : "描述事件、動作、鏡頭、台詞和聲音";
  $("#mgPromptInfo").classList.toggle("hidden", !mgMode);
  $("#prompt").placeholder = mgMode
    ? "例如：第三軸停輪後出現中獎結果，角色立刻看向中獎圖騰並歡呼；背景光線同步亮起，播放停輪聲與短促中獎音效。若沒有額外需求，可保留預設內容。"
    : "例如：小明走進神殿，看見金色佛像後停下腳步。攝影機從背後緩慢推進，小明轉頭說：「有人在這裡嗎？」背景只有微弱風聲與遠處鐘聲。";
  $("#insertPromptTemplate").textContent = mgMode ? "插入整體補充範本" : "插入提示詞範本";
  $("#referencePanelTitle").textContent = popupMode ? "彈窗面板素材" : mgMode ? "MG 分層素材" : "角色與參考素材";
  $("#referencePanelDescription").textContent = popupMode ? "背景圖固定；面板與其他表演素材可自由擴充" : mgMode ? "背景圖、轉輪帶與角色各自保留身份；仍可新增其他素材" : "在敘述詞中直接使用名稱代號";
  $("#referenceInfoTitle").textContent = popupMode ? "背景鎖定" : mgMode ? "三層分工" : "自動映射";
  $("#referenceInfoText").textContent = popupMode ? "背景圖全程固定不動；面板、分數、按鈕、特效與新增素材都可以獨立表演。" : mgMode ? "背景圖負責環境，轉輪帶只控制可見轉輪窗，角色依指定方位表演；不要改動數學轉輪表與圖騰機率。" : "圖片、動作影片與聲音會自動轉成模型參考標籤，不需要手動編號。";
  $("#addReference").classList.remove("hidden");
  state.replacement.defaultPrompt ||= mode === "replace" ? replacementPrompt() : "";
  renderReplacement();
  renderSymbolLoop();
  renderContinuation();
  renderMgAnimation();
  renderReferences();
  renderStoryboards();
  renderLoraPanels();
  updateSummary();
  saveState();
  if (mode === "fl2va") refreshKeyframes();
  if (previousMode !== mode) requestAnimationFrame(() => animateModeInterface($(`.mode-card[data-mode='${mode}']`)));
}

function renderKeyframePreview(target, asset, label, optional) {
  const element = $(`#${target}ImagePreview`);
  element.classList.toggle("has-image", Boolean(asset));
  element.style.backgroundImage = asset ? `url("${asset.url}")` : "";
  const sourceName = asset?.source_name || asset?.name || "";
  const size = asset?.width && asset?.height ? `${asset.width} × ${asset.height}` : "";
  element.innerHTML = asset
    ? `<button class="keyframe-remove" type="button" data-remove-keyframe="${target}" aria-label="移除${escapeHtml(label)}" title="移除${escapeHtml(label)}">×</button><strong>${escapeHtml(label)}</strong><small>${escapeHtml(sourceName)}${size ? ` · ${size}` : ""}</small>`
    : `<span class="upload-plus">＋</span><strong>${escapeHtml(label)}</strong><small>${optional ? "選填" : "點擊或拖入圖片"}</small>`;
}

function clearKeyframe(target) {
  const stateKey = target === "first" ? "firstImage" : "lastImage";
  const label = target === "first" ? "起始圖片" : "結束圖片";
  if (!state[stateKey]) return;
  keyframePrepareVersion++;
  state[stateKey] = null;
  refreshPromptTemplateIfUntouched();
  const input = $(`#${target}ImageInput`);
  if (input) input.value = "";
  renderKeyframePreview(target, null, label, target === "last");
  updateSummary();
  saveState();
  toast(`${label}已移除。`);
}

function renderReplacement() {
  const replacement = state.replacement;
  $("#replacementAlias").value = replacement.alias;
  $("#replacementTarget").value = replacement.target;
  $("#replacementDescription").value = replacement.description;
  $("#replacementImageCount").textContent = `${replacement.images.length} 張`;
  $("#replacementSourceImageCount").textContent = `${replacement.sourceImages.length} 張`;
  $("#replacementSourceImageList").innerHTML = replacement.sourceImages.length
    ? replacement.sourceImages.map((asset, index) => `<div class="asset-thumb" style="background-image:url('${asset.url}')" title="${escapeHtml(asset.name)}"><button data-replacement-remove-source-image="${index}" type="button" aria-label="移除原角色參考圖">×</button></div>`).join("")
    : `<span class="asset-placeholder">拖入原影片中要替換的人物截圖；建議裁切至單一角色，清楚露出臉部與服裝</span>`;
  $("#replacementImageList").innerHTML = replacement.images.length
    ? replacement.images.map((asset, index) => `<div class="asset-thumb" style="background-image:url('${asset.url}')" title="${escapeHtml(asset.name)}"><button data-replacement-remove-image="${index}" type="button">×</button></div>`).join("")
    : `<span class="asset-placeholder">拖入至少 1 張替換後角色圖片；用來決定生成後的臉部、服裝與外觀</span>`;
  $("#replacementVideoPreview").innerHTML = replacement.video
    ? `<div class="asset-thumb video"><span>▶</span><span>${escapeHtml(replacement.video.name)}</span><button id="removeReplacementVideo" type="button">×</button></div>`
    : `<span class="asset-placeholder">拖入含有要被替換角色的原影片</span>`;
  $("#replacementUseAudio").checked = replacement.videoUseAudio;
  $("#replacementAutoSplit").checked = replacement.autoSplit !== false;
  $("#replacementContinuity").checked = replacement.continuity !== false;
  $("#replacementSplitStrategy").value = replacement.splitStrategy || "smart";
  $("#replacementAudioMode").value = replacement.audioMode || "original";
  const infoPanel = $("#replacementVideoInfo");
  if (replacement.video && replacement.videoInfo) {
    const info = replacement.videoInfo;
    const count = replacement.segmentPlan?.length || 1;
    const audio = info.has_audio ? "含原始音軌" : "沒有音軌";
    const long = Number(info.duration) > 15;
    infoPanel.classList.remove("empty");
    infoPanel.innerHTML = `<strong>${long ? `長片 · 預計 ${count} 段` : "單段影片"}</strong><span>${info.width} × ${info.height} · ${Number(info.fps).toFixed(2)} FPS · ${Number(info.duration).toFixed(2)} 秒 · ${audio}${long ? " · 每段含 0.5 秒連續性重疊" : ""}</span>`;
  } else {
    infoPanel.classList.add("empty");
    infoPanel.innerHTML = `<strong>尚未分析來源影片</strong><span>上傳後會顯示尺寸、時長、音軌與預計片段數。</span>`;
  }
  $("#duration").disabled = state.mode === "replace" && replacement.autoSplit !== false && Number(replacement.videoInfo?.duration) > 15;
}

async function prepareReplacementVideo() {
  if (!state.replacement.video) return;
  const result = await api("/api/replacement/prepare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      asset_id: state.replacement.video.id,
      strategy: state.replacement.splitStrategy || "smart",
    }),
  });
  state.replacement.videoInfo = result.source;
  state.replacement.segmentPlan = result.segments || [];
  if (Number(result.source.duration) <= 15) {
    $("#duration").value = Math.max(5, Math.min(15, Number(result.source.duration))).toFixed(1);
  }
}

async function addReplacementFiles(kind, files) {
  const isImage = kind === "images" || kind === "sourceImages";
  const accepted = [...files].filter(file => acceptsReferenceFile(file, isImage ? "images" : "video"));
  if (!accepted.length) throw new Error(isImage ? "請拖入角色圖片。" : "請拖入原始表演影片。");
  if (isImage) {
    const remaining = Math.max(0, 9 - state.replacement.images.length - state.replacement.sourceImages.length);
    if (accepted.length > remaining) throw new Error(`原角色參考圖與替換後角色圖合計最多 9 張，目前還可加入 ${remaining} 張。`);
    const target = kind === "sourceImages" ? state.replacement.sourceImages : state.replacement.images;
    for (const file of accepted) target.push(await uploadFile(file, kind === "sourceImages" ? "replacement-source-character" : "replacement-character"));
  } else {
    state.replacement.video = await uploadFile(accepted[0], "replacement-performance-video");
    state.replacement.videoInfo = null;
    state.replacement.segmentPlan = [];
    renderReplacement();
    toast("正在分析影片與智慧切點...");
    await prepareReplacementVideo();
  }
  renderReplacement();
  updateSummary();
  saveState();
}

function renderSymbolLoop() {
  const symbol = state.symbolLoop;
  const preview = $("#symbolPreview");
  const hasAsset = Boolean(symbol.preparedAsset);
  preview.classList.toggle("empty", !hasAsset);
  $(".symbol-canvas-preview", preview).style.backgroundImage = hasAsset ? `url("${symbol.preparedAsset.url}")` : "";
  $("#symbolSourceName").textContent = hasAsset ? symbol.sourceName : "尚未選擇圖片";
  if (hasAsset && symbol.sourceInfo) {
    const info = symbol.sourceInfo;
    $("#symbolSourceInfo").textContent = `原圖 ${info.source_width}×${info.source_height} → 畫布 ${info.canvas_width}×${info.canvas_height} · 四邊擴張 ${info.padding.left}/${info.padding.top}/${info.padding.right}/${info.padding.bottom}px`;
    $("#symbolScaleInfo").textContent = info.pixel_size_preserved
      ? "原圖像素尺寸完整保留，只增加四周畫布"
      : `原圖超過 H3 最大畫布，已等比例縮放至 ${(info.scale * 100).toFixed(1)}%，沒有變形`;
  } else {
    $("#symbolSourceInfo").textContent = "上傳後會自動選擇畫布與解析度";
    $("#symbolScaleInfo").textContent = "原圖容得下時保留原始像素尺寸";
  }
}

async function useSymbolFile(file) {
  if (!acceptsReferenceFile(file, "images")) throw new Error("請拖入 PNG、JPG、WebP 或 BMP 圖片。");
  const sourceAsset = await uploadFile(file, "symbol-loop-source");
  const result = await api("/api/symbol/prepare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ asset_id: sourceAsset.id }),
  });
  state.symbolLoop.sourceAsset = sourceAsset;
  state.symbolLoop.preparedAsset = result.prepared_asset;
  state.symbolLoop.sourceName = result.source_name;
  state.symbolLoop.sourceInfo = result;
  $("#aspectRatio").value = result.aspect_ratio;
  $("#megapixels").value = String(result.megapixels);
  renderSymbolLoop();
  updateSummary();
  saveState();
  toast(result.pixel_size_preserved ? "已擴張畫布，圖騰像素尺寸保持不變。" : "已等比例縮小並擴張畫布，圖騰沒有變形。");
}

function renderReferences() {
  const list = $("#referenceList");
  const references = activeReferences();
  const popupMode = state.mode === "popup_panel";
  const mgMode = state.mode === "mg_animation";
  const lockedIds = lockedReferenceIds();
  $("#referenceEmpty").classList.toggle("hidden", references.length > 0);
  list.innerHTML = references.map((item, index) => `
    <article class="reference-card" data-reference-id="${item.id}">
      <div class="reference-head">
        <label>名稱代號<input data-ref-field="alias" value="${escapeHtml(item.alias)}" placeholder="例如：小明" ${lockedIds.has(item.id) ? "disabled" : ""}></label>
        <label>素材類型<select data-ref-field="type" ${lockedIds.has(item.id) ? "disabled" : ""}>${Object.entries(typeLabels).map(([value, label]) => `<option value="${value}" ${item.type === value ? "selected" : ""}>${label}</option>`).join("")}</select></label>
        <button class="delete-button ${lockedIds.has(item.id) ? "hidden" : ""}" data-ref-action="delete" title="刪除素材" type="button">×</button>
      </div>
      <div class="reference-body ${(popupMode && item.id === "popup-background") || (mgMode && item.id === "mg-background") ? "single" : ""}">
        <div class="asset-zone" data-drop-kind="images">
          <div class="asset-zone-title"><span>形象圖片 · ${item.images.length}/${((popupMode && item.id === "popup-background") || (mgMode && item.id === "mg-background")) ? 1 : 9}</span><button data-ref-action="add-images" type="button">${item.images.length && ((popupMode && item.id === "popup-background") || (mgMode && item.id === "mg-background")) ? "更換圖片" : "＋加入圖片"}</button></div>
          <div class="thumb-grid">
            ${item.images.length ? item.images.map((asset, assetIndex) => `<div class="asset-thumb" style="background-image:url('${asset.url}')" title="${escapeHtml(asset.name)}"><button data-ref-action="remove-image" data-asset-index="${assetIndex}" type="button">×</button></div>`).join("") : `<span class="asset-placeholder">拖入圖片，或加入正面、側面與全身圖</span>`}
          </div>
        </div>
        <div class="asset-zone ${(popupMode && item.id === "popup-background") || (mgMode && item.id === "mg-background") ? "hidden" : ""}" data-drop-kind="video">
          <div class="asset-zone-title"><span>動作參考影片 · 選填</span><button data-ref-action="add-video" type="button">${item.video ? "更換" : "＋加入影片"}</button></div>
          <div class="thumb-grid">
            ${item.video ? `<div class="asset-thumb video"><span>▶</span><span>${escapeHtml(item.video.name)}</span><button data-ref-action="remove-video" type="button">×</button></div>` : `<span class="asset-placeholder">拖入 MP4、MOV 或 WebM；建議 2–15 秒</span>`}
          </div>
          <label class="check-row"><input data-ref-field="videoUseAudio" type="checkbox" ${item.videoUseAudio ? "checked" : ""}><span>同時參考影片原聲</span></label>
        </div>
        <div class="asset-zone ${(popupMode && item.id === "popup-background") || (mgMode && item.id === "mg-background") ? "hidden" : ""}" data-drop-kind="audio">
          <div class="asset-zone-title"><span>對應聲音 · 選填</span><button data-ref-action="add-audio" type="button">${item.audio ? "更換" : "＋加入聲音"}</button></div>
          <div class="thumb-grid">
            ${item.audio ? `<div class="asset-thumb audio"><span>◉</span><span>${escapeHtml(item.audio.name)}</span><button data-ref-action="remove-audio" type="button">×</button></div>` : `<span class="asset-placeholder">拖入 WAV、MP3、FLAC 或影片音訊</span>`}
          </div>
          <label>聲音用途<select data-ref-field="voiceMode"><option value="timbre" ${item.voiceMode === "timbre" ? "selected" : ""}>只參考音色</option><option value="reuse" ${item.voiceMode === "reuse" ? "selected" : ""}>沿用原聲內容</option></select></label>
        </div>
      </div>
      <label class="description-row">固定特徵與素材用途<input data-ref-field="description" value="${escapeHtml(item.description)}" placeholder="例如：固定黑色短髮、藍色外套；背景只參考建築與燈光"></label>
    </article>
  `).join("");
}

function renderMgAnimation() {
  const settings = state.mgAnimation;
  const fields = {
    mgCharacterPosition: settings.characterPosition,
    mgCharacterPositionDetail: settings.characterPositionDetail,
    mgCharacterMotion: settings.characterMotion,
    mgReelMotionModel: settings.reelMotionModel,
    mgReelDirection: settings.reelDirection,
    mgReelStopOrder: settings.reelStopOrder,
    mgReelStopStagger: settings.reelStopStagger,
    mgReelMotion: settings.reelMotion,
    mgSymbolPostStopMotion: settings.symbolPostStopMotion,
    mgBackgroundMotionLevel: settings.backgroundMotionLevel,
    mgBackgroundMotion: settings.backgroundMotion,
    mgCameraMotion: settings.cameraMotion,
    mgCameraMotionDetail: settings.cameraMotionDetail,
  };
  for (const [id, value] of Object.entries(fields)) {
    const element = $(`#${id}`);
    if (element && document.activeElement !== element) element.value = value ?? "";
  }
}

function renderStoryboards() {
  const list = $("#storyboardList");
  const model = $("#videoModel")?.value;
  const freevideo = model === "freevideo_vdn_h3";
  const dmad = model === "dmad_h3_8step";
  $("#storyboardHint").textContent = dmad ? "DMAD H3 支援文字分鏡；使用分鏡圖時請切換影片模型。" : freevideo
    ? "FreeVideo 文字分鏡可用；多模態模式的圖片只作構圖參考。需要精確錨定畫面時請切回 H3。"
    : ["r2v", "mg_animation"].includes(state.mode) ? "圖片可選柔性構圖參考，或用官方 Guide 精確錨定在本段開始" : "分鏡圖片會用官方 Guide 精確錨定在本段開始時間";
  $("#storyboardEmpty").classList.toggle("hidden", state.storyboards.length > 0);
  let cursor = 0;
  list.innerHTML = state.storyboards.map((shot, index) => {
    const start = cursor;
    cursor += Number(shot.duration) || 0;
    const softReferenceAllowed = ["r2v", "mg_animation"].includes(state.mode);
    const guideMode = softReferenceAllowed ? (shot.guideMode || "reference") : "exact";
    const guideOptions = softReferenceAllowed
      ? `<option value="reference" ${guideMode === "reference" ? "selected" : ""}>提示詞構圖參考</option><option value="exact" ${guideMode === "exact" ? "selected" : ""} ${freevideo ? "disabled" : ""}>精確錨定本段開始${freevideo ? "（需切回 H3）" : ""}</option>`
      : `<option value="exact" selected>精確錨定本段開始</option>`;
    return `
      <article class="shot-card" data-shot-id="${shot.id}">
        <div class="shot-index"><span>SHOT</span><strong>${String(index + 1).padStart(2, "0")}</strong><small>${start.toFixed(1)}–${cursor.toFixed(1)}s</small></div>
        <div class="shot-fields">
          <label>秒數<input data-shot-field="duration" type="number" min="0.5" max="15" step="0.5" value="${escapeHtml(shot.duration)}"></label>
          <label>鏡頭與運鏡<input data-shot-field="camera" value="${escapeHtml(shot.camera)}" placeholder="低角度緩慢推進"></label>
          <label>台詞<input data-shot-field="dialogue" value="${escapeHtml(shot.dialogue)}" placeholder="小明說：「你好。」"><small class="field-help">預覽與送出時自動加上台詞標籤</small></label>
          <label class="wide-field">畫面與動作<textarea data-shot-field="description" rows="2" placeholder="描述這個鏡頭發生的動作">${escapeHtml(shot.description)}</textarea></label>
          <label class="wide-field">動態節拍<input data-shot-field="motionBeats" value="${escapeHtml(shot.motionBeats)}" placeholder="例如：蓄力 → 快速揮擊 → 接觸停頓 → 回彈收勢"></label>
          <label class="wide-field">特效時序<input data-shot-field="effects" value="${escapeHtml(shot.effects)}" placeholder="例如：接觸點閃光 → 衝擊波擴散 → 火花拖尾消散"></label>
          <label class="wide-field">聲音與音樂<input data-shot-field="sound" value="${escapeHtml(shot.sound)}" placeholder="腳步聲、風聲、低沉配樂"></label>
        </div>
        <div class="shot-guide">
          ${!dmad || shot.image ? `<div class="shot-image ${shot.image ? "has-image" : ""}" ${dmad ? "" : `data-shot-action="image"`} style="${shot.image ? `background-image:url('${shot.image.url}')` : ""}">${shot.image ? "已加入" : "＋ 分鏡圖"}</div>` : ""}
          ${shot.image ? `<button class="shot-image-remove" data-shot-action="remove-image" title="移除分鏡圖" type="button">×</button>` : ""}
          ${dmad ? "" : `<label>圖片用途<select data-shot-field="guideMode" ${freevideo && !softReferenceAllowed ? "disabled" : ""}>${guideOptions}</select></label>
          <small>${freevideo && guideMode === "exact" ? "FreeVideo 不支援精確錨定，請切回 H3；原分鏡設定保留。" : guideMode === "exact" ? `鎖定 ${start.toFixed(3)} 秒畫面` : "作為柔性構圖參考"}</small>`}
          <button class="delete-button" data-shot-action="delete" title="刪除鏡頭" type="button">×</button>
        </div>
      </article>
    `;
  }).join("");
}

function collectPayload() {
  const form = currentSettings();
  const dmadText = form.video_model === "dmad_h3_8step" && state.mode === "t2v";
  const references = state.mode === "replace" ? [{
    alias: state.replacement.alias.trim(),
    type: "character",
    description: state.replacement.description.trim(),
    image_asset_ids: state.replacement.images.map(asset => asset.id),
    video_asset_id: state.replacement.video?.id || null,
    video_use_audio: Boolean(state.replacement.video && state.replacement.videoUseAudio),
    audio_asset_id: null,
    voice_mode: "timbre",
  }] : (dmadText ? [] : activeReferences()).map(item => ({
    alias: item.alias.trim(),
    type: item.type,
    description: item.description.trim(),
    image_asset_ids: item.images.map(asset => asset.id),
    video_asset_id: item.video?.id || null,
    video_use_audio: Boolean(item.video && item.videoUseAudio),
    audio_asset_id: item.audio?.id || null,
    voice_mode: item.voiceMode,
  }));
  return {
    mode: state.mode,
    ...form,
    first_image_asset_id: ["extend", "r2v"].includes(state.mode)
      ? state.continuation.lastFrame?.id || null
      : state.mode === "symbol_loop"
        ? state.symbolLoop.preparedAsset?.id || null
        : dmadText ? null : state.firstImage?.id || null,
    last_image_asset_id: state.mode === "symbol_loop"
      ? state.symbolLoop.preparedAsset?.id || null
      : state.mode === "fl2va" ? state.lastImage?.id || null : null,
    continuation_source_job_id: state.mode === "extend" ? state.continuation.sourceJobId : null,
    continuation_source_asset_id: state.mode === "extend" ? state.continuation.sourceAsset?.id || null : null,
    continuation_merge: state.mode === "extend" && state.continuation.merge,
    continuation_audio: state.continuation.audio,
    replacement_auto_split: state.mode === "replace" && state.replacement.autoSplit !== false,
    replacement_continuity: state.mode === "replace" && state.replacement.continuity !== false,
    replacement_split_strategy: state.replacement.splitStrategy || "smart",
    replacement_audio_mode: state.replacement.audioMode || "original",
    replacement_target: state.mode === "replace" ? state.replacement.target.trim() : "",
    replacement_source_image_asset_ids: state.mode === "replace" ? state.replacement.sourceImages.map(asset => asset.id) : [],
    mg_animation: {
      character_position: state.mgAnimation.characterPosition,
      character_position_detail: state.mgAnimation.characterPositionDetail.trim(),
      character_motion: state.mgAnimation.characterMotion.trim(),
      reel_motion_model: state.mgAnimation.reelMotionModel,
      reel_direction: state.mgAnimation.reelDirection,
      reel_stop_order: state.mgAnimation.reelStopOrder,
      reel_stop_stagger: Number(state.mgAnimation.reelStopStagger),
      reel_motion: state.mgAnimation.reelMotion.trim(),
      symbol_post_stop_motion: state.mgAnimation.symbolPostStopMotion.trim(),
      background_motion_level: state.mgAnimation.backgroundMotionLevel,
      background_motion: state.mgAnimation.backgroundMotion.trim(),
      camera_motion: state.mgAnimation.cameraMotion,
      camera_motion_detail: state.mgAnimation.cameraMotionDetail.trim(),
    },
    references,
    storyboards: state.storyboards.map(shot => ({
      duration: Number(shot.duration),
      description: shot.description.trim(),
      camera: shot.camera.trim(),
      dialogue: shot.dialogue.trim(),
      sound: shot.sound.trim(),
      motion_beats: shot.motionBeats.trim(),
      effects: shot.effects.trim(),
      image_asset_id: shot.image?.id || null,
      guide_mode: ["r2v", "mg_animation"].includes(state.mode) ? (shot.guideMode || "reference") : "exact",
    })),
  };
}

function validateReplacementSourceCompilation(payload, compiled) {
  if (payload.mode !== "replace" || !payload.replacement_source_image_asset_ids?.length) return;
  if (!compiled.mapping?.some(item => item.type === "replacement_source") ||
      !payload.replacement_source_image_asset_ids.every(id => compiled.reference_images?.includes(id))) {
    throw new Error("目前 Studio 後端尚未支援原角色參考圖。請等工作完成後，關閉 Studio 執行視窗並重新執行 start_h3_studio.bat，再送出生成。");
  }
}

function generationPreflightSignature(payload) {
  return JSON.stringify(payload);
}

function showGenerationPreflight(compiled) {
  const modes = { T2VA: "文字生成", I2VA: "首圖帶動", FL2VA: "首尾圖片銜接", L2VA: "尾圖收束", Ref2VA: "多素材參考" };
  const duration = Number(compiled.actual_duration);
  const translation = compiled.prepared_payload?.h3_translation?.status;
  const languageStatus = { translated: "已整理成英文，原文保留", not_needed: "已符合語言設定", unavailable: "保留原敘述，請查看提醒", disabled: "使用原敘述" }[translation];
  $("#compileSummary").innerHTML = [
    ["生成方式", modes[compiled.official_mode] || modeLabels[state.mode] || "依目前設定"],
    ["實際片長", Number.isFinite(duration) && duration > 0 ? `${duration.toFixed(2)} 秒` : "依目前設定"],
    ["參考素材", `${Number(compiled.asset_count || 0)} 個`],
    ...(compiled.freevideo_preview_first === true ? [["影片流程", "先生成預覽，確認後接續精修"]] : []),
    ...(languageStatus ? [["敘述整理", languageStatus]] : []),
  ].map(([label, value]) => `<div><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`).join("");
  const labels = { character: "角色", creature: "動物／生物", object: "物件", background: "背景", style: "風格", motion: "動作", effect: "特效", replacement_source: "原角色" };
  const mapping = Array.isArray(compiled.mapping) ? compiled.mapping : [];
  $("#compileMapping").innerHTML = mapping.length ? mapping.map(item => {
    const tags = [item.subject_tag, ...(item.picture_tags || []), ...(item.video_tags || []), ...(item.video_audio_tags || []), item.audio_tag].filter(Boolean);
    return `<p><strong>${escapeHtml(item.alias || labels[item.type] || "參考素材")}</strong> · ${escapeHtml(labels[item.type] || "參考")}<br><small>${escapeHtml(tags.join("、") || "文字設定")}</small></p>`;
  }).join("") : "這次依文字與首尾圖片設定生成。";
  const warnings = Array.isArray(compiled.warnings) ? compiled.warnings.filter(value => typeof value === "string" && value.trim()) : [];
  $("#compileWarnings").innerHTML = warnings.length ? `<strong>生成提醒</strong><ul>${warnings.map(value => `<li>${escapeHtml(value)}</li>`).join("")}</ul>` : "";
  $("#compileWarnings").classList.toggle("hidden", !warnings.length);
  $("#compileSummaryPanel").classList.remove("hidden");
  $("#compiledPrompt").textContent = compiled.prompt || "";
  $("#compiledPanel").classList.remove("hidden");
}

async function prepareGeneration(payload, reuse = true) {
  if (payload.video_model === "freevideo_vdn_h3") {
    const error = freevideoFastSelectionError(payload.freevideo_quality);
    if (error) throw new Error(error);
  }
  if (payload.freevideo_preview_first === true) {
    const reason = freevideoPreviewSelectionError(payload.freevideo_quality, payload.mode);
    if (reason) throw new Error(`${reason} 若要直接生成，請取消勾選。`);
  }
  const signature = generationPreflightSignature(payload);
  let compiled;
  const cached = generationPreflight?.compiled;
  const fallbackSeedChanged = cached?.prepared_payload?.h3_translation?.status === "unavailable"
    && cached.prepared_payload.seed !== payload.seed;
  const expired = cached?.review_expires_at && Date.parse(cached.review_expires_at) <= Date.now();
  if (reuse && generationPreflight?.signature === signature && !fallbackSeedChanged && !expired) compiled = cached;
  else {
    compiled = await api("/api/compile", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    validateReplacementSourceCompilation(payload, compiled);
    if (payload.freevideo_preview_first === true &&
        (compiled.freevideo_preview_first !== true || compiled.prepared_payload?.freevideo_preview_first !== true)) {
      throw new Error("主機尚未提供 FreeVideo 預覽續算，影片尚未送出。請更新並重新啟動 Studio。");
    }
    generationPreflight = { signature, compiled };
  }
  showGenerationPreflight(compiled);
  return { compiled, payload: { ...(compiled.prepared_payload || payload) } };
}

function showGenerationStage(message) {
  const note = $("#generationPreparationStatus");
  if (!note) return;
  note.textContent = message;
  note.classList.remove("hidden");
}

function finishGenerationReview(choice) {
  if (!generationReview) return;
  const review = generationReview;
  if (choice === "approve" && review.needsOriginalChoice && !review.originalChosen) return;
  generationReview = null;
  $("#generationReviewDialog").close();
  review.resolve(choice);
}

function chooseGenerationOriginal() {
  if (!generationReview?.needsOriginalChoice) return;
  generationReview.originalChosen = true;
  $("#generationReviewLanguageStatus").textContent = `已選擇使用原文。請檢查下方完整稿件，再按「${$("#approveGenerationReview").textContent}」。`;
  $("#approveGenerationReview").disabled = false;
}

function generationReviewPromptText(compiled, payload = {}) {
  const selection = compiled.video_model || payload.video_model || "h3";
  const model = ({ h3: "MiniMax H3", fasth3_omni_nvfp4: "FastH3-Omni NVFP4", pika_h3_flex: "Pika H3 Flex", h3_ref_patch: "H3 FL2VA + Ref Patch", freevideo_vdn_h3: "FreeVideo／VDN-H3", dmad_h3_8step: "DMAD H3 · 8 步" })[selection] || "未知影片模型";
  const quality = compiled.quality_mode || payload.quality_mode || "native";
  const freevideo = selection === "freevideo_vdn_h3";
  const freevideoPreview = freevideo && compiled.freevideo_preview_first === true;
  const freevideoRefinement = freevideo && compiled.freevideo_stage === "refinement";
  const staged = freevideoPreview || freevideoRefinement;
  const freevideoQuality = compiled.freevideo_quality || payload.freevideo_quality || "medium";
  const qualityLabel = freevideo ? ({ fast: "FreeVideo Fast · 兩步極速（實驗）", light: "FreeVideo Light · 快速預覽", medium: "FreeVideo Medium · 標準", high: "FreeVideo High · 精細", max: "FreeVideo Max · 極致" })[freevideoQuality] || freevideoQuality : ({ native: "原生／模型專用設定", turbo: "Turbo 快速預覽 · 自動適配", turbo_fast: "FL2VA Turbo · 4 步 v1.1", turbo_quality: "FL2VA Turbo · 8 步 v1.0", turbo_audio: "FL2VA Turbo · 4 步 v1.2", turbo_ref_quality: "Ref Turbo · 8 步 v1.0", turbo_fast_v13: "FL2VA Turbo · 4 步 v1.3", turbo_quality_v11: "FL2VA Turbo · 8 步 v1.1", turbo_ref_fast_v10: "Ref Turbo · 4 步 v1.0", turbo_ref_quality_v11: "Ref Turbo · 8 步 v1.1", turbo_sla: "實驗性 Turbo-SLA", sparse_experimental: "實驗性稀疏加速" })[quality] || quality;
  const stepsLabel = freevideoPreview ? "8 步（第一階段預覽）" : freevideoRefinement ? "3 步（接續精修）" : freevideo ? ({ fast: "2 步（單階段）", light: "8＋3 步（兩階段）", medium: "8＋3 步（兩階段）", high: "16 步（單階段）", max: "20 步（單階段）" })[freevideoQuality] || "依 FreeVideo 品質設定" : `${compiled.steps ?? payload.steps ?? "依模型設定"}${Number.isFinite(compiled.steps ?? payload.steps) ? " 步" : ""}`;
  const adapter = compiled.model_adapter || compiled.turbo_lora;
  const settings = [`模型：${model}`, `生成品質：${staged ? "FreeVideo 共用兩階段設定" : qualityLabel}`, `採樣步數：${stepsLabel}`, ...(freevideo && !staged && ["light", "medium"].includes(freevideoQuality) ? ["品質提醒：小尺寸的 Light／Medium 可能使用相同計畫，實際尺寸依作者保護規則調整，不保證品質或速度差異。"] : []), ...(adapter ? [`內建組件：${String(adapter).split(/[\\/]/).pop()}`] : []), ...(compiled.scheduler === "manual" ? ["時間表：作者專用設定"] : []), `片長：${compiled.actual_duration ?? compiled.duration ?? payload.duration ?? "依設定"} 秒`, `${staged ? "精修成品尺寸" : "尺寸"}：${compiled.width || "?"} × ${compiled.height || "?"}`, `Seed：${compiled.seed ?? payload.seed ?? "依保存設定"}`];
  if (selection === "dmad_h3_8step") settings.splice(3, 0, "採樣設定：LCM／simple · CFG 1 · 影片／聲音 Shift 12／2 · FP16 解碼");
  const mapping = Array.isArray(compiled.mapping) ? compiled.mapping : [];
  const warnings = Array.isArray(compiled.warnings) ? compiled.warnings : [];
  const materials = mapping.map(item => `${item.alias || "參考素材"} → ${[item.subject_tag, ...(item.picture_tags || []), ...(item.video_tags || []), ...(item.video_audio_tags || []), item.audio_tag].filter(Boolean).join("、") || "文字設定"}`);
  if (freevideoPreview) settings.push(`先生成影片預覽，精修需另行確認。${compiled.freevideo_preview_upscale_factor === 2 ? "兩階段流程優先使用兩倍放大。" : ""} 實際預覽尺寸依引擎的尺寸保護規則調整。`);
  if (freevideoRefinement) {
    const size = compiled.freevideo_preview_width && compiled.freevideo_preview_height
      ? ` · ${compiled.freevideo_preview_width}×${compiled.freevideo_preview_height}` : "";
    settings.push(`來源預覽：${compiled.freevideo_source_preview_id?.slice(0, 8) || "此工作"}${size}。接續已保存的第一階段結果，沿用稿件、素材與 Seed。`);
  }
  return `${settings.join("\n")}\n\n素材對應：\n${materials.length ? materials.join("\n") : freevideoRefinement ? "沿用來源預覽的素材與順序" : "依首尾圖片／文字設定"}\n\n${warnings.length ? `生成提醒：\n${warnings.join("\n")}\n\n` : ""}實際送給模型的稿件：\n${compiled.prompt || ""}`;
}

function requestGenerationReview(compiled, payload, { title = "生成前確認", receiptRequired = true, canRetry = true, replacementPlan = false } = {}) {
  if (generationReview) throw new Error("請先完成目前的稿件確認，或返回修改。");
  if (!compiled?.prompt?.trim()) throw new Error("主機沒有提供完整生成稿，影片尚未送出。請重新整理稿件。");
  if (receiptRequired && !compiled.review_receipt) throw new Error("主機尚未提供稿件確認功能，影片尚未送出。請更新並重新啟動 Studio。");
  const translation = payload?.h3_translation;
  const needsOriginalChoice = translation?.status === "unavailable";
  const freevideoPreview = compiled.freevideo_preview_first === true;
  const freevideoRefinement = compiled.freevideo_stage === "refinement";
  $("#generationReviewTitle").textContent = title;
  $("#generationReviewPromptTitle").textContent = replacementPlan ? "長片替換設定稿" : "實際送給模型的稿件";
  $("#approveGenerationReview").textContent = replacementPlan ? "確認設定並準備分段"
    : freevideoPreview ? "確認稿件並生成預覽" : freevideoRefinement ? "確認預覽並接續精修" : "確認稿件並生成";
  $("#cancelGenerationReview").textContent = freevideoRefinement ? "先不精修" : "返回修改";
  $("#closeGenerationReview").setAttribute("aria-label", freevideoRefinement ? "先不精修" : "返回修改");
  $("#generationReviewPrompt").textContent = compiled.prompt;
  $("#generationReviewSummary").textContent = generationReviewPromptText({ ...compiled, prompt: "" }, payload).replace(/\n\n實際送給模型的稿件：\n$/, "");
  $("#generationReviewLanguageStatus").textContent = needsOriginalChoice ? `${translation.reason_code === "timeout" ? "英文整理逾時" : "英文整理未完成"}，目前顯示原文。請選擇重試整理，或明確選擇使用原文；影片尚未送出。` : replacementPlan ? "先確認長片替換設定；每段的真正生成稿會在準備完成後逐段等待確認。這次確認只開始準備分段，不會立即送出影片生成。" : freevideoPreview
    ? "這次只送出第一階段。預覽完成後，可在工作卡播放並決定是否精修。"
    : freevideoRefinement ? "確認預覽後，從已保存的第一階段結果接續精修。"
      : "這是本次實際送給模型的完整稿件。確認前不會建立影片工作。";
  $("#generationReviewFallback").classList.toggle("hidden", !needsOriginalChoice);
  $("#retryGenerationReview").classList.toggle("hidden", !needsOriginalChoice || !canRetry);
  $("#approveGenerationReview").disabled = needsOriginalChoice;
  const pending = new Promise(resolve => { generationReview = { compiled, payload, resolve, needsOriginalChoice, originalChosen: false }; });
  $("#generationReviewDialog").showModal();
  return pending;
}

async function compilePreview() {
  const button = $("#compileButton");
  if (button.disabled || $("#renderButton").getAttribute("aria-busy") === "true") return null;
  if (($("#videoModel")?.value || "h3") !== "h3") {
    const error = videoModelSelectionError($("#videoModel").value, state.mode);
    if (error) { toast(error, true); return null; }
  }
  const renderButton = $("#renderButton");
  const renderWasDisabled = renderButton.disabled;
  setButtonBusy(button, true);
  renderButton.disabled = true;
  showGenerationStage("正在整理提示詞與參考素材；這一步還沒進影片佇列，本機模型可能需幾分鐘。");
  try {
    const payload = collectPayload();
    const { compiled: result } = await prepareGeneration(payload, false);
    showGenerationStage(result.prepared_payload?.h3_translation?.status === "unavailable"
      ? "英文整理未完成，已顯示原文與提醒；影片尚未送出。"
      : "影片內容準備完成，可檢查提示詞後開始生成。");
    toast(`提示詞已編譯，使用 ${result.asset_count} 個素材`);
    return result;
  } catch (error) {
    showGenerationStage(`內容準備失敗：${error.message}。影片尚未送出。`);
    toast(error.message, true);
    throw error;
  } finally {
    setButtonBusy(button, false);
    renderButton.disabled = renderWasDisabled;
  }
}

async function renderVideo() {
  const button = $("#renderButton");
  if (button.disabled || $("#compileButton").disabled) return null;
  if (($("#videoModel")?.value || "h3") !== "h3") {
    const error = videoModelSelectionError($("#videoModel").value, state.mode);
    if (error) { toast(error, true); return null; }
  }
  const unresolvedKeywords = promptKeywords();
  if (unresolvedKeywords.length && !confirm(`提示詞還有 ${unresolvedKeywords.length} 個 {{關鍵字}} 尚未替換：\n\n${unresolvedKeywords.slice(0, 8).join("、")}${unresolvedKeywords.length > 8 ? "…" : ""}\n\n仍要送出生成嗎？`)) return;
  if (state.mode === "replace") {
    const batchDuration = state.replacement.autoSplit && Number(state.replacement.videoInfo?.duration) > 15
      ? Math.max(...(state.replacement.segmentPlan || []).map(segment => Number(segment.input_duration) || 0), 5)
      : Number($("#duration").value);
    const highRisk = batchDuration > 10 || (Number($("#megapixels").value) >= 0.9 && batchDuration > 5);
    if (highRisk && !confirm("目前的解析度／時長對 16GB VRAM 有較高爆顯存風險。建議先改成 0.4MP、5 秒。仍要送出嗎？")) return;
  }
  const previewButton = $("#compileButton");
  setButtonBusy(button, true);
  previewButton.disabled = true;
  button.querySelector("span").textContent = "正在準備影片內容…";
  showGenerationStage("正在整理提示詞與參考素材；這一步還沒進影片佇列，本機模型可能需幾分鐘。");
  let submittedJob = null;
  try {
    if ($("#videoSeedAuto").getAttribute("aria-pressed") === "true" && generationPreflight?.signature !== generationPreflightSignature(collectPayload())) {
      $("#seed").value = randomVideoSeed($("#seed").value);
      persistForm();
    }
    const original = collectPayload();
    const signature = generationPreflightSignature(original);
    let prepared = await prepareGeneration(original);
    if (generationPreflightSignature(collectPayload()) !== signature) throw new Error("準備期間設定已變更，這次未送出。請確認設定後再生成。");
    while (true) {
      showGenerationStage("完整生成稿已準備好，等待你確認；影片尚未送入佇列。");
      const replacementPlan = prepared.compiled.review_kind === "replacement_plan";
      const title = replacementPlan ? "長片替換設定確認" : prepared.compiled.freevideo_preview_first === true ? "生成預覽前確認" : "生成前確認";
      const choice = await requestGenerationReview(prepared.compiled, prepared.payload, { title, replacementPlan });
      if (choice === "retry") { showGenerationStage("正在重新整理英文敘述；影片尚未送出。"); prepared = await prepareGeneration(original, false); continue; }
      if (choice !== "approve") { showGenerationStage("已返回修改，影片尚未送出。編輯內容與素材均保留。"); return null; }
      break;
    }
    if (generationPreflightSignature(collectPayload()) !== signature) throw new Error("設定已變更，原確認稿已失效；影片尚未送出，請重新檢查稿件。");
    const payload = { ...prepared.payload, review_receipt: prepared.compiled.review_receipt };
    button.querySelector("span").textContent = "正在送入工作佇列…";
    showGenerationStage("內容準備完成，正在提交影片工作…");
    const job = await api("/api/render", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    submittedJob = job;
    generationPreflight = null;
    const workLabel = job.freevideo_stage === "preview" ? "預覽" : "工作";
    if (job.freevideo_stage === "preview") expandedJobIds.add(job.id);
    showGenerationStage(`${workLabel} ${job.id.slice(0, 8)} 已加入佇列，可在生成工作查看進度。`);
    toast(`${workLabel} ${job.id.slice(0, 8)} 已加入佇列`);
    await loadJobs(true);
    $(".jobs-section").scrollIntoView({ behavior: "smooth" });
  } catch (error) {
    const message = submittedJob ? `工作 ${submittedJob.id.slice(0, 8)} 已送出，但列表更新失敗：${error.message}` : error.message;
    showGenerationStage(submittedJob ? message : `準備或提交失敗：${message}`);
    toast(message, true);
  } finally {
    setButtonBusy(button, false);
    previewButton.disabled = false;
    button.querySelector("span").textContent = $("#videoModel")?.value === "freevideo_vdn_h3" && $("#freevideoPreviewFirst")?.checked ? "開始生成預覽" : "開始生成影片";
  }
}

function statusLabel(status) {
  return ({ waiting: "等待中", queued: "等待中", preparing: "準備素材", awaiting_review: "等待確認稿件", running: "生成中", completed: "已完成", failed: "失敗", cancelled: "已取消", interrupted: "已中斷" })[status] || status;
}

function videoJobErrorPresentation(job) {
  const message = typeof job.error === "string" ? job.error : "";
  const detail = typeof job.error_detail === "string" && job.error_detail ? job.error_detail : message;
  if (!message && !detail) return null;
  const cpuOom = /\b(?:DefaultCPUAllocator|CPUAllocator)\b|\bCPU\s+(?:out of memory|not enough memory)\b/i.test(detail);
  const legacyOom = !cpuOom && (
    /\bAllocation on device\s+\d+\s+would exceed allowed memory\b/i.test(detail)
    || (/\bout of memory\b|\bOutOfMemoryError\b/i.test(detail)
      && /\bCUDA\b|\bGPU\b|\bdevice\s+\d+\b|\btorch(?:\.cuda)?\.OutOfMemoryError\b/i.test(detail))
  );
  if (job.error_code !== "gpu_out_of_memory" && !legacyOom) return { message, detail: "", node: "", oom: false };
  const node = job.error_node && typeof job.error_node === "object" ? job.error_node : {};
  const nodeName = node.title || node.type || "";
  const nodeLabel = [nodeName, node.id === undefined || node.id === null ? "" : `節點 ${node.id}`].filter(Boolean).join(" · ");
  return {
    message: job.error_code === "gpu_out_of_memory" && message && message !== detail
      ? message
      : "顯示卡記憶體不足，這次影片未完成。請降低解析度或縮短片長，再確認生成稿後重試；原稿與素材可繼續使用。",
    detail,
    node: nodeLabel,
    oom: true,
  };
}

function videoJobErrorHtml(job) {
  const error = videoJobErrorPresentation(job);
  if (!error) return "";
  if (!error.oom) return `<div class="job-error">${escapeHtml(error.message)}</div>`;
  return `<div class="job-error job-error-memory"><p>${escapeHtml(error.message)}</p><details class="job-error-technical"><summary>查看技術原文</summary>${error.node ? `<p>失敗步驟：${escapeHtml(error.node)}</p>` : ""}<pre>${escapeHtml(error.detail)}</pre></details></div>`;
}

function queueJobPresentation(job, queue = sharedQueueData) {
  const active = ["queued", "preparing", "running"].includes(job.status);
  const staleProgress = active && (job.progress_is_stale === true || queue?.jobs?.[job.id]?.progress_is_stale === true);
  const percent = value => staleProgress || value === null || value === undefined || value === "" || !Number.isFinite(Number(value)) ? null : Math.max(0, Math.min(100, Math.round(Number(value))));
  if (job.recovery_state === "engine_missing") return { label: job.status === "cancelled" ? "已取消" : "引擎紀錄遺失", detail: "引擎已無此工作，尚未取得完成影片；可套用原設定並重新確認稿件", progress: null, waiting: false };
  if (["monitoring", "unknown"].includes(job.recovery_state)) return { label: active ? "等待恢復確認" : statusLabel(job.status), detail: active ? "正在確認引擎紀錄，未確認仍在生成；不會自動重新送出" : "引擎執行紀錄未確認", progress: null, waiting: active };
  if (job.status === "awaiting_review") return { label: "等待確認稿件", detail: "請檢查本段完整生成稿；確認前不會開始本段生成", progress: percent(job.progress), waiting: true };
  if (job.status === "completed" && job.freevideo_stage === "preview") {
    return { label: "預覽完成", detail: job.freevideo_can_refine === true ? "播放預覽，滿意後接續精修" : "第一階段預覽", progress: null, waiting: false };
  }
  if (job.status === "completed" && job.freevideo_stage === "refinement") {
    return { label: "精修完成", detail: "精修成品已就緒", progress: percent(job.progress), waiting: false };
  }
  if (!active) return { label: statusLabel(job.status), detail: job.current_node || statusLabel(job.status), progress: percent(job.progress), waiting: false };
  const row = queue?.jobs?.[job.id];
  const phase = row?.phase;
  if (["remote_waiting", "remote_preparing", "remote_processing"].includes(phase) || job.engine_mode === "remote") {
    const remotePhase = ["remote_waiting", "remote_preparing", "remote_processing"].includes(phase)
      ? phase : { queued: "remote_waiting", preparing: "remote_preparing", running: "remote_processing" }[job.status];
    if (remotePhase === "remote_waiting") return { label: "遠端排隊中", detail: job.current_node || "等待遠端 GPU 主機執行", progress: null, waiting: true };
    if (remotePhase === "remote_preparing") return { label: "遠端準備中", detail: job.current_node || "正在準備或上傳遠端語音素材", progress: null, waiting: false };
    return { label: "遠端生成中", detail: staleProgress ? "遠端仍在執行，進度待同步" : job.current_node || "由遠端 GPU 主機生成語音", progress: percent(row?.progress ?? job.progress), waiting: false };
  }
  if (queue?.error_code === "studio_restart_required") return { label: "Studio 待重啟", detail: "介面已更新；請等工作完成後重啟 Studio，才能確認引擎順位。", progress: null, waiting: false };
  if (phase === "engine_waiting" && queue.available) {
    const position = Number.isInteger(row.position) && row.position > 0 ? row.position : null;
    const ahead = Number.isInteger(row.ahead_count) && row.ahead_count >= 0 ? row.ahead_count : null;
    return { label: position ? `排隊第 ${position} 位` : "引擎排隊", detail: ahead !== null ? `前方 ${ahead} 筆工作${position === 1 ? " · 下一個輪到" : ""}` : "已送達引擎，等待輪到", progress: null, waiting: true };
  }
  if (phase === "engine_running" && queue.available) return { label: "引擎生成中", detail: staleProgress ? "引擎仍在執行，進度待同步" : job.current_node || "正在生成", progress: percent(row.progress ?? job.progress), waiting: false };
  if (phase === "local_waiting") return { label: "本機待送出", detail: queue.stale ? "上次狀態：等待本機工作完成後送出" : "等待本機工作完成後送出 · 尚無引擎順位", progress: null, waiting: true };
  if (phase === "preparing" || (!row && job.status === "preparing")) return { label: "準備素材", detail: "正在準備或上傳素材", progress: null, waiting: false };
  if (phase === "finishing") return { label: "完成後處理", detail: "正在下載、轉檔或整理輸出", progress: null, waiting: false };
  if (phase === "local_processing") return { label: "本機處理中", detail: "由本機工作程序執行", progress: null, waiting: false };
  return { label: queue && !queue.available ? "狀態暫無法確認" : "確認狀態中", detail: queue && !queue.available ? "排隊資訊暫時無法取得，工作可能仍在進行" : "正在同步引擎狀態與排隊位置", progress: null, waiting: true };
}

function queueJobAttributes(job) {
  if (!["queued", "preparing", "running"].includes(job.status)) return "";
  return ` data-queue-job="${escapeHtml(job.id)}" data-queue-status="${escapeHtml(job.status)}" data-queue-progress="${escapeHtml(job.progress ?? "")}" data-queue-node="${escapeHtml(job.current_node || "")}" data-queue-engine-mode="${escapeHtml(job.engine_mode || "")}" data-queue-recovery-state="${escapeHtml(job.recovery_state || "")}" data-queue-error-code="${escapeHtml(job.error_code || "")}" data-queue-progress-is-stale="${job.progress_is_stale === true ? "true" : "false"}"`;
}

function queueJobBadgeHtml(job, className = "job-badge") {
  const style = job.status === "completed" && job.freevideo_stage === "preview" ? "preview-ready" : job.status || "draft";
  return `<span class="${className} ${escapeHtml(style)}"${queueJobAttributes(job)} data-queue-badge>${escapeHtml(queueJobPresentation(job).label)}</span>`;
}

function queueProgressContent(presentation) {
  const known = presentation.progress !== null;
  return `<div class="progress-track${known ? "" : " queue-progress-unmeasured"}"><span style="width:${known ? presentation.progress : 0}%"></span></div><small><span>${escapeHtml(presentation.detail)}</span><span>${known ? `${presentation.progress}%` : ""}</span></small>`;
}

function queueJobProgressHtml(job) {
  return `<div class="job-progress${queueJobPresentation(job).waiting ? " queue-job-waiting" : ""}"${queueJobAttributes(job)} data-queue-progress-panel>${queueProgressContent(queueJobPresentation(job))}</div>`;
}

function refreshQueueJobAnnotations() {
  $$('[data-queue-job]').forEach(element => {
    const job = { id: element.dataset.queueJob, status: element.dataset.queueStatus, progress: element.dataset.queueProgress, current_node: element.dataset.queueNode, engine_mode: element.dataset.queueEngineMode, recovery_state: element.dataset.queueRecoveryState, error_code: element.dataset.queueErrorCode, progress_is_stale: element.dataset.queueProgressIsStale === "true" };
    const presentation = queueJobPresentation(job);
    if (element.hasAttribute("data-queue-badge")) {
      element.textContent = presentation.label;
      element.title = presentation.detail;
    } else if (element.hasAttribute("data-queue-progress-panel")) {
      element.classList.toggle("queue-job-waiting", presentation.waiting);
      element.innerHTML = queueProgressContent(presentation);
    }
  });
}

function queueRowsHtml(rows, group) {
  const kinds = { video: "影片", music: "音樂", voice: "語音", sfx: "音效", image: "圖片", unknown: "其他工作" };
  return rows.map(row => {
    const rank = Number.isInteger(row.position) && row.position > 0 ? `第 ${row.position} 位` : "等待中";
    const phaseLabel = { engine_running: "執行中", engine_waiting: rank, local_waiting: "待送出", preparing: "準備素材", finishing: "完成後處理", local_processing: "本機處理", remote_waiting: "遠端排隊中", remote_preparing: "遠端準備中", remote_processing: "遠端生成中", unknown: "同步狀態中" }[row.phase] || "同步狀態中";
    const progressPhase = ["engine_running", "remote_processing"].includes(row.phase);
    const progress = progressPhase && row.progress_is_stale === true ? " · 進度待同步" : progressPhase && row.progress !== null && row.progress !== undefined && row.progress !== "" && Number.isFinite(Number(row.progress)) ? ` · ${Math.max(0, Math.min(100, Math.round(Number(row.progress))))}%` : "";
    const ahead = row.phase === "engine_waiting" && Number.isInteger(row.ahead_count) && row.ahead_count >= 0 ? ` · 前方 ${row.ahead_count} 筆` : "";
    const action = row.job_id && Object.hasOwn(kinds, row.kind) && row.kind !== "unknown" ? `<button type="button" class="button ghost small queue-work-link" data-queue-open="${escapeHtml(row.job_id)}" data-queue-kind="${escapeHtml(row.kind)}">查看工作</button>` : "";
    return `<li class="queue-work-row ${group}"><span class="queue-row-position">${escapeHtml(phaseLabel)}</span><div><strong>${escapeHtml(row.title || "未命名工作")}</strong><small>${escapeHtml(kinds[row.kind] || kinds.unknown)}${row.owner ? ` · ${escapeHtml(row.owner)}` : ""}${escapeHtml(ahead)}${escapeHtml(progress)}</small></div>${action}</li>`;
  }).join("");
}

async function revealQueueJob(kind, id) {
  if (!/^[a-f0-9]{32}$/.test(id)) return;
  let card;
  if (kind === "image") { window.open(`/images?job=${encodeURIComponent(id)}`, "_blank", "noopener"); return; }
  if (kind === "voice") {
    voiceFocusedJobId = id; openVoiceStudio(); await loadVoiceJobs(true);
    card = $(`[data-voice-job="${id}"]`);
  } else if (kind === "music") {
    musicFocusedJobId = id; openMusicStudio(); await loadMusicJobs(true);
    card = $(`[data-music-job="${id}"]`);
  } else if (kind === "sfx") {
    await window.H3SoundEffects?.workspace?.open();
    card = $(`[data-sfx-job="${id}"]`);
  } else if (kind === "video") {
    const job = await api(`/api/jobs/${id}`);
    if (job.shortfilm_project_id) {
      await loadShortFilmProjects(); activeShortFilmId = job.shortfilm_project_id;
      setWorkspace("shortfilm"); shortFilmJobSearch = id; shortFilmJobPage = 1;
      $("#shortfilmJobSearch").value = id; expandedShortFilmJobIds.add(id);
      await loadShortFilmJobs(true); card = $(`[data-shortfilm-job-id="${id}"]`);
    } else {
      setWorkspace("quick"); jobSearch = id; jobPage = 1;
      $("#jobSearch").value = id; expandedJobIds.add(id);
      await loadJobs(true); card = $(`[data-job-id="${id}"]`);
    }
  }
  if (card) {
    if (card.tagName === "DETAILS") card.open = true;
    card.scrollIntoView({ block: "center", behavior: "smooth" });
    const target = card.querySelector("button,summary,a"); target?.focus({ preventScroll: true });
  } else toast("工作清單已開啟；若工作剛完成，請重新整理清單。", true);
}

function renderSharedQueue() {
  const panel = $("#sharedQueue");
  if (!panel) return;
  const data = sharedQueueData;
  const available = data?.available === true;
  panel.classList.toggle("queue-idle", available && data.running_count === 0 && data.pending_count === 0 && data.local_waiting_count === 0 && !(data.local_active || []).length);
  const count = value => Number.isInteger(value) && value >= 0 ? String(value) : "—";
  $("#queueRunningCount").textContent = available ? count(data.running_count) : "—";
  $("#queuePendingCount").textContent = available ? count(data.pending_count) : "—";
  $("#queueLocalCount").textContent = count(data?.local_waiting_count);
  panel.classList.toggle("queue-unavailable", !available && Boolean(data));
  const date = data?.updated_at ? new Date(data.updated_at) : null;
  $("#queueUpdatedAt").textContent = date && !Number.isNaN(date.getTime()) ? `${data.stale ? "上次取得" : "更新於"} ${date.toLocaleTimeString("zh-TW", { hour12: false })}` : "尚未取得狀態";
  const allActive = Array.isArray(data?.local_active) ? data.local_active : [];
  const remotePhases = ["remote_waiting", "remote_preparing", "remote_processing"];
  const remoteActive = allActive.filter(row => remotePhases.includes(row.phase));
  const localActive = allActive.filter(row => !remotePhases.includes(row.phase));
  let message = "正在確認引擎排隊狀態...";
  if (data && !available) message = data.error || "目前無法取得引擎佇列，無法確認是否仍有工作執行。";
  else if (available && data.running_count > 0) message = `引擎正在執行 ${data.running_count} 筆工作${data.pending_count > 0 ? `，另有 ${data.pending_count} 筆等待輪到。` : "。"}`;
  else if (available && data.pending_count > 0) message = `引擎已收到 ${data.pending_count} 筆等待工作，正在同步執行狀態。`;
  else if (available) message = "引擎目前沒有已接收的執行或排隊工作。";
  const localProcessing = localActive.filter(row => row.phase !== "unknown").length;
  const unknown = localActive.length - localProcessing;
  if (localProcessing) message += ` 本機另有 ${localProcessing} 筆正在準備或處理，詳見清單。`;
  if (remoteActive.length) message += ` 遠端另有 ${remoteActive.length} 筆正在排隊、準備或生成，詳見清單。`;
  if (unknown) message += ` 另有 ${unknown} 筆工作正在確認引擎狀態。`;
  if (data?.stale) message += remoteActive.length
    ? ` ${localActive.length || data?.local_waiting?.length ? "本機與遠端" : "遠端"}資訊為上次取得的狀態。`
    : " 本機資訊為上次取得的狀態。";
  const messageElement = $("#queueStatusMessage");
  if (messageElement.textContent !== message) messageElement.textContent = message;
  const groups = [
    ["引擎執行", available ? data.running : [], "running"],
    ["引擎排隊", available ? data.pending : [], "pending"],
    ["本機待送出", data?.local_waiting, "local"],
    ["本機工作狀態", localActive, "local"],
    ["遠端工作狀態", remoteActive, "remote"],
  ].filter(([, rows]) => Array.isArray(rows) && rows.length);
  $("#queueWorkList").innerHTML = groups.length ? groups.map(([label, rows, group]) => `<section class="queue-work-group"><h3>${label}<span>${rows.length}</span></h3><ol>${queueRowsHtml(rows, group)}</ol></section>`).join("") : `<p class="queue-empty">${available ? "目前沒有待顯示的工作" : "引擎工作清單暫時無法取得"}</p>`;
}

async function loadSharedQueue() {
  if (sharedQueueLoading) return;
  sharedQueueLoading = true;
  const button = $("#refreshSharedQueue");
  if (button) button.disabled = true;
  $("#sharedQueue")?.setAttribute("aria-busy", "true");
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 8000);
  try {
    const data = await api("/api/queue", { signal: controller.signal });
    if (typeof data.available !== "boolean" || !data.jobs || typeof data.jobs !== "object") throw new Error("無法辨識排隊資訊，請更新並重新啟動 Studio。");
    if (data.available && ![data.running_count, data.pending_count].every(value => Number.isInteger(value) && value >= 0)) throw new Error("引擎排隊數量尚未提供。");
    sharedQueueData = { ...data, error_code: null, stale: false };
  } catch (error) {
    const restartRequired = error.status === 404 || (!Number.isInteger(error.status) && /\bHTTP 404\b/.test(error.message));
    const localJobs = Object.fromEntries(Object.entries(sharedQueueData?.jobs || {}).filter(([, row]) => ["local_waiting", "preparing", "finishing", "local_processing"].includes(row.phase)));
    sharedQueueData = { ...sharedQueueData, available: false, running_count: null, pending_count: null, running: [], pending: [], jobs: localJobs, stale: Boolean(sharedQueueData?.updated_at), error_code: restartRequired ? "studio_restart_required" : null, error: restartRequired ? "介面已更新，背景 Studio 尚未提供排隊資訊。請等生成工作完成後，更新並重新啟動 Studio：關閉 Studio 執行視窗，再執行 start_h3_studio.bat。只重新整理瀏覽器不會重啟 Studio。" : "排隊資訊暫時無法取得，請確認引擎連線；工作可能仍在進行。" };
  } finally {
    clearTimeout(timeout);
    sharedQueueLoading = false;
    if (button) button.disabled = false;
    $("#sharedQueue")?.setAttribute("aria-busy", "false");
    renderSharedQueue();
    refreshQueueJobAnnotations();
  }
}

function formatExecutionTime(seconds) {
  if (!Number.isFinite(Number(seconds))) return "尚未記錄";
  const total = Math.max(0, Math.round(Number(seconds)));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const remainder = total % 60;
  if (hours) return `${hours} 小時 ${minutes} 分 ${remainder} 秒`;
  if (minutes) return `${minutes} 分 ${remainder} 秒`;
  return `${remainder} 秒`;
}

function batchSegmentsHtml(job) {
  if (job.batch_type !== "replace_long" || !Array.isArray(job.segments)) return "";
  const completed = job.segments.filter(segment => segment.status === "completed").length;
  return `<div class="batch-segments">
    <div class="batch-segments-heading"><strong>完整長片替換進度</strong><span>${completed} / ${job.segments.length} 段完成</span></div>
    ${job.segments.map(segment => {
      const progress = Number(segment.progress) || (segment.status === "completed" ? 100 : 0);
      const child = { id: segment.child_job_id, status: segment.status || "waiting", progress };
      const range = `${Number(segment.core_start).toFixed(2)}–${Number(segment.core_end).toFixed(2)} 秒`;
      return `<div class="batch-segment"><strong>第 ${segment.index} 段</strong><div>${queueJobProgressHtml(child)}<small>${range}</small></div>${queueJobBadgeHtml(child, "batch-segment-status")}</div>`;
    }).join("")}
  </div>`;
}

function jobTimingValue(value) {
  if (!["number", "string"].includes(typeof value) || (typeof value === "string" && !value.trim())) return null;
  const number = Number(value);
  return Number.isFinite(number) && number >= 0 ? number : null;
}

function jobExecutionSeconds(job) {
  if (!["engine", "observed"].includes(job.execution_timing_source)) return null;
  return jobTimingValue(job.execution_seconds);
}

function jobExecutionLabel(job) {
  const seconds = jobExecutionSeconds(job);
  const active = ["queued", "preparing", "running"].includes(job.status);
  let timing = "生成耗時未確認";
  if (seconds !== null) timing = job.execution_timing_source === "engine"
    ? `生成耗時 ${formatExecutionTime(seconds)}`
    : `處理經過 ${formatExecutionTime(seconds)}（非引擎計時）`;
  else if (!job.execution_timing_source && job.status === "completed") {
    const historical = jobTimingValue(job.execution_seconds);
    if (historical !== null) timing = `歷史記錄耗時 ${formatExecutionTime(historical)}（未經引擎確認）`;
  }
  if (job.recovery_state === "engine_missing") return `引擎已無此工作 · ${timing}`;
  if (["monitoring", "unknown"].includes(job.recovery_state)) return `${active ? "等待恢復引擎紀錄" : "引擎紀錄未確認"} · ${timing}`;
  if (seconds !== null) return timing;
  if (["queued", "preparing", "running"].includes(job.status)) {
    const created = job.created_at ? new Date(job.created_at).getTime() : NaN;
    return Number.isFinite(created) ? `工作經過 ${formatExecutionTime(Math.max(0, (Date.now() - created) / 1000))}（含等待與處理）` : "等待與處理時間尚未記錄";
  }
  return timing;
}

function recipeAsset(assetId, assets) {
  return assetId && assets[assetId] ? { ...assets[assetId] } : null;
}

function recipeReference(reference, assets, id = uid()) {
  return {
    id,
    alias: reference.alias || "未命名素材",
    type: reference.type || "object",
    description: reference.description || "",
    images: (reference.image_asset_ids || []).map(assetId => recipeAsset(assetId, assets)).filter(Boolean),
    video: recipeAsset(reference.video_asset_id, assets),
    videoUseAudio: Boolean(reference.video_use_audio),
    audio: recipeAsset(reference.audio_asset_id, assets),
    voiceMode: reference.voice_mode || "timbre",
  };
}

function restoreLockedReferences(defaults, references, assets) {
  const restored = references.map(reference => recipeReference(reference, assets));
  const locked = defaults.map(preset => {
    const match = restored.find(item => item.alias.trim() === preset.alias);
    return match ? { ...match, id: preset.id, alias: preset.alias, type: preset.type } : structuredClone(preset);
  });
  const lockedAliases = new Set(defaults.map(item => item.alias));
  return [...locked, ...restored.filter(item => !lockedAliases.has(item.alias.trim()))];
}

async function loadJobRecipe(jobId) {
  return api(`/api/jobs/${jobId}/recipe`);
}

async function showJobPrompt(jobId) {
  const panel = $(`[data-job-recipe-panel="${jobId}"]`);
  if (!panel) return;
  if (!panel.classList.contains("hidden")) {
    panel.classList.add("hidden");
    return;
  }
  panel.classList.remove("hidden");
  const promptElement = $("[data-job-compiled-prompt]", panel);
  if (panel.dataset.loaded === "true") return;
  promptElement.textContent = "正在載入提示詞…";
  try {
    const recipe = await loadJobRecipe(jobId);
    promptElement.textContent = recipe.compiled_prompt || recipe.request?.prompt || "這筆工作沒有提示詞。";
    panel.dataset.loaded = "true";
  } catch (error) {
    promptElement.textContent = error.message;
    toast(error.message, true);
  }
}

async function reviewReplacementJobPrompt(jobId) {
  const job = await api(`/api/jobs/${jobId}`);
  if (job.status !== "awaiting_review" || !job.review?.id || !job.review.prompts?.length) { toast("本段稿件狀態已更新，請重新整理工作列表。", true); return null; }
  const item = job.review.prompts[0], reviewId = job.review.id;
  const choice = await requestGenerationReview({ ...item, actual_duration: item.duration }, { video_model: item.video_model, seed: item.seed, h3_translation: item.h3_translation }, { title: `${job.name || "長片替換"} · 本段生成前確認`, receiptRequired: false, canRetry: false });
  if (choice !== "approve") return null;
  const result = await api(`/api/jobs/${jobId}/approve`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ review_id: reviewId }) });
  toast("已確認本段生成稿。後續片段仍會逐段等待確認。"); await loadJobs(true); return result;
}

async function resumeReplacementJob(jobId) {
  const capabilities = await api("/api/scripts/status");
  if (capabilities.prompt_review_supported !== true) throw new Error("主機尚未提供逐段生成稿確認功能。請更新並重新啟動 Studio；工作尚未接續。");
  const result = await api(`/api/jobs/${jobId}/resume`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ require_prompt_review: true }) });
  toast("已接續準備未完成片段；每段完整生成稿均需確認後才生成。"); await loadJobs(true); return result;
}

async function reviewFreevideoRefinement(jobId) {
  if (freevideoRefinementRequests.has(jobId)) return null;
  freevideoRefinementRequests.add(jobId);
  const path = `/api/jobs/${encodeURIComponent(jobId)}`;
  try {
    const job = await api(path);
    if (job.status !== "completed" || job.freevideo_stage !== "preview" || job.freevideo_can_refine !== true) {
      throw new Error(job.freevideo_refine_error || "預覽狀態已更新，請查看工作卡上的精修狀態。");
    }
    const recipe = await loadJobRecipe(jobId);
    const choice = await requestGenerationReview({
      prompt: recipe.compiled_prompt, video_model: job.video_model, freevideo_quality: job.freevideo_quality,
      freevideo_stage: "refinement", freevideo_source_preview_id: jobId,
      freevideo_preview_width: job.freevideo_preview_width, freevideo_preview_height: job.freevideo_preview_height,
      actual_duration: job.duration, width: job.width, height: job.height,
      mapping: recipe.freevideo_mapping, seed: recipe.freevideo_seed ?? recipe.request?.seed,
    }, {}, { title: `${job.name || "FreeVideo"} · 接續精修`, receiptRequired: false, canRetry: false });
    if (choice !== "approve") return null;
    const result = await api(`${path}/refine`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ confirmed: true }),
    });
    expandedJobIds.add(jobId);
    expandedJobIds.add(result.id);
    toast(result.status === "completed" ? "精修成品已就緒。" : `精修工作 ${result.id.slice(0, 8)} 已加入佇列。`);
    await loadJobs(true);
    return result;
  } finally {
    freevideoRefinementRequests.delete(jobId);
  }
}

function originalGenerationRequest(request) {
  const restored = structuredClone(request);
  const fields = request.h3_translation?.source_texts;
  if (!fields || typeof fields !== "object" || Array.isArray(fields)) return restored;
  const allowed = /^(?:prompt|shortfilm_summary|shortfilm_soundscape|shortfilm_music|soundscape|music|references\.\d+\.description|storyboards\.\d+\.(?:description|camera|sound|motion_beats|effects)|mg_animation\.(?:character_position_detail|character_motion|reel_motion|symbol_post_stop_motion|background_motion|camera_motion_detail))$/;
  for (const [path, value] of Object.entries(fields)) {
    if (!allowed.test(path) || typeof value !== "string") continue;
    const keys = path.split(".");
    let target = restored;
    for (const key of keys.slice(0, -1)) {
      if (!target || typeof target !== "object" || !Object.prototype.hasOwnProperty.call(target, key)) { target = null; break; }
      target = target[key];
    }
    const key = keys.at(-1);
    if (target && typeof target === "object" && Object.prototype.hasOwnProperty.call(target, key) && typeof target[key] === "string") target[key] = value;
  }
  return restored;
}

async function applyJobRecipe(jobId) {
  const recipe = await loadJobRecipe(jobId);
  const raw = originalGenerationRequest(recipe.request || {});
  if (raw.video_model && !["h3", "fasth3_omni_nvfp4", "pika_h3_flex", "h3_ref_patch", "freevideo_vdn_h3", "dmad_h3_8step"].includes(raw.video_model)) throw new Error("這筆紀錄使用尚未支援的影片模型；未套用設定，請更新 Studio 或選擇其他紀錄。");
  const previousModel = $("#videoModel")?.value || state.form?.video_model || "h3";
  if (previousModel === "h3" && (raw.video_model || "h3") !== "h3") rememberH3ModelSettings();
  const assets = recipe.assets || {};
  const mode = raw.mode || "t2v";
  keyframePrepareVersion++;
  state.firstImage = null;
  state.lastImage = null;
  setMode(mode);
  $("#videoModel").value = raw.video_model || "h3";
  if (typeof syncVideoModelStatus === "function") syncVideoModelStatus();
  $("#qualityMode").value = raw.quality_mode || "native";
  if (raw.video_model === "freevideo_vdn_h3" || raw.freevideo_quality) $("#freevideoQuality").value = raw.freevideo_quality || "medium";
  if (raw.video_model === "freevideo_vdn_h3" && $("#freevideoPreviewFirst")) {
    $("#freevideoPreviewFirst").checked = raw.freevideo_preview_first === true && recipe.job?.freevideo_stage !== "refinement";
  }
  $("#videoVae").value = ["auto", "int8", "fp16"].includes(raw.video_vae) ? raw.video_vae : "auto";
  state.customLoras = structuredClone(raw.custom_loras || []);
  renderLoraPanels();

  const formFields = {
    aspectRatio: "aspect_ratio", megapixels: "megapixels", duration: "duration", seed: "seed",
    steps: "steps", scheduler: "scheduler", refImageSize: "ref_image_size", qualityMode: "quality_mode", keyframeFit: "keyframe_fit",
    motionProfile: "motion_profile", motionIntensity: "motion_intensity", physicsStyle: "physics_style",
    cameraResponse: "camera_response", prompt: "prompt",
  };
  for (const [elementId, requestKey] of Object.entries(formFields)) {
    if (raw[requestKey] !== undefined && $(`#${elementId}`)) $(`#${elementId}`).value = raw[requestKey];
  }
  const hasRetime = Number.isFinite(Number(raw.retime_duration)) && Number(raw.retime_duration) > 0;
  $("#retimeEnabled").checked = hasRetime;
  if (hasRetime) $("#retimeDuration").value = raw.retime_duration;
  $("#retimeDuration").disabled = !hasRetime;
  $("#exportFrames").checked = raw.export_frames === true;
  $("#memoryOptimization").checked = raw.memory_optimization === true;
  $("#translateDirections").checked = raw.translate_directions !== false;
  $("#jobName").value = recipe.job?.name || raw.job_name || "";
  state.modePrompts ||= {};
  state.modePrompts[mode] = raw.prompt || "";

  if (mode === "fl2va") {
    state.firstImage = recipeAsset(raw.first_image_asset_id, assets);
    state.lastImage = recipeAsset(raw.last_image_asset_id, assets);
  }
  if (mode === "symbol_loop") {
    const prepared = recipeAsset(raw.first_image_asset_id, assets);
    state.symbolLoop = {
      ...structuredClone(defaultState.symbolLoop),
      sourceAsset: prepared,
      preparedAsset: prepared,
      sourceName: prepared?.name || "已套用的圖騰素材",
    };
  }
  if (["extend", "r2v"].includes(mode)) {
    const frame = recipeAsset(raw.first_image_asset_id, assets);
    const sourceAsset = recipeAsset(raw.continuation_source_asset_id, assets);
    state.continuation = {
      ...structuredClone(defaultState.continuation),
      sourceJobId: raw.continuation_source_job_id || null,
      sourceAsset,
      lastFrame: frame,
      sourceName: sourceAsset?.name || frame?.name || recipe.job?.name || "已套用的續接來源",
      merge: Boolean(raw.continuation_merge),
      audio: raw.continuation_audio || "both",
    };
  }

  const references = raw.references || [];
  if (mode === "replace") {
    const reference = references[0] || {};
    const video = recipeAsset(reference.video_asset_id, assets);
    state.replacement = {
      ...structuredClone(defaultState.replacement),
      alias: reference.alias || "新角色",
      target: raw.replacement_target || "動態參考影片中的主要角色",
      description: reference.description || "",
      images: (reference.image_asset_ids || []).map(id => recipeAsset(id, assets)).filter(Boolean),
      sourceImages: (raw.replacement_source_image_asset_ids || []).map(id => recipeAsset(id, assets)).filter(Boolean),
      video,
      videoUseAudio: Boolean(reference.video_use_audio),
      videoInfo: video?.video_info || null,
      segmentPlan: video?.replacement_plan_smart || video?.replacement_plan_balanced || [],
      autoSplit: raw.replacement_auto_split !== false,
      continuity: raw.replacement_continuity !== false,
      splitStrategy: raw.replacement_split_strategy || "smart",
      audioMode: raw.replacement_audio_mode || "original",
      defaultPrompt: raw.prompt || "",
      safeDefaultsApplied: true,
    };
  } else if (mode === "popup_panel") {
    state.popupReferences = restoreLockedReferences(defaultState.popupReferences, references, assets);
    state.popupPanel = { safeDefaultsApplied: true };
  } else if (mode === "mg_animation") {
    state.mgReferences = restoreLockedReferences(defaultState.mgReferences, references, assets);
    const mg = raw.mg_animation || {};
    state.mgAnimation = {
      ...structuredClone(defaultState.mgAnimation), safeDefaultsApplied: true,
      characterPosition: mg.character_position ?? defaultState.mgAnimation.characterPosition,
      characterPositionDetail: mg.character_position_detail ?? defaultState.mgAnimation.characterPositionDetail,
      characterMotion: mg.character_motion ?? defaultState.mgAnimation.characterMotion,
      reelMotionModel: mg.reel_motion_model ?? defaultState.mgAnimation.reelMotionModel,
      reelDirection: mg.reel_direction ?? defaultState.mgAnimation.reelDirection,
      reelStopOrder: mg.reel_stop_order ?? defaultState.mgAnimation.reelStopOrder,
      reelStopStagger: mg.reel_stop_stagger ?? defaultState.mgAnimation.reelStopStagger,
      reelMotion: mg.reel_motion ?? defaultState.mgAnimation.reelMotion,
      symbolPostStopMotion: mg.symbol_post_stop_motion ?? defaultState.mgAnimation.symbolPostStopMotion,
      backgroundMotionLevel: mg.background_motion_level ?? defaultState.mgAnimation.backgroundMotionLevel,
      backgroundMotion: mg.background_motion ?? defaultState.mgAnimation.backgroundMotion,
      cameraMotion: mg.camera_motion ?? defaultState.mgAnimation.cameraMotion,
      cameraMotionDetail: mg.camera_motion_detail ?? defaultState.mgAnimation.cameraMotionDetail,
    };
  } else {
    state.references = references.map(reference => recipeReference(reference, assets));
  }

  state.storyboards = (raw.storyboards || []).map(shot => ({
    id: uid(), duration: shot.duration ?? 2, description: shot.description || "", camera: shot.camera || "",
    dialogue: shot.dialogue || "", sound: shot.sound || "", motionBeats: shot.motion_beats || "",
    effects: shot.effects || "", guideMode: shot.guide_mode || "reference", image: recipeAsset(shot.image_asset_id, assets),
  }));

  if (mode === "replace" && state.replacement.video && !state.replacement.videoInfo) {
    try { await prepareReplacementVideo(); }
    catch (error) { toast(`影片設定已套用，但重新分析失敗：${error.message}`, true); }
  }

  renderKeyframePreview("first", state.firstImage, "起始圖片", false);
  renderKeyframePreview("last", state.lastImage, "結束圖片", true);
  renderReplacement();
  renderSymbolLoop();
  renderContinuation();
  renderMgAnimation();
  renderReferences();
  renderStoryboards();
  updateSummary();
  saveState();
  $("#modeGrid").scrollIntoView({ behavior: "smooth", block: "start" });
  toast(recipe.missing_assets?.length
    ? `設定已套用；有 ${recipe.missing_assets.length} 個舊素材已不存在，請重新加入。`
    : "已套用完整生成設定，可以直接微調後再次生成。", Boolean(recipe.missing_assets?.length));
}

function renderContinuation() {
  const continuation = state.continuation;
  const multimodal = state.mode === "r2v";
  const preview = $("#continuationPreview");
  const frame = $(".continuation-frame", preview);
  const hasSource = Boolean(continuation.lastFrame);
  preview.classList.toggle("empty", !hasSource);
  frame.style.backgroundImage = hasSource ? `url("${continuation.lastFrame.url}")` : "";
  $("#continuationSourceName").textContent = hasSource ? continuation.sourceName : "尚未選擇影片";
  if (hasSource && continuation.sourceInfo) {
    const info = continuation.sourceInfo;
    $("#continuationSourceInfo").textContent = `${info.width} × ${info.height} · ${Number(info.duration || 0).toFixed(2)} 秒 · 已擷取最後一幀`;
  } else {
    $("#continuationSourceInfo").textContent = "選擇後會顯示最後一幀與影片資訊";
  }
  $("#continuationTitle").textContent = multimodal ? "參考上一段影片結尾" : "選擇上一段影片";
  $("#continuationDescription").textContent = multimodal
    ? "自動擷取最後一幀，作為多模態新影片的開頭構圖與連續性參考"
    : "自動擷取最後一幀，作為新影片的精確起始畫面";
  $("#continuationSourceKind").textContent = multimodal ? "OPENING REFERENCE" : "CONTINUATION SOURCE";
  $("#multimodalContinuationNote").classList.toggle("hidden", !multimodal);
  $("#continuationOptions").classList.toggle("hidden", multimodal);
  $("#continuationMerge").checked = Boolean(continuation.merge);
  $("#continuationAudio").value = continuation.audio || "both";
}

function renderContinuationJobs(jobs) {
  const select = $("#continuationJob");
  const selected = state.continuation.sourceJobId || select.value;
  const completed = jobs.filter(job => job.status === "completed" && job.output && job.freevideo_stage !== "preview");
  select.innerHTML = `<option value="">選擇一支已完成影片</option>${completed.map(job => {
    const date = new Date(job.created_at).toLocaleString("zh-TW", { hour12: false });
    const label = job.name ? `${job.name} · ${modeLabels[job.mode] || job.mode}` : (modeLabels[job.mode] || job.mode);
    return `<option value="${escapeHtml(job.id)}">${escapeHtml(label)} · ${job.width}×${job.height} · ${escapeHtml(date)} · ${job.id.slice(0, 8)}</option>`;
  }).join("")}`;
  if (completed.some(job => job.id === selected)) select.value = selected;
}

async function prepareContinuation(source) {
  const result = await api("/api/continuation/prepare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(source),
  });
  state.continuation.sourceJobId = result.source_job_id || null;
  state.continuation.sourceAsset = result.source_asset_id
    ? { id: result.source_asset_id, name: result.source_name }
    : null;
  state.continuation.lastFrame = result.last_frame;
  state.continuation.sourceName = result.source_name;
  state.continuation.sourceInfo = {
    width: result.width,
    height: result.height,
    duration: result.duration,
    fps: result.fps,
  };
  $("#aspectRatio").value = result.aspect_ratio;
  $("#megapixels").value = String(result.megapixels);
  renderContinuation();
  updateSummary();
  saveState();
  toast(state.mode === "r2v"
    ? "已加入上一段最後一幀，將作為多模態影片的開頭參考。"
    : "已擷取上一段最後一幀，解析度也已自動匹配。");
}

async function useContinuationFile(file) {
  if (!acceptsReferenceFile(file, "video")) throw new Error("請拖入 MP4、MOV、WebM、MKV 或 AVI 影片。");
  const asset = await uploadFile(file, "continuation-video");
  await prepareContinuation({ asset_id: asset.id });
}

function loadJobs(force = false) {
  if (jobsPoll) {
    if (force || jobsPoll.page !== jobPage || jobsPoll.search !== jobSearch) {
      jobsPoll.pending = true;
      jobsPoll.force ||= Boolean(force);
    }
    return jobsPoll.promise;
  }
  const poll = { page: jobPage, search: jobSearch, force: Boolean(force), pending: true, promise: null };
  jobsPoll = poll;
  poll.promise = (async () => {
    try {
      do {
        poll.pending = false;
        poll.page = jobPage;
        poll.search = jobSearch;
        const force = poll.force;
        poll.force = false;
        await loadJobsPage(poll, force);
      } while (poll.pending);
    } finally { if (jobsPoll === poll) jobsPoll = null; }
  })();
  return poll.promise;
}

async function loadJobsPage(request, force) {
  const current = () => {
    if (request.pending || request.page !== jobPage || request.search !== jobSearch) { request.pending = true; return false; }
    return true;
  };
  try {
    const query = encodeURIComponent(request.search);
    const response = await api(`/api/jobs?page=${request.page}&page_size=20&q=${query}&workspace=quick`);
    if (!current()) return;
    let jobs;
    let meta;
    let page = request.page;
    let totalPages;
    if (Array.isArray(response)) {
      const filtered = request.search ? response.filter(job => `${job.name || ""} ${job.id} ${job.mode}`.toLowerCase().includes(request.search.toLowerCase())) : response;
      totalPages = Math.max(1, Math.ceil(filtered.length / 20));
      page = Math.min(page, totalPages);
      jobs = filtered.slice((page - 1) * 20, page * 20);
      meta = { total: filtered.length, total_pages: totalPages, page };
    } else {
      jobs = response.items || [];
      page = response.page || 1;
      totalPages = response.total_pages || 1;
      meta = response;
    }
    if (force || Date.now() - lastJobOptionsLoad > 10000) {
      try {
        const options = await api("/api/jobs/options");
        if (!current()) return;
        renderContinuationJobs(options);
        lastJobOptionsLoad = Date.now();
      } catch {
        if (!current()) return;
        renderContinuationJobs(jobs);
      }
    }
    if (!current()) return;
    jobPage = page;
    jobTotalPages = totalPages;
    $("#jobPagination").classList.toggle("hidden", jobTotalPages <= 1);
    $("#jobPageLabel").textContent = `第 ${jobPage} / ${jobTotalPages} 頁 · 共 ${meta.total || 0} 筆`;
    $("#previousJobPage").disabled = jobPage <= 1;
    $("#nextJobPage").disabled = jobPage >= jobTotalPages;
    const hasActiveJob = jobs.some(job => ["queued", "preparing", "running"].includes(job.status));
    const signature = JSON.stringify({ jobs, meta, activeSecond: hasActiveJob ? Math.floor(Date.now() / 1000) : 0 });
    if (!force && signature === lastJobsSignature) return;
    if (!force && $$(".job-video").some(video => !video.paused)) return;
    lastJobsSignature = signature;
    $("#jobEmpty").classList.toggle("hidden", jobs.length > 0);
    $("#jobList").innerHTML = jobs.map(job => {
      const active = ["queued", "preparing", "running", "awaiting_review"].includes(job.status);
      const preview = job.freevideo_stage === "preview";
      const refinement = job.freevideo_stage === "refinement";
      const finalVideo = job.status === "completed" && !preview;
      const previewVideo = job.status === "completed" && preview;
      const date = new Date(job.created_at).toLocaleString("zh-TW", { hour12: false });
      const previewSize = Number.isInteger(job.freevideo_preview_width) && Number.isInteger(job.freevideo_preview_height)
        ? `${job.freevideo_preview_width}×${job.freevideo_preview_height}` : "";
      const fallbackName = `${modeLabels[job.mode] || job.mode} · ${previewSize || `${job.width}×${job.height}`}`;
      const modelLabel = ({ h3: "MiniMax H3", fasth3_omni_nvfp4: "FastH3-Omni NVFP4", pika_h3_flex: "Pika H3 Flex", h3_ref_patch: "H3 FL2VA + Ref Patch", freevideo_vdn_h3: "FreeVideo／VDN-H3", dmad_h3_8step: "DMAD H3 · 8 步" })[job.video_model || "h3"] || "未知影片模型";
      const title = job.name || fallbackName;
      const executionLabel = jobExecutionLabel(job);
      const batchLabel = job.batch_type === "replace_long" ? ` · 完整長片 ${job.segments?.length || 0} 段` : preview ? " · 第一階段預覽" : refinement ? " · 接續精修" : "";
      const hasRetime = Boolean(job.retimed && job.original_local_output);
      const frameSequence = job.frame_sequence && job.frame_sequence.filename ? job.frame_sequence : null;
      const durationLabel = hasRetime
        ? `原始 ${Number(job.original_duration).toFixed(2)} 秒 → 節奏版 ${Number(job.duration).toFixed(2)} 秒`
        : `影片 ${Number(job.duration).toFixed(2)} 秒`;
      const subtitle = job.name ? `${modelLabel} · ${fallbackName}${batchLabel} · ${date} · ${durationLabel} · ${executionLabel} · ${job.id.slice(0, 8)}` : `${modelLabel} · ${date}${batchLabel} · ${durationLabel} · ${executionLabel} · ${job.id.slice(0, 8)}`;
      const open = active || expandedJobIds.has(job.id);
      const linkedId = previewVideo ? job.freevideo_refinement_job_id : refinement ? job.freevideo_source_preview_id : null;
      const linkedLabel = previewVideo ? "查看精修工作" : "查看來源預覽";
      const recomputed = refinement && job.freevideo_first_pass_reused === false;
      const previewNote = previewVideo ? job.freevideo_refine_error || (job.freevideo_can_refine === true
        ? "播放預覽確認動作與構圖。滿意後可接續精修。"
        : job.freevideo_refinement_status === "completed" ? "精修成品已就緒。"
          : linkedId ? "可查看接續精修工作。" : "這份預覽目前無法接續精修。") : "";
      return `
        <details class="job-card ${job.favorite ? "favorite" : ""}" data-job-id="${job.id}" ${open ? "open" : ""}>
          <summary class="job-summary">
            <div class="job-title"><button class="job-favorite ${job.favorite ? "active" : ""}" data-job-favorite="${job.id}" data-favorite="${job.favorite ? "true" : "false"}" type="button" title="${job.favorite ? "取消我的最愛" : "加入我的最愛"}">★</button>${queueJobBadgeHtml(job)}<div><strong>${escapeHtml(title)}</strong><small>${escapeHtml(subtitle)}</small></div></div>
            ${queueJobProgressHtml(job)}
            <span class="job-chevron">⌄</span>
          </summary>
          <div class="job-detail">
            <div class="job-detail-copy"><small>完整工作編號：${escapeHtml(job.id)}</small><small>工作時間：${escapeHtml(executionLabel)}</small>${recomputed ? "<small>引擎重新採樣第一階段。請對照來源預覽確認畫面。</small>" : ""}${hasRetime ? `<small>節奏處理：原始 ${Number(job.original_duration).toFixed(2)} 秒，已調整為 ${Number(job.duration).toFixed(2)} 秒</small>` : ""}${frameSequence ? `<small>連續圖：${Number(frameSequence.frame_count)} 張 PNG · ${Number(frameSequence.width)}×${Number(frameSequence.height)} · ${Number(frameSequence.fps).toFixed(2)} FPS</small>` : ""}${job.output?.filename ? `<small>輸出檔名：${escapeHtml(job.output.filename)}</small>` : ""}</div>
            <div class="job-actions">
              ${previewVideo && job.freevideo_can_refine === true ? `<button class="button primary" data-job-refine="${escapeHtml(job.id)}" type="button" ${freevideoRefinementRequests.has(job.id) ? "disabled" : ""}>${linkedId ? "重試接續精修" : "接續精修"}</button>` : ""}
              ${linkedId ? `<button class="button secondary" data-job-linked-video="${escapeHtml(linkedId)}" type="button">${linkedLabel}</button>` : ""}
              ${job.batch_type === "replace_long" && job.status === "awaiting_review" ? `<button class="button primary" data-job-review="${job.id}" type="button">檢查本段生成稿</button>` : ""}
              <button class="button ghost" data-job-show-prompt="${job.id}" type="button">查看生成提示詞</button>
              ${job.face_repair ? "" : `<button class="button secondary" data-job-apply="${job.id}" type="button">快速套用</button>`}
              ${job.status === "completed" && job.video_model !== "freevideo_vdn_h3" ? `<button class="button secondary" data-face-repair="${job.id}" type="button">臉部修復</button>` : ""}
              ${finalVideo ? `<a class="button secondary" href="/editor?job=${encodeURIComponent(job.id)}" target="_blank" rel="noopener">✂ 剪輯影片</a>` : ""}
              <button class="button ghost" data-job-rename="${job.id}" data-job-name="${escapeHtml(job.name || "")}" type="button">重新命名</button>
              ${previewVideo || finalVideo ? `<a class="button secondary" href="/api/jobs/${job.id}/video?download=1" download>${previewVideo ? "下載預覽" : hasRetime ? "下載節奏版" : "下載"}</a>${hasRetime ? `<a class="button ghost" href="/api/jobs/${job.id}/video?original=1&download=1" download>下載原始版</a>` : ""}` : ""}
              ${frameSequence ? `<a class="button secondary" href="/api/jobs/${job.id}/frames" download>下載連續圖 ZIP</a>` : ""}
              ${active ? `<button class="button ghost" data-job-cancel="${job.id}" type="button">取消</button>` : ""}
              ${job.batch_type === "replace_long" && ["failed", "cancelled", "interrupted"].includes(job.status) ? `<button class="button secondary" data-job-resume="${job.id}" type="button">從未完成片段接續</button>` : ""}
              ${["completed", "failed", "cancelled", "interrupted"].includes(job.status) ? `<button class="button danger" data-job-delete="${job.id}" type="button">刪除項目</button>` : ""}
            </div>
            ${batchSegmentsHtml(job)}
            ${job.preview_version ? `<div class="job-live-preview"><div><span>TAEH3 LIVE PREVIEW</span><strong>${active ? "生成中近似畫面" : "最後一張生成預覽"}</strong><small>這是低成本潛空間預覽，細節與最終影片可能不同。</small></div><img src="/api/jobs/${job.id}/preview?v=${encodeURIComponent(job.preview_version)}" alt="${escapeHtml(title)}生成中預覽"></div>` : ""}
            <div class="job-recipe hidden" data-job-recipe-panel="${job.id}"><div class="job-recipe-heading"><strong>實際送給 AI 的生成提示詞</strong><button class="text-button" data-job-copy-prompt="${job.id}" type="button">複製提示詞</button></div><pre data-job-compiled-prompt></pre></div>
            ${videoJobErrorHtml(job)}
            ${job.merge_error ? `<div class="job-error">${escapeHtml(job.merge_error)}</div>` : ""}
            ${job.retime_error ? `<div class="job-error">${escapeHtml(job.retime_error)}</div>` : ""}
            ${job.frame_export_error ? `<div class="job-error">${escapeHtml(job.frame_export_error)}</div>` : ""}
            ${previewVideo ? `<div class="job-preview-note"><strong>第一階段預覽${previewSize ? ` · ${previewSize}` : ""}</strong><small>${escapeHtml(previewNote)} 精修目標 ${escapeHtml(job.width)}×${escapeHtml(job.height)}。</small></div>` : ""}
            ${previewVideo || finalVideo ? `${hasRetime ? '<div class="job-video-label">節奏預覽版</div>' : ""}<video class="job-video" controls preload="none" data-src="/api/jobs/${job.id}/video" aria-label="${previewVideo ? "第一階段影片預覽" : refinement ? "精修成品" : "生成影片"}"></video>` : ""}
          </div>
        </details>
      `;
    }).join("");
    $$(".job-card[open] .job-video").forEach(video => {
      if (!video.src) video.src = video.dataset.src;
    });
  } catch (error) {
    if (current()) console.warn(error);
  }
}

function showEngineStarting() {
  if (!engineStartingAt) engineStartingAt = Date.now();
  const elapsed = Math.max(0, Math.floor((Date.now() - engineStartingAt) / 1000));
  $("#statusDot").className = "status-dot starting";
  $("#statusText").textContent = `ComfyUI 啟動中 · ${elapsed} 秒`;
  $("#deviceName").textContent = "正在載入模型引擎";
  $("#startEngine").classList.remove("hidden");
  $("#startEngine").disabled = true;
  $("#startEngine").textContent = "啟動中...";
}

async function checkStatus() {
  if (statusLoading) return;
  statusLoading = true;
  try {
    const data = await api("/api/status", { readTimeoutMs: 30000 });
    if (typeof data.ready !== "boolean") throw new Error("引擎狀態回應不完整。");
    if (data.studio_role) applyStudioRole({ studio_role: data.studio_role });
    engineModelInventory = data.models || {};
    videoModelSupported = data.video_model_supported === true;
    videoModelProfiles = Array.isArray(data.video_models) ? data.video_models : [];
    syncVideoModelStatus();
    syncVideoVaeHints();
    syncQualityMode(...dimensions());
    syncShortFilmAcceleration();
    const remote = data.connection_mode === "remote";
    $("#executionMode").textContent = remote ? "遠端 GPU" : "本機 GPU";
    $("#renderNote").textContent = remote
      ? "素材會傳送到你設定的遠端 ComfyUI；完成影片會存回這台面板電腦。"
      : "工作會依序進入本機 GPU 佇列。";
    if (data.ready) {
      engineStartingAt = 0;
      $("#statusDot").className = "status-dot ready";
      $("#statusText").textContent = remote ? "遠端 ComfyUI 已連線" : "本機 ComfyUI 已就緒";
      $("#deviceName").textContent = data.device ? data.device.replace(/^cuda:\d+\s*/, "") : "引擎已就緒";
      $("#startEngine").classList.add("hidden");
      $("#startEngine").disabled = false;
      $("#startEngine").textContent = "啟動引擎";
    } else if (data.starting || engineStartingAt) {
      showEngineStarting();
    } else {
      $("#statusDot").className = "status-dot error";
      $("#statusText").textContent = remote ? "遠端 ComfyUI 無法連線" : "本機 ComfyUI 尚未啟動";
      $("#deviceName").textContent = remote ? "等待遠端主機" : "等待引擎";
      $("#startEngine").classList.toggle("hidden", !data.can_start);
      $("#startEngine").disabled = !data.can_start;
      $("#startEngine").textContent = "啟動引擎";
    }
  } catch {
    if (engineStartingAt) showEngineStarting();
    else {
      $("#statusDot").className = "status-dot error";
      $("#statusText").textContent = "暫時無法檢查引擎 · 正在重新連線";
      $("#deviceName").textContent = "連線恢復後會自動更新，工作仍可能進行中";
    }
  } finally {
    statusLoading = false;
  }
}

function refreshStudioConnection() {
  if (document.hidden) return;
  checkStatus();
  loadSharedQueue();
  loadJobs();
}

function addReference() {
  const references = activeReferences();
  const popupMode = state.mode === "popup_panel";
  const mgMode = state.mode === "mg_animation";
  let alias;
  if (popupMode) {
    const usedAliases = new Set(references.map(item => item.alias.trim().toLocaleLowerCase()));
    let index = 1;
    do alias = `面板素材${index++}`; while (usedAliases.has(alias.toLocaleLowerCase()));
  } else if (mgMode) {
    const usedAliases = new Set(references.map(item => item.alias.trim().toLocaleLowerCase()));
    let index = 1;
    do alias = `MG素材${index++}`; while (usedAliases.has(alias.toLocaleLowerCase()));
  } else {
    alias = `角色${references.length + 1}`;
  }
  references.push({ id: uid(), alias, type: popupMode || mgMode ? "object" : "character", description: "", images: [], video: null, videoUseAudio: false, audio: null, voiceMode: "timbre" });
  renderReferences();
  updateSummary();
  saveState();
}

function addStoryboard() {
  const guideMode = ["r2v", "mg_animation"].includes(state.mode) ? "reference" : "exact";
  state.storyboards.push({ id: uid(), duration: 2, description: "", camera: "", dialogue: "", sound: "", motionBeats: "", effects: "", guideMode, image: null });
  renderStoryboards();
  saveState();
}

function replacementPrompt() {
  const alias = state.replacement?.alias?.trim() || "新角色";
  const target = state.replacement?.target?.trim() || "動態參考影片中的主要角色";
  return `[Shot 1] Create ${alias} as the only visual replacement for ${target} in the uploaded source video. Use any original-character identification images only to locate the person to replace. Preserve ${alias}'s face, hairstyle, body proportions, costume, colors, and identifying details from the new-character appearance pictures throughout the entire shot. Transfer only the source character's screen position, pose sequence, timing, gaze direction, body mechanics, and interactions to ${alias}. The replacement performance is {{主要表演動作}}.

Remove every visual identity trait of the original character. Never show the original character beside ${alias}, never blend their faces, hair, clothing, or anatomy, and never add ${alias} to frames where the specified source character is absent. Preserve all other people, props, scenery, lighting, camera motion, framing, and edit rhythm from the source video.

Across automatically split segments, continue the incoming pose, motion vector, gaze, camera direction, lighting, and spatial position without a fresh start or pause. End with ${alias} in {{最後姿勢與畫面位置}}, while all non-replaced content remains consistent with the source video.

Sound direction: preserve {{原影片環境聲與同步音效}}. Audience-only score: {{配樂；不需要請整句刪除}}.`;
}

function symbolLoopPrompt() {
  return `[Shot 1] The uploaded slot symbol is the immutable design and the exact opening and closing frame. Keep the canvas, front-facing camera, crop, center pivot, visual scale, silhouette, text, materials, colors, border shape, and margins fixed. The complete symbol remains visible at all times.

The symbol performs one closed motion cycle: {{主要循環動作}}. Add only {{次要材質或特效表演}}. Build from a still opening state through clear anticipation, reach the largest readable motion near the middle, then reverse the motion path and progressively settle. Return the pose, position, rotation, scale, silhouette, material, lighting, particles, and effect state to the exact opening state at the final frame, without a second pause at the seam.

The camera remains completely static. Prohibit camera movement, crop changes, subject translation, scale drift, redesign, added objects, duplicated parts, melting deformation, text changes, background generation, lighting drift, flicker, and particles crossing the canvas boundary.

Sound direction: {{循環同步音效；不需要請整句刪除}}. Audience-only score: N/A.`;
}

function popupPanelPrompt() {
  const duration = actualDuration();
  const enterEnd = Math.min(0.75, Math.max(0.35, duration * 0.1));
  const exitStart = Math.max(enterEnd + 0.5, duration - enterEnd);
  return `[Shot 1] Use 背景圖 as a completely locked game background for the full ${duration.toFixed(2)}-second shot. Keep its position, scale, crop, pixels, lighting, depth of field, and parallax unchanged. The camera is a Static Shot with no push, pan, zoom, shake, or reframing. Animate only 面板 and the named foreground assets.

From 0.00s to ${enterEnd.toFixed(2)}s, an approximately 80%-opaque black dimming layer fades in above 背景圖. 面板 enters from {{進場方向或起始位置}}, scales from small to full size, makes one restrained overshoot, and settles at {{面板最後位置}}. Synchronize the entrance with {{進場音效}}.

From ${enterEnd.toFixed(2)}s to ${exitStart.toFixed(2)}s, keep the panel frame and anchor stable. {{面板主要內容}} performs {{面板內物件表演}}; use one readable primary action and restrained supporting glow or particles. All motion stays inside the panel safe area and never moves 背景圖.

From ${exitStart.toFixed(2)}s to ${duration.toFixed(2)}s, 面板 and every attached foreground element {{退場動作}}, then disappear completely as the dimming layer fades out. The final visible state contains only the original unchanged 背景圖.

Sound direction: {{面板動作同步音效與環境聲}}. Audience-only score: {{配樂；不需要請整句刪除}}.`;
}

function mgAnimationPrompt() {
  return `Cross-layer event: when {{觸發事件或指定軸停輪}} occurs, 角色 looks toward {{目標圖騰或介面位置}} and performs {{角色主要反應}}. The reaction begins with anticipation and a natural weight shift, reaches one clear peak, includes delayed secondary motion in clothing or accessories, and ends in {{角色最後姿勢}} without covering the reel window, title, score, payout values, or JP meters.

At the same moment, 轉輪帶 shows {{停輪結果或中獎圖騰表演}} only after the relevant reels have fully settled. 背景圖 responds only with {{低幅度背景回饋}}, remaining visually subordinate and preserving the complete game layout.

Sound direction: synchronize {{停輪聲、角色聲音與中獎音效}} with the visible contacts and reactions. Audience-only score: {{配樂；不需要請整句刪除}}. End on a clean, stable, readable final state.`;
}

function firstReferenceAlias(types, fallback) {
  return activeReferences().find(item => types.includes(item.type) && item.alias?.trim())?.alias.trim() || fallback;
}

function t2vPrompt() {
  return `[Shot 1] In {{場景}}, {{角色}} is {{初始姿勢與畫面位置}}. The visual style and lighting are {{美術風格與光線}}. The character begins with {{預備動作}}, then performs {{主要動作}} with visible weight shift, contact, reaction, follow-through, and a natural settle.

The camera {{運鏡方式、幅度與速度}} while keeping the subject readable and spatially consistent. Optional dialogue: {{角色}} (S1) says <d>[Chinese] {{台詞內容}}</d>. Visible on-screen text reads "{{畫面文字；不需要請整句刪除}}".

The shot ends with {{最後可見狀態}}, held clearly and stably. Sound direction: {{環境聲與同步動作音效}}. Audience-only score: {{配樂樂器、速度與強弱；不需要請整句刪除}}.`;
}

function keyframePrompt() {
  const subject = "{{主體}}";
  let path;
  if (state.firstImage && state.lastImage) {
    path = `The shot begins from the exact uploaded first frame and ends on the exact uploaded final frame. Preserve ${subject}'s identity, composition, object layout, and lighting while describing the visible path between the two anchors.`;
  } else if (state.firstImage) {
    path = `The shot begins from the exact uploaded first frame. Preserve ${subject}'s identity, composition, pose, object layout, and lighting at the start, then develop the action continuously.`;
  } else if (state.lastImage) {
    path = `The action begins from {{合理的前置狀態}} and progressively converges on the exact uploaded final frame. Narrow every difference in pose, composition, object layout, lighting, and camera angle before the ending.`;
  } else {
    path = `Use the uploaded frame anchors exactly as configured. Describe a continuous, observable path between the opening and required final state.`;
  }
  return `[Shot 1] ${path}

${subject} moves through {{中間連續動作}} with clear anticipation, weight transfer, interaction, reaction, follow-through, and deceleration. The camera {{運鏡方式、幅度與速度}} without sudden reframing. Avoid teleportation, pose resets, identity drift, or unexplained changes.

The final visible state is {{最後姿勢、構圖與光線}}, clearly settled${state.lastImage ? " and matching the uploaded final frame" : ""}. Optional dialogue: ${subject} (S1) says <d>[Chinese] {{台詞內容；不需要請整句刪除}}</d>. Sound direction: {{環境聲與同步音效}}. Audience-only score: {{配樂；不需要請整句刪除}}.`;
}

function referencePrompt() {
  const character = firstReferenceAlias(["character", "creature"], "{{角色名稱代號}}");
  const background = firstReferenceAlias(["background"], "{{背景名稱代號}}");
  return `[Shot 1] ${character} appears in ${background} at {{角色畫面方位與初始姿勢}}. Preserve ${character}'s face, body proportions, costume, colors, and voice ownership from the named reference assets. Preserve ${background}'s spatial layout, architecture, palette, and lighting without transferring its traits into the character.

${character} performs {{主要動作與互動對象}} through clear anticipation, weight shift, contact or reaction, follow-through, and a stable settle. The camera {{運鏡方式、幅度與速度}}. Any named motion reference controls only timing and body mechanics; it must not overwrite identity, costume, or scene design.

Optional dialogue: ${character} (S1) says <d>[Chinese] {{台詞內容}}</d>, using only the voice sample assigned to ${character}. The final visible state is {{所有角色、物件與鏡頭的結尾狀態}}. Sound direction: {{環境聲、動作音效與同步聲音}}. Audience-only score: {{配樂；不需要請整句刪除}}.`;
}

function continuationPrompt() {
  const character = firstReferenceAlias(["character", "creature"], "{{角色名稱代號}}");
  return `[Shot 1] Continue directly from the previous video's final frame with no restart, duplicated opening pose, or pause. Preserve ${character}'s identity, costume, exact incoming pose, gaze, screen position, motion vector, lighting, environment, and camera direction.

${character} follows the existing momentum into {{接續主要動作}}. Show natural acceleration or deceleration, weight transfer, contact, reaction, follow-through, and continuity of secondary motion. The camera {{接續運鏡}} without a cut or sudden reframing. If other named characters, objects, or scenes are referenced, preserve each alias independently and do not mix their attributes.

The continuation ends with {{新的最後姿勢與畫面狀態}}, clearly settled and ready for a possible next segment. Optional dialogue: ${character} (S1) says <d>[Chinese] {{台詞內容；不需要請整句刪除}}</d>. Sound direction: continue {{上一段環境聲}} and synchronize {{新的動作音效}}. Audience-only score: {{延續配樂；不需要請整句刪除}}.`;
}

function promptTemplate(mode = state.mode) {
  if (mode === "popup_panel") return popupPanelPrompt();
  if (mode === "mg_animation") return mgAnimationPrompt();
  if (mode === "r2v") return referencePrompt();
  if (mode === "extend") return continuationPrompt();
  if (mode === "replace") return replacementPrompt();
  if (mode === "symbol_loop") return symbolLoopPrompt();
  if (mode === "fl2va") return keyframePrompt();
  return t2vPrompt();
}

function applyPromptTemplate(mode = state.mode) {
  const template = promptTemplate(mode);
  $("#prompt").value = template;
  state.promptTemplateSnapshots ||= {};
  state.modePrompts ||= {};
  state.promptTemplateSnapshots[mode] = template;
  state.modePrompts[mode] = template;
  renderPromptKeywords();
  return template;
}

function refreshPromptTemplateIfUntouched() {
  state.promptTemplateSnapshots ||= {};
  const previous = state.promptTemplateSnapshots[state.mode];
  if (!previous || $("#prompt").value !== previous) return false;
  applyPromptTemplate(state.mode);
  updateSummary();
  return true;
}

function promptKeywords(value = $("#prompt")?.value || "") {
  return [...new Set([...value.matchAll(/\{\{([^{}\n]+)\}\}/g)].map(match => match[1].trim()))];
}

function renderPromptKeywords() {
  const panel = $("#promptTemplateHelp");
  if (!panel) return;
  const keywords = promptKeywords();
  panel.classList.toggle("hidden", !keywords.length);
  $("#promptKeywordStatus").textContent = keywords.length ? `尚有 ${keywords.length} 個待替換項目；點擊即可定位` : "範本關鍵字已全部替換";
  $("#promptKeywordList").innerHTML = keywords.map(keyword => `<button type="button" data-prompt-keyword="${escapeHtml(keyword)}">${escapeHtml(keyword)}</button>`).join("");
}

function selectPromptKeyword(keyword) {
  const textarea = $("#prompt");
  const token = `{{${keyword}}}`;
  let index = textarea.value.indexOf(token, textarea.selectionEnd);
  if (index < 0) index = textarea.value.indexOf(token);
  if (index < 0) return;
  textarea.focus();
  textarea.setSelectionRange(index, index + token.length);
}

const shortFilmAssetTypeLabels = {
  character: "角色", creature: "動物／怪物", object: "道具／物件", background: "場景／背景",
  style: "美術風格", motion: "動作參考", effect: "特效參考",
};
const shortFilmShotSizeLabels = { wide: "遠景／建立鏡頭", full: "全身", medium: "中景", close: "近景", extreme_close: "特寫", pov: "主觀鏡頭" };
const shortFilmCameraLabels = { static: "固定鏡頭", push_in: "緩慢推進", pull_out: "緩慢拉遠", pan_left: "向左平移", pan_right: "向右平移", tracking: "跟隨運鏡", handheld: "克制手持", custom: "自訂運鏡" };

function activeShortFilmProject() {
  return shortFilmProjects.find(project => project.id === activeShortFilmId) || null;
}

function setWorkspace(workspace, animate = true) {
  studioWorkspace = workspace === "shortfilm" ? "shortfilm" : "quick";
  localStorage.setItem("h3studio-workspace-v1", studioWorkspace);
  $$('[data-workspace]').forEach(button => button.classList.toggle("active", button.dataset.workspace === studioWorkspace));
  $("#quickWorkspace").classList.toggle("hidden", studioWorkspace !== "quick");
  $("#shortfilmWorkspace").classList.toggle("hidden", studioWorkspace !== "shortfilm");
  if (studioWorkspace === "shortfilm") {
    renderShortFilmWorkspace();
    if (animate) replayAnimation($("#shortfilmWorkspace"), "interface-enter");
  } else if (animate) {
    replayAnimation($("#quickWorkspace"), "interface-enter");
  }
}

async function loadShortFilmProjects(force = false) {
  if (shortFilmProjects.length && !force) return;
  const saved = await api("/api/shortfilms");
  const coordinator = getShortFilmSaveCoordinator();
  const restoredIds = [];
  shortFilmProjects = saved.map(server => {
    const recovery = coordinator.restore(server);
    if (recovery.conflict) shortFilmRecoveries.set(server.id, recovery.draft);
    else if (recovery.restored) restoredIds.push(server.id);
    return recovery.project;
  });
  if (!shortFilmProjects.some(project => project.id === activeShortFilmId)) activeShortFilmId = shortFilmProjects[0]?.id || "";
  localStorage.setItem("h3studio-shortfilm-active-v1", activeShortFilmId);
  renderShortFilmWorkspace();
  restoredIds.forEach(id => coordinator.schedule(shortFilmProjects.find(project => project.id === id)));
  if (restoredIds.length) toast("已恢復未儲存的短片草稿，正在保存至 Studio。");
  api("/api/shortfilm-storage").then(status => {
    if (status.message) toast(status.message, status.available === false);
  }).catch(error => { if (error.status !== 404) toast(error.message, true); });
  await loadShortFilmBatchStatus();
}

async function createShortFilmProject() {
  const project = await api("/api/shortfilms", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title: "未命名短片", memory_optimization: true, video_vae: "auto", scenes: [{ title: "場次 1", shots: [{}] }] }),
  });
  shortFilmProjects.unshift(project);
  activeShortFilmId = project.id;
  shortFilmJobPage = 1;
  lastShortFilmJobsSignature = "";
  localStorage.setItem("h3studio-shortfilm-active-v1", activeShortFilmId);
  renderShortFilmWorkspace();
  setTimeout(() => { $("#sfTitle")?.focus(); $("#sfTitle")?.select(); }, 80);
  toast("短片專案已建立，可直接輸入專案名稱。")
}

async function deleteShortFilmProject() {
  const project = activeShortFilmProject();
  if (!project || !confirm(`確定刪除短片專案「${project.title}」嗎？\n\n生成工作與影片不會刪除，但場次、分鏡和素材對應設定會移除。`)) return;
  await api(`/api/shortfilms/${project.id}`, { method: "DELETE" });
  getShortFilmSaveCoordinator().forget(project.id);
  shortFilmRecoveries.delete(project.id);
  shortFilmProjects = shortFilmProjects.filter(item => item.id !== project.id);
  activeShortFilmId = shortFilmProjects[0]?.id || "";
  shortFilmJobPage = 1;
  lastShortFilmJobsSignature = "";
  localStorage.setItem("h3studio-shortfilm-active-v1", activeShortFilmId);
  renderShortFilmWorkspace();
  toast("短片專案已刪除；已生成影片仍保留。")
}

async function saveShortFilmProject(project = activeShortFilmProject()) {
  if (!project) return null;
  return getShortFilmSaveCoordinator().save(project);
}

function scheduleShortFilmSave(project = activeShortFilmProject()) {
  if (!project?.id) project = activeShortFilmProject();
  if (project) getShortFilmSaveCoordinator().schedule(project);
}

function shortFilmModelSaveError(project, returned = null) {
  const selection = project?.video_model || "h3";
  if (!["h3", "fasth3_omni_nvfp4", "pika_h3_flex", "h3_ref_patch", "freevideo_vdn_h3", "dmad_h3_8step"].includes(selection)) return "尚未支援這份草稿的影片模型，原選擇已保留；請明確選擇清單中的模型。";
  if (selection !== "h3" && !videoModelSupported) return "主機尚未確認支援所選模型儲存，請重新啟動更新後的 Studio，再重新檢查；模型選擇與草稿已保留。";
  if (returned && (returned.video_model || "h3") !== selection) return "主機未完整保存影片模型，原模型選擇與瀏覽器草稿已保留；請更新主機並重新檢查。";
  return "";
}

function getShortFilmSaveCoordinator() {
  if (shortFilmSaveCoordinator) return shortFilmSaveCoordinator;
  shortFilmSaveCoordinator = ShortFilmPersistence.create({
    send: async project => {
      const error = shortFilmModelSaveError(project);
      if (error) throw new Error(error);
      const saved = await api(`/api/shortfilms/${project.id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(project) });
      const saveError = shortFilmModelSaveError(project, saved);
      if (saveError) throw new Error(saveError);
      return saved;
    },
    getProject: id => shortFilmProjects.find(project => project.id === id),
    storage: localStorage,
    onSaved: (saved, { current }) => {
      if (current) Object.assign(current, { revision: saved.revision, updated_at: saved.updated_at, created_at: saved.created_at });
    },
    onState: (id, status) => {
      if (status.state === "conflict") {
        const project = shortFilmProjects.find(item => item.id === id);
        if (project && !shortFilmRecoveries.has(id)) shortFilmRecoveries.set(id, structuredClone(project));
      }
      if (id === activeShortFilmId) renderShortFilmSaveStatus(status);
    },
    onError: error => toast(`短片儲存未完成：${error.message}。瀏覽器草稿已保留。`, true),
    onDraftError: () => toast("瀏覽器草稿空間不足，請確認已儲存至 Studio 後再離開。", true),
  });
  return shortFilmSaveCoordinator;
}

function renderShortFilmSaveStatus(status = null) {
  const element = $("#shortfilmSaveStatus");
  if (!element) return;
  status ||= getShortFilmSaveCoordinator().status(activeShortFilmId);
  const labels = { saved: "已儲存至 Studio", dirty: "瀏覽器草稿已保留，等待儲存…", saving: "正在儲存至 Studio…", error: "保存失敗，草稿仍在這個瀏覽器", conflict: "主機已有較新版本，請處理草稿" };
  element.textContent = status.draftError || labels[status.state] || "尚未儲存";
  element.dataset.state = status.state;
  const notice = $("#shortfilmRecovery");
  if (notice) notice.classList.toggle("hidden", !shortFilmRecoveries.has(activeShortFilmId));
}

async function recoverShortFilmDraft(copy) {
  if (shortFilmRecovering) return;
  const id = activeShortFilmId, draft = getShortFilmSaveCoordinator().draft(id) || shortFilmRecoveries.get(id);
  if (!draft) return;
  if (!copy && !confirm("載入主機版本並放棄這份瀏覽器草稿？若要保留，請先按「草稿另存新短片」。")) return;
  shortFilmRecovering = true;
  setShortFilmBatchEditing(true);
  $("#copyShortfilmDraft").disabled = true; $("#discardShortfilmDraft").disabled = true;
  try {
  if (copy) {
    const modelError = shortFilmModelSaveError(draft);
    if (modelError) throw new Error(modelError);
    const payload = structuredClone(draft);
    delete payload.id; delete payload.revision;
    payload.title = `${draft.title || "短片"}（草稿救援）`.slice(0, 80);
    const created = await api("/api/shortfilms", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    const saveError = shortFilmModelSaveError(payload, created);
    if (saveError) throw new Error(saveError);
    shortFilmProjects.unshift(created); activeShortFilmId = created.id;
  }
  const fresh = await api(`/api/shortfilms/${id}`), index = shortFilmProjects.findIndex(project => project.id === id);
  if (index >= 0) shortFilmProjects[index] = fresh.project;
  getShortFilmSaveCoordinator().forget(id); shortFilmRecoveries.delete(id);
  localStorage.setItem("h3studio-shortfilm-active-v1", activeShortFilmId);
  renderShortFilmWorkspace();
  toast(copy ? "草稿已另存為新短片，原專案主機版本保留。" : "已載入主機版本。");
  } finally {
    shortFilmRecovering = false;
    setShortFilmBatchEditing(shortFilmBatchRunning);
    $("#copyShortfilmDraft").disabled = false; $("#discardShortfilmDraft").disabled = false;
  }
}

async function uploadShortFilmAssetFiles(project, assetId, files, kind) {
  const uploaded = [];
  let failure = null;
  for (const file of files) {
    try { uploaded.push(await uploadFile(file, kind === "images" ? "shortfilm-reference-image" : "shortfilm-reference-audio")); }
    catch (error) { failure = error; break; }
  }
  const current = shortFilmProjects.find(item => item.id === project.id), asset = current?.assets.find(item => item.id === assetId);
  if (uploaded.length && asset) {
    if (kind === "images") asset.image_asset_ids = [...new Set([...asset.image_asset_ids, ...uploaded.map(item => item.id)])].slice(0, 9);
    else asset.audio_asset_id = uploaded[0].id;
    invalidateShortFilmRenders(current, shortFilmAssetShotIds(current, asset.id));
    scheduleShortFilmSave(current);
    if (activeShortFilmId === current.id) { renderShortFilmAssets(); renderShortFilmScenes(); renderShortFilmSummary(); }
  }
  if (failure) throw new Error(`${uploaded.length ? `已加入 ${uploaded.length} 個素材；` : ""}上傳未全部完成：${failure.message}`);
  if (uploaded.length && !asset) toast("原素材已移除，上傳結果未加入其他專案。", true);
}

function shortFilmFlatten(project) {
  return (project?.scenes || []).flatMap(scene => (scene.shots || []).map(shot => ({ scene, shot })));
}

function shortFilmAssetShotIds(project, assetId) {
  return shortFilmFlatten(project).filter(({ shot }) => shortFilmShotAssetSelection(project, shot).selectedIds.has(assetId)).map(({ shot }) => shot.id);
}

function invalidateShortFilmRenders(project, shotIds = null) {
  if (!project) return;
  const requested = shotIds === null ? null : new Set(shotIds);
  let connected = false;
  for (const { shot } of shortFilmFlatten(project)) {
    const affected = requested === null || requested.has(shot.id) || (connected && shot.continue_previous);
    connected = affected;
    if (!affected) continue;
    shot.job_id = null;
    shot.status = "draft";
    shot.continuation_asset_id = null;
    shot.continuation_job_id = null;
    if (typeof document !== "undefined") {
      const badge = $(`[data-sf-shot-id="${shot.id}"] .shortfilm-shot-status`);
      if (badge) badge.outerHTML = queueJobBadgeHtml({ id: null, status: "draft" }, "shortfilm-shot-status");
    }
  }
}

function updateShortFilmGenerationField(project, target, field, value, scope = {}) {
  if (target[field] === value) return;
  const priorAssetShots = scope.assetId ? shortFilmAssetShotIds(project, scope.assetId) : [];
  target[field] = value;
  if (["title", "synopsis", "target_duration"].includes(field)) return;
  if (scope.shotId) invalidateShortFilmRenders(project, [scope.shotId]);
  else if (scope.sceneId) invalidateShortFilmRenders(project, target.shots.map(shot => shot.id));
  else if (scope.assetId && field !== "type") invalidateShortFilmRenders(project, [...priorAssetShots, ...shortFilmAssetShotIds(project, scope.assetId)]);
  else invalidateShortFilmRenders(project);
}

function shortFilmSegmentDraft(project) {
  if (!project.segment_draft) project.segment_draft = { target_duration: 60, duration: 5, prompts: [], asset_ids: [] };
  return project.segment_draft;
}

function shortFilmSegmentPreview(project) {
  const draft = shortFilmSegmentDraft(project);
  const scene = { id: "segment-preview", title: "連續分段", shots: draft.prompts.map((action, index) => ({
    id: `segment-${index}`, title: `第 ${index + 1} 段`, action, duration: draft.duration,
    asset_ids: draft.asset_ids, continue_previous: index > 0,
  })) };
  return { project: { ...project, scenes: [scene] }, scene };
}

function updateShortFilmSegmentUsage() {
  const project = activeShortFilmProject();
  if (!project) return;
  const preview = shortFilmSegmentPreview(project);
  let invalid = 0;
  preview.scene.shots.forEach((shot, index) => {
    const usage = shortFilmShotReferenceUsage(preview.project, shot);
    const node = $(`[data-sf-segment-usage="${index}"]`);
    if (node) node.innerHTML = shortFilmUsageMarkup(usage).badge;
    if (!shot.action.trim() || usage.assetCount > 9 || usage.imageCount > 9 || usage.audioCount > 3) invalid++;
  });
  const draft = project.segment_draft;
  const total = draft.prompts.length * Number(draft.duration);
  const mismatch = total !== Number(draft.target_duration)
    || Number($("#sfSegmentTarget").value) !== Number(draft.target_duration)
    || Number($("#sfSegmentDuration").value) !== Number(draft.duration);
  $("#sfSegmentSummary").textContent = draft.prompts.length
    ? `${draft.prompts.length} 段 × ${draft.duration} 秒 = ${total} 秒。${mismatch ? "秒數已調整，請先按建立／調整輸入欄。" : invalid ? `有 ${invalid} 段未填寫或超過素材上限，請修正後再加入。` : "檢查通過，可加入連續分鏡。"}`
    : "請先建立輸入欄。";
  $("#sfAppendSegments").disabled = shortFilmBatchRunning || !draft.prompts.length || invalid > 0 || mismatch;
}

function renderShortFilmSegmentBuilder() {
  const project = activeShortFilmProject();
  if (!project) return;
  const draft = shortFilmSegmentDraft(project);
  $("#sfSegmentTarget").value = draft.target_duration;
  $("#sfSegmentDuration").value = draft.duration;
  $("#sfSegmentAssets").innerHTML = project.assets.map(asset => `<label class="shortfilm-asset-chip"><input type="checkbox" data-sf-segment-asset="${asset.id}" ${draft.asset_ids.includes(asset.id) ? "checked" : ""}><span>${escapeHtml(asset.alias)} (${(asset.image_asset_ids || []).length} 張)</span></label>`).join("") || '<small>先在上方素材庫加入角色、場景或道具。</small>';
  $("#sfSegmentRows").innerHTML = draft.prompts.map((prompt, index) => `<label class="sf-segment-row"><strong>第 ${index + 1} 段 · ${index * draft.duration}–${(index + 1) * draft.duration} 秒${index ? " · 接上一段尾幀" : " · 新的開頭"}</strong><textarea data-sf-segment-prompt="${index}" rows="3" maxlength="5000" placeholder="使用素材名稱描述本段可見動作、鏡頭與結尾狀態；時間以這一段的 0 秒起算。對白例如：小明說：「你好。」">${escapeHtml(prompt)}</textarea><span data-sf-segment-usage="${index}"></span></label>`).join("");
  updateShortFilmSegmentUsage();
}

function buildShortFilmSegmentRows() {
  const project = activeShortFilmProject();
  if (!project || shortFilmBatchRunning) return;
  const draft = shortFilmSegmentDraft(project);
  const target = Number($("#sfSegmentTarget").value);
  const duration = Number($("#sfSegmentDuration").value);
  const count = target / duration;
  if (![5, 10, 15].includes(duration) || !Number.isInteger(count) || count < 1 || target > 3600 || count + shortFilmFlatten(project).length > 500) {
    return toast("目標秒數需為每段秒數的整數倍，且加入後總鏡頭不得超過 500 個。", true);
  }
  if (draft.prompts.slice(count).some(text => text.trim()) && !confirm("減少段數會移除尾端已填寫的草稿分鏡詞，確定調整？")) return;
  draft.target_duration = target;
  draft.duration = duration;
  draft.prompts = Array.from({ length: count }, (_, index) => draft.prompts[index] || "");
  renderShortFilmSegmentBuilder();
  scheduleShortFilmSave();
}

async function appendShortFilmSegments() {
  if (shortFilmBatchRunning) return;
  const button = $("#sfAppendSegments");
  setButtonBusy(button, true);
  // Prevent edits or switching projects during the save + append transaction.
  setShortFilmBatchEditing(true);
  try {
    const project = await saveShortFilmProject();
    if (!project) return;
    const result = await api(`/api/shortfilms/${project.id}/segments`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(project.segment_draft),
    });
    shortFilmProjects[shortFilmProjects.findIndex(item => item.id === project.id)] = result;
    renderShortFilmWorkspace();
    toast("已加入連續分鏡；檢查後按「依序生成未完成鏡頭」。");
  } catch (error) { toast(error.message, true); }
  finally { setButtonBusy(button, false); setShortFilmBatchEditing(false); updateShortFilmSegmentUsage(); }
}

function shortFilmBatchBlockers(project) {
  return shortFilmFlatten(project).flatMap(({ scene, shot }, index) => {
    const label = `${scene.title}／${shot.title}`;
    const usage = shortFilmShotReferenceUsage(project, shot);
    if (!shot.action?.trim()) return [`${label} 尚未填寫可見動作。`];
    if (shot.continue_previous && index === 0) return [`${label} 是第一鏡，沒有上一鏡尾幀。`];
    if (project.video_model === "dmad_h3_8step") {
      const error = shortFilmDmadShotError(usage, shot.duration);
      if (error) return [`${label}：${error}`];
    }
    if (usage.assetCount > 9 || usage.imageCount > 9 || usage.audioCount > 3) return [`${label} 超過素材上限：${usage.assetCount}/9 項、圖片 ${usage.imageCount}/9 張（含尾幀）、聲音 ${usage.audioCount}/3 段。`];
    return [];
  });
}

function setShortFilmBatchEditing(locked) {
  locked = locked || shortFilmRecovering;
  $(".shortfilm-main-column").inert = locked;
  for (const selector of ["#shortfilmProjectSelect", "#newShortfilmProject", "#deleteShortfilmProject"]) $(selector).disabled = locked;
}

function shortFilmAliasMentioned(text, alias) {
  const normalizedText = String(text || "").toLocaleLowerCase();
  const normalizedAlias = String(alias || "").trim().toLocaleLowerCase();
  if (!normalizedAlias) return false;
  if (/^[\x00-\x7f]+$/.test(normalizedAlias)) {
    const escaped = normalizedAlias.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return new RegExp(`(^|[^a-z0-9_])${escaped}(?=$|[^a-z0-9_])`, "i").test(normalizedText);
  }
  return normalizedText.includes(normalizedAlias);
}

function shortFilmShotAssetSelection(project, shot) {
  const scene = (project?.scenes || []).find(item => (item.shots || []).some(value => value.id === shot?.id));
  const referenceText = [
    scene?.location, scene?.time_of_day, scene?.description,
    shot?.camera_detail, shot?.action, shot?.ending, shot?.speaker_alias,
    shot?.dialogue, shot?.sound, shot?.music,
  ].filter(Boolean).join("\n");
  const manualIds = new Set(shot?.asset_ids || []);
  const automaticIds = new Set((project?.assets || [])
    .filter(asset => shortFilmAliasMentioned(referenceText, asset.alias))
    .map(asset => asset.id));
  const selectedIds = new Set((project?.assets || [])
    .filter(asset => manualIds.has(asset.id) || automaticIds.has(asset.id))
    .map(asset => asset.id));
  return { manualIds, automaticIds, selectedIds };
}

function shortFilmShotReferenceUsage(project, shot) {
  const selection = shortFilmShotAssetSelection(project, shot);
  const selected = (project?.assets || []).filter(asset => selection.selectedIds.has(asset.id));
  const materialImages = selected.reduce((sum, asset) => sum + (asset.image_asset_ids || []).length, 0);
  const storyboardImages = shot.storyboard_asset_id ? 1 : 0;
  const continuationImages = shot.continue_previous ? 1 : 0;
  const audioCount = selected.filter(asset => asset.audio_asset_id).length;
  return {
    assetCount: selected.length,
    automaticAssetCount: selected.filter(asset => selection.automaticIds.has(asset.id)).length,
    materialImages,
    storyboardImages,
    continuationImages,
    imageCount: materialImages + storyboardImages + continuationImages,
    audioCount,
  };
}

function shortFilmUsageMarkup(usage) {
  const over = usage.assetCount > 9 || usage.imageCount > 9 || usage.audioCount > 3;
  const near = !over && (usage.imageCount >= 8 || usage.audioCount >= 3);
  const statusClass = over ? " over" : near ? " near" : "";
  const breakdown = [
    usage.materialImages ? `素材圖片 ${usage.materialImages}` : "",
    usage.storyboardImages ? "分鏡圖 1" : "",
    usage.continuationImages ? "續接尾幀 1" : "",
  ].filter(Boolean).join("＋") || "尚未使用圖片";
  const selectionLabel = usage.automaticAssetCount
    ? `已套用 ${usage.assetCount} 項（自動 ${usage.automaticAssetCount}）`
    : `已選 ${usage.assetCount} 項`;
  return {
    badge: `<span class="shortfilm-reference-count${statusClass}">${selectionLabel} / 上限 9 項 · 參考圖片 ${usage.imageCount}/9 · 聲音 ${usage.audioCount}/3</span>`,
    note: `<small class="shortfilm-reference-note${over ? " over" : ""}">${breakdown}。分鏡文字提到名稱代號時會自動套用；其餘素材可手動勾選。每鏡頭圖片合計最多 9 張。</small>`,
  };
}

function updateShortFilmShotUsage(shotCard, project, shot) {
  if (!shotCard || !project || !shot) return;
  const markup = shortFilmUsageMarkup(shortFilmShotReferenceUsage(project, shot));
  const badge = shotCard.querySelector("[data-sf-reference-count]");
  const note = shotCard.querySelector("[data-sf-reference-note]");
  if (badge) badge.outerHTML = markup.badge.replace("class=", "data-sf-reference-count class=");
  if (note) note.outerHTML = markup.note.replace("class=", "data-sf-reference-note class=");
}

function updateShortFilmShotAssetState(shotCard, project, shot) {
  if (!shotCard || !project || !shot) return;
  const selection = shortFilmShotAssetSelection(project, shot);
  $$("[data-sf-shot-asset]", shotCard).forEach(input => {
    const assetId = input.dataset.sfShotAsset;
    const automatic = selection.automaticIds.has(assetId);
    const selected = selection.selectedIds.has(assetId);
    const chip = input.closest(".shortfilm-asset-chip");
    input.checked = selected;
    input.disabled = automatic;
    chip?.classList.toggle("selected", selected);
    chip?.classList.toggle("auto-selected", automatic);
    const label = $("span", chip);
    const marker = $("small", label);
    if (automatic && !marker) label?.insertAdjacentHTML("beforeend", "<small>自動</small>");
    if (!automatic && marker) marker.remove();
  });
  updateShortFilmShotUsage(shotCard, project, shot);
}

function shortFilmWarnings(project) {
  const warnings = [];
  const shots = shortFilmFlatten(project);
  const [width, height] = dimensions(project.megapixels ?? 0.4, project.aspect_ratio || "16:9");
  const total = shots.reduce((sum, item) => sum + Number(item.shot.retime_duration || item.shot.duration || 0), 0);
  if (!shots.length) warnings.push("尚未建立任何分鏡鏡頭。");
  else if (Math.abs(total - Number(project.target_duration || 0)) > 1) warnings.push(`分鏡合計（成品節奏）${total.toFixed(1)} 秒，與目標 ${Number(project.target_duration || 0).toFixed(1)} 秒不一致。`);
  const aliases = new Set((project.assets || []).map(asset => asset.alias));
  shots.forEach(({ scene, shot }, index) => {
    const label = `${scene.title}／${shot.title}`;
    if (!shot.action?.trim()) warnings.push(`${label} 尚未填寫可見動作。`);
    if (shot.dialogue?.trim() && !shot.speaker_alias) warnings.push(`${label} 有台詞但沒有指定說話角色。`);
    if (shot.speaker_alias && !aliases.has(shot.speaker_alias)) warnings.push(`${label} 的說話角色不存在。`);
    if (shot.continue_previous && index === 0) warnings.push(`${label} 是第一鏡，不能沿用上一鏡尾幀。`);
    const usage = shortFilmShotReferenceUsage(project, shot);
    if (usage.assetCount > 9) warnings.push(`${label} 引用 ${usage.assetCount} 項素材，超過每鏡頭 9 項上限。`);
    const referenceMode = shortFilmShotUsesReferenceMode(project, shot);
    if (project.video_model === "h3_ref_patch" && !referenceMode) warnings.push(`${label} 沒有可用參考素材；Ref Patch 不支援純文字鏡頭，請提供參考圖或切換影片模型。`);
    if (project.video_model === "dmad_h3_8step") {
      const error = shortFilmDmadShotError(usage, shot.duration);
      if (error) warnings.push(`${label}：${error}`);
    }
    const fixedModel = ["fasth3_omni_nvfp4", "pika_h3_flex", "h3_ref_patch", "freevideo_vdn_h3", "dmad_h3_8step"].includes(project.video_model);
    const compatible = fixedModel || qualityModeCompatible(project.quality_mode, referenceMode);
    if (!compatible) warnings.push(`${label} 使用${referenceMode ? "素材參考（Ref2VA）" : "文生／首尾（FL2VA）"}模型，與全片所選品質不相容；本鏡頭會改用 Turbo 快速預覽。若不希望自動適配，請改選全片共用的原生品質。`);
    const effectiveQuality = fixedModel ? "native" : compatible ? project.quality_mode : "turbo";
    const resolutionWarning = referenceMode && effectiveQuality === "turbo" ? referenceTurboResolutionWarning(width, height) : "";
    if (resolutionWarning) warnings.push(`${label} 使用 Ref2VA v0.1 4 步快速預覽。${resolutionWarning}`);
    if (usage.imageCount > 9) warnings.push(`${label} 使用 ${usage.imageCount} 張參考圖片，超過每鏡頭 9 張上限。`);
    if (usage.audioCount > 3) warnings.push(`${label} 使用 ${usage.audioCount} 段參考聲音，超過每鏡頭 3 段上限。`);
  });
  return warnings;
}

function shortFilmShotUsesReferenceMode(project, shot) {
  if (shot.storyboard_asset_id || shot.continue_previous) return true;
  const selection = shortFilmShotAssetSelection(project, shot);
  return (project.assets || []).some(asset => selection.selectedIds.has(asset.id) && ((asset.image_asset_ids || []).length || asset.audio_asset_id));
}

function shortFilmDmadShotError(usage, duration) {
  if (usage.imageCount || usage.audioCount) return "DMAD H3 僅支援文字鏡頭。請調整參考圖片、參考聲音或續接尾幀，或切換影片模型。";
  const profile = videoModelProfiles.find(item => item.id === "dmad_h3_8step");
  if (Math.round(Number(duration) * 24) > 124 && profile?.ready && profile.dmad_h3_long_duration_supported !== true) return "目前引擎的 DMAD H3 支援 5 秒；更長的鏡頭需要作者的記憶體最佳化節點。";
  return "";
}

function syncShortFilmAcceleration() {
  const project = activeShortFilmProject();
  if (!project) return;
  const freevideo = project.video_model === "freevideo_vdn_h3";
  const dmad = project.video_model === "dmad_h3_8step";
  $("#sfFreevideoQualityWrap")?.classList?.toggle("hidden", !freevideo);
  $("#sfQualityHint")?.classList?.toggle("hidden", freevideo);
  for (const id of ["sfH3QualityWrap", "sfBuiltinLoraHelp", "sfVideoVaeWrap", "sfMemoryOptimizationWrap"]) $(`#${id}`)?.classList?.toggle("hidden", freevideo || dmad);
  $("#sfVideoVae").disabled = freevideo || dmad;
  if (freevideo) {
    $("#sfQuality").disabled = true;
    $("#sfQuality").value = "native";
    $("#sfMemoryOptimization").disabled = true;
    $("#sfMemoryOptimization").checked = false;
    syncFreevideoFastOption("#sfFreevideoQuality");
    $("#sfFreevideoQuality").value = project.freevideo_quality || "medium";
    const quality = $("#sfFreevideoQuality").value;
    $("#sfFreevideoQualityHint").textContent = ({ fast: "Fast 極速：單階段 2 步、直接像素輸出（實驗）；高動態細節可能閃爍。", light: "Light：兩階段 8＋3 步；小尺寸時可能與 Medium 使用相同實際計畫。", medium: "Medium：兩階段 8＋3 步；小尺寸時可能與 Light 相同，不保證更多細節或更慢，以作者實際計畫為準。", high: "High：單階段 16 步，搭配作者音畫快取。", max: "Max：單階段 20 步，搭配作者音畫快取。" })[quality] || "各鏡頭依所選 FreeVideo 品質生成。";
    if (freevideoFastSelectionError("fast")) $("#sfFreevideoQualityHint").textContent += " " + freevideoFastSelectionError("fast");
    $("#sfMemoryOptimizationHint").textContent = "FreeVideo 自動管理顯存與解碼；切回 H3 會恢復原選擇。";
    return;
  }
  const fixed = { fasth3_omni_nvfp4: { label: "FastH3", steps: 8 }, pika_h3_flex: { label: "Pika H3 Flex", steps: 6 }, h3_ref_patch: { label: "H3 Ref Patch", steps: 20 }, dmad_h3_8step: { label: "DMAD H3", steps: 8 } }[project.video_model];
  $("#sfQuality").disabled = Boolean(fixed);
  if (fixed) {
    $("#sfQuality").value = "native";
    $("#sfMemoryOptimization").disabled = true;
    $("#sfMemoryOptimization").checked = false;
    $("#sfQualityHint").textContent = dmad ? "每個文字鏡頭採用 DMAD H3 固定 8 步、LCM／simple 與 FP16 解碼。" : `${fixed.label}：每鏡使用專用 ${fixed.steps} 步設定，不另套 H3 Turbo 或自訂 LoRA；專案原本的 H3 設定已保留。${project.video_model === "h3_ref_patch" ? "每鏡需有參考素材，純文字鏡頭會提示修正。" : ""}`;
    $("#sfMemoryOptimizationHint").textContent = "此專用流程暫不疊加 H3 記憶體最佳化；切回 H3 會恢復原選擇。";
    return;
  }
  const qualityMode = project.quality_mode || "native";
  const memoryInput = $("#sfMemoryOptimization");
  memoryInput.disabled = qualityMode === "turbo_sla";
  if (qualityMode === "turbo_sla") {
    memoryInput.checked = false;
    project.memory_optimization = false;
  }
  $("#sfMemoryOptimizationHint").textContent = "每個鏡頭共用。" + memoryOptimizationHint(memoryInput.checked, qualityMode);
  if (qualityMode === "native") {
    $("#sfQualityHint").textContent = "所有鏡頭使用原生品質：res_multistep、simple、20 步，不載入 Turbo LoRA；省顯存可獨立勾選。";
    return;
  }
  const referenceMode = ["turbo_ref_quality", "turbo_ref_fast_v10", "turbo_ref_quality_v11"].includes(qualityMode);
  const [width, height] = dimensions(project.megapixels ?? 0.4, project.aspect_ratio || "16:9");
  const profile = turboProfile(width, height, qualityMode, referenceMode);
  const adaptationNote = qualityMode === "turbo"
    ? " 全片會依各鏡頭有無參考素材自動選用 FL2VA／Ref2VA Turbo；參考鏡頭使用 544p（約 0.5MP）訓練的 Ref2VA v0.1 4 步快速預覽，細密動態可能出現重影或雜點。右側規則檢查會逐鏡頭提醒解析度；下方模型狀態為非參考鏡頭。"
    : " 本選項為全片設定；模型類型不相容的鏡頭會改用 Turbo 快速預覽，右側規則檢查會逐鏡頭提醒。缺少節點或模型則會報錯，不會自動換用其他方案。";
  $("#sfQualityHint").textContent = profile.hint + adaptationNote + accelerationAvailabilityNote(qualityMode, profile);
}

function renderShortFilmWorkspace() {
  const select = $("#shortfilmProjectSelect");
  if (!select) return;
  select.innerHTML = shortFilmProjects.length
    ? shortFilmProjects.map(project => `<option value="${project.id}" ${project.id === activeShortFilmId ? "selected" : ""}>${escapeHtml(project.title)}</option>`).join("")
    : '<option value="">尚未建立專案</option>';
  const project = activeShortFilmProject();
  $("#shortfilmEmpty").classList.toggle("hidden", Boolean(project));
  $("#shortfilmEditor").classList.toggle("hidden", !project);
  $("#deleteShortfilmProject").disabled = !project;
  if (!project) return;
  renderShortFilmSaveStatus();
  $("#sfTitle").value = project.title || "";
  $("#sfFormat").value = project.format || "narrative";
  $("#sfTargetDuration").value = project.target_duration || 30;
  $("#sfAspectRatio").value = project.aspect_ratio || "16:9";
  $("#sfMegapixels").value = String(project.megapixels ?? 0.4);
  const videoModel = project.video_model || "h3";
  if (!["h3", "fasth3_omni_nvfp4", "pika_h3_flex", "h3_ref_patch", "freevideo_vdn_h3", "dmad_h3_8step"].includes(videoModel) && !Array.from($("#sfVideoModel").options).some(option => option.value === String(videoModel))) $("#sfVideoModel").add(new Option(`不支援的影片模型：${String(videoModel)}`, String(videoModel)));
  $("#sfVideoModel").value = videoModel;
  if (typeof syncVideoModelStatus === "function") syncVideoModelStatus();
  $("#sfQuality").value = project.quality_mode || "native";
  $("#sfFreevideoQuality").value = project.freevideo_quality || "medium";
  $("#sfVideoVae").value = ["auto", "int8", "fp16"].includes(project.video_vae) ? project.video_vae : "auto";
  $("#sfMemoryOptimization").checked = project.memory_optimization === true;
  $("#sfExportFrames").checked = project.export_frames === true;
  $("#sfStyle").value = project.style || "";
  $("#sfSynopsis").value = project.synopsis || "";
  renderLoraPanels();
  renderShortFilmAssets();
  renderShortFilmScenes();
  renderShortFilmSummary();
  loadShortFilmJobs(true).catch(error => console.warn("短片作品載入失敗：", error));
}

function renderShortFilmAssets() {
  const project = activeShortFilmProject();
  if (!project) return;
  renderShortFilmSegmentBuilder();
  const list = $("#shortfilmAssetList");
  $("#shortfilmAssetEmpty").classList.toggle("hidden", project.assets.length > 0);
  list.innerHTML = project.assets.map(asset => {
    const imageHtml = asset.image_asset_ids.length
      ? asset.image_asset_ids.map((assetId, index) => `<div class="shortfilm-asset-thumb" style="background-image:url('/api/assets/${assetId}')"><button type="button" data-sf-remove-image="${index}" title="移除圖片">×</button></div>`).join("")
      : '<span class="asset-placeholder">拖入或選擇角色／場景參考圖</span>';
    const typeOptions = Object.entries(shortFilmAssetTypeLabels).map(([value, label]) => `<option value="${value}" ${asset.type === value ? "selected" : ""}>${label}</option>`).join("");
    return `<article class="shortfilm-asset-card" data-sf-asset-id="${asset.id}">
      <div class="shortfilm-asset-head">
        <span>${escapeHtml(shortFilmAssetTypeLabels[asset.type] || asset.type)}</span>
        <button class="delete-button" type="button" data-sf-delete-asset title="刪除素材">×</button>
      </div>
      <div class="form-grid two">
        <label>名稱代號<input data-sf-asset-field="alias" value="${escapeHtml(asset.alias)}" placeholder="例如：小雨"></label>
        <label>素材類型<select data-sf-asset-field="type">${typeOptions}</select></label>
      </div>
      <label>固定特徵<input data-sf-asset-field="description" value="${escapeHtml(asset.description || "")}" placeholder="臉部、髮型、服裝、色彩與不可改變的特徵"></label>
      <div class="shortfilm-asset-media">
        <div class="shortfilm-image-zone" data-sf-drop="images"><div class="thumb-grid">${imageHtml}</div><button class="text-button" type="button" data-sf-add-images>＋ 加入圖片 (${asset.image_asset_ids.length}/9)</button></div>
        <div class="shortfilm-audio-zone ${asset.audio_asset_id ? "has-audio" : ""}" data-sf-drop="audio"><span>${asset.audio_asset_id ? "已加入聲音參考" : "聲音選填"}</span><button class="text-button" type="button" data-sf-add-audio>${asset.audio_asset_id ? "更換" : "＋ 加入聲音"}</button>${asset.audio_asset_id ? '<button class="text-button danger-text" type="button" data-sf-remove-audio>移除</button>' : ""}</div>
      </div>
    </article>`;
  }).join("");
}

function renderShortFilmScenes() {
  const project = activeShortFilmProject();
  if (!project) return;
  $("#shortfilmSceneEmpty").classList.toggle("hidden", project.scenes.length > 0);
  $("#shortfilmSceneList").innerHTML = project.scenes.map((scene, sceneIndex) => {
    const shots = scene.shots.map((shot, shotIndex) => {
      const usageMarkup = shortFilmUsageMarkup(shortFilmShotReferenceUsage(project, shot));
      const selection = shortFilmShotAssetSelection(project, shot);
      const assetChecks = project.assets.length ? project.assets.map(asset => {
        const automatic = selection.automaticIds.has(asset.id);
        const selected = selection.selectedIds.has(asset.id);
        return `<label class="shortfilm-asset-chip ${selected ? "selected" : ""} ${automatic ? "auto-selected" : ""}" title="${automatic ? "分鏡文字已提到此名稱，將自動套用" : "手動補充本鏡頭素材"}"><input type="checkbox" data-sf-shot-asset="${asset.id}" ${selected ? "checked" : ""} ${automatic ? "disabled" : ""}><span>${escapeHtml(asset.alias)}${automatic ? "<small>自動</small>" : ""}</span></label>`;
      }).join("") : '<small class="asset-placeholder">請先建立角色或場景素材</small>';
      const speakerOptions = ['<option value="">無台詞／未指定</option>', ...project.assets.filter(asset => ["character", "creature"].includes(asset.type)).map(asset => `<option value="${escapeHtml(asset.alias)}" ${shot.speaker_alias === asset.alias ? "selected" : ""}>${escapeHtml(asset.alias)}</option>`)].join("");
      const shotSizeOptions = Object.entries(shortFilmShotSizeLabels).map(([value, label]) => `<option value="${value}" ${shot.shot_size === value ? "selected" : ""}>${label}</option>`).join("");
      const cameraOptions = Object.entries(shortFilmCameraLabels).map(([value, label]) => `<option value="${value}" ${shot.camera === value ? "selected" : ""}>${label}</option>`).join("");
      const storyboard = shot.storyboard_asset_id
        ? `<div class="shortfilm-storyboard-preview" style="background-image:url('/api/assets/${shot.storyboard_asset_id}')"><button type="button" data-sf-remove-storyboard>×</button></div>`
        : '<div class="shortfilm-storyboard-placeholder">＋ 分鏡圖</div>';
      return `<article class="shortfilm-shot-card" data-sf-shot-id="${shot.id}">
        <div class="shortfilm-shot-heading"><div><span>SHOT ${String(shotIndex + 1).padStart(2, "0")}</span><input data-sf-shot-field="title" value="${escapeHtml(shot.title)}"></div>${queueJobBadgeHtml({ id: shot.job_id, status: shot.status || "draft" }, "shortfilm-shot-status")}<button class="delete-button" type="button" data-sf-delete-shot>×</button></div>
        <div class="form-grid four">
          <label>時長<div class="field-unit"><input data-sf-shot-field="duration" type="number" min="5" max="15" step="0.5" value="${escapeHtml(shot.duration)}"><span>秒</span></div></label>
          <label>節奏預覽<div class="field-unit"><input data-sf-shot-field="retime_duration" type="number" min="0.5" max="60" step="0.1" value="${escapeHtml(shot.retime_duration ?? "")}" placeholder="不變速"><span>秒</span></div><small class="field-help">留空即使用原始時長</small></label>
          <label>景別<select data-sf-shot-field="shot_size">${shotSizeOptions}</select></label>
          <label>運鏡<select data-sf-shot-field="camera">${cameraOptions}</select></label>
        </div>
        <label>運鏡補充<input data-sf-shot-field="camera_detail" value="${escapeHtml(shot.camera_detail || "")}" placeholder="例如：保持兩位角色在同一軸線，不跨越視線方向"></label>
        <label>畫面與動作<textarea data-sf-shot-field="action" rows="4" placeholder="用可見動作描述：預備 → 主要動作 → 反應 → 收勢">${escapeHtml(shot.action || "")}</textarea></label>
        <label>最後狀態<input data-sf-shot-field="ending" value="${escapeHtml(shot.ending || "")}" placeholder="明確描述鏡頭最後停在哪個姿勢與構圖"></label>
        <div class="shortfilm-dialogue-grid">
          <label>說話角色<select data-sf-shot-field="speaker_alias">${speakerOptions}</select></label>
          <label>語言<input data-sf-shot-field="dialogue_language" value="${escapeHtml(shot.dialogue_language || "Chinese")}"></label>
          <label class="dialogue-text">精確台詞<input data-sf-shot-field="dialogue" value="${escapeHtml(shot.dialogue || "")}" placeholder="保留原文與標點，不要加引號"><small class="field-help">依所選語言自動加上台詞標籤</small></label>
        </div>
        <div class="form-grid two"><label>環境與動作聲<input data-sf-shot-field="sound" value="${escapeHtml(shot.sound || "")}"></label><label>觀眾配樂<input data-sf-shot-field="music" value="${escapeHtml(shot.music || "N/A")}" placeholder="不需要配樂請填 N/A"></label></div>
        <div class="shortfilm-shot-assets"><div class="shortfilm-shot-assets-heading"><strong>本鏡頭使用素材</strong>${usageMarkup.badge.replace("class=", "data-sf-reference-count class=")}</div><div class="shortfilm-shot-asset-chips">${assetChecks}</div>${usageMarkup.note.replace("class=", "data-sf-reference-note class=")}</div>
        <div class="shortfilm-shot-footer">
          <label class="check-option"><input type="checkbox" data-sf-shot-field="continue_previous" ${shot.continue_previous ? "checked" : ""}><span><strong>沿用上一鏡尾幀</strong><small>上一鏡完成後自動擷取</small></span></label>
          <div class="shortfilm-storyboard-button" role="button" tabindex="0" data-sf-add-storyboard>${storyboard}</div>
          <label>Seed<input data-sf-shot-field="seed" type="number" min="0" value="${escapeHtml(shot.seed ?? 1)}"></label>
          <div class="shortfilm-shot-actions"><button class="button ghost small" type="button" data-sf-preview-shot>預覽提示詞</button><button class="button primary small" type="button" data-sf-generate-shot>生成此鏡頭</button>${shot.job_id ? '<button class="button ghost small" type="button" data-sf-open-jobs>查看工作</button>' : ""}</div>
        </div>
        <p class="render-note shortfilm-shot-feedback hidden" data-sf-shot-feedback role="status" aria-live="polite"></p>
      </article>`;
    }).join("");
    return `<section class="shortfilm-scene-card" data-sf-scene-id="${scene.id}">
      <div class="shortfilm-scene-heading"><span>SCENE ${String(sceneIndex + 1).padStart(2, "0")}</span><input data-sf-scene-field="title" value="${escapeHtml(scene.title)}"><button class="button ghost small" type="button" data-sf-add-shot>＋ 新增鏡頭</button><button class="delete-button" type="button" data-sf-delete-scene>×</button></div>
      <div class="form-grid two"><label>地點<input data-sf-scene-field="location" value="${escapeHtml(scene.location || "")}" placeholder="例如：雨夜的老車站月台"></label><label>時間／光線<input data-sf-scene-field="time_of_day" value="${escapeHtml(scene.time_of_day || "")}" placeholder="例如：午夜，冷色日光燈"></label></div>
      <label>場景固定狀態<input data-sf-scene-field="description" value="${escapeHtml(scene.description || "")}" placeholder="空間配置、固定道具、光源與跨鏡頭不能改變的內容"></label>
      <div class="shortfilm-shot-list">${shots || '<div class="empty-state compact"><span>＋</span><strong>這個場次還沒有鏡頭</strong></div>'}</div>
    </section>`;
  }).join("");
  renderShortFilmShotRequests();
}

function renderShortFilmSummary(extraWarnings = null) {
  syncVideoVaeHints();
  const project = activeShortFilmProject();
  if (!project) return;
  syncShortFilmAcceleration();
  const shots = shortFilmFlatten(project);
  const generatedTotal = shots.reduce((sum, item) => sum + Number(item.shot.duration || 0), 0);
  const total = shots.reduce((sum, item) => sum + Number(item.shot.retime_duration || item.shot.duration || 0), 0);
  $("#sfSceneCount").textContent = project.scenes.length;
  $("#sfShotCount").textContent = shots.length;
  $("#sfTimelineDuration").textContent = Math.abs(generatedTotal - total) > 0.01 ? `${total.toFixed(1)} 秒（H3 生成 ${generatedTotal.toFixed(1)} 秒）` : `${total.toFixed(1)} 秒`;
  $("#sfCompletedCount").textContent = shots.filter(item => item.shot.status === "completed").length;
  const warnings = extraWarnings || shortFilmWarnings(project);
  $("#shortfilmWarnings").innerHTML = warnings.length
    ? `<strong>需要確認 ${warnings.length} 項</strong><ul>${warnings.slice(0, 8).map(item => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`
    : '<strong class="all-clear">規則檢查通過</strong><p>素材、台詞與鏡頭時長目前沒有明顯衝突。</p>';
}

function shortFilmJobContext(project, job) {
  for (const scene of project?.scenes || []) {
    for (const shot of scene.shots || []) {
      if (shot.id === job.shortfilm_shot_id || shot.job_id === job.id) {
        return { sceneTitle: scene.title || "場次", shotTitle: shot.title || "鏡頭" };
      }
    }
  }
  return {
    sceneTitle: job.shortfilm_scene_title || "歷史場次",
    shotTitle: job.shortfilm_shot_title || "歷史鏡頭",
  };
}

async function loadShortFilmJobs(force = false) {
  const project = activeShortFilmProject();
  const list = $("#shortfilmJobList");
  if (!list) return;
  if (!project) {
    list.innerHTML = "";
    $("#shortfilmJobEmpty").classList.remove("hidden");
    $("#shortfilmJobPagination").classList.add("hidden");
    return;
  }
  const query = encodeURIComponent(shortFilmJobSearch);
  const response = await api(`/api/shortfilms/${project.id}/jobs?page=${shortFilmJobPage}&page_size=20&q=${query}`);
  if (activeShortFilmId !== project.id) return;
  const jobs = response.items || [];
  shortFilmJobPage = response.page || 1;
  shortFilmJobTotalPages = response.total_pages || 1;
  $("#shortfilmJobEmpty").classList.toggle("hidden", jobs.length > 0);
  $("#shortfilmJobPagination").classList.toggle("hidden", shortFilmJobTotalPages <= 1);
  $("#shortfilmJobPageLabel").textContent = `第 ${shortFilmJobPage} / ${shortFilmJobTotalPages} 頁 · 共 ${response.total || 0} 筆`;
  $("#previousShortfilmJobPage").disabled = shortFilmJobPage <= 1;
  $("#nextShortfilmJobPage").disabled = shortFilmJobPage >= shortFilmJobTotalPages;
  const hasActiveJob = jobs.some(job => ["queued", "preparing", "running"].includes(job.status));
  const signature = JSON.stringify({ project: project.id, jobs, page: response.page, total: response.total, activeSecond: hasActiveJob ? Math.floor(Date.now() / 1000) : 0 });
  if (!force && signature === lastShortFilmJobsSignature) return;
  if (!force && $$(".shortfilm-job-video").some(video => !video.paused)) return;
  lastShortFilmJobsSignature = signature;
  list.innerHTML = jobs.map(job => {
    const active = ["queued", "preparing", "running"].includes(job.status);
    const context = shortFilmJobContext(project, job);
    const date = new Date(job.created_at).toLocaleString("zh-TW", { hour12: false });
    const contextLabel = `${context.sceneTitle}／${context.shotTitle}`;
    const title = job.name || contextLabel;
    const executionLabel = jobExecutionLabel(job);
    const hasRetime = Boolean(job.retimed && job.original_local_output);
    const frameSequence = job.frame_sequence?.filename ? job.frame_sequence : null;
    const durationLabel = hasRetime
      ? `原始 ${Number(job.original_duration).toFixed(2)} 秒 → 節奏版 ${Number(job.duration).toFixed(2)} 秒`
      : `影片 ${Number(job.duration || 0).toFixed(2)} 秒`;
    const modelLabel = ({ h3: "MiniMax H3", fasth3_omni_nvfp4: "FastH3-Omni NVFP4", pika_h3_flex: "Pika H3 Flex", h3_ref_patch: "H3 FL2VA + Ref Patch", freevideo_vdn_h3: "FreeVideo／VDN-H3", dmad_h3_8step: "DMAD H3 · 8 步" })[job.video_model || "h3"] || "未知影片模型";
    const subtitle = `${contextLabel} · ${modelLabel} · ${job.width}×${job.height} · ${date} · ${durationLabel} · ${executionLabel} · ${job.id.slice(0, 8)}`;
    const open = active || expandedShortFilmJobIds.has(job.id);
    return `<details class="job-card shortfilm-job-card ${job.favorite ? "favorite" : ""}" data-shortfilm-job-id="${job.id}" ${open ? "open" : ""}>
      <summary class="job-summary">
        <div class="job-title"><button class="job-favorite ${job.favorite ? "active" : ""}" data-sf-job-favorite="${job.id}" data-favorite="${job.favorite ? "true" : "false"}" type="button" title="${job.favorite ? "取消我的最愛" : "加入我的最愛"}">★</button>${queueJobBadgeHtml(job)}<div><strong>${escapeHtml(title)}</strong><small>${escapeHtml(subtitle)}</small></div></div>
        ${queueJobProgressHtml(job)}
        <span class="job-chevron">⌄</span>
      </summary>
      <div class="job-detail">
        <div class="job-detail-copy"><small>短片鏡頭：${escapeHtml(contextLabel)}</small><small>完整工作編號：${escapeHtml(job.id)}</small><small>工作時間：${escapeHtml(executionLabel)}</small>${job.output?.filename ? `<small>輸出檔名：${escapeHtml(job.output.filename)}</small>` : ""}</div>
        <div class="job-actions">
          <button class="button ghost" data-sf-job-show-prompt="${job.id}" type="button">查看生成提示詞</button>
          ${job.status === "completed" && job.video_model !== "freevideo_vdn_h3" ? `<button class="button secondary" data-face-repair="${job.id}" type="button">臉部修復</button>` : ""}
          ${job.status === "completed" ? `<a class="button secondary" href="/editor?job=${encodeURIComponent(job.id)}" target="_blank" rel="noopener">✂ 剪輯影片</a>` : ""}
          <button class="button ghost" data-sf-job-rename="${job.id}" data-job-name="${escapeHtml(job.name || "")}" type="button">重新命名</button>
          ${job.status === "completed" ? `<a class="button secondary" href="/api/jobs/${job.id}/video?download=1" download>${hasRetime ? "下載節奏版" : "下載影片"}</a>${hasRetime ? `<a class="button ghost" href="/api/jobs/${job.id}/video?original=1&download=1" download>下載原始版</a>` : ""}` : ""}
          ${frameSequence ? `<a class="button secondary" href="/api/jobs/${job.id}/frames" download>下載連續圖 ZIP</a>` : ""}
          ${active ? `<button class="button ghost" data-sf-job-cancel="${job.id}" type="button">取消</button>` : ""}
          ${["completed", "failed", "cancelled", "interrupted"].includes(job.status) ? `<button class="button danger" data-sf-job-delete="${job.id}" type="button">刪除項目</button>` : ""}
        </div>
        ${job.preview_version ? `<div class="job-live-preview"><div><span>TAEH3 LIVE PREVIEW</span><strong>${active ? "生成中近似畫面" : "最後一張生成預覽"}</strong><small>細節與最終影片可能不同。</small></div><img src="/api/jobs/${job.id}/preview?v=${encodeURIComponent(job.preview_version)}" alt="${escapeHtml(title)}生成預覽"></div>` : ""}
        <div class="job-recipe hidden" data-job-recipe-panel="${job.id}"><div class="job-recipe-heading"><strong>實際送給 AI 的生成提示詞</strong><button class="text-button" data-sf-job-copy-prompt="${job.id}" type="button">複製提示詞</button></div><pre data-job-compiled-prompt></pre></div>
        ${videoJobErrorHtml(job)}
        ${job.status === "completed" ? `<video class="job-video shortfilm-job-video" controls preload="none" data-src="/api/jobs/${job.id}/video"></video>` : ""}
      </div>
    </details>`;
  }).join("");
  $$(".shortfilm-job-card[open] .shortfilm-job-video").forEach(video => {
    if (!video.src) video.src = video.dataset.src;
  });
}

function findShortFilmShot(shotId) {
  return shortFilmFlatten(activeShortFilmProject()).find(item => item.shot.id === shotId) || null;
}

function shortFilmGenerationSignature(project) {
  const source = structuredClone(project);
  for (const field of ["created_at", "updated_at", "revision", "segment_draft"]) delete source[field];
  for (const { shot } of shortFilmFlatten(source)) {
    for (const field of ["job_id", "status", "continuation_asset_id", "continuation_job_id"]) delete shot[field];
  }
  return JSON.stringify(source);
}

function renderShortFilmShotRequests() {
  const project = activeShortFilmProject();
  if (!project) return;
  $$("[data-sf-shot-id]", $("#shortfilmSceneList")).forEach(card => {
    const request = shortFilmShotRequests.get(`${project.id}:${card.dataset.sfShotId}`);
    const busy = Boolean(request && request.phase !== "error");
    for (const [selector, label, generate] of [["[data-sf-preview-shot]", "預覽提示詞", false], ["[data-sf-generate-shot]", "生成此鏡頭", true]]) {
      const button = $(selector, card);
      setButtonBusy(button, busy && request.generate === generate);
      button.disabled = busy || shortFilmBatchRunning;
      button.textContent = busy && request.generate === generate ? (request.phase === "submitting" ? "正在送出…" : "正在準備…") : label;
    }
    const note = $("[data-sf-shot-feedback]", card);
    note.classList.toggle("hidden", !request);
    note.classList.toggle("error", request?.phase === "error");
    note.textContent = request?.message || "";
  });
}

async function compileShortFilmShot(shotId, generate = false) {
  const original = activeShortFilmProject();
  const shot = original && shortFilmFlatten(original).find(item => item.shot.id === shotId)?.shot;
  if (!shot) throw new Error("找不到短片鏡頭。");
  if (original.video_model === "dmad_h3_8step") {
    const error = shortFilmDmadShotError(shortFilmShotReferenceUsage(original, shot), shot.duration);
    if (error) throw new Error(error);
  }
  if (original.video_model && original.video_model !== "h3") {
    const error = videoModelSelectionError(original.video_model, null, original.freevideo_quality);
    if (error) throw new Error(error);
  }
  const projectId = original.id;
  const requestKey = `${projectId}:${shotId}`;
  if (shortFilmShotRequests.get(requestKey)?.phase && shortFilmShotRequests.get(requestKey).phase !== "error") return null;
  if ([...shortFilmShotRequests].some(([key, request]) => key.startsWith(`${projectId}:`) && request.phase !== "error")) {
    toast("另一個鏡頭正在準備，請等它送出後再操作。");
    return null;
  }
  const update = (phase, message) => {
    shortFilmShotRequests.set(requestKey, { phase, message, generate });
    renderShortFilmShotRequests();
  };
  let submittedJob = null;
  update("saving", "正在儲存鏡頭設定…");
  try {
    const saved = await saveShortFilmProject(original);
    const signature = shortFilmGenerationSignature(saved);
    const item = shortFilmFlatten(saved).find(item => item.shot.id === shotId);
    update("preparing", "正在整理提示詞與參考素材；本機英文整理可能需幾分鐘，完成後才會送入生成佇列。");
    const cached = shortFilmReviewCache.get(requestKey);
    let result = generate && cached?.signature === signature && (!cached.result.compiled.review_expires_at || Date.parse(cached.result.compiled.review_expires_at) > Date.now()) ? cached.result : await api(`/api/shortfilms/${projectId}/shots/${shotId}/compile`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prepare_continuity: true }),
    });
    if (result.review_receipt) result.compiled.review_receipt = result.review_receipt;
    result.compiled.warnings = [...new Set([...(result.compiled.warnings || []), ...(result.warnings || [])])];
    shortFilmReviewCache.set(requestKey, { signature, result });
    const current = shortFilmProjects.find(value => value.id === projectId);
    if (!current || shortFilmGenerationSignature(current) !== signature) throw new Error("準備期間鏡頭內容已變更，這次未送出。請確認設定後再次生成。");
    const refreshed = shortFilmFlatten(current).find(item => item.shot.id === shotId);
    const preparedShot = shortFilmFlatten(result.project).find(item => item.shot.id === shotId)?.shot;
    if (Number.isInteger(result.project?.revision)) current.revision = Math.max(current.revision || 0, result.project.revision);
    for (const field of ["continuation_asset_id", "continuation_job_id"]) refreshed.shot[field] = preparedShot?.[field] || null;
    if (activeShortFilmId === projectId) {
      $("#shortfilmCompiledTitle").textContent = `${item.scene.title}／${item.shot.title}`;
      $("#shortfilmCompiledPrompt").textContent = result.compiled.prompt;
      $("#shortfilmCompiledPanel").classList.remove("hidden");
      renderShortFilmSummary(result.warnings);
    }
    if (!generate) {
      toast(`提示詞已依官方格式編譯，使用 ${result.compiled.asset_count} 個素材。`);
      return null;
    }
    while (true) {
      update("review", "等待確認完整生成稿；影片尚未送入佇列。");
      const choice = await requestGenerationReview(result.compiled, result.payload, { title: `${item.scene.title}／${item.shot.title} · 生成前確認` });
      if (choice === "retry") {
        update("preparing", "正在重新整理英文敘述；影片尚未送出。");
        result = await api(`/api/shortfilms/${projectId}/shots/${shotId}/compile`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prepare_continuity: true }) });
        if (result.review_receipt) result.compiled.review_receipt = result.review_receipt;
        result.compiled.warnings = [...new Set([...(result.compiled.warnings || []), ...(result.warnings || [])])];
        shortFilmReviewCache.set(requestKey, { signature, result });
        continue;
      }
      if (choice !== "approve") { update("error", "已返回修改，影片尚未送出；稿件、素材與設定保留。"); return null; }
      break;
    }
    if (shortFilmGenerationSignature(shortFilmProjects.find(value => value.id === projectId)) !== signature) throw new Error("鏡頭設定已變更，原確認稿已失效；請重新檢查稿件。");
    update("submitting", result.payload?.h3_translation?.status === "unavailable"
      ? "英文整理未完成，已保留原文；正在送入生成佇列…"
      : "內容準備完成，正在送入生成佇列…");
    const job = await api("/api/render", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...result.payload, review_receipt: result.compiled.review_receipt }),
    });
    submittedJob = job;
    shortFilmReviewCache.delete(requestKey);
    const target = shortFilmProjects.find(value => value.id === projectId);
    if (target && shortFilmGenerationSignature(target) === signature) {
      const refreshed = shortFilmFlatten(target).find(item => item.shot.id === shotId);
      refreshed.shot.job_id = job.id;
      refreshed.shot.status = job.status || "queued";
      const flattened = shortFilmFlatten(target);
      const refreshedIndex = flattened.findIndex(item => item.shot.id === shotId);
      for (let index = refreshedIndex + 1; index < flattened.length && flattened[index].shot.continue_previous; index += 1) {
        flattened[index].shot.continuation_asset_id = null;
        flattened[index].shot.continuation_job_id = null;
        flattened[index].shot.job_id = null;
        flattened[index].shot.status = "draft";
      }
      await saveShortFilmProject(target);
    }
    if (activeShortFilmId === projectId) {
      renderShortFilmScenes();
      renderShortFilmSummary();
      expandedShortFilmJobIds.add(job.id);
      await loadShortFilmJobs(true).catch(error => console.warn("短片作品載入失敗：", error));
      $(".shortfilm-jobs-section")?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    loadJobs(true).catch(error => console.warn("工作列表載入失敗：", error));
    toast(`${item.scene.title}／${item.shot.title} 已加入生成佇列，可在短片作品查看進度。`);
    return job;
  } catch (error) {
    const message = submittedJob ? `影片已送出（${submittedJob.id.slice(0, 8)}），但分鏡紀錄尚未同步：${error.message}。請查看短片作品。` : `準備失敗：${error.message}`;
    update("error", message);
    if (submittedJob && activeShortFilmId === projectId) {
      expandedShortFilmJobIds.add(submittedJob.id);
      loadShortFilmJobs(true).catch(error => console.warn("短片作品載入失敗：", error));
      toast(message, true);
      return submittedJob;
    }
    if (submittedJob) { toast(message, true); return submittedJob; }
    throw error;
  } finally {
    if (shortFilmShotRequests.get(requestKey)?.phase !== "error") shortFilmShotRequests.delete(requestKey);
    renderShortFilmShotRequests();
  }
}

async function refreshShortFilmShotStatuses(force = false) {
  if (shortFilmBatchRunning && !force) return;
  if (shortFilmStatusRefreshing || !shortFilmProjects.length) return;
  shortFilmStatusRefreshing = true;
  try {
    const project = activeShortFilmProject();
    if (!project) return;
    if ([...shortFilmShotRequests].some(([key, request]) => key.startsWith(`${project.id}:`) && request.phase !== "error")) return;
    const tracked = shortFilmFlatten(project).filter(item => item.shot.job_id);
    let changed = false;
    await Promise.all(tracked.map(async item => {
      try {
        const job = await api(`/api/jobs/${item.shot.job_id}`);
        if (item.shot.status !== job.status) { item.shot.status = job.status; changed = true; }
      } catch { /* deleted jobs remain linked for traceability */ }
    }));
    if (shortFilmProjects.find(value => value.id === project.id) !== project
      || [...shortFilmShotRequests].some(([key, request]) => key.startsWith(`${project.id}:`) && request.phase !== "error")) return;
    if (changed) {
      await saveShortFilmProject(project);
      if (studioWorkspace === "shortfilm" && activeShortFilmId === project.id) { renderShortFilmScenes(); renderShortFilmSummary(); }
    }
  } finally {
    shortFilmStatusRefreshing = false;
  }
}

async function waitForShortFilmJob(jobId) {
  while (shortFilmBatchRunning) {
    const job = await api(`/api/jobs/${jobId}`);
    $("#shortfilmBatchNote").textContent = `目前工作：${job.name || job.id.slice(0, 8)} · ${statusLabel(job.status)} ${Math.round(job.progress || 0)}%`;
    if (job.status === "completed") return job;
    if (["failed", "cancelled", "interrupted"].includes(job.status)) throw new Error(`鏡頭工作${statusLabel(job.status)}：${job.error || "請檢查生成紀錄"}`);
    await new Promise(resolve => setTimeout(resolve, 5000));
  }
  return null;
}

function renderShortFilmBatch(batch = shortFilmBatch) {
  shortFilmBatch = batch;
  shortFilmBatchRunning = Boolean(batch && ["queued", "running", "awaiting_review"].includes(batch.status));
  setShortFilmBatchEditing(shortFilmBatchRunning);
  const resumable = Boolean(batch && ["failed", "cancelled", "interrupted"].includes(batch.status));
  $("#runShortfilmBatch").classList.toggle("hidden", shortFilmBatchRunning);
  $("#runShortfilmBatch span").textContent = resumable ? "以目前設定開始新的流程" : "依序生成未完成鏡頭";
  $("#resumeShortfilmBatch").classList.toggle("hidden", !resumable);
  $("#stopShortfilmBatch").classList.toggle("hidden", !shortFilmBatchRunning);
  $("#reviewShortfilmBatch").classList.toggle("hidden", batch?.status !== "awaiting_review");
  if (batch?.status === "awaiting_review") $("#shortfilmBatchNote").textContent = `本鏡完整生成稿已準備好，等待你確認；確認前不會送出此鏡頭。${batch.current_shot_title || ""}`;
  else if (shortFilmBatchRunning) {
    const count = (batch.completed_shot_ids || []).length;
    $("#shortfilmBatchNote").textContent = `已完成 ${count}/${(batch.shot_ids || []).length} 鏡頭${batch.current_shot_title ? ` · 目前：${batch.current_shot_title}` : ""}。主機會準備下一鏡，完整稿需回到此頁確認後才生成。`;
  } else if (batch?.status === "completed") $("#shortfilmBatchNote").textContent = "未完成鏡頭已依序製作完成，可在短片作品列表預覽。";
  else if (batch) $("#shortfilmBatchNote").textContent = batch.error || "流程已暫停。接續會使用原設定；修改內容後請開始新的流程。";
  else $("#shortfilmBatchNote").textContent = "連戲鏡頭會等待上一鏡完成並擷取尾幀。每鏡完整稿均需確認後才生成；關閉頁面後可再回來確認。";
  if (batch) $("#shortfilmBatchNote").textContent += ` · ${({ h3: "MiniMax H3", fasth3_omni_nvfp4: "FastH3-Omni NVFP4", pika_h3_flex: "Pika H3 Flex", h3_ref_patch: "H3 FL2VA + Ref Patch", freevideo_vdn_h3: "FreeVideo／VDN-H3", dmad_h3_8step: "DMAD H3 · 8 步" })[batch.snapshot?.video_model || "h3"] || "未知影片模型"}`;
}

async function loadShortFilmBatchStatus() {
  const project = activeShortFilmProject();
  if (!project || shortFilmBatchLoading) return;
  const projectId = project.id;
  shortFilmBatchLoading = true;
  try {
    const response = await api(`/api/shortfilm-batches?project_id=${encodeURIComponent(projectId)}`);
    if (activeShortFilmProject()?.id !== projectId) return;
    const batches = Array.isArray(response) ? response : response.items || [];
    const batch = batches.find(item => ["queued", "running", "awaiting_review"].includes(item.status)) || batches[0] || null;
    const wasRunning = shortFilmBatchRunning;
    const nowRunning = Boolean(batch && ["queued", "running", "awaiting_review"].includes(batch.status));
    if (nowRunning) { shortFilmBatchRunning = true; setShortFilmBatchEditing(true); }
    if (nowRunning || wasRunning) {
      const response = await api(`/api/shortfilms/${projectId}`);
      const current = response.project || response;
      if (activeShortFilmProject()?.id !== projectId) return;
      const index = shortFilmProjects.findIndex(item => item.id === projectId);
      const persistenceState = getShortFilmSaveCoordinator().status(projectId).state;
      if (index >= 0 && persistenceState === "saved" && !shortFilmRecoveries.has(projectId)) shortFilmProjects[index] = current;
      renderShortFilmScenes(); renderShortFilmSummary();
    }
    renderShortFilmBatch(batch);
  } catch (error) {
    if (shortFilmBatchRunning) $("#shortfilmBatchNote").textContent = `正在重新連接製作進度：${error.message}。已提交的流程仍由 Studio 主機執行。`;
  } finally { shortFilmBatchLoading = false; }
}

async function runShortFilmBatch(resume = false) {
  if (shortFilmBatchRunning) return;
  const project = activeShortFilmProject();
  const selection = (resume ? shortFilmBatch?.snapshot?.video_model : project?.video_model) || "h3";
  if (selection !== "h3") {
    const error = videoModelSelectionError(selection, null, resume ? shortFilmBatch?.snapshot?.freevideo_quality : project?.freevideo_quality);
    if (error) { toast(error, true); return; }
  }
  if (!project || !shortFilmFlatten(project).length) return toast("請先建立至少一個鏡頭。", true);
  if (!resume) {
    const blockers = shortFilmBatchBlockers(project);
    if (blockers.length) { renderShortFilmSummary(blockers); return toast(`尚未送出：${blockers[0]}`, true); }
  }
  shortFilmBatchRunning = true;
  setShortFilmBatchEditing(true);
  try {
    const capabilities = await api("/api/scripts/status");
    if (capabilities.prompt_review_supported !== true) throw new Error("主機尚未提供逐鏡生成稿確認功能。請更新並重新啟動 Studio；影片流程尚未送出。");
    await saveShortFilmProject();
    const url = resume && shortFilmBatch ? `/api/shortfilm-batches/${shortFilmBatch.id}/resume` : `/api/shortfilms/${project.id}/batch`;
    const batch = await api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ require_prompt_review: true }) });
    renderShortFilmBatch(batch);
    toast(resume ? "已使用原設定接續，每鏡會先等待你確認完整生成稿。" : "已開始準備分鏡，每鏡會先等待你確認完整生成稿。" );
  } catch (error) {
    shortFilmBatchRunning = false;
    setShortFilmBatchEditing(false);
    renderShortFilmBatch(shortFilmBatch);
    toast(error.message, true);
  }
}

async function reviewShortFilmBatchPrompt() {
  const batch = shortFilmBatch;
  if (batch?.status !== "awaiting_review" || !batch.review?.id || !batch.review.prompts?.length) return;
  const item = batch.review.prompts[0], reviewId = batch.review.id;
  const choice = await requestGenerationReview({ ...item, actual_duration: item.duration }, { video_model: item.video_model, seed: item.seed, h3_translation: item.h3_translation }, { title: `${batch.current_shot_title || "短片鏡頭"} · 生成前確認`, receiptRequired: false, canRetry: false });
  if (choice !== "approve") return;
  if (shortFilmBatch?.id !== batch.id || shortFilmBatch?.review?.id !== reviewId || shortFilmBatch.status !== "awaiting_review") { toast("稿件狀態已更新，請重新檢查本鏡生成稿。", true); return; }
  try {
    const result = await api(`/api/shortfilm-batches/${batch.id}/approve`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ review_id: reviewId }) });
    renderShortFilmBatch(result); toast("已確認本鏡生成稿，後續鏡頭仍會逐一等待確認。");
  } catch (error) { toast(error.message, true); }
}

async function stopShortFilmBatch() {
  if (!shortFilmBatch?.id || !shortFilmBatchRunning) return;
  try {
    const batch = await api(`/api/shortfilm-batches/${shortFilmBatch.id}/cancel`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    renderShortFilmBatch(batch);
    toast("已停止提交後續鏡頭；目前已送出的工作仍會完成。" );
  } catch (error) { toast(error.message, true); }
}

function bindEvents() {
  $("#reviewShortfilmBatch").addEventListener("click", () => reviewShortFilmBatchPrompt().catch(error => toast(error.message, true)));
  $("#approveGenerationReview").addEventListener("click", () => finishGenerationReview("approve"));
  $("#cancelGenerationReview").addEventListener("click", () => finishGenerationReview("cancel"));
  $("#closeGenerationReview").addEventListener("click", () => finishGenerationReview("cancel"));
  $("#retryGenerationReview").addEventListener("click", () => finishGenerationReview("retry"));
  $("#useOriginalGenerationReview").addEventListener("click", chooseGenerationOriginal);
  $("#generationReviewDialog").addEventListener("cancel", event => { event.preventDefault(); finishGenerationReview("cancel"); });
  $("#copyGenerationReview").addEventListener("click", async () => { if (!generationReview) return; try { await navigator.clipboard.writeText(generationReviewPromptText(generationReview.compiled, generationReview.payload)); toast("已複製完整生成稿與素材對應。"); } catch (_) { toast("無法自動複製，請選取稿件文字複製。", true); } });
  bindLoraPanels();
  $("#refreshSharedQueue")?.addEventListener("click", loadSharedQueue);
  $("#sfBuildSegmentRows").addEventListener("click", buildShortFilmSegmentRows);
  $("#sfAppendSegments").addEventListener("click", appendShortFilmSegments);
  $("#sfSegmentBuilder").addEventListener("input", event => {
    const project = activeShortFilmProject();
    if (!project || shortFilmBatchRunning) return;
    const draft = shortFilmSegmentDraft(project);
    if (event.target.dataset.sfSegmentPrompt !== undefined) draft.prompts[Number(event.target.dataset.sfSegmentPrompt)] = event.target.value;
    if (event.target.id === "sfSegmentTarget" || event.target.id === "sfSegmentDuration") {
      $("#sfSegmentSummary").textContent = "秒數已調整，請按「建立／調整輸入欄」套用。";
      $("#sfAppendSegments").disabled = true;
      return;
    }
    const assetId = event.target.dataset.sfSegmentAsset;
    if (assetId) draft.asset_ids = event.target.checked ? [...new Set([...draft.asset_ids, assetId])] : draft.asset_ids.filter(id => id !== assetId);
    updateShortFilmSegmentUsage();
    scheduleShortFilmSave();
  });
  $(".workspace-switch").addEventListener("click", event => {
    const button = event.target.closest("[data-workspace]");
    if (button) setWorkspace(button.dataset.workspace);
  });
  $("#newShortfilmProject").addEventListener("click", () => createShortFilmProject().catch(error => toast(error.message, true)));
  $("[data-shortfilm-create]").addEventListener("click", () => createShortFilmProject().catch(error => toast(error.message, true)));
  $("#deleteShortfilmProject").addEventListener("click", () => deleteShortFilmProject().catch(error => toast(error.message, true)));
  $("#shortfilmProjectSelect").addEventListener("change", event => {
    const previous = activeShortFilmProject();
    if (previous && getShortFilmSaveCoordinator().status(previous.id).state !== "saved") saveShortFilmProject(previous).catch(() => {});
    activeShortFilmId = event.target.value;
    shortFilmJobPage = 1;
    lastShortFilmJobsSignature = "";
    localStorage.setItem("h3studio-shortfilm-active-v1", activeShortFilmId);
    renderShortFilmWorkspace();
    renderShortFilmBatch(null);
    loadShortFilmBatchStatus();
  });
  $("#refreshShortfilmJobs").addEventListener("click", () => loadShortFilmJobs(true).catch(error => toast(error.message, true)));
  let shortFilmSearchTimer;
  $("#shortfilmJobSearch").addEventListener("input", event => {
    clearTimeout(shortFilmSearchTimer);
    shortFilmSearchTimer = setTimeout(() => {
      shortFilmJobSearch = event.target.value.trim();
      shortFilmJobPage = 1;
      loadShortFilmJobs(true).catch(error => toast(error.message, true));
    }, 250);
  });
  $("#previousShortfilmJobPage").addEventListener("click", () => {
    if (shortFilmJobPage <= 1) return;
    shortFilmJobPage--;
    loadShortFilmJobs(true).catch(error => toast(error.message, true));
    $(".shortfilm-jobs-section").scrollIntoView({ behavior: "smooth" });
  });
  $("#nextShortfilmJobPage").addEventListener("click", () => {
    if (shortFilmJobPage >= shortFilmJobTotalPages) return;
    shortFilmJobPage++;
    loadShortFilmJobs(true).catch(error => toast(error.message, true));
    $(".shortfilm-jobs-section").scrollIntoView({ behavior: "smooth" });
  });
  $("#shortfilmJobList").addEventListener("toggle", event => {
    const card = event.target.closest("[data-shortfilm-job-id]");
    if (!card) return;
    const video = $(".shortfilm-job-video", card);
    if (card.open) {
      expandedShortFilmJobIds.add(card.dataset.shortfilmJobId);
      if (video && !video.getAttribute("src")) video.src = video.dataset.src;
    } else {
      expandedShortFilmJobIds.delete(card.dataset.shortfilmJobId);
      if (video) video.pause();
    }
  }, true);
  $("#shortfilmJobList").addEventListener("click", async event => {
    const favorite = event.target.closest("[data-sf-job-favorite]");
    const showPrompt = event.target.closest("[data-sf-job-show-prompt]");
    const copyPrompt = event.target.closest("[data-sf-job-copy-prompt]");
    const rename = event.target.closest("[data-sf-job-rename]");
    const cancel = event.target.closest("[data-sf-job-cancel]");
    const deleteButton = event.target.closest("[data-sf-job-delete]");
    try {
      if (favorite) {
        event.preventDefault(); event.stopPropagation();
        const enabled = favorite.dataset.favorite !== "true";
        await api(`/api/jobs/${favorite.dataset.sfJobFavorite}/favorite`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ favorite: enabled }),
        });
        shortFilmJobPage = 1;
        toast(enabled ? "已加入我的最愛並置頂。" : "已從我的最愛移除。");
      } else if (showPrompt) {
        await showJobPrompt(showPrompt.dataset.sfJobShowPrompt);
        return;
      } else if (copyPrompt) {
        const jobId = copyPrompt.dataset.sfJobCopyPrompt;
        const panel = $(`[data-job-recipe-panel="${jobId}"]`);
        if (panel?.dataset.loaded !== "true") await showJobPrompt(jobId);
        await navigator.clipboard.writeText($("[data-job-compiled-prompt]", panel)?.textContent || "");
        toast("已複製這次的生成提示詞。");
        return;
      } else if (rename) {
        const name = prompt("輸入任務名稱（最多 80 個字）", rename.dataset.jobName || "");
        if (name === null) return;
        await api(`/api/jobs/${rename.dataset.sfJobRename}/rename`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
        });
        toast("任務名稱已更新。");
      } else if (cancel) {
        await api(`/api/jobs/${cancel.dataset.sfJobCancel}/cancel`, { method: "POST" });
        toast("已送出取消要求。");
      } else if (deleteButton) {
        if (!confirm("確定要刪除這筆短片作品紀錄嗎？\n\n任務紀錄、提示詞、預覽與面板快取影片會一併刪除；ComfyUI 原始輸出仍會保留。")) return;
        const jobId = deleteButton.dataset.sfJobDelete;
        await api(`/api/jobs/${jobId}`, { method: "DELETE" });
        expandedShortFilmJobIds.delete(jobId);
        const linked = shortFilmFlatten(activeShortFilmProject()).find(item => item.shot.job_id === jobId);
        if (linked) {
          linked.shot.job_id = null;
          linked.shot.status = "draft";
          await saveShortFilmProject();
          renderShortFilmScenes(); renderShortFilmSummary();
        }
        toast("短片作品紀錄已刪除；ComfyUI 原始輸出仍保留。");
      } else return;
      await loadShortFilmJobs(true);
    } catch (error) { toast(error.message, true); }
  });
  const shortFilmProjectFields = {
    sfTitle: "title", sfFormat: "format", sfTargetDuration: "target_duration", sfAspectRatio: "aspect_ratio",
    sfMegapixels: "megapixels", sfQuality: "quality_mode", sfFreevideoQuality: "freevideo_quality", sfVideoVae: "video_vae", sfStyle: "style", sfSynopsis: "synopsis",
  };
  Object.entries(shortFilmProjectFields).forEach(([id, field]) => {
    $(`#${id}`).addEventListener("input", event => {
      const project = activeShortFilmProject();
      if (!project) return;
      updateShortFilmGenerationField(project, project, field, ["target_duration", "megapixels"].includes(field) ? Number(event.target.value) : event.target.value);
      if (field === "title") {
        const option = $(`#shortfilmProjectSelect option[value='${project.id}']`);
        if (option) option.textContent = project.title || "未命名短片";
      }
      renderShortFilmSummary(); scheduleShortFilmSave();
    });
    $(`#${id}`).addEventListener("change", scheduleShortFilmSave);
  });
  $("#sfExportFrames").addEventListener("change", event => {
    const project = activeShortFilmProject();
    if (!project) return;
    project.export_frames = event.target.checked;
    scheduleShortFilmSave();
  });
  $("#sfVideoModel").addEventListener("change", event => {
    const project = activeShortFilmProject();
    if (!project) return;
    updateShortFilmGenerationField(project, project, "video_model", event.target.value || "h3");
    renderShortFilmWorkspace();
    scheduleShortFilmSave();
  });
  $("#sfMemoryOptimization").addEventListener("change", event => {
    const project = activeShortFilmProject();
    if (!project) return;
    updateShortFilmGenerationField(project, project, "memory_optimization", event.target.checked);
    syncShortFilmAcceleration();
    scheduleShortFilmSave();
  });
  $$("[data-sf-add-asset]").forEach(button => button.addEventListener("click", () => {
    const project = activeShortFilmProject();
    if (!project) return;
    const type = button.dataset.sfAddAsset;
    const counts = project.assets.filter(asset => asset.type === type).length + 1;
    const baseName = type === "background" ? "場景" : type === "object" ? "道具" : "角色";
    project.assets.push({ id: uid(), alias: `${baseName}${counts}`, type, description: "", image_asset_ids: [], audio_asset_id: null, voice_mode: "timbre" });
    renderShortFilmAssets(); renderShortFilmScenes(); renderShortFilmSummary(); scheduleShortFilmSave();
  }));
  $("#shortfilmAssetList").addEventListener("input", event => {
    const card = event.target.closest("[data-sf-asset-id]");
    const field = event.target.dataset.sfAssetField;
    if (!card || !field) return;
    const asset = activeShortFilmProject()?.assets.find(item => item.id === card.dataset.sfAssetId);
    if (!asset) return;
    updateShortFilmGenerationField(activeShortFilmProject(), asset, field, event.target.value, { assetId: asset.id });
    scheduleShortFilmSave(); renderShortFilmSummary();
  });
  $("#shortfilmAssetList").addEventListener("change", event => {
    if (event.target.dataset.sfAssetField === "alias" || event.target.dataset.sfAssetField === "type") renderShortFilmScenes();
  });
  $("#shortfilmAssetList").addEventListener("dragover", event => {
    const zone = event.target.closest("[data-sf-drop]");
    if (!zone) return;
    event.preventDefault(); zone.classList.add("drag-active"); event.dataTransfer.dropEffect = "copy";
  });
  $("#shortfilmAssetList").addEventListener("dragleave", event => {
    const zone = event.target.closest("[data-sf-drop]");
    if (zone && (!event.relatedTarget || !zone.contains(event.relatedTarget))) zone.classList.remove("drag-active");
  });
  $("#shortfilmAssetList").addEventListener("drop", async event => {
    const zone = event.target.closest("[data-sf-drop]");
    const card = event.target.closest("[data-sf-asset-id]");
    if (!zone || !card) return;
    event.preventDefault(); zone.classList.remove("drag-active");
    const project = activeShortFilmProject();
    const asset = project?.assets.find(item => item.id === card.dataset.sfAssetId);
    if (!asset) return;
    try {
      if (zone.dataset.sfDrop === "images") {
        const files = [...event.dataTransfer.files].filter(file => acceptsReferenceFile(file, "images")).slice(0, Math.max(0, 9 - asset.image_asset_ids.length));
        await uploadShortFilmAssetFiles(project, asset.id, files, "images");
      } else {
        const file = [...event.dataTransfer.files].find(value => acceptsReferenceFile(value, "audio"));
        if (file) await uploadShortFilmAssetFiles(project, asset.id, [file], "audio");
      }
    } catch (error) { toast(error.message, true); }
  });
  $("#shortfilmAssetList").addEventListener("click", async event => {
    const card = event.target.closest("[data-sf-asset-id]");
    if (!card) return;
    const project = activeShortFilmProject();
    const asset = project?.assets.find(item => item.id === card.dataset.sfAssetId);
    if (!project || !asset) return;
    const before = JSON.stringify(asset);
    const affectedShotIds = shortFilmAssetShotIds(project, asset.id);
    try {
      if (event.target.closest("[data-sf-delete-asset]")) {
        if (!confirm(`刪除素材「${asset.alias}」？分鏡中的選取也會一起移除。`)) return;
        project.assets = project.assets.filter(item => item.id !== asset.id);
        shortFilmFlatten(project).forEach(item => item.shot.asset_ids = item.shot.asset_ids.filter(id => id !== asset.id));
      } else if (event.target.closest("[data-sf-add-images]")) {
        const files = await chooseFiles("image/*", true);
        const remaining = Math.max(0, 9 - asset.image_asset_ids.length);
        await uploadShortFilmAssetFiles(project, asset.id, files.filter(file => acceptsReferenceFile(file, "images")).slice(0, remaining), "images");
        return;
      } else if (event.target.closest("[data-sf-add-audio]")) {
        const file = (await chooseFiles("audio/*,video/mp4,video/webm,video/quicktime"))[0];
        if (file) await uploadShortFilmAssetFiles(project, asset.id, [file], "audio");
        return;
      } else if (event.target.closest("[data-sf-remove-audio]")) {
        asset.audio_asset_id = null;
      } else {
        const removeImage = event.target.closest("[data-sf-remove-image]");
        if (!removeImage) return;
        asset.image_asset_ids.splice(Number(removeImage.dataset.sfRemoveImage), 1);
      }
      if (JSON.stringify(asset) !== before || !project.assets.includes(asset)) invalidateShortFilmRenders(project, ["character", "creature"].includes(asset.type) && !project.assets.includes(asset) ? null : affectedShotIds);
      renderShortFilmAssets(); renderShortFilmScenes(); renderShortFilmSummary(); scheduleShortFilmSave();
    } catch (error) { toast(error.message, true); }
  });
  $("#addShortfilmScene").addEventListener("click", () => {
    const project = activeShortFilmProject();
    if (!project) return;
    project.scenes.push({ id: uid(), title: `場次 ${project.scenes.length + 1}`, location: "", time_of_day: "", description: "", shots: [] });
    renderShortFilmScenes(); renderShortFilmSummary(); scheduleShortFilmSave();
  });
  $("#shortfilmSceneList").addEventListener("input", event => {
    const sceneCard = event.target.closest("[data-sf-scene-id]");
    const shotCard = event.target.closest("[data-sf-shot-id]");
    const project = activeShortFilmProject();
    const scene = project?.scenes.find(item => item.id === sceneCard?.dataset.sfSceneId);
    if (!scene) return;
    if (event.target.dataset.sfSceneField) {
      updateShortFilmGenerationField(project, scene, event.target.dataset.sfSceneField, event.target.value, { sceneId: scene.id });
      for (const shot of scene.shots) {
        const card = $(`[data-sf-shot-id='${shot.id}']`, sceneCard);
        updateShortFilmShotAssetState(card, project, shot);
      }
    }
    if (event.target.dataset.sfShotField && shotCard) {
      const shot = scene.shots.find(item => item.id === shotCard.dataset.sfShotId);
      const field = event.target.dataset.sfShotField;
      if (shot) {
        const value = event.target.type === "checkbox" ? event.target.checked
          : field === "retime_duration" ? (event.target.value === "" ? null : Number(event.target.value))
          : ["duration", "seed"].includes(field) ? Number(event.target.value) : event.target.value;
        updateShortFilmGenerationField(project, shot, field, value, { shotId: shot.id });
        updateShortFilmShotAssetState(shotCard, project, shot);
      }
    }
    renderShortFilmSummary(); scheduleShortFilmSave();
  });
  $("#shortfilmSceneList").addEventListener("change", event => {
    const shotCard = event.target.closest("[data-sf-shot-id]");
    const assetId = event.target.dataset.sfShotAsset;
    if (!shotCard || !assetId) return;
    const found = findShortFilmShot(shotCard.dataset.sfShotId);
    if (!found) return;
    invalidateShortFilmRenders(activeShortFilmProject(), [found.shot.id]);
    if (event.target.checked && !found.shot.asset_ids.includes(assetId)) found.shot.asset_ids.push(assetId);
    if (!event.target.checked) found.shot.asset_ids = found.shot.asset_ids.filter(id => id !== assetId);
    event.target.closest(".shortfilm-asset-chip")?.classList.toggle("selected", event.target.checked);
    updateShortFilmShotUsage(shotCard, activeShortFilmProject(), found.shot);
    renderShortFilmSummary();
    scheduleShortFilmSave();
  });
  $("#shortfilmSceneList").addEventListener("click", async event => {
    const sceneCard = event.target.closest("[data-sf-scene-id]");
    const shotCard = event.target.closest("[data-sf-shot-id]");
    const project = activeShortFilmProject();
    const scene = project?.scenes.find(item => item.id === sceneCard?.dataset.sfSceneId);
    if (!project || !scene) return;
    const shot = shotCard ? scene.shots.find(item => item.id === shotCard.dataset.sfShotId) : null;
    try {
      if (event.target.closest("[data-sf-delete-scene]")) {
        if (!confirm(`刪除「${scene.title}」及其中所有分鏡？已生成影片不會刪除。`)) return;
        invalidateShortFilmRenders(project, scene.shots.map(shot => shot.id));
        project.scenes = project.scenes.filter(item => item.id !== scene.id);
      } else if (event.target.closest("[data-sf-add-shot]")) {
        const globalIndex = shortFilmFlatten(project).length + 1;
        scene.shots.push({
          id: uid(), title: `鏡頭 ${globalIndex}`, duration: 5, retime_duration: null, shot_size: "medium", camera: "static", camera_detail: "", action: "",
          ending: "The subjects settle into a readable final pose and the final composition remains stable.", speaker_alias: "", dialogue_language: "Chinese", dialogue: "",
          sound: "Natural room tone and synchronized physical action sounds.", music: "N/A", asset_ids: [], storyboard_asset_id: null,
          continue_previous: false, continuation_asset_id: null, seed: Math.floor(Math.random() * Number.MAX_SAFE_INTEGER), job_id: null, status: "draft",
        });
      } else if (shot && event.target.closest("[data-sf-delete-shot]")) {
        if (!confirm(`刪除分鏡「${shot.title}」？已生成工作與影片不會刪除。`)) return;
        invalidateShortFilmRenders(project, [shot.id]);
        scene.shots = scene.shots.filter(item => item.id !== shot.id);
      } else if (shot && event.target.closest("[data-sf-add-storyboard]")) {
        const originalStoryboard = shot.storyboard_asset_id;
        if (event.target.closest("[data-sf-remove-storyboard]")) shot.storyboard_asset_id = null;
        else {
          const file = (await chooseFiles("image/*"))[0];
          if (file) shot.storyboard_asset_id = (await uploadFile(file, "shortfilm-storyboard")).id;
        }
        if (shot.storyboard_asset_id !== originalStoryboard) invalidateShortFilmRenders(project, [shot.id]);
      } else if (shot && event.target.closest("[data-sf-preview-shot]")) {
        await compileShortFilmShot(shot.id, false);
        return;
      } else if (shot && event.target.closest("[data-sf-generate-shot]")) {
        await compileShortFilmShot(shot.id, true);
        return;
      } else if (shot && event.target.closest("[data-sf-open-jobs]")) {
        expandedShortFilmJobIds.add(shot.job_id);
        await loadShortFilmJobs(true);
        $(".shortfilm-jobs-section").scrollIntoView({ behavior: "smooth", block: "start" }); return;
      } else return;
      renderShortFilmScenes(); renderShortFilmSummary(); scheduleShortFilmSave();
    } catch (error) { toast(error.message, true); }
  });
  $("#copyShortfilmCompiled").addEventListener("click", async () => {
    await navigator.clipboard.writeText($("#shortfilmCompiledPrompt").textContent || ""); toast("已複製鏡頭提示詞。")
  });
  $("#runShortfilmBatch").addEventListener("click", () => runShortFilmBatch(false));
  $("#resumeShortfilmBatch").addEventListener("click", () => runShortFilmBatch(true));
  $("#stopShortfilmBatch").addEventListener("click", stopShortFilmBatch);
  $("#modeGrid").addEventListener("click", event => {
    const card = event.target.closest(".mode-card");
    if (card) setMode(card.dataset.mode);
  });
  ["aspectRatio", "megapixels", "duration", "retimeDuration", "seed", "steps", "scheduler", "refImageSize", "videoVae", "freevideoQuality", "keyframeFit", "motionProfile", "motionIntensity", "physicsStyle", "cameraResponse", "prompt", "jobName", "translateDirections"].forEach(id => {
    $(`#${id}`).addEventListener("input", updateSummary);
    $(`#${id}`).addEventListener("change", updateSummary);
  });
  $("#retimeEnabled").addEventListener("change", event => {
    $("#retimeDuration").disabled = !event.target.checked;
    updateSummary();
    if (event.target.checked) $("#retimeDuration").focus();
  });
  $("#exportFrames").addEventListener("change", updateSummary);
  $("#freevideoPreviewFirst").addEventListener("change", updateSummary);
  $("#memoryOptimization").addEventListener("change", updateSummary);
  $("#duration").addEventListener("change", refreshPromptTemplateIfUntouched);
  $("#qualityMode").addEventListener("change", changeQualityMode);
  $("#videoModel").addEventListener("change", changeVideoModel);
  ["aspectRatio", "megapixels", "keyframeFit"].forEach(id => {
    $(`#${id}`).addEventListener("change", refreshKeyframes);
  });
  $("#mgDirectorPanel").addEventListener("input", event => {
    const field = event.target.dataset.mgField;
    if (!field) return;
    state.mgAnimation[field] = event.target.type === "number" ? Number(event.target.value) : event.target.value;
    saveState();
  });
  $("#mgDirectorPanel").addEventListener("change", event => {
    const field = event.target.dataset.mgField;
    if (!field) return;
    state.mgAnimation[field] = event.target.type === "number" ? Number(event.target.value) : event.target.value;
    saveState();
  });
  $("#randomSeed").addEventListener("click", () => {
    $("#seed").value = randomVideoSeed($("#seed").value);
    updateSummary();
  });
  $("#videoSeedAuto").addEventListener("click", () => {
    setVideoSeedAuto($("#videoSeedAuto").getAttribute("aria-pressed") !== "true");
  });
  $("#startEngine").addEventListener("click", async () => {
    engineStartingAt = Date.now();
    showEngineStarting();
    try { await api("/api/comfy/start", { method: "POST" }); toast("ComfyUI 已啟動"); } catch (error) { toast(error.message, true); }
    finally { checkStatus(); }
  });
  $("#openConnectionSettings").addEventListener("click", async () => {
    try { await loadConnectionSettings(true); } catch (error) { toast(error.message, true); }
  });
  $("#openModelUpdates").addEventListener("click", async () => {
    try { await openModelUpdates(); } catch (error) { toast(error.message, true); }
  });
  $("#openGatewaySettings").addEventListener("click", async () => {
    try { await loadGatewayStatus(true); } catch (error) { toast(error.message, true); }
  });
  $("#openPromptGuide").addEventListener("click", openPromptGuide);
  $("#openMusicStudio").addEventListener("click", openMusicStudio);
  $("#openVoiceStudio").addEventListener("click", openVoiceStudio);
  $$('[data-close-music]').forEach(element => element.addEventListener("click", closeMusicStudio));
  $$('[data-music-mode]').forEach(button => button.addEventListener("click", () => setMusicMode(button.dataset.musicMode)));
  $("#randomMusicSeed").addEventListener("click", () => { $("#musicSeed").value = randomMusicSeed(); });
  $("#generateMusic").addEventListener("click", generateMusic);
  $("#installMusicModels").addEventListener("click", async () => {
    try {
      renderMusicStatus(await api("/api/music/install", { method: "POST" }));
      toast("Music 3 模型開始下載；關閉面板不會中斷。")
    } catch (error) { toast(error.message, true); }
  });
  $("#cancelMusicInstall").addEventListener("click", async () => {
    try { renderMusicStatus(await api("/api/music/install/cancel", { method: "POST" })); toast("正在暫停下載，進度會保留。"); }
    catch (error) { toast(error.message, true); }
  });
  $("#refreshMusicJobs").addEventListener("click", () => loadMusicJobs(true).catch(error => toast(error.message, true)));
  $("#previousMusicPage").addEventListener("click", () => { if (musicPage > 1) { musicPage--; loadMusicJobs(true); } });
  $("#nextMusicPage").addEventListener("click", () => { if (musicPage < musicTotalPages) { musicPage++; loadMusicJobs(true); } });
  $("#musicJobList").addEventListener("click", async event => {
    const favorite = event.target.closest("[data-music-favorite]");
    const rename = event.target.closest("[data-music-rename]");
    const cancel = event.target.closest("[data-music-cancel]");
    const resume = event.target.closest("[data-music-resume]");
    const caption = event.target.closest("[data-music-caption]");
    try {
      if (favorite) {
        await api(`/api/music/jobs/${favorite.dataset.musicFavorite}/favorite`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ favorite: favorite.dataset.favorite !== "true" }),
        });
        musicPage = 1;
      } else if (rename) {
        const name = prompt("輸入音樂任務名稱（最多 80 個字）", rename.dataset.name || "");
        if (name === null) return;
        await api(`/api/music/jobs/${rename.dataset.musicRename}/rename`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
        });
      } else if (cancel) {
        await api(`/api/music/jobs/${cancel.dataset.musicCancel}/cancel`, { method: "POST" });
      } else if (resume) {
        await api(`/api/music/jobs/${resume.dataset.musicResume}/resume`, { method: "POST" });
      } else if (caption) {
        const panel = $(`[data-music-caption-panel="${caption.dataset.musicCaption}"]`);
        panel.classList.toggle("hidden");
        return;
      } else return;
      await loadMusicJobs(true);
    } catch (error) { toast(error.message, true); }
  });
  $$('[data-close-voice]').forEach(element => element.addEventListener("click", closeVoiceStudio));
  $$('[data-voice-mode]').forEach(button => button.addEventListener("click", () => setVoiceMode(button.dataset.voiceMode)));
  $("#voiceModelChoice").addEventListener("change", event => setVoiceModel(event.target.value));
  $("#randomVoiceSeed").addEventListener("click", () => { $("#voiceSeed").value = randomVoiceSeed(); });
  $("#generateVoice").addEventListener("click", generateVoice);
  $("#installVoiceModel").addEventListener("click", async () => {
    try {
      renderVoiceStatus(await api("/api/voice/install", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(collectVoiceInstallPayload()),
      }));
      toast("語音環境與模型開始在背景安裝；大型檔案支援續傳。");
    } catch (error) { toast(error.message, true); }
  });
  $("#cancelVoiceInstall").addEventListener("click", async () => {
    try { renderVoiceStatus(await api("/api/voice/install/cancel", { method: "POST" })); toast("正在取消安裝；已完成的檔案會保留。"); }
    catch (error) { toast(error.message, true); }
  });
  $("#voiceReferenceDrop").addEventListener("click", async event => {
    if (event.target.closest("button,audio")) return;
    try { await selectVoiceReference(await chooseFiles("audio/*,.wav,.mp3,.flac,.m4a,.aac,.ogg")); }
    catch (error) { toast(error.message, true); }
  });
  $("#voiceReferenceDrop").addEventListener("dragover", event => { event.preventDefault(); event.currentTarget.classList.add("dragging"); });
  $("#voiceReferenceDrop").addEventListener("dragleave", event => event.currentTarget.classList.remove("dragging"));
  $("#voiceReferenceDrop").addEventListener("drop", async event => {
    event.preventDefault(); event.currentTarget.classList.remove("dragging");
    try { await selectVoiceReference(event.dataTransfer.files); }
    catch (error) { toast(error.message, true); }
  });
  $("#clearVoiceReference").addEventListener("click", event => {
    event.stopPropagation(); voiceReferenceAsset = null; renderVoiceReference();
  });
  $("#voiceXVectorOnly").addEventListener("change", event => {
    $("#voiceReferenceText").disabled = event.target.checked;
    if (event.target.checked) $("#voiceReferenceText").value = "";
  });
  $("#refreshVoiceJobs").addEventListener("click", () => loadVoiceJobs(true).catch(error => toast(error.message, true)));
  $("#previousVoicePage").addEventListener("click", () => { if (voicePage > 1) { voicePage--; loadVoiceJobs(true); } });
  $("#nextVoicePage").addEventListener("click", () => { if (voicePage < voiceTotalPages) { voicePage++; loadVoiceJobs(true); } });
  $("#voiceJobList").addEventListener("click", async event => {
    const favorite = event.target.closest("[data-voice-favorite]");
    const rename = event.target.closest("[data-voice-rename]");
    const cancel = event.target.closest("[data-voice-cancel]");
    const resume = event.target.closest("[data-voice-resume]");
    const recipe = event.target.closest("[data-voice-recipe]");
    try {
      if (favorite) {
        await api(`/api/voice/jobs/${favorite.dataset.voiceFavorite}/favorite`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ favorite: favorite.dataset.favorite !== "true" }),
        });
        voicePage = 1;
      } else if (rename) {
        const name = prompt("輸入語音任務名稱（最多 80 個字）", rename.dataset.name || "");
        if (name === null) return;
        await api(`/api/voice/jobs/${rename.dataset.voiceRename}/rename`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
        });
      } else if (cancel) {
        await api(`/api/voice/jobs/${cancel.dataset.voiceCancel}/cancel`, { method: "POST" });
      } else if (resume) {
        await api(`/api/voice/jobs/${resume.dataset.voiceResume}/resume`, { method: "POST" });
      } else if (recipe) {
        $(`[data-voice-recipe-panel="${recipe.dataset.voiceRecipe}"]`).classList.toggle("hidden");
        return;
      } else return;
      await loadVoiceJobs(true);
    } catch (error) { toast(error.message, true); }
  });
  $$('[data-close-prompt-guide]').forEach(element => element.addEventListener("click", closePromptGuide));
  $$(".prompt-guide-nav button").forEach(button => button.addEventListener("click", () => {
    $$(".prompt-guide-nav button").forEach(item => item.classList.toggle("active", item === button));
    $(`#${button.dataset.guideTarget}`).scrollIntoView({ behavior: "smooth", block: "start" });
  }));
  $$('[data-copy-guide]').forEach(button => button.addEventListener("click", async () => {
    try { await copyGuideCode(button.dataset.copyGuide); } catch (error) { toast("無法複製指南範例", true); }
  }));
  $("#guideGoToPrompt").addEventListener("click", () => {
    closePromptGuide();
    $("#prompt").scrollIntoView({ behavior: "smooth", block: "center" });
    setTimeout(() => $("#prompt").focus(), 350);
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    if (!$("#voiceModal").classList.contains("hidden")) closeVoiceStudio();
    else if (!$("#musicModal").classList.contains("hidden")) closeMusicStudio();
    else if (!$("#promptGuideModal").classList.contains("hidden")) closePromptGuide();
    else if (!$("#gatewayModal").classList.contains("hidden")) closeGatewaySettings();
    else if (!$("#modelUpdateModal").classList.contains("hidden")) closeModelUpdates();
    else if (!$("#connectionModal").classList.contains("hidden")) closeConnectionSettings();
  });
  $$("[data-close-connection]").forEach(element => element.addEventListener("click", closeConnectionSettings));
  $$("[data-close-model-update]").forEach(element => element.addEventListener("click", closeModelUpdates));
  $$("[data-close-gateway]").forEach(element => element.addEventListener("click", closeGatewaySettings));
  $("#startModelUpdate").addEventListener("click", async () => {
    const button = $("#startModelUpdate");
    setButtonBusy(button, true);
    try {
      const data = await api("/api/model-updates/start", { method: "POST" });
      renderModelUpdate(data);
      toast("模型更新已開始；完整檔案會接續下載");
    } catch (error) { toast(error.message, true); }
    finally { setButtonBusy(button, false); }
  });
  $("#cancelModelUpdate").addEventListener("click", async () => {
    try {
      renderModelUpdate(await api("/api/model-updates/cancel", { method: "POST" }));
      toast("模型更新已取消；已完成的檔案會保留");
    } catch (error) { toast(error.message, true); }
  });
  $("#remindModelUpdate").addEventListener("click", async () => {
    try { await setModelUpdatePreference("later"); } catch (error) { toast(error.message, true); }
  });
  $("#skipModelUpdate").addEventListener("click", async () => {
    try { await setModelUpdatePreference("skip"); } catch (error) { toast(error.message, true); }
  });
  $("#saveGatewaySettings").addEventListener("click", async () => {
    const button = $("#saveGatewaySettings");
    setButtonBusy(button, true);
    try {
      const result = await api("/api/gateway/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: $("#gatewayEnabled").checked, port: Number($("#gatewayPort").value) }),
      });
      renderGatewayStatus(result);
      toast(result.running ? "共享引擎已啟用" : "共享引擎已停用");
    } catch (error) { toast(error.message, true); }
    finally { setButtonBusy(button, false); }
  });
  $("#gatewayCreateUser").addEventListener("submit", async event => {
    event.preventDefault();
    const name = $("#gatewayUserName").value.trim();
    if (!name) return;
    const button = event.currentTarget.querySelector("button");
    setButtonBusy(button, true);
    try {
      const result = await api("/api/gateway/users", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
      });
      $("#gatewayUserName").value = "";
      revealGatewayToken(result);
      await loadGatewayStatus();
      toast(`已建立 ${result.user.name} 的共享帳號`);
    } catch (error) { toast(error.message, true); }
    finally { setButtonBusy(button, false); }
  });
  $("#gatewayUrlList").addEventListener("click", async event => {
    const button = event.target.closest("[data-gateway-copy-url]");
    if (!button) return;
    try { await navigator.clipboard.writeText(button.dataset.gatewayCopyUrl); toast("Gateway 網址已複製"); }
    catch { toast("無法複製網址", true); }
  });
  $("#copyGatewayToken").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText($("#gatewayTokenValue").textContent); toast("個人金鑰已複製"); }
    catch { toast("無法複製金鑰", true); }
  });
  $("#gatewayUserList").addEventListener("click", async event => {
    const rotate = event.target.closest("[data-gateway-rotate]");
    const toggle = event.target.closest("[data-gateway-enable]");
    const button = rotate || toggle;
    if (!button) return;
    setButtonBusy(button, true);
    try {
      if (rotate) {
        const result = await api(`/api/gateway/users/${rotate.dataset.gatewayRotate}/rotate`, { method: "POST" });
        revealGatewayToken(result);
        toast(`${result.user.name} 的舊金鑰已失效`);
      } else {
        await api(`/api/gateway/users/${toggle.dataset.gatewayEnable}/enabled`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ enabled: toggle.dataset.enabled === "true" }),
        });
      }
      await loadGatewayStatus();
    } catch (error) { toast(error.message, true); }
    finally { setButtonBusy(button, false); }
  });
  $$("input[name='connectionMode']").forEach(element => element.addEventListener("change", refreshConnectionFields));
  $("#connectionComfyDir").addEventListener("input", () => {
    installerPreflightData = null;
    $("#installerPreflight").textContent = "安裝路徑已變更，請重新檢查這台電腦。";
    $("#installerPreflight").className = "installer-preflight muted";
    updateInstallerButton();
  });
  $("#checkLocalEngine").addEventListener("click", async () => {
    try { await runInstallerPreflight(); } catch (error) { toast(error.message, true); }
  });
  ["acceptH3License", "confirmH3Territory"].forEach(id => {
    $(`#${id}`).addEventListener("change", updateInstallerButton);
  });
  $("#installLocalEngine").addEventListener("click", async () => {
    const button = $("#installLocalEngine");
    button.disabled = true;
    try {
      if (!installerPreflightData) await runInstallerPreflight();
      const result = await api("/api/engine-installer/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          comfy_dir: $("#connectionComfyDir").value.trim(),
          accepted_license: $("#acceptH3License").checked && $("#confirmH3Territory").checked,
        }),
      });
      renderInstallerStatus(result);
      toast(installerPreflightData?.installed ? "已套用本機引擎" : "已開始安裝，可關閉視窗後稍後回來查看");
    } catch (error) { toast(error.message, true); }
    finally { updateInstallerButton(); }
  });
  $("#cancelLocalEngine").addEventListener("click", async () => {
    try {
      renderInstallerStatus(await api("/api/engine-installer/cancel", { method: "POST" }));
      toast("安裝已取消；已下載的完整檔案會保留，之後可以續裝");
    } catch (error) { toast(error.message, true); }
  });
  $("#testConnection").addEventListener("click", async () => {
    const button = $("#testConnection");
    button.disabled = true;
    button.textContent = "測試中...";
    try {
      const result = await api("/api/connection/test", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(connectionPayload()),
      });
      toast(result.ready ? `連線成功${result.device ? `：${result.device}` : ""}` : "目前無法連線到 ComfyUI", !result.ready);
    } catch (error) { toast(error.message, true); }
    finally { button.disabled = false; button.textContent = "測試連線"; }
  });
  $("#saveConnection").addEventListener("click", async () => {
    const button = $("#saveConnection");
    button.disabled = true;
    try {
      connectionSettings = await api("/api/connection", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(connectionPayload()),
      });
      applyStudioRole(connectionSettings);
      renderVoiceStatus({ connection_mode: connectionSettings.mode, available: false, can_install: false, models: {}, error: "正在重新檢查語音狀態…" });
      loadVoiceStatus().catch(error => console.warn(error));
      closeConnectionSettings();
      engineStartingAt = 0;
      toast("引擎設定已儲存");
      await checkStatus();
      await loadModelUpdateStatus(true);
    } catch (error) { toast(error.message, true); }
    finally { button.disabled = false; }
  });

  $$(".upload-box").forEach(box => {
    const target = box.dataset.uploadTarget;
    const input = $(`#${target}ImageInput`);
    box.addEventListener("click", event => {
      const removeButton = event.target.closest("[data-remove-keyframe]");
      if (removeButton) {
        event.stopPropagation();
        clearKeyframe(removeButton.dataset.removeKeyframe);
        return;
      }
      input.click();
    });
    box.addEventListener("dragover", event => event.preventDefault());
    box.addEventListener("drop", async event => {
      event.preventDefault();
      if (event.dataTransfer.files[0]) await setKeyframe(target, event.dataTransfer.files[0]);
    });
    input.addEventListener("change", async () => {
      const file = input.files[0];
      input.value = "";
      if (file) await setKeyframe(target, file);
    });
  });

  const symbolUpload = $("#symbolUpload");
  const symbolInput = $("#symbolImageInput");
  symbolUpload.addEventListener("click", () => symbolInput.click());
  symbolUpload.addEventListener("dragover", event => {
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    symbolUpload.classList.add("drag-active");
  });
  symbolUpload.addEventListener("dragleave", event => {
    if (event.relatedTarget && symbolUpload.contains(event.relatedTarget)) return;
    symbolUpload.classList.remove("drag-active");
  });
  symbolUpload.addEventListener("drop", async event => {
    event.preventDefault();
    symbolUpload.classList.remove("drag-active");
    const file = event.dataTransfer.files[0];
    if (!file) return;
    try { await useSymbolFile(file); }
    catch (error) { toast(error.message, true); }
  });
  symbolInput.addEventListener("change", async () => {
    const file = symbolInput.files[0];
    symbolInput.value = "";
    if (!file) return;
    try { await useSymbolFile(file); }
    catch (error) { toast(error.message, true); }
  });

  $("#useContinuationJob").addEventListener("click", async () => {
    const jobId = $("#continuationJob").value;
    if (!jobId) return toast("請先選擇一支已完成影片。", true);
    try { await prepareContinuation({ job_id: jobId }); }
    catch (error) { toast(error.message, true); }
  });
  const continuationUpload = $("#continuationUpload");
  const continuationInput = $("#continuationVideoInput");
  continuationUpload.addEventListener("click", () => continuationInput.click());
  continuationUpload.addEventListener("dragover", event => {
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    continuationUpload.classList.add("drag-active");
  });
  continuationUpload.addEventListener("dragleave", event => {
    if (event.relatedTarget && continuationUpload.contains(event.relatedTarget)) return;
    continuationUpload.classList.remove("drag-active");
  });
  continuationUpload.addEventListener("drop", async event => {
    event.preventDefault();
    continuationUpload.classList.remove("drag-active");
    const file = event.dataTransfer.files[0];
    if (!file) return;
    try { await useContinuationFile(file); }
    catch (error) { toast(error.message, true); }
  });
  continuationInput.addEventListener("change", async () => {
    const file = continuationInput.files[0];
    continuationInput.value = "";
    if (!file) return;
    try { await useContinuationFile(file); }
    catch (error) { toast(error.message, true); }
  });
  $("#continuationMerge").addEventListener("change", event => {
    state.continuation.merge = event.target.checked;
    saveState();
  });
  $("#continuationAudio").addEventListener("change", event => {
    state.continuation.audio = event.target.value;
    saveState();
  });

  for (const [id, field] of [["replacementAlias", "alias"], ["replacementTarget", "target"]]) {
    $(`#${id}`).addEventListener("input", event => {
      const previousDefault = state.replacement.defaultPrompt || replacementPrompt();
      state.replacement[field] = event.target.value;
      const nextDefault = replacementPrompt();
      if (!$("#prompt").value.trim() || $("#prompt").value === previousDefault) $("#prompt").value = nextDefault;
      state.replacement.defaultPrompt = nextDefault;
      updateSummary();
      saveState();
    });
  }
  $("#replacementDescription").addEventListener("input", event => {
    state.replacement.description = event.target.value;
    saveState();
  });
  $("#addReplacementImages").addEventListener("click", () => $("#replacementImageInput").click());
  $("#addReplacementSourceImages").addEventListener("click", () => $("#replacementSourceImageInput").click());
  $("#replacementSourceImageInput").addEventListener("change", async event => {
    try { await addReplacementFiles("sourceImages", event.target.files); }
    catch (error) { toast(error.message, true); }
    event.target.value = "";
  });
  $("#addReplacementVideo").addEventListener("click", () => $("#replacementVideoInput").click());
  $("#replacementImageInput").addEventListener("change", async event => {
    try { await addReplacementFiles("images", event.target.files); }
    catch (error) { toast(error.message, true); }
    event.target.value = "";
  });
  $("#replacementVideoInput").addEventListener("change", async event => {
    try { await addReplacementFiles("video", event.target.files); }
    catch (error) { toast(error.message, true); }
    event.target.value = "";
  });
  $$("[data-replacement-kind]").forEach(zone => {
    zone.addEventListener("dragover", event => {
      event.preventDefault();
      event.dataTransfer.dropEffect = "copy";
      zone.classList.add("drag-active");
    });
    zone.addEventListener("dragleave", event => {
      if (event.relatedTarget && zone.contains(event.relatedTarget)) return;
      zone.classList.remove("drag-active");
    });
    zone.addEventListener("drop", async event => {
      event.preventDefault();
      zone.classList.remove("drag-active");
      try { await addReplacementFiles(zone.dataset.replacementKind, event.dataTransfer.files); }
      catch (error) { toast(error.message, true); }
    });
  });
  $("#replacementImageList").addEventListener("click", event => {
    const button = event.target.closest("[data-replacement-remove-image]");
    if (!button) return;
    state.replacement.images.splice(Number(button.dataset.replacementRemoveImage), 1);
    renderReplacement(); updateSummary(); saveState();
  });
  $("#replacementSourceImageList").addEventListener("click", event => {
    const button = event.target.closest("[data-replacement-remove-source-image]");
    if (!button) return;
    state.replacement.sourceImages.splice(Number(button.dataset.replacementRemoveSourceImage), 1);
    renderReplacement(); updateSummary(); saveState();
  });
  $("#replacementVideoPreview").addEventListener("click", event => {
    if (!event.target.closest("#removeReplacementVideo")) return;
    state.replacement.video = null;
    state.replacement.videoInfo = null;
    state.replacement.segmentPlan = [];
    renderReplacement(); updateSummary(); saveState();
  });
  $("#replacementUseAudio").addEventListener("change", event => {
    state.replacement.videoUseAudio = event.target.checked;
    saveState();
  });
  $("#replacementAutoSplit").addEventListener("change", event => {
    state.replacement.autoSplit = event.target.checked;
    renderReplacement(); updateSummary(); saveState();
  });
  $("#replacementContinuity").addEventListener("change", event => {
    state.replacement.continuity = event.target.checked;
    saveState();
  });
  $("#replacementAudioMode").addEventListener("change", event => {
    state.replacement.audioMode = event.target.value;
    saveState();
  });
  $("#replacementSplitStrategy").addEventListener("change", async event => {
    state.replacement.splitStrategy = event.target.value;
    if (state.replacement.video) {
      try {
        toast("正在重新規劃影片切點...");
        await prepareReplacementVideo();
        renderReplacement(); updateSummary();
      } catch (error) { toast(error.message, true); }
    }
    saveState();
  });

  $("#addReference").addEventListener("click", addReference);
  $("#referenceList").addEventListener("input", event => {
    const card = event.target.closest("[data-reference-id]");
    const field = event.target.dataset.refField;
    if (!card || !field) return;
    const item = activeReferences().find(value => value.id === card.dataset.referenceId);
    item[field] = event.target.type === "checkbox" ? event.target.checked : event.target.value;
    if (["alias", "type"].includes(field)) refreshPromptTemplateIfUntouched();
    updateSummary();
    saveState();
  });
  $("#referenceList").addEventListener("dragover", event => {
    const zone = event.target.closest("[data-drop-kind]");
    if (!zone) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    zone.classList.add("drag-active");
  });
  $("#referenceList").addEventListener("dragleave", event => {
    const zone = event.target.closest("[data-drop-kind]");
    if (!zone || (event.relatedTarget && zone.contains(event.relatedTarget))) return;
    zone.classList.remove("drag-active");
  });
  $("#referenceList").addEventListener("drop", async event => {
    const zone = event.target.closest("[data-drop-kind]");
    const card = event.target.closest("[data-reference-id]");
    if (!zone || !card) return;
    event.preventDefault();
    zone.classList.remove("drag-active");
    const item = activeReferences().find(value => value.id === card.dataset.referenceId);
    try {
      await addReferenceFiles(item, zone.dataset.dropKind, event.dataTransfer.files);
      renderReferences(); updateSummary(); saveState();
      toast("素材已加入。")
    } catch (error) {
      toast(error.message, true);
    }
  });
  $("#referenceList").addEventListener("click", async event => {
    const actionElement = event.target.closest("[data-ref-action]");
    const card = event.target.closest("[data-reference-id]");
    if (!actionElement || !card) return;
    const references = activeReferences();
    const item = references.find(value => value.id === card.dataset.referenceId);
    const action = actionElement.dataset.refAction;
    try {
      if (action === "delete" && !lockedReferenceIds().has(item.id)) {
        if (state.mode === "popup_panel") state.popupReferences = references.filter(value => value.id !== item.id);
        else if (state.mode === "mg_animation") state.mgReferences = references.filter(value => value.id !== item.id);
        else state.references = references.filter(value => value.id !== item.id);
      }
      if (action === "add-images") {
        const files = await chooseFiles("image/*", true);
        if (files.length) await addReferenceFiles(item, "images", files);
      }
      if (action === "add-video") {
        const files = await chooseFiles("video/mp4,video/webm,video/quicktime,.mov,.mkv,.avi");
        if (files[0]) await addReferenceFiles(item, "video", files);
      }
      if (action === "add-audio") {
        const files = await chooseFiles("audio/*,video/mp4,video/webm,video/quicktime");
        if (files[0]) await addReferenceFiles(item, "audio", files);
      }
      if (action === "remove-image") item.images.splice(Number(actionElement.dataset.assetIndex), 1);
      if (action === "remove-video") { item.video = null; item.videoUseAudio = false; }
      if (action === "remove-audio") item.audio = null;
      renderReferences(); updateSummary(); saveState();
    } catch (error) {
      toast(error.message, true);
    }
  });

  $("#addStoryboard").addEventListener("click", addStoryboard);
  $("#storyboardList").addEventListener("input", event => {
    const card = event.target.closest("[data-shot-id]");
    const field = event.target.dataset.shotField;
    if (!card || !field) return;
    const shot = state.storyboards.find(value => value.id === card.dataset.shotId);
    shot[field] = event.target.value;
    saveState();
    if (["duration", "guideMode"].includes(field)) renderStoryboards();
  });
  $("#storyboardList").addEventListener("click", async event => {
    const actionElement = event.target.closest("[data-shot-action]");
    const card = event.target.closest("[data-shot-id]");
    if (!actionElement || !card) return;
    const shot = state.storyboards.find(value => value.id === card.dataset.shotId);
    if (actionElement.dataset.shotAction === "delete") state.storyboards = state.storyboards.filter(value => value.id !== shot.id);
    if (actionElement.dataset.shotAction === "remove-image") shot.image = null;
    if (actionElement.dataset.shotAction === "image") {
      const files = await chooseFiles("image/*");
      if (files[0]) {
        shot.image = await uploadFile(files[0], "storyboard-image");
        if (!["r2v", "mg_animation"].includes(state.mode)) shot.guideMode = "exact";
      }
    }
    renderStoryboards(); updateSummary(); saveState();
  });

  $("#insertPromptTemplate").addEventListener("click", () => {
    if ($("#prompt").value.trim() && !confirm("要用提示詞範本取代目前內容嗎？")) return;
    applyPromptTemplate();
    updateSummary();
    saveState();
    toast("已載入目前模式的官方格式範本；點擊下方關鍵字即可逐一替換。");
  });
  $("#promptKeywordList").addEventListener("click", event => {
    const button = event.target.closest("[data-prompt-keyword]");
    if (button) selectPromptKeyword(button.dataset.promptKeyword);
  });
  $("#compileButton").addEventListener("click", () => compilePreview().catch(() => {}));
  $("#copyCompiled").addEventListener("click", async () => {
    await navigator.clipboard.writeText($("#compiledPrompt").textContent);
    toast("已複製編譯後提示詞");
  });
  $("#renderButton").addEventListener("click", renderVideo);
  $("#refreshJobs").addEventListener("click", () => loadJobs(true));
  let searchTimer;
  $("#jobSearch").addEventListener("input", event => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      jobSearch = event.target.value.trim();
      jobPage = 1;
      loadJobs(true);
    }, 250);
  });
  $("#previousJobPage").addEventListener("click", () => {
    if (jobPage <= 1) return;
    jobPage--;
    loadJobs(true);
    $(".jobs-section").scrollIntoView({ behavior: "smooth" });
  });
  $("#nextJobPage").addEventListener("click", () => {
    if (jobPage >= jobTotalPages) return;
    jobPage++;
    loadJobs(true);
    $(".jobs-section").scrollIntoView({ behavior: "smooth" });
  });
  $("#jobList").addEventListener("toggle", event => {
    const card = event.target.closest(".job-card");
    if (!card) return;
    if (card.open) {
      expandedJobIds.add(card.dataset.jobId);
      const video = $(".job-video", card);
      if (video && !video.getAttribute("src")) video.src = video.dataset.src;
    } else {
      expandedJobIds.delete(card.dataset.jobId);
      const video = $(".job-video", card);
      if (video) video.pause();
    }
  }, true);
  $("#jobList").addEventListener("click", async event => {
    const favoriteButton = event.target.closest("[data-job-favorite]");
    const showPromptButton = event.target.closest("[data-job-show-prompt]");
    const copyPromptButton = event.target.closest("[data-job-copy-prompt]");
    const applyButton = event.target.closest("[data-job-apply]");
    const cancelButton = event.target.closest("[data-job-cancel]");
    const resumeButton = event.target.closest("[data-job-resume]");
    const reviewButton = event.target.closest("[data-job-review]");
    const refineButton = event.target.closest("[data-job-refine]");
    const linkedVideoButton = event.target.closest("[data-job-linked-video]");
    const renameButton = event.target.closest("[data-job-rename]");
    const deleteButton = event.target.closest("[data-job-delete]");
    if (refineButton) {
      if (refineButton.disabled) return;
      setButtonBusy(refineButton, true);
      try { await reviewFreevideoRefinement(refineButton.dataset.jobRefine); }
      catch (error) { toast(error.message, true); await loadJobs(true); }
      finally {
        const currentButton = $$('[data-job-refine]').find(button => button.dataset.jobRefine === refineButton.dataset.jobRefine);
        if (currentButton) setButtonBusy(currentButton, false);
      }
      return;
    }
    if (linkedVideoButton) {
      try { await revealQueueJob("video", linkedVideoButton.dataset.jobLinkedVideo); }
      catch (error) { toast(error.message, true); }
      return;
    }
    if (reviewButton) {
      reviewButton.disabled = true;
      try { await reviewReplacementJobPrompt(reviewButton.dataset.jobReview); }
      catch (error) { toast(error.message, true); }
      finally { reviewButton.disabled = false; }
      return;
    }
    if (favoriteButton) {
      event.preventDefault();
      event.stopPropagation();
      try {
        const favorite = favoriteButton.dataset.favorite !== "true";
        await api(`/api/jobs/${favoriteButton.dataset.jobFavorite}/favorite`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ favorite }),
        });
        jobPage = 1;
        toast(favorite ? "已加入我的最愛並置頂。" : "已從我的最愛移除。");
        loadJobs(true);
      } catch (error) { toast(error.message, true); }
      return;
    }
    if (showPromptButton) {
      try { await showJobPrompt(showPromptButton.dataset.jobShowPrompt); }
      catch (error) { toast(error.message, true); }
      return;
    }
    if (copyPromptButton) {
      try {
        const jobId = copyPromptButton.dataset.jobCopyPrompt;
        const panel = $(`[data-job-recipe-panel="${jobId}"]`);
        if (panel?.dataset.loaded !== "true") await showJobPrompt(jobId);
        const promptText = $("[data-job-compiled-prompt]", panel)?.textContent || "";
        await navigator.clipboard.writeText(promptText);
        toast("已複製這次的生成提示詞。");
      } catch (error) { toast(error.message, true); }
      return;
    }
    if (applyButton) {
      if (!confirm("要用這筆工作的模式、提示詞、素材、解析度與全部生成設定取代目前編輯內容嗎？")) return;
      applyButton.disabled = true;
      try { await applyJobRecipe(applyButton.dataset.jobApply); }
      catch (error) { toast(error.message, true); }
      finally { applyButton.disabled = false; }
      return;
    }
    if (cancelButton) {
      try { await api(`/api/jobs/${cancelButton.dataset.jobCancel}/cancel`, { method: "POST" }); toast("已送出取消要求"); loadJobs(true); }
      catch (error) { toast(error.message, true); }
      return;
    }
    if (resumeButton) {
      resumeButton.disabled = true;
      try {
        await resumeReplacementJob(resumeButton.dataset.jobResume);
      } catch (error) { toast(error.message, true); }
      finally { resumeButton.disabled = false; }
      return;
    }
    if (deleteButton) {
      const confirmed = confirm(
        "確定要永久刪除這筆生成項目嗎？\n\n操作面板中的任務紀錄、提示詞、工作流、預覽與本機快取影片會一併刪除。ComfyUI 原始輸出會保留。此操作無法復原。"
      );
      if (!confirmed) return;
      deleteButton.disabled = true;
      try {
        const jobId = deleteButton.dataset.jobDelete;
        await api(`/api/jobs/${jobId}`, { method: "DELETE" });
        expandedJobIds.delete(jobId);
        toast("生成項目已刪除；ComfyUI 原始輸出仍保留。");
        await loadJobs(true);
      } catch (error) {
        toast(error.message, true);
        deleteButton.disabled = false;
      }
      return;
    }
    if (renameButton) {
      const name = prompt("輸入任務名稱（最多 80 個字）", renameButton.dataset.jobName || "");
      if (name === null) return;
      try {
        await api(`/api/jobs/${renameButton.dataset.jobRename}/rename`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name }),
        });
        toast("任務名稱已更新。");
        loadJobs(true);
      } catch (error) { toast(error.message, true); }
    }
  });
}

async function prepareKeyframeAsset(sourceAsset) {
  const result = await api("/api/keyframes/prepare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      asset_id: sourceAsset.source_asset_id || sourceAsset.id,
      aspect_ratio: $("#aspectRatio").value,
      megapixels: Number($("#megapixels").value),
      fit_mode: $("#keyframeFit").value,
    }),
  });
  return result.prepared_asset;
}

function keyframeNeedsRefresh(asset) {
  if (!asset) return false;
  const [width, height] = dimensions();
  return asset.width !== width || asset.height !== height || asset.fit_mode !== $("#keyframeFit").value || asset.background_mode !== "chroma_green";
}

async function refreshKeyframes() {
  if (state.mode !== "fl2va" || (!state.firstImage && !state.lastImage)) return;
  if (!keyframeNeedsRefresh(state.firstImage) && !keyframeNeedsRefresh(state.lastImage)) return;
  const version = ++keyframePrepareVersion;
  try {
    const prepared = await Promise.all([
      keyframeNeedsRefresh(state.firstImage) ? prepareKeyframeAsset(state.firstImage) : state.firstImage,
      keyframeNeedsRefresh(state.lastImage) ? prepareKeyframeAsset(state.lastImage) : state.lastImage,
    ]);
    if (version !== keyframePrepareVersion) return;
    [state.firstImage, state.lastImage] = prepared;
    renderKeyframePreview("first", state.firstImage, "起始圖片", false);
    renderKeyframePreview("last", state.lastImage, "結束圖片", true);
    updateSummary();
    saveState();
    toast("首尾圖片已依新比例重新適配。");
  } catch (error) {
    if (version === keyframePrepareVersion) toast(error.message, true);
  }
}

async function setKeyframe(target, file) {
  try {
    const sourceAsset = await uploadFile(file, `${target}-frame-source`);
    const asset = await prepareKeyframeAsset(sourceAsset);
    state[target === "first" ? "firstImage" : "lastImage"] = asset;
    refreshPromptTemplateIfUntouched();
    renderKeyframePreview(target, asset, target === "first" ? "起始圖片" : "結束圖片", target === "last");
    updateSummary(); saveState();
    toast(asset.transparency_filled ? "透明背景已填入螢光綠，並依輸出比例完成適配。" : "圖片已依輸出比例完成適配。");
  } catch (error) { toast(error.message, true); }
}

function initialize() {
  restoreForm();
  setVideoSeedAuto(localStorage.getItem("h3studio-video-seed-auto-v1") !== "false", false);
  bindEvents();
  $("#queueWorkList").addEventListener("click", event => {
    const button = event.target.closest("[data-queue-open]");
    if (button) revealQueueJob(button.dataset.queueKind, button.dataset.queueOpen).catch(error => toast(error.message, true));
  });
  $("#copyShortfilmDraft").addEventListener("click", () => recoverShortFilmDraft(true).catch(error => toast(error.message, true)));
  $("#discardShortfilmDraft").addEventListener("click", () => recoverShortFilmDraft(false).catch(error => toast(error.message, true)));
  window.addEventListener("pagehide", () => shortFilmSaveCoordinator?.flushAll().catch(() => {}));
  document.addEventListener("visibilitychange", refreshStudioConnection);
  window.addEventListener("online", refreshStudioConnection);
  window.addEventListener("pageshow", refreshStudioConnection);
  window.addEventListener("beforeunload", event => {
    if (shortFilmProjects.some(project => shortFilmSaveCoordinator && shortFilmSaveCoordinator.status(project.id).state !== "saved")) { event.preventDefault(); event.returnValue = ""; }
  });
  installInteractionMotion();
  setWorkspace(studioWorkspace, false);
  loadShortFilmProjects(true).catch(error => toast(`短片專案載入失敗：${error.message}。原始資料已保留，請先檢查再建立新案。`, true));
  setMusicMode("instrumental");
  $("#musicSeed").value = randomMusicSeed();
  setVoiceMode("custom");
  $("#voiceSeed").value = randomVoiceSeed();
  renderVoiceReference();
  audioWorkspace = H3AudioWorkspace.install({
    document, storage: localStorage, toast,
    getState(kind) {
      return kind === "music" ? { mode: musicMode } : { mode: voiceMode, modelSelection: { ...voiceModelSelection }, instructDrafts: { ...voiceInstructDrafts }, referenceAsset: voiceReferenceAsset };
    },
    setState(kind, draft) {
      if (kind === "music") { setMusicMode(draft.mode); return; }
      Object.assign(voiceModelSelection, draft.modelSelection);
      setVoiceMode(draft.mode);
      Object.assign(voiceInstructDrafts, draft.instructDrafts);
      $("#voiceInstruct").value = draft.fields?.instruct ?? voiceInstructDrafts[voiceMode] ?? "";
      voiceReferenceAsset = draft.referenceAsset; renderVoiceReference();
    },
  });
  renderKeyframePreview("first", state.firstImage, "起始圖片", false);
  renderKeyframePreview("last", state.lastImage, "結束圖片", true);
  renderContinuation();
  setMode(state.mode || "t2v");
  renderReferences();
  renderStoryboards();
  updateSummary();
  loadConnectionSettings().catch(error => console.warn(error));
  loadModelUpdateStatus(true).catch(error => console.warn("模型版本檢查失敗：", error));
  checkStatus();
  loadSharedQueue();
  loadJobs(true);
  setInterval(() => { if (!document.hidden) loadSharedQueue(); }, 3000);
  setInterval(() => { if (!document.hidden) checkStatus(); }, 10000);
  setInterval(() => { if (!document.hidden) loadInstallerStatus().catch(error => console.warn(error)); }, 2500);
  setInterval(() => {
    const active = ["starting", "running", "cancelling"].includes(modelUpdateData?.installer?.status);
    const modalOpen = !$("#modelUpdateModal").classList.contains("hidden");
    if (!document.hidden && (active || modalOpen)) loadModelUpdateStatus(false).catch(error => console.warn(error));
  }, 2500);
  setInterval(() => engineStartingAt && showEngineStarting(), 1000);
  setInterval(() => { if (!document.hidden) loadJobs(); }, 3000);
  setInterval(() => {
    if (!document.hidden && studioWorkspace === "shortfilm") loadShortFilmJobs().catch(error => console.warn("短片作品更新失敗：", error));
  }, 3000);
  setInterval(() => { if (!document.hidden) refreshShortFilmShotStatuses().catch(error => console.warn("短片工作狀態更新失敗：", error)); }, 5000);
  setInterval(() => {
    if (!document.hidden && studioWorkspace === "shortfilm") loadShortFilmBatchStatus();
  }, 3000);
  setInterval(() => {
    if (document.hidden || $("#musicModal").classList.contains("hidden")) return;
    loadMusicStatus().catch(error => console.warn(error));
    loadMusicJobs().catch(error => console.warn(error));
  }, 2500);
  setInterval(() => {
    if (document.hidden || $("#voiceModal").classList.contains("hidden")) return;
    loadVoiceStatus().catch(error => console.warn(error));
    loadVoiceJobs().catch(error => console.warn(error));
  }, 2500);
}

initialize();
