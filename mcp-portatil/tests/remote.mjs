import assert from 'node:assert/strict';
import { compactPolicy } from '../remote.mjs';

const github = compactPolicy(true);
function request(name, args) {
  const params = { name, arguments: args };
  github.request({ method: 'tools/call', id: 1, params });
  return params.arguments;
}

assert.deepEqual(request('get_file_contents', { path: 'docs' }), { path: 'docs', fields: ['name', 'type'] });
assert.deepEqual(request('list_commits', { perPage: 3 }), { perPage: 3, fields: ['sha', 'commit'] });
assert.deepEqual(request('list_pull_requests', { compact: false, state: 'open' }), { state: 'open' });
assert.deepEqual(request('list_pull_requests', { fields: ['labels'] }), { fields: ['labels'] });
const write = { branch: 'demo', files: [{ path: 'a', content: 'test' }] };
assert.deepEqual(request('push_files', structuredClone(write)), write);
