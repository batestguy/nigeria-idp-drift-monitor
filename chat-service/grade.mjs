// Checks Amina's answers against questions.json.
//   node chat-service/grade.mjs --live out.json    asks the public service (uses the shared trial)
//   node chat-service/grade.mjs saved.json         grades saved answers again, no calls
import { readFileSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

export const questions = JSON.parse(readFileSync(new URL('./questions.json', import.meta.url)));
const SITE = 'https://batestguy.github.io';
const DATA = SITE + '/nigeria-idp-drift-monitor/chat-context.json';
const CHAT = 'https://dtm-sentinel-journalist.lafiya-pwa.workers.dev/chat';

// Returns the reasons an answer fails. An empty list is a pass.
export function grade(turn, answer) {
  if (typeof answer !== 'string' || !answer.trim()) return ['no answer'];
  const text = answer.replace(/[\u2018\u2019]/g, "'").replace(/[\u2010-\u2015\u2212]/g, '-').trim();
  const hit = pattern => new RegExp(pattern, 'i').test(text);
  return [
    ...turn.must.filter(p => !hit(p)).map(p => 'missing: ' + p),
    ...(turn.must_not ?? []).filter(hit).map(p => 'should not say: ' + p),
    ...(/[*#]{2}|\]\(/.test(text) ? ['uses formatting'] : [])
  ];
}

export function summary(answers) {
  const results = questions.cases.map(item => {
    const problems = item.turns.flatMap((turn, i) =>
      grade(turn, answers[item.id]?.[i]).map(p => `turn ${i + 1}: ${p}`));
    return {id: item.id, critical: item.critical, passed: problems.length === 0, problems};
  });
  const share = list => `${list.filter(r => r.passed).length}/${list.length}`;
  return {passed: share(results), critical_passed: share(results.filter(r => r.critical)), results};
}

async function live() {
  const snapshot = await (await fetch(DATA)).json();
  for (const [series, round] of Object.entries(questions.valid_for))
    if (snapshot.rounds[series]?.round !== round)
      throw new Error(`questions.json was written for ${series} round ${round}; update it first`);
  const answers = {};
  for (const item of questions.cases) {
    const session = crypto.randomUUID(), messages = [];
    answers[item.id] = [];
    for (const turn of item.turns) {
      messages.push({role: 'user', content: turn.ask});
      const response = await fetch(CHAT, {
        method: 'POST', headers: {'Content-Type': 'application/json', Origin: SITE},
        body: JSON.stringify({session, messages}), signal: AbortSignal.timeout(45000)
      });
      const data = await response.json();
      answers[item.id].push(data.answer ?? null);
      if (!data.answer) { console.error(item.id, response.status, data.error); break; }
      messages.push({role: 'assistant', content: data.answer});
    }
  }
  return {asked_at: new Date().toISOString(), rounds: snapshot.rounds, news: snapshot.news, answers};
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [mode, file] = process.argv[2] === '--live' ? ['live', process.argv[3]] : ['saved', process.argv[2]];
  const run = mode === 'live' ? await live() : JSON.parse(readFileSync(file));
  const graded = {...run, ...summary(run.answers)};
  if (mode === 'live') writeFileSync(file, JSON.stringify(graded, null, 2) + '\n');
  console.log(JSON.stringify({passed: graded.passed, critical_passed: graded.critical_passed,
    failures: graded.results.filter(r => !r.passed)}, null, 2));
  process.exitCode = graded.results.every(r => r.passed) ? 0 : 1;
}
