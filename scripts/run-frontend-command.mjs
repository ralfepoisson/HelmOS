#!/usr/bin/env node

import { spawn } from 'node:child_process';

const separator = process.argv.indexOf('--');
const options = separator >= 0 ? process.argv.slice(2, separator) : [];
const command = separator >= 0 ? process.argv.slice(separator + 1) : [];
const modeOption = options.find((option) => option.startsWith('--mode='));
const mode = modeOption?.slice('--mode='.length);
if (!['test', 'build'].includes(mode) || command.length === 0) {
  console.error('usage: run-frontend-command.mjs --mode=test|build -- command [args...]');
  process.exit(2);
}

const graceMs = Number.parseInt(process.env.HELMOS_FRONTEND_EXIT_GRACE_MS ?? '5000', 10);
const timeoutMs = Number.parseInt(process.env.HELMOS_FRONTEND_COMMAND_TIMEOUT_MS ?? '600000', 10);
if (!Number.isSafeInteger(graceMs) || graceMs < 0 || !Number.isSafeInteger(timeoutMs) || timeoutMs < 1) {
  console.error('frontend command grace and timeout values must be non-negative integer milliseconds');
  process.exit(2);
}

let output = '';
let terminalPass = false;
let forcedAfterPass = false;
let graceTimer;

const child = spawn(command[0], command.slice(1), {
  detached: process.platform !== 'win32',
  env: { ...process.env, CI: 'true', NG_CLI_ANALYTICS: 'false' },
  stdio: ['ignore', 'pipe', 'pipe'],
});

function terminateChild(signal) {
  if (child.exitCode !== null || child.signalCode !== null) return;
  try {
    if (process.platform === 'win32') child.kill(signal);
    else process.kill(-child.pid, signal);
  } catch (error) {
    if (error.code !== 'ESRCH') throw error;
  }
}

function hasTerminalSuccess() {
  if (mode === 'test') {
    return /Test Files\s+\d+ passed(?:\s+\(\d+\))?/.test(output)
      && /Tests\s+\d+ passed(?:\s+\(\d+\))?/.test(output)
      && !/(?:Test Files|Tests)\s+[^\n]*\bfailed\b/.test(output);
  }
  return /Application bundle generation complete[.]/.test(output)
    && /Output location:/.test(output)
    && !/\bERROR\b/.test(output);
}

function inspectTerminalSummary() {
  if (terminalPass || !hasTerminalSuccess()) return;
  terminalPass = true;
  graceTimer = setTimeout(() => {
    forcedAfterPass = true;
    console.error(`frontend ${mode} process remained open after its success marker; terminating it after ${graceMs}ms grace`);
    terminateChild('SIGTERM');
    setTimeout(() => terminateChild('SIGKILL'), 2000).unref();
  }, graceMs);
}

for (const [stream, destination] of [[child.stdout, process.stdout], [child.stderr, process.stderr]]) {
  stream.on('data', (chunk) => {
    destination.write(chunk);
    output = `${output}${chunk}`.slice(-65536);
    inspectTerminalSummary();
  });
}

const timeout = setTimeout(() => {
  console.error(`frontend ${mode} command exceeded ${timeoutMs}ms`);
  terminateChild('SIGTERM');
  setTimeout(() => terminateChild('SIGKILL'), 2000).unref();
}, timeoutMs);

child.on('error', (error) => {
  clearTimeout(timeout);
  clearTimeout(graceTimer);
  console.error(`failed to start frontend ${mode} command: ${error.message}`);
  process.exitCode = 1;
});

child.on('exit', (code, signal) => {
  clearTimeout(timeout);
  clearTimeout(graceTimer);
  if (code === 0 || (forcedAfterPass && terminalPass && signal === 'SIGTERM')) process.exitCode = 0;
  else {
    console.error(`frontend ${mode} command did not exit successfully (code=${code}, signal=${signal})`);
    process.exitCode = code ?? 1;
  }
});
