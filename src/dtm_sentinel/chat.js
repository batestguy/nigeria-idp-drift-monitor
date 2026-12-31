// All answers use the public page snapshot. No storage or network requests.
(() => {
  const root = document.querySelector('#chat');
  const form = root.querySelector('form');
  const field = form.querySelector('input');
  const log = root.querySelector('.messages');
  const rows = JSON.parse(document.querySelector('#chat-data').textContent);
  const clean = s => s.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const area = r => r.area.replace(/ \([^()]*\)$/, '');
  const states = Array.from(document.querySelectorAll('.directory a'), a => a.firstChild.textContent);
  const fmt = n => n == null ? 'unavailable' : n.toLocaleString('en-US');
  const date = r => r.reporting_date ? new Date(r.reporting_date + 'T00:00:00Z')
    .toLocaleDateString('en-GB', {timeZone:'UTC', day:'numeric', month:'short', year:'numeric'}) : 'undated';
  const describe = r => {
    const pct = r.prev_idps > 0 && r.change != null ?
      ' (' + (100 * r.change / r.prev_idps).toFixed(1) + '%)' : '';
    const change = r.change == null ? 'change unavailable' :
      (r.change > 0 ? '+' : '') + fmt(r.change) + pct;
    return r.area + ' · ' + date(r) + '\nPrevious count ' + fmt(r.prev_idps) +
      ', latest ' + fmt(r.idps) + ', change ' + change + '.';
  };
  let left = 5, previous = [], scope = [], lastTopic = '';
  function answer(question) {
    const q = clean(question);
    const mentions = name => (' ' + q + ' ').includes(' ' + clean(name) + ' ');
    const named = states.filter(name => mentions(name) ||
      (name.startsWith('Federal Capital') && (mentions('fct') || mentions('abuja'))));
    if (/\b(weather|president|capital of|election|sports?|football|write code|poem|recipe)\b/.test(q))
      return ['I can check survey figures and headlines on this dashboard only.', 'brief'];
    const areas = rows.filter(r => mentions(area(r)) && !named.includes(area(r)));
    const global = /\b(overall|nationwide|national|all states|whole queue|across nigeria)\b/.test(q);
    const next = /\b(there|those|them|it|that|its|their|these|same|they|previous|before|when|percentage|percent|why|follow up|how much|how many more|which ones|what about|and the)\b/.test(q) || q.startsWith('and ');
    if (global) { previous = []; scope = []; }
    if (named.length || areas.length) {
      scope = rows.filter(r => areas.includes(r) || named.includes(r.state));
      previous = scope;
    }
    const news = /\b(news|article|journalist|reports in the press|headlines?|stories|publisher|reported by)\b/.test(q)
      || (lastTopic === 'news' && (next || named.length));
    lastTopic = news ? 'news' : 'data';
    if (news) {
      const links = Array.from(document.querySelectorAll('#news li'));
      const stories = links.filter(li => !named.length ||
        named.some(name => clean(li.innerText).includes(clean(name))));
      return [stories.map(li => li.innerText.replace('↗','').trim()).join('\n\n') ||
        'No matching headline is displayed. The news list covers only recent selected reports.', 'news'];
    }
    if (/\b(what is a flag|flagged mean|what does pending|what is a review|why flagged|why was .* flagged|why is .* flagged)\b/.test(q))
      return ['A flag asks a reviewer to check an unusual change. It does not confirm an emergency or a reporting error.', 'guide'];
    if (/\b(why|cause|caused|reason|responsible|explain the rise)\b/.test(q))
      return ['The figures cannot establish a cause. Check whether survey teams covered the same places. Movement and changes in coverage can both affect counts. Headlines alone cannot confirm a link.', 'guide'];
    if (/\b(idp|idps|internally displaced)\b/.test(q) && /\b(meaning|stand for|what are|what is an|define|who are)\b/.test(q))
      return ['Internally displaced people left their homes but remain inside their own country. Here the country is Nigeria.', 'guide'];
    if (/\b(forecast|predict|tomorrow|next year|next month|will happen|future)\b/.test(q))
      return ['This dashboard reports past surveys. It cannot predict future displacement.', 'guide'];
    if (/\b(total|how many|number of)\b/.test(q) && /\b(people|displaced|idps|population)\b/.test(q) && !areas.length && !(next && previous.length === 1))
      return ['The review queue covers selected changes. Adding these counts would not give a reliable population total. Ask about a specific area for its reported count.', 'guide'];
    if (/\b(rounds?|survey dates?|latest surveys?)\b/.test(q) && !named.length && !areas.length && !next)
      return [document.querySelector('.digest ul').innerText, 'rounds'];
    const score = /\bscores?\b/.test(q);
    const rank = /\b(largest|highest|biggest|greatest|most|steepest|top|lowest|smallest)\b/.test(q);
    const rise = /\b(rise|rises|rose|grew|growth|up|increases?|increased|positive|higher|gain|gains)\b/.test(q);
    const fall = /\b(drop|drops|declines?|decreased|decreases?|fell|fall|down|negative|lower|reduction|declined)\b/.test(q);
    if (score && !rank && !named.length && !areas.length && (!next || !previous.length))
      return ['The score compares the change with typical variation in that area. A positive score means a rise and a negative score means a fall. Larger absolute values are more unusual.', 'guide'];
    if (named.length && !scope.length)
      return ['No pending review is listed for ' + named.join(' or ') + '. This does not mean displacement stayed the same.', 'states'];
    if (!rows.length) return ['There are no pending reviews on this page.', 'queue'];
    const explicit = named.length || areas.length;
    let group = explicit ? scope : next && previous.length ? previous : rows;
    if ((rank || rise || fall) && !explicit) group = next && scope.length ? scope : rows;
    if (!explicit && !next && !global) scope = [];
    if (rise !== fall) group = group.filter(r => rise ? r.change > 0 : r.change < 0);
    if (!group.length) return ['No pending change matches that direction in this selection.', 'queue'];
    const countRank = /\b(most|highest)\b/.test(q) && /\b(flags|reviews|pending|alerts)\b/.test(q)
      && !score && !rise && !fall;
    if (rank && !countRank) {
      const value = r => score ? r.score : r.change;
      const metric = r => {
        if (mentions('lowest')) return -value(r);
        if (mentions('smallest')) return -Math.abs(value(r));
        return score && mentions('highest') ? value(r) : Math.abs(value(r));
      };
      group = group.filter(r => value(r) != null).sort((a,b) => metric(b) - metric(a)).slice(0,1);
      if (!group.length) return ['No matching value was reported.', 'queue'];
    }
    if (countRank) {
      const counts = states.map(name => [name, rows.filter(r => r.state === name).length]);
      const peak = Math.max(...counts.map(x => x[1]));
      const leaders = counts.filter(x => x[1] === peak).map(x => x[0]);
      previous = scope = rows.filter(r => leaders.includes(r.state));
      return [leaders.join(', ') + ' — ' + peak + ' pending per state, the highest count.', 'ranked'];
    }
    const overview = /\b(summary|summarize|overview|pending|review|reviews|flags|flagged|states|areas|changes|alerts|queue|how many)\b/.test(q);
    if (!explicit && !rank && !rise && !fall && !overview && !(next && previous.length))
      return ['I can check the displayed surveys, pending areas and headlines. Try “Which states have pending reviews?” or “What changed in Damaturu?”', 'brief'];
    previous = group;
    const names = [...new Set(group.map(r => r.state))];
    if (score) return [group.map(r => r.area + ' · score ' + fmt(r.score)).join('\n'), 'queue'];
    if (group.length <= 3 && (explicit || next || rank))
      return [(group.length > 1 ? group.length + ' pending reviews.\n' : '') +
        group.map(describe).join('\n\n'), 'queue'];
    const places = /\b(states|state)\b/.test(q) ? names : group.map(r => r.area);
    return [group.length + ' pending ' + (group.length === 1 ? 'review' : 'reviews') + ' across ' +
      names.length + (names.length === 1 ? ' state' : ' states') + '.\n' + places.join(', ') + '.', 'queue'];
  }
  const update = () => {
    root.querySelector('.remaining').textContent = left ?
      left + (left === 1 ? ' question left' : ' questions left') : 'Session complete. Reload to ask five more questions.';
    for (const el of root.querySelectorAll('button,input')) el.disabled = !left;
  };
  function ask(text) {
    if (!left || !text.trim()) return;
    const [reply, source] = answer(text);
    const question = document.createElement('p');
    question.className = 'question';
    question.textContent = text;
    const response = document.createElement('p');
    response.textContent = reply;
    const link = document.createElement('a');
    link.href = '#' + source;
    link.textContent = 'View source';
    log.append(question, response, link);
    log.scrollTop = log.scrollHeight;
    field.value = '';
    left--;
    update();
    (left ? field : log).focus({preventScroll:true});
  }
  form.addEventListener('submit', e => { e.preventDefault(); ask(field.value); });
  for (const b of root.querySelectorAll('.prompts button')) b.onclick = () => ask(b.textContent);
  field.value = '';
  update();
  root.querySelector('.conversation').hidden = false;
})();
