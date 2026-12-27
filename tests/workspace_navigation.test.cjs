const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../static/js/chat/main.js'), 'utf8')
  .replace(/^import .*;\r?\n/gm, '').replace(/^void boot\(\);\s*$/m, '');
const projectSidebarSource = fs.readFileSync(
  require.resolve('../static/js/chat/project_sidebar.js'),
  'utf8',
);
const project = 'prj_test_12345678';
const base = `/project=${project}`;
const workspaces = [
  ['project', 'einstellungen'], ['map', 'map'], ['3d', '3d'], ['2d', '2d'],
  ['lv', 'lv'], ['qs', 'qs'], ['files', 'file'], ['mail', 'mail'], ['structural_calculation', 'statik'],
  ['energy_calculation', 'energie'], ['sound_protection_calculation', 'schallschutz'],
];

function fixture(path = `${base}/2d`, embedded = false, creating = false) {
  const changes = [], handlers = {}, sent = [];
  let reloads = 0;
  const window = {
    location: new URL(path, 'http://localhost:5103'),
    history: {}, addEventListener: (name, handler) => { handlers[name] = handler; },
  };
  window.location.reload = () => { reloads++; };
  window.parent = embedded ? { postMessage: (...args) => sent.push(args) } : window;
  for (const action of ['pushState', 'replaceState']) {
    window.history[action] = (state, _, url) => {
      changes.push({ action, url, state });
      window.location = new URL(url, window.location.href);
      window.location.reload = () => { reloads++; };
    };
  }
  const uiState = { workspaceMode: '2d' };
  const context = vm.createContext({ window, uiState, URL, console });
  vm.runInContext(source, context);
  Object.assign(context, {
    platformParentOrigin: () => embedded ? 'http://localhost:5200' : '',
    ...(!creating && { projectPublicId: () => project, isWorkspaceModeAllowed: () => true }),
    setUiMode: mode => { uiState.workspaceMode = mode; return mode; },
    activateWorkspaceFrame() {}, setRawOpenUrl() {}, prepareEditorPreloadFrame() {},
    cacheBustLocalUrl: target => target, hardSwapIframe() {}, versionsClose() {},
    showStatus() {}, persistWorkspaceMode: async () => {},
    filesUrl: () => '/files', ...(!creating && {resolve2dUrl: async () => '/2d'}), editorUrl: () => '/3d',
  });
  const navigate = (workspace, source = 'workspace_mode') => context.relayProjectNavigation(
    { projectPublicId: project, workspace }, source,
  );
  return { context, window, uiState, changes, handlers, sent, navigate, reloads: () => reloads };
}

function creationFixture() {
  const { context, window, sent } = fixture('/project=new', true, true);
  // Run the real API defaults. A new workspace already has a chat ID, but
  // its project-specific paths arrive only in the project:created event.
  vm.runInContext(fs.readFileSync(require.resolve('../static/js/chat/api.js'), 'utf8')
    .replace(/^export /gm, ''), context);
  window.APP_CONFIG = {
    projectPublicId: 'new', projectIsNew: true, chatId: 'chat_before_save',
    projectPagePath: '/ui/project/new/project', lvPagePath: '',
    workspaceTabs: { lv: { path: '', enabled: false } },
  };
  const button = path => ({
    dataset: { workspacePath: path }, classList: { toggle() {} }, setAttribute() {},
  });
  const buttons = {
    modeLvBtn: button(''), modeQsBtn: button(''), modeProjectBtn: button('/ui/project/new/project'),
    modeMapBtn: button(''), mode2dBtn: button(''),
  };
  const root = { dataset: {} }, frames = [];
  Object.assign(context, {
    $: id => buttons[id], document: { querySelector: () => root }, location: window.location, URLSearchParams,
    hardSwapIframe: target => frames.push(target), refreshProjectSidebar() {}, refreshVersionsUI() {},
  });
  context.syncWorkspaceGating({ fallbackToProject: false });
  const save = (public_id, paths = {}) => context.handleProjectSaved({
    project: { public_id, is_configured: true, paths },
  }, 'vectoplan:project:created');
  return { context, buttons, save, frames, sent };
}

test('creating a project replaces temporary state paths for boundary, map and coordinate edits', () => {
  const {context} = creationFixture();
  const config = context.window.APP_CONFIG;
  Object.assign(config, {authenticated: true, persistent: true, projectApiPath: '/v1/projects',
    workspacePaths: {statePutPath: '/v1/chats/old/state', stateGetPath: '/v1/chats/old/state'}});
  context.handleProjectSaved({project: {public_id: project, is_configured: true,
    conversation_id: 'saved-chat', access:{can_view:true,can_edit:true}}}, 'vectoplan:project:created');
  assert.equal(config.chatId, 'saved-chat');
  for(const name of ['statePutPath','stateGetPath'])
    assert.equal(context.pathValue(name), '/v1/chats/saved-chat/viewer/selection');
  assert.equal(context.pathValue('projectApiPath'), '/v1/projects/' + project);
});

test('planning after creation uses the saved project for the CAD frame and all three disciplines', async () => {
  const { context, buttons, frames, sent } = creationFixture();
  const config = context.window.APP_CONFIG;
  Object.assign(config, { authenticated: true, persistent: true, planningMember: false,
    workspacePaths: {cadEmbedJsonPath: '/ui/chat/previous/cad-embed.json'} });
  const calls = [];
  context.fetch = async path => {
    calls.push(path);
    return {ok: true, json: async () => path.endsWith('cad-embed.json') ?
      {iframe_url: 'http://localhost:5104/cad?core_project_id=c&project_public_id=' + project} : {project}};
  };
  Object.assign(context, {setTimeout: () => 1, setFrameDataset() {}});
  vm.runInContext(fs.readFileSync(require.resolve('../static/js/chat/planning-bridge.js'), 'utf8') +
    '\nmountPlanningFrame = url => { planningFrame = {contentWindow:{postMessage(){}}, dataset:{}}; return true; };', context);
  context.handleProjectSaved({project: {public_id: project, is_configured: true, access:{can_view:true}}},
    'vectoplan:project:created');
  assert.equal(config.planningMember, true);
  assert.equal(config.cadEmbedJsonPath, '/ui/project/' + project + '/cad-embed.json');
  await context.setWorkspaceMode('lv');
  assert.equal(frames.at(-1), '/ui/project/' + project + '/lv');
  for (const [mode, discipline, suffix] of [
    ['structural_calculation','statik','statik'], ['energy_calculation','energie','energie'],
    ['sound_protection_calculation','schall','schallschutz']]) {
    assert.equal(await context.setWorkspaceMode(mode), true);
    assert.ok(calls.includes('/ui/project/' + project + '/planning/' + discipline + '/open'));
    assert.equal(sent.at(-1)[0].detail.workspacePath, base + '/' + suffix);
  }
  assert.ok(calls.includes(config.cadEmbedJsonPath));
  assert.ok(calls.every(path => path.startsWith('/ui/project/' + project + '/')));
  context.updateAppConfigProject({public_id:project, is_configured:true, access:{can_view:true, public_viewer:true}});
  assert.equal(config.planningMember, false);
});

test('first LV click after creating a project opens the project LV without a page reload', async () => {
  const { context, buttons, save, frames, sent } = creationFixture();
  assert.equal(buttons.modeLvBtn.disabled, true);
  assert.equal(buttons.modeLvBtn.dataset.workspacePath, '');
  save(project);
  assert.equal(await context.setWorkspaceMode('lv'), true);
  assert.equal(sent.at(-1)[0].detail.workspacePath, `${base}/lv`);
  assert.equal(frames.at(-1), `/ui/project/${project}/lv`);
  assert.equal(buttons.modeLvBtn.disabled, false);
  assert.equal(buttons.modeLvBtn.dataset.workspacePath, frames.at(-1));
  assert.equal(buttons.modeProjectBtn.dataset.workspacePath, `/ui/project/${project}/project`);
  assert.equal(buttons.modeMapBtn.dataset.workspacePath, `/ui/project/${project}/map`);
  assert.equal(buttons.mode2dBtn.dataset.workspacePath, `/ui/project/${project}/cad2d`);
});

test('switching LV to QS and back after saving keeps frame and platform route together', async () => {
  const { context, buttons, frames, sent } = creationFixture();
  Object.assign(context.window.APP_CONFIG, { authenticated: true, persistent: true });
  context.handleProjectSaved({
    project: { public_id: project, is_configured: true, access: { can_view: true } },
  }, 'vectoplan:project:created');
  assert.equal(buttons.modeQsBtn.disabled, false);
  for (const mode of ['lv', 'qs', 'lv']) {
    assert.equal(await context.setWorkspaceMode(mode), true);
    const target = new URL(frames.at(-1), context.location);
    assert.equal(target.pathname, `/ui/project/${project}/${mode}`);
    if (mode === 'qs') assert.equal(target.searchParams.get('allow_embed'), '1');
    assert.equal(sent.at(-1)[0].detail.workspacePath, `${base}/${mode}`);
  }
});

test('workspace paths follow the active project and retain its explicit LV route', async () => {
  const { context, buttons, save, frames } = creationFixture();
  save(project);
  const target = '/ui/project/prj_second_12345/lv?allow_embed=1';
  save('prj_second_12345', { lvPagePath: target });
  assert.equal(await context.setWorkspaceMode('lv'), true);
  assert.equal(frames.at(-1), target);
  assert.equal(buttons.modeLvBtn.dataset.workspacePath, target);
});

function projectSidebarFixture(path) {
  const document = { readyState: 'loading', addEventListener() {} };
  const window = {
    location: new URL(path, 'http://localhost:5103'),
    document,
    APP_CONFIG: {},
  };
  const context = vm.createContext({ window, document, URL, Date, console });
  vm.runInContext(projectSidebarSource, context);
  return window.VectoplanProjectSidebar._private;
}

test('every workspace has a canonical URL and accepts its suffix as a mode', () => {
  const f = fixture();
  for (const [mode, suffix] of workspaces) {
    assert.equal(f.context.normalizeMode(suffix), mode);
    f.navigate(mode);
    assert.equal(f.window.location.pathname, `${base}/${suffix}`);
    const count = f.changes.length;
    f.navigate(mode);
    assert.equal(f.changes.length, count);
  }
});

test('initial navigation replaces legacy mode parameters while retaining embed options', () => {
  const f = fixture(`${base}?mode=files&allow_embed=1&client_source=desktop`);
  f.navigate('files', 'initial-workspace');
  assert.equal(f.changes[0].action, 'replaceState');
  assert.equal(f.window.location.pathname, `${base}/file`);
  assert.equal(f.window.location.searchParams.has('mode'), false);
  assert.equal(f.window.location.searchParams.get('allow_embed'), '1');
  assert.equal(f.window.location.searchParams.get('client_source'), 'desktop');
  f.context.wireWorkspaceHistory();
  f.handlers.popstate();
  assert.equal(f.reloads(), 1);
  assert.equal(f.changes.length, 1);
});

test('desktop embed markers propagate to nested same-origin and editor frames', () => {
  const f = fixture(`${base}?allow_embed=1&client_source=desktop`);
  const local = new URL(f.context.desktopEmbedUrl('/ui/project/prj_nested/project'), 'http://localhost:5103');
  assert.equal(local.searchParams.get('allow_embed'), '1');
  assert.equal(local.searchParams.get('client_source'), 'desktop');

  const editor = new URL(f.context.desktopEmbedUrl('http://127.0.0.1:5100/editor'));
  assert.equal(editor.searchParams.get('allow_embed'), '1');
  assert.equal(editor.searchParams.get('client_source'), 'desktop');

  const normal = fixture(base);
  assert.equal(normal.context.desktopEmbedUrl('/ui/project/prj_nested/project'), '/ui/project/prj_nested/project');
});

test('desktop embed markers survive native project sidebar navigation', () => {
  const desktop = projectSidebarFixture(`${base}?allow_embed=1&client_source=desktop`);
  const target = new URL(desktop.buildProjectHref('prj_next'));
  assert.equal(target.pathname, '/project=prj_next');
  assert.equal(target.searchParams.get('allow_embed'), '1');
  assert.equal(target.searchParams.get('client_source'), 'desktop');

  const apiHref = desktop.preserveDesktopEmbedMarkers('/project=prj_api');
  const apiTarget = new URL(apiHref);
  assert.equal(apiTarget.searchParams.get('allow_embed'), '1');
  assert.equal(apiTarget.searchParams.get('client_source'), 'desktop');

  const browser = projectSidebarFixture(base);
  assert.equal(browser.buildProjectHref('prj_next'), '/project=prj_next');
});

test('project updates preserve the current workspace and the URL prefix', () => {
  const f = fixture(`/app${base}/file`);
  f.uiState.workspaceMode = 'files';
  f.navigate('');
  assert.equal(f.window.location.pathname, `/app${base}/file`);
  assert.equal(f.changes.length, 0);
});

test('mobile frames retain their own history after creation and workspace changes', () => {
  const f = fixture('/project=new?allow_embed=1&client_source=mobile', true);
  f.context.wireWorkspaceHistory();
  assert.equal(typeof f.handlers.popstate, 'function');
  f.navigate('project', 'vectoplan:project:created');
  assert.equal(f.window.location.pathname, `${base}/einstellungen`);
  f.navigate('3d');
  assert.equal(f.window.location.pathname, `${base}/3d`);
  assert.equal(f.window.location.searchParams.get('client_source'), 'mobile');
  assert.equal(f.sent.length, 0);
  const editor = new URL(f.context.desktopEmbedUrl('http://127.0.0.1:5100/editor'));
  assert.equal(editor.searchParams.get('client_source'), 'mobile');
  assert.equal(editor.searchParams.get('allow_embed'), '1');
});

test('mobile project switching and new-project links keep presentation markers', () => {
  const mobile = projectSidebarFixture(`${base}?allow_embed=1&client_source=mobile`);
  for (const id of ['new', 'prj_next']) {
    const url = new URL(mobile.buildProjectHref(id));
    assert.equal(url.pathname, `/project=${id}`);
    assert.equal(url.searchParams.get('client_source'), 'mobile');
    assert.equal(url.searchParams.get('allow_embed'), '1');
  }
  const foreignUrl = 'https://example.org/';
  assert.equal(mobile.preserveDesktopEmbedMarkers(foreignUrl), foreignUrl);
});

test('embedded shells relay all workspace paths and leave history to the platform', () => {
  const f = fixture(undefined, true);
  f.context.wireWorkspaceHistory();
  assert.equal(f.handlers.popstate, undefined);
  for (const [mode, suffix] of workspaces) {
    f.navigate(mode);
    const [message, origin] = f.sent.at(-1);
    assert.equal(message.detail.workspacePath, `${base}/${suffix}`);
    assert.equal(message.detail.workspace, mode);
    assert.equal(origin, 'http://localhost:5200');
  }
  assert.equal(f.changes.length, 0);
});

test('the URL switches immediately even while persistence is still pending', async () => {
  const f = fixture();
  let finishPersistence;
  f.context.persistWorkspaceMode = () => new Promise(resolve => { finishPersistence = resolve; });
  const pending = f.context.setWorkspaceMode('files');
  assert.equal(f.window.location.pathname, `${base}/file`);
  finishPersistence();
  assert.equal(await pending, true);
});

test('a slow 2D URL lookup cannot overwrite a more recent workspace selection', async () => {
  const f = fixture();
  const frames = [];
  let resolveCad;
  f.context.hardSwapIframe = target => frames.push(target);
  f.context.resolve2dUrl = () => new Promise(resolve => { resolveCad = resolve; });
  const pending = f.context.setWorkspaceMode('2d');
  await f.context.setWorkspaceMode('files');
  resolveCad('/2d');
  assert.equal(await pending, false);
  assert.deepEqual(frames, ['/files']);
  assert.equal(f.window.location.pathname, `${base}/file`);
});

test('3D navigation is reflected before editor readiness', async () => {
  const f = fixture();
  assert.equal(await f.context.setWorkspaceMode('3d'), true);
  assert.equal(f.window.location.pathname, `${base}/3d`);
  assert.ok(f.uiState.pendingEditorWorkspace);
});

test('initial map view preloads the 3D frame only when that workspace is available', async () => {
  for (const available of [false, true]) {
    const { context } = fixture();
    const frame = { dataset: {}, src: 'about:blank', getAttribute() { return this.src; } };
    Object.assign(context, {
      viewerFrame: () => null, editorPreloadFrame: () => frame,
      isWorkspaceModeAllowed: mode => mode !== '3d' || available,
      applyIframeCapabilities() {}, makeIframeLoadHandlers() {}, syncWorkspaceGating() {},
      desktopEmbedUrl: url => url, setWorkspaceMode: async () => true,
      URLSearchParams, location: { search: '?mode=map' },
    });
    await context.applyInitialWorkspaceMode();
    assert.equal(frame.src, available ? '/3d' : 'about:blank');
  }
});
