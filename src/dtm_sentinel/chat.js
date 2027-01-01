// Full five-turn history lives only in this page's memory.
(() => {
  const root = document.querySelector('#chat');
  const form = root.querySelector('form');
  const field = form.querySelector('input');
  const log = root.querySelector('.messages');
  const status = root.querySelector('.remaining');
  const endpoint = 'https://dtm-sentinel-journalist.lafiya-pwa.workers.dev/chat';
  const messages = [];
  let session = crypto.randomUUID();
  let waiting = false;
  let closed = false;
  const update = text => {
    status.textContent = text;
    field.disabled = waiting || closed;
    form.querySelector('button').disabled = waiting || closed;
  };
  function add(role, text) {
    const item = document.createElement('p');
    item.className = role;
    item.textContent = text;
    item.setAttribute('aria-label', (role === 'question' ? 'You' : 'Amina') + ': ' + text);
    log.append(item);
    log.scrollTop = log.scrollHeight;
  }
  function reset() {
    messages.length = 0;
    log.replaceChildren();
    field.value = '';
    session = crypto.randomUUID();
    waiting = closed = false;
    update('5 questions available, including follow-ups.');
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const text = field.value.trim();
    if (!text || waiting || closed || messages.length >= 10) return;
    const current = session;
    messages.push({role:'user', content:text});
    add('question', text);
    field.value = '';
    waiting = true;
    update('Amina is reviewing the figures…');
    try {
      const response = await fetch(endpoint, {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({session, messages}), credentials:'omit',
        referrerPolicy:'no-referrer', signal:AbortSignal.timeout(45000)
      });
      const data = await response.json();
      if (session !== current) return;
      if (!response.ok || typeof data.answer !== 'string') {
        closed = true;
        const errors = {
          budget:'The shared trial allowance has been used. The survey reports remain available.',
          today:'Today\u2019s shared conversations have all been used. Please try again tomorrow.',
          visitor:'You have reached today\u2019s limit of two conversations. Please try again tomorrow.',
          session:'This conversation has ended. Reload the page to start again.',
          size:'This conversation is too long to send. Reload to start a shorter conversation.'
        };
        update(errors[data.error] || 'Amina is unavailable. Reload to start a new chat later.');
        return;
      }
      messages.push({role:'assistant', content:data.answer});
      add('answer', data.answer);
      waiting = false;
      const left = 5 - messages.length / 2;
      closed = left === 0;
      field.placeholder = 'Ask a follow-up';
      update(left ? left + (left === 1 ? ' question left' : ' questions left') :
        'You have asked five questions. Reload to begin a new conversation.');
      (closed ? log : field).focus({preventScroll:true});
    } catch {
      if (session !== current) return;
      closed = true;
      update('The connection was interrupted. Reload to start a new conversation.');
    }
  });
  reset();
  window.addEventListener('pageshow', e => { if (e.persisted) reset(); });
  root.querySelector('.conversation').hidden = false;
})();
