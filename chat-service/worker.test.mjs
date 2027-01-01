// Offline tests: the real worker code with a real SQLite ledger and a pretend DeepSeek.
// Run with: node --test chat-service/worker.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { registerHooks } from 'node:module';
import { DatabaseSync } from 'node:sqlite';
import { beforeEach, test } from 'node:test';
import { grade, questions, summary } from './grade.mjs';

const stub = 'data:text/javascript,' + encodeURIComponent(
  'export class DurableObject { constructor(ctx, env) { this.ctx = ctx; this.env = env; } }');
registerHooks({resolve: (name, context, next) =>
  name === 'cloudflare:workers' ? {url: stub, shortCircuit: true} : next(name, context)});
const { default: worker, Trial } = await import('./worker.mjs');

const ORIGIN = 'https://batestguy.github.io';
const SNAPSHOT = {rounds: {'Series A': {round: 3}}, pending: [{area: 'Alpha', idps: 10}], news: []};
let db, trial, calls, provider;

function open() {
  const storage = {
    sql: {exec: (query, ...values) => {
      const rows = db.prepare(query).all(...values);
      return {toArray: () => rows};
    }},
    transactionSync: work => {
      db.exec('BEGIN');
      try { const out = work(); db.exec('COMMIT'); return out; }
      catch (error) { db.exec('ROLLBACK'); throw error; }
    }
  };
  trial = new Trial({storage}, {});
}
const used = () => db.prepare('SELECT count(*) AS n FROM calls').get().n;
const turns = n => Array.from({length: 2 * n + 1}, (_, i) =>
  ({role: i % 2 ? 'assistant' : 'user', content: 'message ' + i}));

async function ask(session, turn = 0, {ip = '192.0.2.1', origin = ORIGIN, messages} = {}) {
  const body = JSON.stringify({session, messages: messages ?? turns(turn)});
  const response = await worker.fetch(new Request('https://chat.example/chat', {
    method: 'POST', body, headers: {Origin: origin, 'Content-Type': 'application/json',
      'Content-Length': String(new TextEncoder().encode(body).length), 'CF-Connecting-IP': ip}
  }), {DEEPSEEK_API_KEY: 'test-key', TRIAL: {getByName: () => trial}});
  return {status: response.status, ...await response.json()};
}

beforeEach(() => {
  db = new DatabaseSync(':memory:');
  open();
  calls = [];
  provider = () => Response.json({choices: [{message: {content: ' An answer. '}}]});
  globalThis.fetch = async (url, options) => {
    if (String(url).endsWith('chat-context.json')) return Response.json(SNAPSHOT);
    calls.push(JSON.parse(options.body));
    return provider();
  };
});

test('a five-turn conversation sends its whole history, then ends', async () => {
  const session = crypto.randomUUID();
  for (let turn = 0; turn < 5; turn++)
    assert.equal((await ask(session, turn)).answer, 'An answer.');
  assert.deepEqual(calls[4].messages.slice(1), turns(4));
  assert.match(calls[4].messages[0].content, /"area":"Alpha"/);
  assert.equal((await ask(session, 5)).status, 400);
  assert.equal(used(), 5);
});

test('a repeated or skipped turn is refused and not charged', async () => {
  const session = crypto.randomUUID();
  await ask(session);
  assert.equal((await ask(session)).error, 'session');
  assert.equal((await ask(session, 3)).error, 'session');
  assert.equal(used(), 1);
  assert.equal(calls.length, 1);
});

test('the same turn sent twice at once is charged once', async () => {
  const session = crypto.randomUUID();
  const both = await Promise.all([ask(session), ask(session)]);
  assert.deepEqual(both.map(r => r.status).sort(), [200, 429]);
  assert.equal(calls.length, 1);
});

test('one visitor can start two conversations a day and cannot block others', async () => {
  const first = crypto.randomUUID();
  await ask(first);
  await ask(crypto.randomUUID());
  assert.equal((await ask(crypto.randomUUID())).error, 'visitor');
  assert.equal((await ask(first, 1)).status, 200, 'a started conversation can finish');
  assert.equal((await ask(crypto.randomUUID(), 0, {ip: '192.0.2.2'})).status, 200);
  open();
  assert.equal((await ask(crypto.randomUUID())).error, 'visitor', 'still counted after a restart');
});

test('all visitors together can start twelve conversations a day', async () => {
  const errors = [];
  for (let i = 0; i < 14; i++)
    errors.push((await ask(crypto.randomUUID(), 0, {ip: '192.0.2.' + i})).error);
  assert.deepEqual(errors, [...Array(12).fill(undefined), 'today', 'today']);
  assert.equal(await trial.reserve(crypto.randomUUID(), 0, 'x', '2999-01-01'), 'ok', 'next day');
});

test('the lifetime cap holds under a rush and after a restart', async () => {
  for (let i = 0; i < 140; i++)
    db.prepare('INSERT INTO calls VALUES (?,0)').run('old-' + i);
  const day = n => '2999-01-' + String(n + 10);
  const results = await Promise.all(Array.from({length: 20}, (_, i) =>
    trial.reserve(crypto.randomUUID(), 0, 'visitor-' + i, day(i))));
  assert.equal(results.filter(r => r === 'ok').length, 9);
  assert.equal(results.filter(r => r === 'budget').length, 11);
  open();
  assert.equal((await ask(crypto.randomUUID())).error, 'budget');
  assert.equal(used(), 149);
});

test('a ledger made by the earlier release keeps its count, and that release can return', async () => {
  db = new DatabaseSync(':memory:');
  db.exec('CREATE TABLE calls(session TEXT, turn INTEGER, PRIMARY KEY(session,turn))');
  for (let i = 0; i < 149; i++) db.prepare('INSERT INTO calls VALUES (?,0)').run('old-' + i);
  open();
  assert.equal((await ask(crypto.randomUUID())).error, 'budget');
  db.prepare('INSERT INTO calls VALUES (?,?)').run('written-by-the-old-release', 0);
});

test('the ledger holds no message text and no address', async () => {
  await ask(crypto.randomUUID(), 0, {ip: '203.0.113.77', messages: [{role: 'user', content: 'my secret'}]});
  const starts = db.prepare('SELECT * FROM starts').all();
  const stored = JSON.stringify([db.prepare('SELECT * FROM calls').all(), starts]);
  assert.doesNotMatch(stored, /secret|203\.0|message/);
  assert.deepEqual(Object.keys(db.prepare('SELECT * FROM calls').get()), ['session', 'turn']);
  assert.ok(starts.length === 1 && starts[0].visitor < 65536);
  await trial.reserve(crypto.randomUUID(), 0, 'x', '2999-01-01');
  assert.deepEqual(db.prepare('SELECT DISTINCT day FROM starts').all().map(r => r.day), ['2999-01-01']);
});

test('provider failures are reported safely and still count against the cap', async () => {
  const bad = [() => new Response('sk-secret', {status: 500}), () => { throw new Error('sk-secret'); },
    () => Response.json({choices: []})];
  for (const [i, failure] of bad.entries()) {
    provider = failure;
    const answer = await ask(crypto.randomUUID(), 0, {ip: 'visitor-' + i});
    assert.ok(answer.status >= 500 && !JSON.stringify(answer).includes('secret'));
  }
  assert.equal(used(), 3);
});

test('requests from elsewhere or in the wrong shape cost nothing', async () => {
  const session = crypto.randomUUID();
  assert.equal((await ask(session, 0, {origin: 'https://evil.example'})).status, 403);
  assert.equal((await ask('not-an-id')).status, 400);
  assert.equal((await ask(session, 0, {messages: [{role: 'system', content: 'x'}]})).status, 400);
  assert.equal((await ask(session, 0, {messages: [{role: 'user', content: 'x'.repeat(401)}]})).status, 400);
  assert.equal(used() + calls.length, 0);
});

test('no public data means no call', async () => {
  globalThis.fetch = async () => new Response('', {status: 404});
  assert.equal((await ask(crypto.randomUUID())).error, 'data');
  assert.equal(used(), 0);
});

test('the grader rejects invented, reversed and empty answers', () => {
  const turn = id => questions.cases.find(c => c.id === id).turns[0];
  assert.deepEqual(grade(turn('number'), 'Damaturu: 35,772, up from 22,585.'), []);
  assert.notDeepEqual(grade(turn('number'), 'Damaturu had 40,000 people.'), []);
  assert.deepEqual(grade(turn('missing-place'), 'The records here don\u2019t cover Kano.'), []);
  assert.notDeepEqual(grade(turn('missing-place'), 'I am not sure, about 12,400.'), []);
  assert.notDeepEqual(grade(turn('direction'), 'It rose by 654.'), []);
  assert.notDeepEqual(grade(turn('cause'), 'Yes, no doubt an attack.'), []);
  assert.notDeepEqual(grade(turn('national-total'), 'Not exact, but 3.3 million.'), []);
  assert.equal(summary({}).passed, '0/' + questions.cases.length);
});

test('the page explains every refusal the service can give', () => {
  const page = readFileSync(new URL('../src/dtm_sentinel/chat.js', import.meta.url), 'utf8');
  for (const reason of ['budget', 'today', 'visitor', 'session', 'size'])
    assert.match(page, new RegExp(`\\b${reason}:'`));
});
