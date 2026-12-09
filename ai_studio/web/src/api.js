export const studioPrefix = window.location.pathname.startsWith('/studio/') ? '/studio' : '';
export const apiUrl = path => studioPrefix + '/api' + path;

export async function api(path, method = 'GET', body) {
  const config = { method };
  if (body !== undefined) {
    config.headers = { 'Content-Type': 'application/json' };
    config.body = JSON.stringify(body);
  }
  const response = await fetch(apiUrl(path), config);
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail ?? data?.error;
    const message = Array.isArray(detail) ? detail.map(item => item.msg).join('. ') : detail;
    throw new Error(message || `The studio returned HTTP ${response.status}.`);
  }
  return data;
}

export function artifact(job, name) {
  return `${apiUrl('/jobs')}/${encodeURIComponent(job.id)}/files/${name.split('/').map(encodeURIComponent).join('/')}`;
}

export const youtubeUploadJob = upload => upload.job_id;
export const localTime = date => date ? new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium', timeStyle: 'short',
}).format(new Date(date)) : '—';
