import React, { useCallback, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Activity, ArrowDownToLine, ArrowRight, ArrowUpRight, CalendarDays, CheckCircle2,
  Clapperboard, Clock3, Film, FolderOpen, HardDrive, History, LayoutDashboard, Menu,
  Pause, Play, Plus, RotateCcw, Settings, Sparkles, Square, Video, Workflow, X,
} from 'lucide-react';
import { api, artifact, localTime } from './api';
import { Calendar, Discover, Preferences, Studio, Workflows } from './pages';
import { Button, Empty, Note, Status, titleCase } from './ui';
import mark from './mark.svg';
import './style.css';

const navigation = [
  ['CREATE', [
    ['dashboard', 'Dashboard', LayoutDashboard],
    ['studio', 'Video Studio', Clapperboard],
    ['topics', 'Topic Discovery', Sparkles],
    ['library', 'Media Library', FolderOpen],
    ['preview', 'Video Preview', Play],
  ]],
  ['MANAGE', [
    ['workflows', 'Automation Workflows', Workflow],
    ['calendar', 'Publishing Calendar', CalendarDays],
    ['history', 'Job History', History],
    ['settings', 'Settings', Settings],
  ]],
];

const terminal = ['completed', 'complete', 'succeeded', 'failed', 'cancelled', 'canceled'];
const complete = job => ['completed', 'complete', 'succeeded'].includes(job.status);
const ready = job => job.has_video || job.files?.includes('final.mp4');
const details = {
  studio: ['Video Studio', 'Build a production brief and send it to the render queue.'],
  topics: ['Topic Discovery', 'Find subjects and open promising ideas in Video Studio.'],
  library: ['Media Library', 'Browse rendered videos and download their production assets.'],
  preview: ['Video Preview', 'Review your render, captions, and thumbnail options before publishing.'],
  workflows: ['Automation Workflows', 'Schedule recurring generation or watch folders for finished MP4s.'],
  calendar: ['Publishing Calendar', 'Approve uploads, schedule releases, and follow YouTube delivery.'],
  history: ['Job History', 'Inspect production progress and manage queued or failed jobs.'],
  settings: ['Settings', 'Configure Gemini, YouTube, and the studio runtime.'],
};

function getPage() {
  const current = window.location.hash.slice(1).split('/')[0];
  return current === 'dashboard' || Object.hasOwn(details, current) ? current : 'dashboard';
}

function JobTable({ jobs, onAction, open }) {
  return <div className="table-scroll"><table>
    <thead><tr><th>Video</th><th>Status</th><th>Progress</th><th>Updated</th><th>Actions</th></tr></thead>
    <tbody>{jobs.map(job => {
      const actions = [];
      if (['running', 'queued', 'retrying'].includes(job.status)) actions.push(['pause', Pause]);
      if (job.status === 'paused') actions.push(['resume', Play]);
      if (!terminal.includes(job.status) || job.status === 'failed') actions.push(['cancel', Square]);
      if (['failed', 'retrying'].includes(job.status)) actions.push(['retry', RotateCcw]);
      return <tr key={job.id}><td><div className="project">
        <div className="project-icon"><Film size={17}/></div>
        <div><strong>{job.title || job.brief?.title || 'Untitled video'}</strong>
          <small>{job.error || [titleCase(job.brief?.format), titleCase(job.stage)].filter(Boolean).join(' · ')}</small></div>
      </div></td><td><Status status={job.status}/></td>
        <td><div className="progress-cell"><progress max="100" value={job.progress || 0}/><span>{job.progress || 0}%</span></div></td>
        <td>{localTime(job.updated_at || job.created_at)}</td>
        <td><div className="row-actions">{job.pending_action && <small>{titleCase(job.pending_action)} requested</small>}{!job.pending_action && actions.map(([action, Icon]) =>
          <button key={action} className="icon-button" aria-label={titleCase(action)} title={titleCase(action)}
            onClick={() => onAction(job, action)}><Icon size={15}/></button>)}
          {ready(job) && <button className="icon-button" aria-label="Preview video" onClick={() => open(job)}><ArrowUpRight size={17}/></button>}</div></td></tr>;
    })}</tbody></table></div>;
}

function Dashboard({ jobs, go, open, onAction, emergency }) {
  const stats = [
    ['Total videos', jobs.length, Clapperboard, 'purple', 'Across all production jobs'],
    ['In production', jobs.filter(job => !terminal.includes(job.status)).length, Activity, 'blue', 'Queued, running, or paused'],
    ['Ready to review', jobs.filter(job => complete(job) && ready(job)).length, CheckCircle2, 'green', 'Finished renders in your library'],
    ['Needs attention', jobs.filter(job => job.status === 'failed').length, Clock3, 'amber', 'Jobs with an error'],
  ];
  return <>
    <div className="page-heading">
      <div><h1>Studio dashboard</h1><p>Manage your video production from the first idea to the final cut.</p></div>
      <Button appearance="primary" icon={Plus} onClick={() => go('studio')}>New video</Button>
    </div>
    {emergency && <Note error>Emergency stop is active. Resume production in Settings.</Note>}
    <section className="hero">
      <div className="hero-content">
        <div className="hero-label"><Sparkles size={14}/> AI Video Studio</div>
        <h2>Make your next<br/>video happen.</h2>
        <p>Start with a topic or title and produce a narrated video with captions, thumbnails, and metadata.</p>
        <Button appearance="primary" icon={Plus} onClick={() => go('studio')}>Create a video</Button>
        <Button appearance="hero-secondary" onClick={() => go('topics')}>Explore topics <ArrowRight size={15}/></Button>
      </div>
    </section>
    <div className="stats-grid">{stats.map(([label, value, Icon, color, help]) =>
      <article className="surface stat" key={label}>
        <div className="stat-head"><div className={`stat-icon ${color}`}><Icon size={18}/></div><span>{label}</span></div>
        <strong>{value}</strong><small>{help}</small>
      </article>)}</div>
    <section className="surface recent">
      <div className="section-heading"><div><h2>Recent projects</h2><p>Monitor your latest production jobs.</p></div>
        <Button onClick={() => go('history')}>View history <ArrowRight size={14}/></Button>
      </div>
      {jobs.length ? <JobTable jobs={jobs.slice(0, 5)} open={open} onAction={onAction}/> :
        <Empty icon={Clapperboard} title="No production jobs yet" text="Create a video to see its progress here."><Button icon={Plus} onClick={() => go('studio')}>New video</Button></Empty>}
    </section>
  </>;
}

function Library({ jobs, open, go }) {
  const videos = jobs.filter(ready);
  return videos.length ? <div className="media-grid">{videos.map(job => <article className="surface media-card" key={job.id}>
    <button className="media-image" onClick={() => open(job)} aria-label={`Preview ${job.title}`}>
      {job.files?.includes('thumbnail_A.png') && <img src={artifact(job, 'thumbnail_A.png')} alt=""/>}
      <span><Play size={22}/></span>
    </button>
    <div className="media-copy"><h2>{job.title}</h2><p>{titleCase(job.brief?.format)} · {localTime(job.updated_at)}</p>
      <Button icon={Play} onClick={() => open(job)}>Preview</Button></div>
  </article>)}</div> : <section className="surface"><Empty icon={FolderOpen} title="No rendered videos yet" text="Your finished MP4 files and production assets will appear here."><Button appearance="primary" icon={Plus} onClick={() => go('studio')}>Create a video</Button></Empty></section>;
}

function PreviewTracks({ job, signature }) {
  const [tracks, setTracks] = useState([]);
  useEffect(() => {
    const controller = new AbortController();
    const urls = [];
    setTracks([]);
    const files = signature.split('|').filter(Boolean);
    const load = async () => {
      const next = await Promise.all(files.map(async name => {
        const source = artifact(job, name);
        const language = name.includes('_ta') ? 'ta' : 'en';
        if (name.endsWith('.vtt')) return { name, language, source };
        const response = await fetch(source, { signal: controller.signal });
        if (!response.ok || controller.signal.aborted) return null;
        const srt = await response.text();
        if (controller.signal.aborted) return null;
        const vtt = 'WEBVTT\n\n' + srt.replace(/(\d{2}:\d{2}:\d{2}),(\d{3})/g, '$1.$2');
        const objectUrl = URL.createObjectURL(new Blob([vtt], { type: 'text/vtt' }));
        urls.push(objectUrl);
        return { name, language, source: objectUrl };
      }));
      if (!controller.signal.aborted) setTracks(next.filter(Boolean));
    };
    load().catch(() => {});
    return () => { controller.abort(); urls.forEach(url => URL.revokeObjectURL(url)); };
  }, [job.id, signature]);
  return tracks.map(track => <track key={track.name} src={track.source} kind="subtitles"
    label={track.language === 'ta' ? 'Tamil' : 'English'} srcLang={track.language}/>);
}

function Preview({ jobs, selected, open, go }) {
  const videos = jobs.filter(ready);
  const job = videos.find(candidate => String(candidate.id) === selected) || videos[0];
  if (!job) return <section className="surface"><Empty icon={Video} title="No video to preview" text="Render a video in Video Studio, then return to review it."><Button onClick={() => go('studio')}>Open Video Studio</Button></Empty></section>;
  const files = job.files || [];
  return <div className="two-column">
    <section className="surface panel">
      <label className="field">Choose a video<select value={job.id} onChange={event => open(videos.find(candidate => String(candidate.id) === event.target.value))}>
        {videos.map(candidate => <option key={candidate.id} value={candidate.id}>{candidate.title}</option>)}
      </select></label>
      <video controls preload="metadata" key={job.id} src={artifact(job, 'final.mp4')} className={`video-player ${job.brief?.format || ''}`}>
        <PreviewTracks job={job} signature={files.filter(name => /^captions_(en|ta)\.(srt|vtt)$/.test(name)).join('|')}/>
      </video>
      <div className="preview-actions"><a className="button secondary" href={artifact(job, 'final.mp4')} download><ArrowDownToLine size={16}/> Download video</a>
        <Button appearance="primary" icon={CalendarDays} onClick={() => go('calendar', job.id)}>Schedule upload</Button>
      </div>
    </section>
    <section className="surface panel"><h2>Production assets</h2>
      {files.some(name => /^thumbnail_[ABC]\.png$/.test(name)) && <div className="thumbnail-grid">
        {files.filter(name => /^thumbnail_[ABC]\.png$/.test(name)).map(name =>
          <a key={name} href={artifact(job, name)} download>
            <img src={artifact(job, name)} alt={`Thumbnail variant ${name.slice(-5, -4)}`}/>
            <span>Variant {name.slice(-5, -4)} <ArrowDownToLine size={13}/></span>
          </a>)}</div>}

      {files.length ? <ul className="file-list">{files.filter(name => name !== 'final.mp4').map(name =>
        <li key={name}><a href={artifact(job, name)} download><span>{name}</span><ArrowDownToLine size={15}/></a></li>)}</ul> :
        <p className="muted">Available assets appear after rendering.</p>}
    </section>
  </div>;
}

function HistoryView({ jobs, open, onAction }) {
  const [filter, setFilter] = useState('');
  const [query, setQuery] = useState('');
  const results = jobs.filter(job => (!filter || job.status === filter) && (!query || (job.title || '').toLowerCase().includes(query.toLowerCase())));
  const statuses = [...new Set(jobs.map(job => job.status))];
  return <section className="surface">
    <div className="filter-row"><input aria-label="Search videos" placeholder="Search videos…" value={query} onChange={event => setQuery(event.target.value)}/>
      <select aria-label="Filter by status" value={filter} onChange={event => setFilter(event.target.value)}><option value="">All statuses</option>
        {statuses.map(status => <option value={status} key={status}>{titleCase(status)}</option>)}</select></div>
    {results.length ? <JobTable jobs={results} open={open} onAction={onAction}/> :
      <Empty icon={History} title={jobs.length ? 'No matching jobs' : 'No job history yet'} text={jobs.length ? 'Try a different title or status.' : 'Production jobs will appear here once you submit them.'}/>}
  </section>;
}

function App() {
  const [page, setPage] = useState(getPage);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [selected, setSelected] = useState(window.location.hash.slice(1).split('/')[1] || '');
  const [jobs, setJobs] = useState([]);
  const [settings, setSettings] = useState({});
  const [online, setOnline] = useState(null);
  const [actionError, setActionError] = useState('');
  const [topic, setTopic] = useState(null);

  const refresh = useCallback(async () => {
    const [jobResult, settingsResult] = await Promise.allSettled([api('/jobs'), api('/settings')]);
    setOnline(jobResult.status === 'fulfilled');
    if (jobResult.status === 'fulfilled') setJobs(jobResult.value || []);
    if (settingsResult.status === 'fulfilled') setSettings(settingsResult.value || {});
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 2400);
    return () => clearInterval(timer);
  }, [refresh]);

  useEffect(() => {
    const handleHash = () => {
      setPage(getPage());
      setSelected(window.location.hash.slice(1).split('/')[1] || '');
      setMobileOpen(false);
      setActionError('');
      window.scrollTo({ top: 0 });
    };
    window.addEventListener('hashchange', handleHash);
    return () => window.removeEventListener('hashchange', handleHash);
  }, []);

  const go = (target, id) => {
    const hash = `#${target}${id ? '/' + id : ''}`;
    if (window.location.hash === hash) setMobileOpen(false);
    else window.location.hash = hash;
  };
  const open = job => go('preview', job.id);
  const onAction = async (job, action) => {
    setActionError('');
    try {
      await api(`/jobs/${encodeURIComponent(job.id)}/${action}`, 'PUT');
      await refresh();
    } catch (error) { setActionError(error.message); }
  };
  const choose = idea => { setTopic(idea); go('studio'); };
  const heading = details[page];
  return <div className="app-shell">
    <a className="skip-link" href="#main-content" onClick={event => { event.preventDefault(); document.getElementById('main-content').focus(); }}>Skip to content</a>
    {mobileOpen && <button type="button" className="mobile-scrim" aria-label="Close menu" onClick={() => setMobileOpen(false)}/>}
    <aside className={`sidebar ${mobileOpen ? 'sidebar-open' : ''}`}>
      <a href="#dashboard" className="brand"><img src={mark} alt="" width="37" height="37"/><div><strong>ChaoticClips</strong><span>AI VIDEO STUDIO</span></div></a>
      <nav className="product-switch" aria-label="Products">
          <a href="/">Clipper</a>
          <a href="/studio/" aria-current="page">AI Studio</a>
        </nav>
        <nav aria-label="Main navigation">{navigation.map(([group, links]) => <div className="nav-group" key={group}>
        <p>{group}</p>{links.map(([id, label, Icon]) =>
          <a href={`#${id}`} key={id} className={page === id ? 'active' : ''} aria-current={page === id ? 'page' : undefined}>
            <Icon size={17} aria-hidden="true"/><span>{label}</span></a>)}</div>)}</nav>
      <div className="workspace-label"><div className="workspace-icon"><HardDrive size={15}/></div><div><strong>Local workspace</strong><small>Production and media</small></div></div>
    </aside>
    <div className="workspace">
      <header className="topbar"><div className="breadcrumb">
        <button className="icon-button mobile-menu" aria-label={mobileOpen ? 'Close menu' : 'Open menu'} onClick={() => setMobileOpen(!mobileOpen)}>{mobileOpen ? <X size={21}/> : <Menu size={21}/>}</button>
        <span>Workspace</span><span className="breadcrumb-slash">/</span><strong>{heading?.[0] || 'Dashboard'}</strong>
      </div><div className="top-actions">
        <span className={`engine-status ${online ? 'engine-up' : ''}`}><i/>{online === null ? 'Connecting' : online ? 'Studio online' : 'Studio offline'}</span>
        <button className="avatar" type="button" aria-label="Open settings" onClick={() => go('settings')}>CC</button>
      </div></header>
      <main className="content" id="main-content" tabIndex="-1">
        {heading && <div className="page-heading"><div><h1>{heading[0]}</h1><p>{heading[1]}</p></div></div>}
        {actionError && <Note error>{actionError}</Note>}
        {online === false && <Note error>Studio API is unavailable. Check that the local server is running on port 8765.</Note>}
        {page === 'dashboard' && <Dashboard jobs={jobs} go={go} open={open} onAction={onAction} emergency={settings.emergency_stop}/>}
        {page === 'studio' && <Studio topic={topic} onQueued={() => { setTopic(null); refresh(); go('history'); }}/>}
        {page === 'topics' && <Discover choose={choose}/>}
        {page === 'library' && <Library jobs={jobs} open={open} go={go}/>}
        {page === 'preview' && <Preview jobs={jobs} selected={selected} open={open} go={go}/>}
        {page === 'workflows' && <Workflows/>}
        {page === 'calendar' && <Calendar jobs={jobs} selected={selected} go={go}/>}
        {page === 'history' && <HistoryView jobs={jobs} open={open} onAction={onAction}/>}
        {page === 'settings' && <Preferences settings={settings} refresh={refresh}/>}
      </main>
    </div>
  </div>;
}

createRoot(document.getElementById('root')).render(<App />);
