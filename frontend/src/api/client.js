/**
 * API client: all backend calls in one place.
 * Single responsibility: HTTP interface to backend.
 */
import config from '../config';

const { API_URL } = config;

function isConnectionError(err) {
  return err?.name === 'TypeError' && (err?.message === 'Failed to fetch' || err?.message?.includes('fetch'));
}

async function fetchWithConnectionError(url, options = {}) {
  try {
    return await fetch(url, options);
  } catch (err) {
    if (isConnectionError(err)) {
      throw new Error(`Backend not running. Start the server at ${API_URL} (e.g. cd backend && .\\start_backend.ps1 or python start_server.py).`);
    }
    throw err;
  }
}

async function handleResponse(res, options = {}) {
  if (!res.ok) {
    if (options.allow404 && res.status === 404) return null;
    let detail = `HTTP ${res.status}`;
    try {
      const ct = res.headers.get('content-type');
      if (ct && ct.includes('application/json')) {
        const data = await res.json();
        detail = data.detail || data.message || detail;
      } else {
        const text = await res.text();
        detail = text ? text.substring(0, 200) : detail;
      }
    } catch (_) {}
    throw new Error(detail);
  }
  const ct = res.headers.get('content-type');
  if (ct && ct.includes('application/json')) return res.json();
  return res.blob();
}

export const api = {
  getTaxonomy() {
    return fetchWithConnectionError(`${API_URL}/api/discrepancy-taxonomy`).then(res => handleResponse(res));
  },

  getDatasets(therapeuticArea) {
    return fetchWithConnectionError(`${API_URL}/api/datasets/${encodeURIComponent(therapeuticArea)}`).then(res => handleResponse(res));
  },

  getCdashIgMetadata(domain) {
    const url = domain
      ? `${API_URL}/api/cdash-ig-metadata?domain=${encodeURIComponent(domain)}`
      : `${API_URL}/api/cdash-ig-metadata`;
    return fetchWithConnectionError(url).then(res => handleResponse(res));
  },

  async suggestCustomDatasetVariables(name, code, therapeuticArea) {
    const res = await fetchWithConnectionError(`${API_URL}/api/suggest-custom-dataset-variables`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: name || '', code: (code || '').trim().toUpperCase().slice(0, 8), therapeutic_area: therapeuticArea || null }),
    });
    return handleResponse(res);
  },

  getStatus(jobId) {
    return fetchWithConnectionError(`${API_URL}/api/status/${jobId}`).then(res => handleResponse(res, { allow404: true }));
  },

  async parseProtocol(file) {
    const formData = new FormData();
    formData.append('file', file);
    const controller = new AbortController();
    // Increased timeout to 15 minutes to handle large protocols with LLM calls
    // Can be reduced if USE_LLM_FAST=true is enabled (parsing completes in ~2-3 minutes)
    const parseTimeoutMs = 900000; // 15 minutes (was 10 minutes)
    const timeoutId = setTimeout(() => controller.abort(), parseTimeoutMs);
    try {
      const res = await fetchWithConnectionError(`${API_URL}/api/parse-protocol`, {
        method: 'POST',
        body: formData,
        signal: controller.signal,
      });
      clearTimeout(timeoutId);
      return handleResponse(res);
    } catch (err) {
      clearTimeout(timeoutId);
      if (err.name === 'AbortError') {
        throw new Error(`Protocol parsing timed out after ${parseTimeoutMs / 60000} minutes.`);
      }
      throw err;
    }
  },

  async uploadFiles(files) {
    const formData = new FormData();
    (Array.isArray(files) ? files : [files]).forEach(f => formData.append('files', f));
    const res = await fetchWithConnectionError(`${API_URL}/api/upload`, { method: 'POST', body: formData });
    return handleResponse(res);
  },

  async generate(body) {
    const res = await fetchWithConnectionError(`${API_URL}/api/generate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    return handleResponse(res);
  },

  download(jobId, fileType) {
    return fetchWithConnectionError(`${API_URL}/api/download/${jobId}/${fileType}`).then(res => {
      if (!res.ok) throw new Error(`Download failed: ${res.status}`);
      return res.blob();
    });
  },

  getGenerations() {
    return fetchWithConnectionError(`${API_URL}/api/generations`).then(res => handleResponse(res));
  },

  getJobFiles(jobId) {
    return fetchWithConnectionError(`${API_URL}/api/jobs/${jobId}/files`).then(res => handleResponse(res));
  },

  getJobPreview(jobId, type, file, rows = 100) {
    const params = new URLSearchParams({ type, file, rows: String(rows) });
    return fetchWithConnectionError(`${API_URL}/api/jobs/${jobId}/preview?${params}`).then(res => handleResponse(res));
  },

  downloadDiscrepancyReport(jobId) {
    return fetchWithConnectionError(`${API_URL}/api/download-discrepancy-report/${jobId}`).then(res => {
      if (!res.ok) throw new Error(`Download failed: ${res.status}`);
      return res.blob();
    });
  },

  downloadErrorSummary(jobId) {
    return fetchWithConnectionError(`${API_URL}/api/download-error-summary/${jobId}`).then(res => {
      if (!res.ok) throw new Error(`Download failed: ${res.status}`);
      return res.blob();
    });
  },

  async uploadALSTemplate(file) {
    const formData = new FormData();
    formData.append('file', file);
    const res = await fetchWithConnectionError(`${API_URL}/api/upload-als-template`, { method: 'POST', body: formData });
    return handleResponse(res);
  },

  async generateALS(body) {
    const res = await fetchWithConnectionError(`${API_URL}/api/generate-als-data`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    return handleResponse(res);
  },

  downloadALSData(jobId, type = 'clean') {
    return fetchWithConnectionError(`${API_URL}/api/download-als-data/${jobId}?type=${type}`).then(res => {
      if (!res.ok) throw new Error(`Download failed: ${res.status}`);
      return res.blob();
    });
  },

  deleteJob(jobId) {
    return fetchWithConnectionError(`${API_URL}/api/job/${jobId}`, { method: 'DELETE' }).then(res => handleResponse(res));
  },
};

export { isConnectionError };

export default api;
