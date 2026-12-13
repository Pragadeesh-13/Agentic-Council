/* Evaluator-operated browser controls; all live requests still originate in the app UI. */
(() => {
  const beginButton = () => [...document.querySelectorAll('.begin-round-btn')].find(e => /^Begin (?:next )?round/.test(e.textContent) && !e.disabled);
  window.EvalOperator = {
    start(id, pass) {
      window.__evalWatchEnabled = true;
      window.__evalStopReason = null;
      window.__evalStopRequested = false;
      document.querySelector('#new-sim-btn')?.click();
      document.querySelector('#eval-case').value = id;
      document.querySelector('#eval-trial').value = pass;
      document.querySelector('#eval-load').click();
      for (const [id,value] of [['model-input','qwen3.5-0.8b-mlx'],['base-url-input','http://localhost:1234/v1']]) {
        const field = document.getElementById(id); field.value = value;
        field.dispatchEvent(new Event('input',{bubbles:true})); field.dispatchEvent(new Event('change',{bubbles:true}));
      }
      document.querySelector('#fetch-next').click();
      [...document.querySelectorAll('button')].find(e=>e.textContent.includes('Session & Council'))?.click();
      return {started:id, pass};
    },
    state() {
      let recording; try { recording = window.CouncilEvaluation.export(); } catch { return {state:'idle'}; }
      if (recording.outcome !== 'incomplete') {
        window.__evalWatchEnabled = false;
        if (window.__evalStopReason) recording.evaluator_stop = window.__evalStopReason;
        return {state:'terminal',recording};
      }
      let pause = 0; const ready = new Map();
      for (const event of recording.events) {
        if (event.name === 'round_ready') ready.set(event.data.round,event.t_ms);
        if (event.name === 'user_approval_requested' && ready.has(event.data.round)) {
          pause += event.t_ms-ready.get(event.data.round); ready.delete(event.data.round);
        }
      }
      for (const time of ready.values()) pause += recording.elapsed_ms-time;
      const active = recording.elapsed_ms-pause;
      if (active > 120000) {
        if (!window.__evalStopRequested) {
          window.__evalStopRequested = true;
          window.__evalStopReason = {reason:'Active-time observation cap',active_ms:active};
          document.querySelector('#stop-sim-btn').click();
        }
        return {state:'stopping',case:recording.case_id,active_ms:active};
      }
      const button = beginButton();
      if (button) return {state:'ready',label:button.textContent,case:recording.case_id,active_ms:active};
      return {state:'running',case:recording.case_id,active_ms:Math.round(active),agents:recording.events.filter(e=>e.name==='agent').length};
    },
    wait(ms=8000) { return new Promise(resolve => {
      let done=false;
      const finish=()=>{if(done)return;done=true;observer.disconnect();clearTimeout(timer);resolve(this.state());};
      const observer = new MutationObserver(()=>{const s=this.state();if(s.state==='ready'||s.state==='terminal')finish();});
      const timer=setTimeout(finish,ms);
      observer.observe(document.querySelector('#evaluation-panel'),{subtree:true,childList:true,characterData:true});
      const s=this.state();if(s.state==='ready'||s.state==='terminal')finish();
    }); },
    advance() { const button=beginButton(); if(!button)return {clicked:false};const label=button.textContent;button.click();return {clicked:true,label}; }
  };
  clearInterval(window.__evalWatchdog);
  window.__evalWatchdog = setInterval(() => {
    if (window.__evalWatchEnabled) window.EvalOperator.state();
  }, 1000);
  return {operator:'ready'};
})();
