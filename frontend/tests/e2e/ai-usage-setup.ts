import { execFileSync, spawn, type ChildProcess } from 'node:child_process';
import { mkdirSync, openSync, closeSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import baseSetup from './global-setup';
import { psql } from './support';
import { startAiProvider } from './ai-provider';

const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const backendDir = path.resolve(frontendDir, '../backend');

function requireEnv(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is required for the isolated AI browser suite`);
  return value;
}

async function stop(child: ChildProcess) {
  if (child.exitCode !== null) return;
  child.kill('SIGTERM');
  await Promise.race([
    new Promise<void>(resolve => child.once('exit', () => resolve())),
    new Promise<void>(resolve => setTimeout(() => { if (child.exitCode === null) child.kill('SIGKILL'); resolve(); }, 5000)),
  ]);
}

export default async function setup() {
  const expected = requireEnv('E2E_EXPECTED_DATABASE');
  if (!expected.startsWith('hr_chan_ai_usage_e2e_')) throw new Error('Use a dedicated hr_chan_ai_usage_e2e_ database');
  if (psql('SELECT current_database()') !== expected) throw new Error('Browser database mismatch');
  const api = new URL(requireEnv('E2E_API_URL'));
  if (!['127.0.0.1', 'localhost'].includes(api.hostname) || api.protocol !== 'http:') throw new Error('AI browser API must be local');
  const provider = await startAiProvider(Number(process.env.E2E_AI_PROVIDER_PORT ?? '18119'));
  process.env.BASE_URL = provider.url;
  process.env.API_KEY = 'synthetic-provider-key';
  process.env.MODEL = 'deepseek-flash';
  process.env.LLM_BUDGET_PROFILE = 'deepseek_flash_text';
  process.env.LLM_BUDGET_OUTPUT_CAP = '16384';
  process.env.E2E_AI_PROVIDER_URL = provider.url.replace(/\/v1$/, '');
  const origin = requireEnv('E2E_BASE_URL');
  process.env.CORS_ORIGINS = JSON.stringify([origin]);
  process.env.TRUSTED_ORIGINS = JSON.stringify([origin]);
  const apiEnv = { ...process.env, DATABASE_URL: requireEnv('E2E_DATABASE_URL'),
    JWT_SECRET: requireEnv('E2E_JWT_SECRET'), LIMITER_SECRET: requireEnv('E2E_LIMITER_SECRET'),
    OUTBOX_ENCRYPTION_KEY: requireEnv('E2E_OUTBOX_ENCRYPTION_KEY'), FRONTEND_URL: origin,
    SMTP_HOST: process.env.E2E_SMTP_HOST ?? '127.0.0.1', SMTP_PORT: process.env.E2E_SMTP_PORT ?? '1025',
    COOKIE_SECURE: 'false' };
  const python = process.env.E2E_PYTHON ?? path.join(backendDir, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  const logDir = path.join(frontendDir, 'test-results', 'ai-usage-server');
  mkdirSync(logDir, { recursive: true });
  const fd = openSync(path.join(logDir, 'api.log'), 'a');
  const child = spawn(python, ['-m', 'uvicorn', 'app.main:app', '--host', api.hostname, '--port', api.port], {
    cwd: backendDir, env: apiEnv, stdio: ['ignore', fd, fd],
  });
  closeSync(fd);
  let spawnError: Error | undefined;
  child.on('error', error => { spawnError = error; });
  let stopWorker: (() => void) | void = undefined;
  try {
    const deadline = Date.now() + 30000;
    let ready = false;
    while (Date.now() < deadline) {
      if (spawnError || child.exitCode !== null) throw new Error('Isolated AI API failed to start; inspect test-results/ai-usage-server/api.log');
      try { ready = (await fetch(`${api.origin}/health`)).ok; } catch { ready = false; }
      if (ready) break;
      await new Promise(resolve => setTimeout(resolve, 200));
    }
    if (!ready) throw new Error('Isolated AI API did not become healthy');
    stopWorker = await baseSetup();
    // baseSetup's verified account reset cascades to accounting seed rows.
    // Explicitly reseed this test policy, never seed it from application startup.
    execFileSync(python, ['-c', [
      'import asyncio, os, app.main',
      'from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker',
      'from app.modules.ai_usage.seeds import seed_ai_usage_policy',
      'async def seed():',
      '    engine=create_async_engine(os.environ["DATABASE_URL"])',
      '    try:',
      '        async with async_sessionmaker(engine)() as session:',
      '            await seed_ai_usage_policy(session)',
      '            await session.commit()',
      '    finally: await engine.dispose()',
      'asyncio.run(seed())',
    ].join('\n')], { cwd: backendDir, env: apiEnv, stdio: 'pipe' });
    return async () => { if (stopWorker) stopWorker(); await stop(child); await provider.close(); };
  } catch (error) {
    if (stopWorker) stopWorker();
    await stop(child); await provider.close(); throw error;
  }
}
