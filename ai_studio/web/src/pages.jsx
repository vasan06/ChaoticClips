import React, { useCallback, useEffect, useState } from 'react';
import { ArrowRight, CalendarDays, Clapperboard, ExternalLink, FolderOpen, Globe2,
  Link2, Plus, RotateCcw, Save, Search, SlidersHorizontal, Sparkles, Workflow } from 'lucide-react';
import { api, apiUrl, localTime } from './api';
import { Button, Empty, Note, Status } from './ui';

const formats = [['short', 'Short · vertical'], ['long', 'Long-form · landscape']];
const languages = [['', 'Auto-detect'], ['en', 'English'], ['ta', 'Tamil'], ['bilingual', 'Tamil audio + English captions']];
const styles = [
  ['auto', 'Auto-select'], ['stickman', 'Stickman / doodle'], ['cartoon', 'Flat 2D cartoon'],
  ['whiteboard', 'Whiteboard'], ['cinematic', 'Cinematic'], ['parallax', '2.5D parallax'],
  ['kinetic', 'Kinetic typography'], ['data', 'Data visualization'], ['3d', '3D-style animation'],
  ['screen', 'Screen graphics'],
];
const contentTypes = [
  'Animated explainer', 'Faceless documentary', 'Listicle / ranking', 'Story / narrative',
  'Tutorial / how-to', 'Comparison', 'Data / infographic', 'Motivation / quotes', 'Facts',
  'News explainer', 'What-if scenario', 'Day in the life / POV', 'Money & career breakdown',
  'AI / tech tools', 'Psychology & self-improvement', 'ASMR process', 'Mini-series',
  'Regional storytelling', 'Cartoon character skit', 'Quiz / challenge',
];
const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
const split = value => value.split(/[\r\n]+/).map(line => line.trim()).filter(Boolean);
const defaults = { title: '', instructions: '', format: 'short', duration: 24, language: '', style: 'auto', niche: '', content_type: '' };

function Select({ label, options, ...props }) {
  return <label className="field">{label}<select {...props}>{options.map(([value, text]) =>
    <option key={value} value={value}>{text}</option>)}</select></label>;
}

function Input({ label, ...props }) {
  return <label className="field">{label}<input {...props}/></label>;
}

function Check({ children, ...props }) {
  return <label className="check"><input type="checkbox" {...props}/><span>{children}</span></label>;
}

function useResult() {
  const [result, setResult] = useState({ error: '', success: '', busy: false });
  async function run(callback, success = '') {
    setResult({ error: '', success: '', busy: true });
    try { await callback(); setResult({ error: '', success, busy: false }); }
    catch (error) { setResult({ error: error.message, success: '', busy: false }); }
  }
  return [result, run];
}

function Feedback({ result }) {
  return result.error ? <Note error>{result.error}</Note> : result.success ? <Note>{result.success}</Note> : null;
}

export function Studio({ topic, onQueued }) {
  const [mode, setMode] = useState('single');
  const [batch, setBatch] = useState('');
  const [brief, setBrief] = useState(defaults);
  const [result, run] = useResult();

  useEffect(() => {
    if (!topic) return;
    setBrief({ ...defaults, title: topic.title, niche: topic.niche || '',
      style: styles.some(([value]) => value === topic.style) ? topic.style : 'auto',
      content_type: topic.content_type || '' });
  }, [topic]);

  const set = (name, value) => setBrief(current => name === 'format'
    ? { ...current, format: value, duration: value === 'short' ? 24 : 480 }
    : { ...current, [name]: value });

  const onSubmit = event => {
    event.preventDefault();
    run(async () => {
      const briefData = { ...brief, language: brief.language || null, duration: Number(brief.duration) };
      if (mode === 'single' && !brief.title.trim() && !brief.instructions.trim()) {
        throw new Error('Enter a video title or custom instructions.');
      }
      if (mode === 'batch') {
        const titles = split(batch);
        if (titles.length < 1 || titles.length > 50) throw new Error('Enter 1–50 titles, one per line.');
        await api('/jobs/batch', 'POST', { briefs: titles.map(title => ({ ...briefData, title })) });
        setBatch('');
      } else {
        await api('/jobs', 'POST', briefData);
      }
      setBrief(defaults);
      onQueued();
    });
  };

  return <div className="two-column studio-columns">
    <form className="surface panel form" onSubmit={onSubmit}>
      <div className="section-heading compact"><div><h2>Production brief</h2><p>Start with a title, custom instructions, or both.</p></div></div>
      <div className="tab-switch" aria-label="Submission type">
        <button type="button" aria-pressed={mode === 'single'} onClick={() => setMode('single')}>Single video</button>
        <button type="button" aria-pressed={mode === 'batch'} onClick={() => setMode('batch')}>Batch generation</button>
      </div>
      {mode === 'single' ? <Input label="Video title" placeholder="How slow motion changes what we see" value={brief.title} maxLength={200} onChange={e => set('title', e.target.value)}/>
        : <label className="field">Video titles<textarea rows="5" required value={batch} placeholder="Enter one title per line" onChange={e => setBatch(e.target.value)}/></label>}
      <label className="field">Custom instructions <span className="optional">Optional</span><textarea rows="4" maxLength={8000} value={brief.instructions} placeholder="Describe the audience, story angle, or highlights to include." onChange={e => set('instructions', e.target.value)}/></label>
      <div className="fields-grid">
        <Select label="Format" options={formats} value={brief.format} onChange={e => set('format', e.target.value)}/>
        <Input label="Duration in seconds" type="number" min={brief.format === 'short' ? 15 : 31} max={brief.format === 'short' ? 30 : 1800} value={brief.duration} required onChange={e => set('duration', e.target.value)}/>
        <Select label="Language" options={languages} value={brief.language} onChange={e => set('language', e.target.value)}/>
        <Select label="Visual style" options={styles} value={brief.style} onChange={e => set('style', e.target.value)}/>
        <Input label="Niche" placeholder="Automatic" maxLength={100} value={brief.niche} onChange={e => set('niche', e.target.value)}/>
        <Select label="Content type" options={[[brief.content_type && !contentTypes.includes(brief.content_type) ? brief.content_type : '', brief.content_type && !contentTypes.includes(brief.content_type) ? brief.content_type : 'Auto-select'], ...contentTypes.map(type => [type, type])]} value={brief.content_type} onChange={e => set('content_type', e.target.value)}/>
      </div>
      <Feedback result={result}/>
      <button className="button primary" type="submit" disabled={result.busy}><Sparkles size={16}/>{result.busy ? 'Queueing…' : mode === 'batch' ? 'Queue videos' : 'Generate video'}</button>
    </form>
    <aside className="surface panel brief-aside"><div className="stat-icon purple"><SlidersHorizontal size={19}/></div>
      <h2>Render settings</h2>
      <dl><div><dt>Resolution</dt><dd>{brief.format === 'short' ? '1080 × 1920' : '1920 × 1080'}</dd></div>
        <div><dt>Aspect ratio</dt><dd>{brief.format === 'short' ? '9:16' : '16:9'}</dd></div>
        <div><dt>Output</dt><dd>MP4 + production assets</dd></div></dl>
      <p>Review the finished render, captions, and thumbnail variants before publishing.</p>
    </aside>
  </div>;
}

export function Discover({ choose }) {
  const [niche, setNiche] = useState('');
  const [topics, setTopics] = useState(null);
  const [result, run] = useResult();
  const search = event => {
    event.preventDefault();
    run(async () => setTopics(await api('/topics?' + new URLSearchParams({ niche }))));
  };
  return <>
    <form className="surface panel search-panel" onSubmit={search}>
      <Input label="Niche or subject" value={niche} placeholder="Try film, science, design, or Tamil culture" maxLength={100} onChange={e => setNiche(e.target.value)}/>
      <button className="button primary" disabled={result.busy}><Search size={16}/>{result.busy ? 'Searching…' : 'Discover topics'}</button>
    </form>
    <Feedback result={result}/>
    {topics?.length ? <div className="topic-grid">{topics.map((topic, i) =>
      <article className="surface panel topic-card" key={topic.title + i}>
        <div className="stat-icon purple"><Sparkles size={17}/></div><span className="topic-niche">{topic.niche || 'Topic idea'}</span>
        <h2>{topic.title}</h2><p>{topic.reason || topic.content_type}</p>
        <div className="topic-actions"><Button appearance="primary" onClick={() => choose(topic)}>Start video <ArrowRight size={15}/></Button>
          {topic.url && /^https?:\/\//i.test(topic.url) && <a className="button secondary" href={topic.url} target="_blank" rel="noreferrer">Source <ExternalLink size={14}/></a>}</div>
      </article>)}</div> : <section className="surface"><Empty icon={Sparkles} title={topics ? 'No topics found' : 'Find your next topic'} text={topics ? 'Try searching for a broader subject.' : 'Search a niche or leave it blank to discover ideas across subjects.'}/></section>}
  </>;
}

const workflowDefaults = {
  name: '', kind: 'recurring', enabled: true, folder: '', titles: '', timezone: timeZone,
  times: '09:00', daily_target: 1, format: 'short', language: 'en', style: 'auto',
  publish_mode: 'manual', publish_time: '', contains_synthetic_media: true, made_for_kids: false,
};

export function Workflows() {
  const [workflows, setWorkflows] = useState([]);
  const [config, setConfig] = useState(workflowDefaults);
  const [editing, setEditing] = useState(null);
  const [result, run] = useResult();
  const [loadError, setLoadError] = useState('');
  const [showForm, setShowForm] = useState(false);
  const load = useCallback(() => api('/workflows').then(setWorkflows).catch(error => setLoadError(error.message)), []);
  useEffect(() => { load(); }, [load]);
  const set = (name, value) => setConfig(current => ({ ...current, [name]: value }));
  const edit = workflow => {
    setEditing(workflow.id);
    setConfig({ ...workflowDefaults, ...workflow, ...workflow.brief, folder: workflow.folder || '',
      times: workflow.times.join(', '), titles: workflow.titles.join('\n'), publish_time: workflow.publish_time || '' });
    setShowForm(true);
  };
  const create = () => {
    setEditing(null);
    setConfig(workflowDefaults);
    setShowForm(true);
  };
  const submit = event => {
    event.preventDefault();
    run(async () => {
      const { name, kind, enabled, folder, titles, timezone, times, daily_target, format, language,
        style, publish_mode, publish_time, contains_synthetic_media, made_for_kids } = config;
      await api(editing ? `/workflows/${editing}` : '/workflows', editing ? 'PATCH' : 'POST', {
        name, kind, enabled, timezone, daily_target: Number(daily_target), publish_mode,
        folder: kind === 'watch' ? folder : null, titles: kind === 'recurring' ? split(titles) : [],
        times: times.split(',').map(value => value.trim()).filter(Boolean),
        brief: { format, ...(language && { language }), style }, publish_time: publish_time || null,
        contains_synthetic_media, made_for_kids,
      });
      setShowForm(false);
      await load();
    }, 'Workflow saved.');
  };
  const toggle = workflow => run(async () => {
    await api(`/workflows/${workflow.id}`, 'PATCH', { enabled: !workflow.enabled });
    await load();
  });
  return <>
    <div className="toolbar"><Button appearance="primary" icon={Plus} onClick={create}>New workflow</Button></div>
    {loadError && <Note error>{loadError}</Note>}<Feedback result={result}/>
    {showForm && <form className="surface panel form" onSubmit={submit}>
      <h2>{editing ? 'Edit workflow' : 'Configure workflow'}</h2>
      <div className="fields-grid">
        <Input label="Workflow name" maxLength={120} required value={config.name} onChange={e => set('name', e.target.value)}/>
        <Select label="Trigger" options={ [['recurring', 'Recurring generation'], ['watch', 'Completed MP4 in a folder']] } value={config.kind} onChange={e => set('kind', e.target.value)}/>
        <Input label="Time zone" value={config.timezone} required placeholder="Asia/Kolkata" onChange={e => set('timezone', e.target.value)}/>
        <Input label="Daily production target" type="number" min="1" max="50" required value={config.daily_target} onChange={e => set('daily_target', e.target.value)}/>
      </div>
      {config.kind === 'watch' ? <Input label="Absolute folder path" placeholder="D:/Videos/Finished" required value={config.folder} onChange={e => set('folder', e.target.value)}/>
        : <><Input label="Run times (HH:MM, comma-separated)" value={config.times} required onChange={e => set('times', e.target.value)}/>
          <label className="field">Topic titles<textarea rows="3" value={config.titles} placeholder="One title per line. Leave blank for automatic discovery." onChange={e => set('titles', e.target.value)}/></label>
          <div className="fields-grid three">
            <Select label="Format" options={formats} value={config.format} onChange={e => set('format', e.target.value)}/>
            <Select label="Language" options={languages} value={config.language} onChange={e => set('language', e.target.value)}/>
            <Select label="Visual style" options={styles} value={config.style} onChange={e => set('style', e.target.value)}/>
          </div></>}
      <div className="fields-grid">
        <Select label="Publishing mode" options={ [['manual', 'Manual approval'], ['automatic', 'Automatic YouTube uploads']] } value={config.publish_mode} onChange={e => set('publish_mode', e.target.value)}/>
        <Input label="Publishing time (optional)" type="time" value={config.publish_time} onChange={e => set('publish_time', e.target.value)}/>
      </div>
      {config.publish_mode === 'automatic' && <>
        <Check checked={config.contains_synthetic_media} onChange={e => set('contains_synthetic_media', e.target.checked)}>Contains realistic altered or synthetic media</Check>
        <Check checked={config.made_for_kids} onChange={e => set('made_for_kids', e.target.checked)}>Made for kids</Check>
      </>}
      <div className="button-row"><button className="button primary" disabled={result.busy}><Save size={16}/> Save workflow</button><Button onClick={() => setShowForm(false)}>Cancel</Button></div>
    </form>}
    {workflows.length ? <div className="surface table-scroll"><table><thead><tr><th>Workflow</th><th>Publishing</th><th>Status</th><th>Actions</th></tr></thead>
      <tbody>{workflows.map(workflow => <tr key={workflow.id}><td><strong>{workflow.name}</strong><small className="table-secondary">{workflow.kind === 'watch' ? workflow.folder : workflow.times.join(', ') + ' · ' + workflow.timezone}</small></td>
        <td>{workflow.publish_mode === 'manual' ? 'Manual approval' : 'Automatic'}</td>
        <td><Status status={workflow.enabled ? 'enabled' : 'paused'}/><small className="table-secondary">{workflow.last_result || workflow.next_notice}</small></td>
        <td><div className="row-actions"><Button onClick={() => edit(workflow)}>Edit</Button><Button disabled={result.busy} onClick={() => toggle(workflow)}>{workflow.enabled ? 'Pause' : 'Enable'}</Button></div></td></tr>)}</tbody></table></div>
      : !showForm && <section className="surface"><Empty icon={Workflow} title="No workflows configured" text="Start with a recurring schedule or a folder that receives completed videos."/></section>}
  </>;
}

export function Calendar({ jobs, selected, go }) {
  const ready = jobs.filter(job => job.status === 'completed' && (job.has_video || job.files?.includes('final.mp4')));
  const [uploads, setUploads] = useState([]);
  const [status, setStatus] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [result, run] = useResult();
  const [form, setForm] = useState({ job_id: selected || '', approved: false, privacy: 'private',
    publish_at: '', timezone: timeZone, title: '', description: '', tags: '', category_id: '',
    made_for_kids: false, synthetic_content: true, thumbnail: 'A' });
  const set = (name, value) => setForm(current => ({ ...current, [name]: value }));
  const load = useCallback(async () => {
    try {
      const [data, connection] = await Promise.all([api('/youtube/uploads'), api('/youtube/status')]);
      setUploads(data);
      setStatus(connection);
      setLoadError('');
    } catch (error) {
      setLoadError(error.message);
    }
  }, []);
  useEffect(() => {
    load();
    const timer = setInterval(load, 6500);
    return () => clearInterval(timer);
  }, [load]);
  useEffect(() => { if (selected) set('job_id', selected); }, [selected]);
  const submit = event => {
    event.preventDefault();
    run(async () => {
      const { publish_at, title, description, tags, category_id, ...required } = form;
      await api('/youtube/uploads', 'POST', {
        ...required, ...(publish_at && { publish_at }), ...(title && { title }),
        ...(description && { description }), ...(tags && { tags: tags.split(',').map(tag => tag.trim()).filter(Boolean) }),
        ...(category_id && { category_id }),
      });
      set('approved', false);
      await load();
    }, 'Upload added to the YouTube queue.');
  };
  return <>
    {loadError && <Note error>{loadError}</Note>}
    {status && !status.connected && <Note><Link2 size={16}/> Connect your YouTube channel in Settings to approve uploads. <button className="text-button" onClick={() => go('settings')}>Open Settings</button></Note>}
    <Feedback result={result}/>
    <div className="two-column studio-columns">
      <form className="surface panel form" onSubmit={submit}>
        <h2>Approve a YouTube upload</h2>
        <Select label="Finished video" options={[['', 'Select a render'], ...ready.map(job => [job.id, job.title])]} value={form.job_id} required onChange={e => set('job_id', e.target.value)}/>
        <Input label="Title override (optional)" value={form.title} maxLength={100} onChange={e => set('title', e.target.value)}/>
        <label className="field">Description override (optional)<textarea rows="3" value={form.description} maxLength={5000} onChange={e => set('description', e.target.value)}/></label>
        <div className="fields-grid">
          <Input label="Tags (comma-separated, optional)" value={form.tags} onChange={e => set('tags', e.target.value)}/>
          <Input label="YouTube category ID (optional)" value={form.category_id} onChange={e => set('category_id', e.target.value)}/>
          <Select label="Privacy" options={ [['private', 'Private'], ['unlisted', 'Unlisted'], ['public', 'Public']] } value={form.privacy} disabled={Boolean(form.publish_at)} onChange={e => set('privacy', e.target.value)}/>
          <Select label="Thumbnail" options={ [['A', 'Variant A'], ['B', 'Variant B'], ['C', 'Variant C']] } value={form.thumbnail} onChange={e => set('thumbnail', e.target.value)}/>
          <Input label="Scheduled publish time (optional)" type="datetime-local" value={form.publish_at} onChange={e => setForm(current => ({ ...current, publish_at: e.target.value, privacy: e.target.value ? 'private' : current.privacy }))}/>
          <Input label="Time zone" value={form.timezone} required onChange={e => set('timezone', e.target.value)}/>
        </div>
        <Check checked={form.synthetic_content} onChange={e => set('synthetic_content', e.target.checked)}>Contains realistic altered or synthetic media</Check>
        <Check checked={form.made_for_kids} onChange={e => set('made_for_kids', e.target.checked)}>Made for kids</Check>
        <Check checked={form.approved} required onChange={e => set('approved', e.target.checked)}>Approve this video for upload to the connected channel</Check>
        <button className="button primary" disabled={result.busy || !status?.connected || !ready.length || !form.approved}><CalendarDays size={16}/> {result.busy ? 'Queueing…' : 'Queue approved upload'}</button>
      </form>
      <section className="surface panel brief-aside"><div className="stat-icon purple"><CalendarDays size={18}/></div>
        <h2>Scheduled releases</h2>
        {uploads.filter(upload => upload.publish_at).length ? <ul className="schedule-list">{uploads.filter(upload => upload.publish_at).map(upload =>
          <li key={upload.id}><strong>{jobs.find(job => job.id === upload.job_id)?.title || 'YouTube video'}</strong><small>{localTime(upload.publish_at)}</small><Status status={upload.state}/></li>)}</ul>
          : <p className="muted">Scheduled uploads appear here after approval.</p>}
      </section>
    </div>
    <section className="surface recent"><div className="section-heading"><div><h2>Upload history</h2><p>Track deliveries and remote YouTube video IDs.</p></div></div>
      {uploads.length ? <div className="table-scroll"><table><thead><tr><th>Video</th><th>Scheduled</th><th>Status</th><th>YouTube ID</th></tr></thead>
        <tbody>{uploads.map(upload => <tr key={upload.id}><td><strong>{jobs.find(job => job.id === upload.job_id)?.title || upload.job_id}</strong><small className="table-secondary">{upload.error || upload.warnings?.join(' · ')}</small></td>
          <td>{localTime(upload.publish_at)}</td><td><Status status={upload.state}/>
            {upload.state === 'failed' && <Button icon={RotateCcw} disabled={result.busy} onClick={() => run(async () => { await api(`/youtube/uploads/${upload.id}/retry`, 'POST'); await load(); })}>Retry</Button>}</td>
          <td>{upload.remote_id ? <a className="text-button" href={`https://www.youtube.com/watch?v=${encodeURIComponent(upload.remote_id)}`} target="_blank" rel="noreferrer">{upload.remote_id}</a> : '—'}</td></tr>)}</tbody></table></div>
        : <Empty icon={CalendarDays} title="No uploads yet" text="Approved uploads will be recorded here."/>}
    </section>
  </>;
}

export function Preferences({ settings, refresh }) {
  const [key, setKey] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [connection, setConnection] = useState(null);
  const [result, run] = useResult();
  const [loadError, setLoadError] = useState('');
  const load = useCallback(() => api('/youtube/status').then(setConnection).catch(error => setLoadError(error.message)), []);
  useEffect(() => setConfirmed(Boolean(settings.free_tier_confirmed)), [settings.free_tier_confirmed]);
  useEffect(() => { load(); }, [load]);
  const submit = event => {
    event.preventDefault();
    run(async () => {
      await api('/settings', 'PUT', { free_tier_confirmed: confirmed, ...(key && { gemini_key: key }) });
      setKey('');
      await refresh();
    }, 'Gemini settings saved.');
  };
  return <>
    <Feedback result={result}/>
    <div className="two-column settings-columns">
      <form className="surface panel form" onSubmit={submit}>
        <div className="stat-icon purple"><Sparkles size={19}/></div><h2>Gemini</h2>
        <p className="muted">{settings.gemini_configured ? 'An API key is configured in the OS credential store.' : 'Add a Gemini key from a project with billing disabled.'}</p>
        <Input label="Gemini API key" type="password" autoComplete="off" value={key} placeholder={settings.gemini_configured ? 'Enter a new key to replace it' : 'Paste a free-tier API key'} onChange={e => setKey(e.target.value)}/>
        <Check checked={confirmed} onChange={e => setConfirmed(e.target.checked)}>I confirm that billing is disabled for this Gemini API project.</Check>
        <button className="button primary" type="submit" disabled={result.busy || Boolean(key && !confirmed)}><Save size={16}/> Save Gemini settings</button>
      </form>
      <section className="surface panel form">
        <div className="stat-icon blue"><Globe2 size={19}/></div><h2>YouTube channel</h2>
        {loadError && <Note error>{loadError}</Note>}
        {connection?.connected ? <>
          <p className="muted">Connected{connection.channel?.title ? ` to ${connection.channel.title}` : ''}.</p>
          <p>{connection.used_today ?? 0} / {connection.limit ?? '—'} tracked quota units used today</p>
          {connection.uploads_limit != null && <p>{connection.uploads_today ?? 0} / {connection.uploads_limit} tracked uploads today</p>}
          <Button icon={Link2} disabled={result.busy} onClick={() => run(async () => { await api('/youtube/disconnect', 'POST'); await load(); }, 'YouTube disconnected.')}>Disconnect channel</Button>
        </> : <><p className="muted">Connect one channel through Google OAuth to upload and schedule videos.</p>
          {connection?.configured ? <a className="button secondary" href={apiUrl('/youtube/connect')}><Link2 size={16}/> Connect YouTube</a>
            : <p className="muted">Set up the OAuth client in the studio environment to enable this connection.</p>}</>}
        {connection?.manual_operations?.length > 0 && <ul className="muted">{connection.manual_operations.map(operation => <li key={operation}>{operation}</li>)}</ul>}
      </section>
    </div>
    <section className="surface panel emergency"><div><h2>Emergency stop</h2><p className="muted">Pause production and automation across the studio.</p></div>
      <Button appearance={settings.emergency_stop ? 'secondary' : 'danger'} disabled={result.busy}
        onClick={() => run(async () => { await api('/settings', 'PUT', { emergency_stop: !settings.emergency_stop }); await refresh(); })}>
        {settings.emergency_stop ? 'Resume studio' : 'Stop studio'}</Button></section>
  </>;
}
