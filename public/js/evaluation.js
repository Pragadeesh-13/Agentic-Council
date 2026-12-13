/* Opt-in browser evaluation recorder. No provider requests or automatic round starts. */
(async () => {
  if (!new URLSearchParams(location.search).has('evaluate')) return;
  const data = await fetch('/evaluation/cases.json').then(r => r.json());
  const panel = document.createElement('details');
  panel.id = 'evaluation-panel';
  panel.open = true;
  panel.style.cssText = 'position:fixed;bottom:16px;right:16px;z-index:10000;width:min(350px,calc(100vw - 32px));padding:14px;border:1px solid #728398;border-radius:10px;background:#101923;color:#ecf2f8;font:13px/1.6 system-ui;box-shadow:0 8px 32px #0008';
  panel.innerHTML = '<summary style="cursor:pointer;font-weight:650">Evaluation recording</summary><p id="eval-status" role="status">Connecting recorder…</p><label for="eval-case">Policy case</label><select id="eval-case" style="display:block;width:100%;margin:8px 0;color:#111;background:#fff"></select><label for="eval-trial">Trial </label><input id="eval-trial" type="number" min="1" value="1" style="width:44px;color:#111;background:#fff"> <button id="eval-load" disabled>Load policy</button> <button id="eval-export" disabled>Download recording</button><pre id="eval-metrics" style="font:12px/1.7 monospace;white-space:pre-wrap;margin-bottom:0"></pre><p style="font-size:11px;margin-bottom:0">Recording public events only. Start and advance the debate using the app controls. This is an evaluation of stipulated facts, not economic forecasting.</p>';
  document.body.append(panel);
  const select = panel.querySelector('#eval-case');
  for (const item of data.cases) {
    const option = document.createElement('option');
    option.value = item.id; option.textContent = item.title; select.append(option);
  }
  let selected = null, recording = null, clock = null, active = false, connected = false;
  const status = panel.querySelector('#eval-status');
  const load = panel.querySelector('#eval-load');
  const download = panel.querySelector('#eval-export');
  const elapsed = () => clock === null ? 0 : performance.now()-clock;
  const add = (name, value) => {
    if (!recording) return;
    const {reasoning, ...safe} = value; // Never retain internal reasoning in evaluation exports.
    recording.events.push({name, t_ms: elapsed(), data: safe});
  };
  const terminal = (outcome) => {
    if (!recording || !active) return;
    recording.outcome = outcome; recording.elapsed_ms = elapsed(); active = false;
    download.disabled = false; load.disabled = !connected;
    status.textContent = `${outcome === 'completed' ? 'Completed' : outcome} • recording ready to export`;
    render();
  };
  function render() {
    if (!recording) return;
    const events = recording.events;
    const starts = events.find(e => e.name === 'council_start');
    const roster = starts?.data.agents?.map(a => a.state) || selected.states;
    const declared = new Set(events.filter(e => e.name === 'agent' && e.data.label === 'Impact Declarations').map(e => e.data.state));
    const completed = events.filter(e => e.name === 'agent').length;
    const tools = events.filter(e => e.name === 'moderator_tool_result');
    const rejected = tools.filter(e => !e.data.ok).length;
    const peakSet = new Set(); let peak = 0;
    for (const e of events) {
      const key = `${e.data.round}:${e.data.state}`;
      if (e.name === 'agent_start') { peakSet.add(key); peak = Math.max(peak, peakSet.size); }
      if (e.name === 'agent' || e.name === 'agent_error') peakSet.delete(key);
    }
    const first = events.find(e => e.name === 'first_public_delta');
    panel.querySelector('#eval-metrics').textContent = [
      `Elapsed: ${((active ? elapsed() : recording.elapsed_ms)/1000).toFixed(1)} s`,
      `First public delta: ${first ? (first.t_ms/1000).toFixed(2)+' s' : 'waiting'}`,
      `States declared: ${declared.size}/${roster.length}`,
      `Agent responses: ${completed} · peak active: ${peak}`,
      `Tool results: ${tools.length} · rejected: ${rejected}`,
      `User round starts: ${events.filter(e => e.name === 'user_approval').length}`,
      `Browser errors: ${(recording.browser_errors || []).length}`,
      `Capture: ${recording.capture_integrity ? 'intact' : 'interrupted (unscorable)'}`
    ].join('\n');
  }
  load.addEventListener('click', () => {
    if (active) return;
    selected = data.cases.find(c => c.id === select.value);
    const field = document.getElementById('topic-input');
    field.value = selected.policy;
    field.dispatchEvent(new Event('input', {bubbles:true}));
    status.textContent = 'Ready. Choose your model, then click Begin Simulation.';
  });
  window.addEventListener('error', event => {
    if (active && recording) recording.browser_errors.push(event.message);
  });
  window.addEventListener('unhandledrejection', () => {
    if (active && recording) recording.browser_errors.push('Unhandled promise rejection');
  });
  const token = localStorage.getItem('agenticCouncilIdToken');
  const stream = new EventSource(token ? `/api/stream?token=${encodeURIComponent(token)}` : '/api/stream');
  stream.addEventListener('open', () => {
    connected = true; load.disabled = active;
    if (!recording) status.textContent = 'Connected. Select a case and load its policy.';
  });
  stream.addEventListener('error', () => {
    connected = false; load.disabled = true;
    if (active && recording) { recording.capture_integrity = false; status.textContent = 'Recorder disconnected. This recording cannot be scored.'; render(); }
  });
  for (const name of ['council_start','moderator_protocol_error','moderator_action','moderator_tool_result','round_start','round_ready','round_complete','round_summary','agent_start','agent','agent_error','council_end','council_error','council_stopped']) {
    stream.addEventListener(name, event => {
      if (!recording || (!active && name !== 'moderator_tool_result')) return;
      const value = JSON.parse(event.data); add(name, value);
      if (name === 'round_ready') status.textContent = `Paused: ${value.label}. Use Begin round to continue.`;
      if (name === 'round_start') status.textContent = `Recording: ${value.label}`;
      if (name === 'council_end') terminal('completed');
      else if (name === 'council_error') terminal('failed');
      else if (name === 'council_stopped') terminal('stopped');
      render();
    });
  }
  stream.addEventListener('agent_delta', event => {
    if (!active || recording.events.some(e => e.name === 'first_public_delta')) return;
    if (JSON.parse(event.data).delta?.trim()) { add('first_public_delta', {}); render(); }
  });
  function redactedURL(value) {
    try { const url = new URL(value); return url.origin+url.pathname; } catch { return ''; }
  }
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input, options = {}) => {
    const path = new URL(typeof input === 'string' ? input : input.url, location.href).pathname;
    let body; try { body = JSON.parse(options.body || '{}'); } catch { body = {}; }
    const submitting = ['/api/run','/api/next'].includes(path) && options.method?.toUpperCase() === 'POST';
    let began = false;
    if (submitting && selected && !active) {
      clock = performance.now(); active = true; began = true;
      recording = {schema_version:1, mode:'browser', case_id:selected.id, case_snapshot:selected,
        dataset_version:data.version, dataset_match:body.query?.trim() === selected.policy.trim(),
        capture_integrity:connected, started_at_utc:new Date().toISOString(),
        model:body.model, provider:body.provider, base_url:redactedURL(body.baseUrl || ''),
        outcome:'incomplete', elapsed_ms:0, events:[], browser_errors:[],
        user_agent:navigator.userAgent, trial:Number(panel.querySelector('#eval-trial').value) || 1};
      load.disabled = true; download.disabled = true; status.textContent = 'Recording submission and policy intake…'; render();
    }
    if (active && path === '/api/round/begin') add('user_approval_requested', {round:body.round});
    try {
      const response = await originalFetch(input, options);
      if (active && path === '/api/round/begin' && response.ok) add('user_approval', {round:body.round});
      if (began && !response.ok) terminal('failed');
      return response;
    } catch (error) { if (began) terminal('failed'); throw error; }
  };
  function exportRecording() {
    if (!recording) throw new Error('No evaluation recorded yet');
    const copy = JSON.parse(JSON.stringify(recording));
    if (active) copy.elapsed_ms = elapsed();
    return copy;
  }
  download.addEventListener('click', () => {
    const blob = new Blob([JSON.stringify(exportRecording(), null, 2)], {type:'application/json'});
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url; link.download = `council-${recording.case_id}-${Date.now()}.json`; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  window.CouncilEvaluation = {export:exportRecording};
  setInterval(() => { if (active) render(); }, 500); // Display clock only; never schedules agents.
})();
