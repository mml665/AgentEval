import { businessLabel } from './businessText';
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { createAPI } from './api';
import type { Agent, Benchmark, Project } from './types';
import { useWorkspace } from './workspace';
import { seedExample } from './sample';
import { AgentForm, AgentVersionForm, BenchmarkForm, CompareForm, ImportForm, ProfileForm, ProjectForm } from './Forms';
import { AgentsPage, BenchmarksPage, ProfilesPage, RegressionsPage, RunsPage, type Action } from './Pages';
import { ComparisonDetail, RunDetail } from './Details';
import { ComponentsPage, OperationsPage } from './Advanced';
import { GuidedEvaluation } from './GuidedEvaluation';
import { QualityWorkbench, IssuesPage, IssueDetail, ReleasesPage, ReleaseDetail, ProjectOverview } from './Product';
import { AuthContext, Authentication, type Identity, type AuthOptions } from './Auth';
import { HttpTests } from './HttpAccess';
import { TeamPage } from './TeamPage';
import { SystemSettings } from './Readiness';
import { PasswordSettings } from './Password';
import { Notifications, Trends } from './Insights';
import { ThemeSelect } from './Theme';
import { ScopeProvider } from './EvaluationScope';
import { Pager } from './ui';
const CareerJourneyPrototype = lazy(() => import('./CareerJourneyPrototype').then(m => ({ default: m.CareerJourneyPrototype })));
import { ConnectedAgents, EnvironmentBanner, StartChoices, WorkspaceSettings } from './Discovery';
import { Empty, ErrorBox, Icon, Logo, Modal } from './ui';

const navigation = [
  { path: '/connected-agents', label: '已接入 Agent', icon: 'agent' },
  { path: '/overview', label: '质量工作台', icon: 'grid' },
  { path: '/trends', label: '质量趋势', icon: 'activity' },
  { path: '/notifications', label: '站内通知', icon: 'clock' },
  { path: '/project', label: '项目总览', icon: 'folder' },
  { path: '/start', label: '开始评测', icon: 'plus' },
  { path: '/issues', label: 'Bad Case 管理', icon: 'search' },
  { path: '/releases', label: '发布决策', icon: 'lock' },
  { path: '/runs', label: '评测任务', icon: 'run' },
  { path: '/agents', label: 'Agent 管理', icon: 'agent' },
  { path: '/benchmarks', label: 'Benchmark', icon: 'data' },
  { path: '/profiles', label: '评分方案', icon: 'sliders' },
  { path: '/regressions', label: '版本回归', icon: 'compare' },
  { path: '/components', label: '组件评测', icon: 'code' },
  { path: '/connection-tests', label: 'HTTP 接入验证', icon: 'agent' },
  { path: '/team', label: '团队与凭据', icon: 'lock' },
  { path: '/account', label: '个人账户', icon: 'lock' },
  { path: '/settings', label: '系统设置与自检', icon: 'sliders' },
  { path: '/operations', label: '运行健康', icon: 'activity' },
];

function Login({ connected }: { connected: (token: string) => Promise<void> }) {
  const [token, setToken] = useState(''), [busy, setBusy] = useState(false), [error, setError] = useState('');
  async function connect(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try { await createAPI(token, () => {}).get('capabilities'); await connected(token); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return <div className="login-page"><div className="login-brand"><Logo/><strong>AgentEval<span> / CONSOLE</span></strong><ThemeSelect/></div><main className="login-content"><section className="login-story"><span className="eyebrow">BUILD WITH CONFIDENCE</span><h1>让 Agent 的每一次进化，<br/><span>都有证据可循。</span></h1><p>统一评测不同实现的 Agent。追踪执行过程，解释失败原因，在版本迭代中守住质量基线。</p><div className="login-flow">{[['agent', 'Agent', '异构接入'], ['run', 'Evaluate', '统一执行'], ['activity', 'Evidence', '评分与回归']].map(([icon, label, hint], i) => <div key={label} className="login-flow-item"><span><Icon name={icon} size={24}/></span><strong>{label}</strong><small>{hint}</small>{i < 2 && <i className="flow-line"/>}</div>)}</div><div className="login-note"><span className="live-dot"/>规则优先 · 过程可观测 · 版本可追溯</div></section><section className="login-card"><span className="resource-icon"><Icon name="lock" size={22}/></span><h2>连接评测工作台</h2><p>使用当前部署的团队访问令牌登录。</p><form onSubmit={connect}><label className="field"><span>访问令牌</span><input type="password" autoComplete="off" placeholder="输入 AGENTEVAL_API_TOKEN" value={token} onChange={e => setToken(e.target.value)} minLength={16} required autoFocus/></label><ErrorBox message={error}/><button className="button primary full" disabled={busy}>{busy ? '正在连接…' : '进入工作台'}<Icon name="arrow"/></button></form><div className="login-security"><Icon name="lock" size={14}/><span>令牌仅保留在页面内存中，不写入浏览器存储。</span></div><span className="login-version">LOCAL WORKSPACE · HTTP / PYTHON</span></section></main><footer className="login-footer"><span>AgentEval / Agent Evaluation Infrastructure</span><span>评测，是迭代的起点。</span></footer></div>;
}

type Dialog = { kind: Exclude<Action, 'run'> | 'agent-version' | 'import'; agent?: Agent; benchmark?: Benchmark };

export function App() {
  const [token, setToken] = useState('');
  const [identity, setIdentity] = useState<Identity | null>(null), [authReady, setAuthReady] = useState(false);
  const [authOptions, setAuthOptions] = useState<AuthOptions>({ mode: 'legacy', legacy_enabled: true, initialized: false });
  const authenticated = Boolean(token || identity);
  const [runtime, setRuntime] = useState({ execution_mode: 'local', judge_configured: false });
  const disconnect = useCallback(() => { setToken(''); setIdentity(null); setMobileNav(false); }, []);
  const api = useMemo(() => createAPI(token, disconnect, identity?.csrf_token), [token, disconnect, identity?.csrf_token]);
  const [projects, setProjects] = useState<Project[]>([]), [projectId, setProjectId] = useState('');
  const [locationHash, setLocationHash] = useState(window.location.hash);
  const [locationPath, locationQuery = ''] = locationHash.slice(1).split('?');
  const route = locationPath || '/overview';
  const routeParams = new URLSearchParams(locationQuery);
  const [dialog, setDialog] = useState<Dialog | null>(null), [error, setError] = useState('');
  const [seeding, setSeeding] = useState(false), [mobileNav, setMobileNav] = useState(false);
  const [narrow, setNarrow] = useState(() => window.matchMedia('(max-width: 600px)').matches);
  const menuOpen = narrow && mobileNav;
  const menuButton = useRef<HTMLButtonElement>(null);
  const sidebar = useRef<HTMLElement>(null);
  const main = useRef<HTMLElement>(null);
  const previousMenu = useRef(false);
  const previousRoute = useRef(route);
  useEffect(() => {
    const media = window.matchMedia('(max-width: 600px)');
    function resize() {
      setNarrow(media.matches);
      if (!media.matches) setMobileNav(false);
    }
    media.addEventListener('change', resize);
    return () => media.removeEventListener('change', resize);
  }, []);
  useEffect(() => {
    if (menuOpen) {
      const active = sidebar.current?.querySelector<HTMLElement>('[aria-current="page"]');
      (active || sidebar.current?.querySelector('button'))?.focus();
    }
    if (previousMenu.current && !menuOpen && narrow) menuButton.current?.focus();
    previousMenu.current = menuOpen;
  }, [menuOpen, narrow]);
  useEffect(() => {
    if (route !== previousRoute.current) main.current?.focus();
    previousRoute.current = route;
  }, [route]);
  function navigateMenu(event: KeyboardEvent<HTMLElement>) {
    if (!menuOpen) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      setMobileNav(false);
    }
    if (event.key === 'Tab') {
      const controls = event.currentTarget.querySelectorAll<HTMLElement>('a[href], button:not(:disabled), select:not(:disabled)');
      const first = controls[0], last = controls[controls.length - 1];
      if (event.shiftKey ? document.activeElement === first : document.activeElement === last) {
        event.preventDefault();
        (event.shiftKey ? last : first)?.focus();
      }
    }
  }
  const { data, loading, error: dataError, reload, pages, setPage } = useWorkspace(api, authenticated ? projectId : '');
  useEffect(() => { let alive = true; const publicApi = createAPI('', () => {}); void Promise.all([publicApi.get<AuthOptions>('auth/options'), publicApi.get<Identity>('auth/session').catch(() => null)]).then(([options, session]) => { if (alive) { setAuthOptions(options); if (session) setIdentity(session); setAuthReady(true); } }).catch(() => { if (alive) setAuthReady(true); }); return () => { alive = false; }; }, []);
  async function logout() { if (!window.dispatchEvent(new Event('agenteval-before-logout', { cancelable: true }))) return; try { await api.post('auth/logout'); disconnect(); } catch (e) { setError(`退出未确认，请重试：${(e as Error).message}`); } }
  const reloadProjects = useCallback(async () => { const list = await api.all<Project>('projects'); setProjects(list); return list; }, [api]);
  useEffect(() => { const listener = (event:HashChangeEvent) => { if (!window.dispatchEvent(new Event('agenteval-before-navigation',{cancelable:true}))) { history.replaceState(null,'',event.oldURL); return; } setLocationHash(window.location.hash); setMobileNav(false); }; window.addEventListener('hashchange', listener); return () => window.removeEventListener('hashchange', listener); }, []);
  useEffect(() => { if (!authenticated) { setProjectId(''); setProjects([]); setDialog(null); return; } let alive = true; void api.all<Project>('projects').then(list => { if (!alive) return; setProjects(list); const requested = new URLSearchParams(window.location.hash.split('?')[1] || '').get('project_id'); if (requested && !list.some(p => p.id === requested)) { setError('链接中的项目不存在或当前身份不可访问，请选择有效项目。'); setProjectId(''); } else setProjectId(requested || list[0]?.id || ''); }).catch(e => { if (alive) setError((e as Error).message); }); return () => { alive = false; }; }, [api, authenticated]);
  useEffect(() => { const restoreProject = () => { if (window.location.hash.split('?')[0] === '#/prototype-journey') return; const params = new URLSearchParams(window.location.hash.split('?')[1] || ''); const requested = params.get('project_id'); if (!authenticated || !projects.length) return; if (!requested && projectId) { params.set('project_id', projectId); history.replaceState(null, '', `${window.location.hash.split('?')[0]}?${params}`); return; } if (!requested) return; if (projects.some(p => p.id === requested)) { setProjectId(requested); } else { setError('链接中的项目不存在或当前身份不可访问，请选择有效项目。'); setProjectId(''); } }; restoreProject(); window.addEventListener('hashchange', restoreProject); return () => window.removeEventListener('hashchange', restoreProject); }, [projects, authenticated, projectId]);
  useEffect(() => { if (authenticated) void api.get<typeof runtime>('capabilities').then(setRuntime).catch(() => {}); }, [api, authenticated]);
  const project = projects.find(p => p.id === projectId);
  function action(kind: Action) { if (!identity?.is_admin && (kind === 'project' || identity?.project_roles[projectId] !== 'evaluator')) { setError('当前身份没有此操作权限。'); return; } if (kind === 'run' && projectId) { window.location.hash = `/start?project_id=${projectId}&mode=reuse`; return; } if (!projectId && kind !== 'project') { setDialog({ kind: 'project' }); return; } if (kind !== 'run') setDialog({ kind }); }
  async function saved() { setDialog(null); await reload(); }
  async function seed() {
    setSeeding(true); setError('');
    try { const created = await seedExample(api); await reloadProjects(); setIdentity(await api.get<Identity>('auth/session')); setProjectId(created.id); window.location.hash = `/overview?project_id=${created.id}`; }
    catch (e) { setError((e as Error).message); await reloadProjects(); }
    finally { setSeeding(false); }
  }
  useEffect(() => { const open = () => { if (authenticated && !seeding) void seed(); }; window.addEventListener('agenteval-open-sample', open); return () => window.removeEventListener('agenteval-open-sample', open); });
  if (!authReady) return <div className="login-page"><p role="status">正在恢复会话…</p></div>;
  if (identity?.must_change_password) return <div className="login-page"><main><PasswordSettings api={api} forced changed={disconnect}/></main></div>;
  if (!authenticated || !identity) return <Authentication options={authOptions} connected={value => { setError(''); setIdentity(value); setToken(''); }} legacy={<Login connected={async value => { const who = await createAPI(value, () => {}).get<Identity>('auth/session'); setError(''); setIdentity(who); setToken(value); }}/>}/>;
  const activeNav = route === '/prototype-journey' ? { path: '/connected-agents', label: 'Career 修复闭环原型', icon: 'agent' } : navigation.find(n => route === n.path || route.startsWith(n.path + '/')) || navigation[0];
  const close = () => setDialog(null);
  const common = { data, api, action };
  const modalTitles: Record<Dialog['kind'], string> = { project: '新建项目', agent: '注册 Agent', 'agent-version': '发布 Agent 版本', benchmark: '创建 Benchmark', import: '导入用例版本', profile: '创建评分方案', compare: '创建版本比较' };
  return <AuthContext.Provider key={`${identity.kind}-${identity.id || 'legacy'}`} value={{ identity, projectId }}><ScopeProvider key={projectId || "no-project"} api={api} projectId={projectId}><div className="app-shell"><a className="skip-content" href="#main-content" inert={menuOpen} onClick={event => {
    event.preventDefault();
    main.current?.focus();
  }}>跳到主要内容</a><aside id="workspace-navigation" ref={sidebar} inert={narrow && !menuOpen}
    role={menuOpen ? 'dialog' : undefined} aria-label={menuOpen ? '工作台导航' : undefined}
    aria-modal={menuOpen || undefined} onKeyDown={navigateMenu} className={`sidebar ${menuOpen ? 'sidebar-open' : ''}`}>{menuOpen && <button className="icon-button close-navigation" aria-label="收起导航" onClick={() => setMobileNav(false)}><Icon name="close"/></button>}<a href="#/overview" className="brand"><Logo/><strong>AgentEval<span>质量评测与回归决策平台</span></strong></a><nav aria-label="主导航">{[{ label: '评测与诊断', paths: ['/overview', '/connected-agents', '/start', '/runs', '/issues', '/regressions', '/releases', '/trends', '/notifications', '/components'] }, { label: '资源配置', paths: ['/project', '/benchmarks', '/profiles', '/connection-tests'] }, { label: '系统管理', paths: ['/team', ...(identity.kind === 'user' ? ['/account'] : []), ...(identity.is_admin ? ['/settings', '/operations'] : [])] }].map(group => <div className="nav-group" key={group.label}><div className="sidebar-caption">{group.label}</div>{group.paths.map(path => navigation.find(n => n.path === path)!).map(n => <a key={n.path} href={`#${n.path}`} className={activeNav.path === n.path ? 'nav-item active' : 'nav-item'} aria-current={activeNav.path === n.path ? 'page' : undefined}><Icon name={n.icon}/>{n.label}</a>)}</div>)}</nav><div className="sidebar-bottom"><ThemeSelect/><div className="engine-card"><span className="live-dot"/><div><strong>{runtime.execution_mode === 'celery' ? '独立 Worker 队列' : '本地持久化执行'}</strong><small>HTTP / Python / LangGraph</small></div></div><button className="sidebar-signout" onClick={() => void logout()}><span className="avatar" aria-hidden="true">AE</span><span>退出登录<small>{identity.display_name}</small></span><Icon name="exit"/></button></div></aside>{menuOpen && <div className="nav-backdrop" aria-hidden="true" onClick={() => setMobileNav(false)}/>}<div className="main-shell" inert={menuOpen}><header className="topbar"><div className="breadcrumbs"><button ref={menuButton} className="icon-button mobile-menu" aria-controls="workspace-navigation" aria-expanded={menuOpen} aria-label="打开导航" onClick={() => setMobileNav(true)}><Icon name="grid"/></button><Icon name="folder" size={16}/><span>工作台</span><span className="slash">/</span><strong>{activeNav.label}</strong></div><div className="topbar-actions"><label className="project-picker"><span className="sr-only">当前项目</span><select aria-label="当前项目" value={projectId} onChange={e => { if (!window.dispatchEvent(new Event('agenteval-before-project-change',{cancelable:true}))) return; setProjectId(e.target.value); window.location.hash = `/overview?project_id=${e.target.value}`; }}>{!projectId && <option value="">{projects.length ? '请选择授权项目' : '尚无项目'}</option>}{projects.map(p => <option value={p.id} key={p.id} title={p.name}>{businessLabel(p.name)}</option>)}</select></label><button className="icon-button" aria-label="新建项目" title="新建项目" disabled={!identity.is_admin} onClick={() => action('project')}><Icon name="plus"/></button><span className="topbar-divider"/><button className={`icon-button ${loading ? 'spinning' : ''}`} aria-label="刷新数据" title="刷新数据" onClick={() => void reload()} disabled={loading}><Icon name="refresh"/></button></div></header><main id="main-content" ref={main} tabIndex={-1} className="content"><EnvironmentBanner api={api}/><ErrorBox message={error || dataError}/>{route === '/overview' && <StartChoices projectId={projectId}/>}<details className="compact-workspace-note"><summary>访问权限与证据说明</summary><p className="view-protection-note">默认展示和导出为脱敏派生视图；原始哈希仅适用于受保护的存储证据，判定仍来自固定评分批次。</p>{identity.legacy && <div className="callout subtle">部署 Token 兼容模式：共享管理员权限，未关联个人。请在团队与凭据中配置成员并按升级说明切换 team 模式。</div>}</details>{!identity.is_admin && identity.project_roles[projectId] === 'viewer' && <div className="callout">当前项目为只读权限，可查看结果和导出报告。</div>}{data.versions_truncated && <div className="callout">版本列表已达到单次加载上限（500），请使用版本分页接口查看更早版本。</div>}{seeding && <div className="progress-banner" role="status"><span className="loading-dot"/>正在创建离线示例并执行评测，请稍候…</div>}{route === '/prototype-journey' ? <Suspense fallback={<p role="status">正在加载流程原型…</p>}><CareerJourneyPrototype/></Suspense> : route === '/connected-agents' ? <ConnectedAgents api={api} projectId={projectId}/> : route === '/account' && identity.kind === 'user' ? <PasswordSettings api={api} changed={disconnect}/> : route === '/settings' && identity.is_admin ? <><WorkspaceSettings api={api}/><SystemSettings api={api}/></> : route === '/connection-tests' && projectId ? <HttpTests key={projectId} api={api} projectId={projectId}/> : route === '/team' ? <TeamPage api={api} projectId={projectId}/> : route === '/start' && !identity.is_admin && identity.project_roles[projectId] !== 'evaluator' ? <Empty title="当前身份无法创建评测" description="请联系项目管理员授予评测成员权限。"/> : route === '/start' && !routeParams.get('mode') && !routeParams.get('source_run_id') ? <StartChoices projectId={projectId}/> : route === '/start' ? <GuidedEvaluation key={`${projectId}:${routeParams.get('mode')}:${routeParams.get('source_run_id')}`} api={api} projectId={projectId} startMode={routeParams.get('mode')} source={routeParams.get('source_run_id')} finished={async run => { await reloadProjects(); setProjectId(run.project_id); window.location.hash = `/runs/${run.id}?project_id=${run.project_id}`; }}/> : !projectId ? <div className="welcome"><span className="eyebrow">YOUR FIRST EVALUATION</span><h1>从一个项目开始，<br/>建立 Agent 的质量基线。</h1><p>连接 Agent、准备测试集、运行评测。你也可以先使用订单示例，体验完整的执行与回归流程。</p><div className="button-group"><a className="button primary" href="#/start?mode=new">三步开始评测</a><button className="button secondary" onClick={() => action('project')}><Icon name="plus"/>新建项目</button><button className="button secondary" disabled={seeding || identity.kind === 'machine'} onClick={() => void seed()}><Icon name="run"/>创建演示项目</button></div><div className="welcome-steps">{[['01', '接入 Agent', 'HTTP API 或可信 Python 插件'], ['02', '定义评测', '固定 Benchmark 与评分方案'], ['03', '追溯与比较', '查看执行证据，识别版本退化']].map(([n, title, desc]) => <div key={n}><span>{n}</span><h3>{title}</h3><p>{desc}</p></div>)}</div></div> : <><div className="project-context"><span className="context-dot"/>{project?.name ? businessLabel(project.name) : '项目'}{project?.description && <span className="project-description">{project.description}</span>}{!data.runs.length && !loading && <button className="text-button" disabled={seeding || identity.kind === 'machine'} onClick={() => void seed()}>体验演示项目<Icon name="arrow" size={14}/></button>}</div>{route === '/notifications' ? <Notifications key={projectId} api={api} projectId={projectId}/> : route === '/trends' ? <Trends key={projectId} api={api} projectId={projectId}/> : route === '/project' ? <ProjectOverview api={api} projectId={projectId}/> : route.startsWith('/issues/') ? <IssueDetail key={route} api={api} id={route.split('/')[2]}/> : route.startsWith('/releases/') ? <ReleaseDetail key={route} api={api} id={route.split('/')[2]}/> : route === '/issues' ? <IssuesPage key={projectId} api={api} projectId={projectId}/> : route === '/releases' ? <ReleasesPage key={projectId} api={api} projectId={projectId}/> : route.startsWith('/runs/') ? <RunDetail key={route} id={route.split('/')[2]} api={api} data={data} changed={reload}/> : route.startsWith('/regressions/') ? <ComparisonDetail key={route} id={route.split('/')[2]} api={api}/> : route === '/operations' ? <OperationsPage api={api}/> : route === '/components' ? <ComponentsPage api={api} data={data} projectId={projectId} changed={reload}/> : route === '/agents' ? <AgentsPage {...common} addVersion={agent => setDialog({ kind: 'agent-version', agent })}/> : route === '/benchmarks' ? <BenchmarksPage {...common} importVersion={benchmark => setDialog({ kind: 'import', benchmark })}/> : route === '/profiles' ? <ProfilesPage {...common}/> : route === '/runs' ? <RunsPage {...common} key={projectId} projectId={projectId}/> : route === '/regressions' ? <RegressionsPage {...common}/> : route === '/overview' ? <QualityWorkbench api={api} projectId={projectId}/> : <Empty title="页面不存在" description="请使用左侧导航返回评测工作台。"/>}</>}{projectId && ['agents', 'benchmarks', 'profiles', 'regressions'].includes(route.slice(1)) && <Pager loading={loading} page={pages[route === '/regressions' ? 'comparisons' : route.slice(1)] || 0} total={data.totals?.[route === '/regressions' ? 'comparisons' : route.slice(1)] || 0} size={10} onChange={page => setPage(route === '/regressions' ? 'comparisons' : route.slice(1), page)}/>}<footer className="workspace-footer"><span><span className="live-dot"/>连接到当前部署</span><span>证据驱动的 Agent 质量评测 <span className="mono">/ 0.15.1</span></span></footer></main></div>{dialog && <Modal title={modalTitles[dialog.kind]} onClose={close} wide={['import', 'profile', 'compare'].includes(dialog.kind)}>{dialog.kind === 'project' ? <ProjectForm api={api} close={close} saved={async id => { await reloadProjects(); setProjectId(id); close(); window.location.hash = '/overview'; }}/> : dialog.kind === 'agent' ? <AgentForm api={api} projectId={projectId} saved={saved} close={close}/> : dialog.kind === 'agent-version' && dialog.agent ? <AgentVersionForm api={api} agent={dialog.agent} saved={saved} close={close}/> : dialog.kind === 'benchmark' ? <BenchmarkForm api={api} projectId={projectId} saved={saved} close={close}/> : dialog.kind === 'import' && dialog.benchmark ? <ImportForm api={api} benchmark={dialog.benchmark} saved={saved} close={close}/> : dialog.kind === 'profile' ? <ProfileForm api={api} projectId={projectId} saved={saved} close={close}/> : dialog.kind === 'compare' ? <CompareForm api={api} projectId={projectId} close={close} saved={async id => { close(); await reload(); window.location.hash = `/regressions/${id}`; }}/> : null}</Modal>}</div></ScopeProvider></AuthContext.Provider>;
}
