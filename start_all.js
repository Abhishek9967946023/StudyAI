/**
 * =============================================================================
 * StudyAI — Unified Multi-Process Application Runner (start_all.js)
 * =============================================================================
 * Starts the Django backend and Vite React frontend concurrently with:
 * - Automatic .env creation & persistent local DJANGO_SECRET_KEY provisioning
 * - Automatic virtual environment resolution (.venv / backend/venv)
 * - Automatic port conflict detection (reuses healthy StudyAI backend or
 *   selects free ports cleanly for both backend and Vite frontend)
 * - Database migration check before serving
 * - Health probing for both backend and frontend before launching browser
 * - Unified graceful shutdown on Ctrl+C / SIGTERM
 * =============================================================================
 */

import { spawn, spawnSync, execSync } from 'child_process';
import crypto from 'crypto';
import net from 'net';
import path from 'path';
import fs from 'fs';
import http from 'http';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const isBackendOnly = process.argv.includes('--backend-only');
const isFrontendOnly = process.argv.includes('--frontend-only');
const noBrowser = process.argv.includes('--no-browser');

const INITIAL_BACKEND_PORT = parseInt(process.env.BACKEND_PORT || process.env.PORT || '8000', 10);
const BACKEND_HOST = process.env.BACKEND_HOST || '127.0.0.1';
const INITIAL_FRONTEND_PORT = parseInt(process.env.FRONTEND_PORT || process.env.VITE_PORT || '5173', 10);
const FRONTEND_HOST = process.env.FRONTEND_HOST || process.env.VITE_HOST || '127.0.0.1';

function openBrowser(url) {
  if (noBrowser) return;
  try {
    if (process.platform === 'win32') {
      execSync(`start "" "${url}"`, { stdio: 'ignore' });
    } else if (process.platform === 'darwin') {
      execSync(`open "${url}"`, { stdio: 'ignore' });
    } else {
      execSync(`xdg-open "${url}"`, { stdio: 'ignore' });
    }
  } catch {
    // Non-fatal if OS browser opener is unavailable
  }
}

function ensureEnvSecretKey() {
  const envPath = path.join(__dirname, '.env');
  const examplePath = path.join(__dirname, '.env.example');

  if (!fs.existsSync(envPath) && fs.existsSync(examplePath)) {
    try {
      fs.copyFileSync(examplePath, envPath);
    } catch {
      return;
    }
  }

  if (fs.existsSync(envPath)) {
    try {
      let content = fs.readFileSync(envPath, 'utf-8');
      const hasValidKey = /^DJANGO_SECRET_KEY=.{32,}/m.test(content) && !content.includes('studyai-change-this');
      if (!hasValidKey) {
        const lines = content.split(/\r?\n/).filter((line) => !line.startsWith('DJANGO_SECRET_KEY='));
        const newSecret = crypto.randomBytes(48).toString('base64url');
        lines.push(`DJANGO_SECRET_KEY=${newSecret}`);
        fs.writeFileSync(envPath, lines.join('\n').trim() + '\n', 'utf-8');
      }
    } catch {
      // Non-fatal
    }
  }
}

function isPortAvailable(port, host = '127.0.0.1') {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.unref();
    server.on('error', () => resolve(false));
    server.listen({ port, host: host === '0.0.0.0' ? '127.0.0.1' : host }, () => {
      server.close(() => resolve(true));
    });
  });
}

async function findAvailablePort(startPort, host = '127.0.0.1', maxOffset = 20) {
  for (let offset = 0; offset <= maxOffset; offset++) {
    const candidate = startPort + offset;
    if (await isPortAvailable(candidate, host)) {
      return candidate;
    }
  }
  return startPort;
}

function pingHttp(url, timeoutMs = 3000) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout: timeoutMs }, (res) => {
      let body = '';
      res.on('data', (chunk) => { body += chunk; });
      res.on('end', () => {
        resolve({ ok: res.statusCode === 200, statusCode: res.statusCode, body });
      });
    });
    req.on('error', () => resolve({ ok: false, statusCode: 0, body: '' }));
    req.on('timeout', () => {
      req.destroy();
      resolve({ ok: false, statusCode: 0, body: '' });
    });
  });
}

async function pingBackend(host, port, timeoutMs = 3000) {
  const probeHost = host === '0.0.0.0' ? '127.0.0.1' : host;
  const res = await pingHttp(`http://${probeHost}:${port}/api/health/`, timeoutMs);
  if (!res.ok) return false;
  try {
    const parsed = JSON.parse(res.body);
    return Boolean(parsed && (parsed.system?.includes('StudyAI') || parsed.backend === 'healthy'));
  } catch {
    return false;
  }
}

function getPythonExecutable() {
  const candidates = [
    path.join(__dirname, '.venv', 'Scripts', 'python.exe'),
    path.join(__dirname, '.venv', 'bin', 'python'),
    path.join(__dirname, 'backend', 'venv', 'Scripts', 'python.exe'),
    path.join(__dirname, 'backend', 'venv', 'bin', 'python'),
    path.join(__dirname, 'venv', 'Scripts', 'python.exe'),
    path.join(__dirname, 'venv', 'bin', 'python'),
    'python',
    'python3',
    'py'
  ];

  for (const candidate of candidates) {
    if (fs.existsSync(candidate) || !path.isAbsolute(candidate)) {
      try {
        const res = spawnSync(candidate, ['-c', 'import django; print("ok")'], { stdio: 'pipe' });
        if (res.status === 0) {
          return { path: candidate, ok: true };
        }
      } catch {
        // Not a working Django python
      }
    }
  }

  for (const c of candidates) {
    if (fs.existsSync(c)) return { path: c, ok: false };
  }
  return { path: 'python', ok: false };
}

ensureEnvSecretKey();
const pyResolved = getPythonExecutable();
const pythonExe = pyResolved.path;
const backendDir = path.join(__dirname, 'backend');
const frontendDir = fs.existsSync(path.join(__dirname, 'frontend')) ? path.join(__dirname, 'frontend') : __dirname;

const children = [];

function cleanup() {
  if (children.length > 0) {
    console.log('\n[StudyAI] Shutting down processes cleanly...');
  }
  for (const child of children) {
    try {
      if (process.platform === 'win32') {
        execSync(`taskkill /pid ${child.pid} /T /F`, { stdio: 'ignore' });
      } else {
        child.kill('SIGINT');
      }
    } catch {
      // Process might already have stopped
    }
  }
  process.exit(0);
}

process.on('SIGINT', cleanup);
process.on('SIGTERM', cleanup);

async function main() {
  let activeBackendPort = INITIAL_BACKEND_PORT;
  const probeBackendHost = BACKEND_HOST === '0.0.0.0' ? '127.0.0.1' : BACKEND_HOST;
  const displayBackendHost = BACKEND_HOST === '0.0.0.0' ? 'localhost' : BACKEND_HOST;

  console.log('================================================================');
  console.log('  StudyAI — AI Study Analyzer & Personalized Exam Generator');
  console.log('================================================================');
  console.log(`[Runtime] Python executable: ${pythonExe}`);
  console.log(`[Runtime] Backend root:      ${backendDir}`);
  console.log(`[Runtime] Frontend root:     ${frontendDir}`);

  if (!isFrontendOnly) {
    if (!pyResolved.ok) {
      console.error('\x1b[31m[ERROR] Django is not installed in the resolved Python environment.\x1b[0m');
      console.error('Please run setup_studyai.bat (Windows) or ./setup_studyai.sh (Linux/macOS) first.\n');
      process.exit(1);
    }

    // Check if backend port is free or already running a healthy StudyAI backend
    const backendPortFree = await isPortAvailable(INITIAL_BACKEND_PORT, BACKEND_HOST);
    let reusingExistingBackend = false;

    if (!backendPortFree) {
      const existingHealthy = await pingBackend(BACKEND_HOST, INITIAL_BACKEND_PORT, 3000);
      if (existingHealthy) {
        reusingExistingBackend = true;
        console.log(`[OK] Reusing active StudyAI backend already running on http://${displayBackendHost}:${activeBackendPort}/`);
      } else {
        activeBackendPort = await findAvailablePort(INITIAL_BACKEND_PORT + 1, BACKEND_HOST);
        console.log(`[Notice] Port ${INITIAL_BACKEND_PORT} is busy; binding StudyAI backend cleanly to port ${activeBackendPort}.`);
      }
    }

    if (!reusingExistingBackend) {
      console.log('[1/2] Checking database migrations...');
      try {
        execSync(`"${pythonExe}" manage.py migrate --noinput`, {
          cwd: backendDir,
          stdio: 'inherit'
        });
        console.log('[1/2] Database ready.');
      } catch {
        console.warn('[WARNING] Migration returned a notice; continuing startup...');
      }

      const backendBind = `${BACKEND_HOST}:${activeBackendPort}`;
      console.log(`[2/2] Launching Django backend on http://${backendBind} ...`);
      const backendProc = spawn(pythonExe, ['manage.py', 'runserver', backendBind], {
        cwd: backendDir,
        stdio: ['pipe', 'inherit', 'inherit']
      });
      children.push(backendProc);

      let backendExitedEarly = false;
      backendProc.on('error', (err) => {
        backendExitedEarly = true;
        console.error('[Backend Error] Failed to start Django:', err.message);
      });
      backendProc.on('exit', (code) => {
        if (code !== 0 && code !== null) {
          backendExitedEarly = true;
          console.error(`[Backend] Django server exited with code ${code}`);
        }
      });

      let healthy = false;
      for (let i = 0; i < 20 && !backendExitedEarly; i++) {
        await new Promise((r) => setTimeout(r, 600));
        healthy = await pingBackend(BACKEND_HOST, activeBackendPort, 3000);
        if (healthy) break;
      }

      if (healthy) {
        console.log('================================================================');
        console.log(`  \x1b[32m✔ Django Backend is ONLINE\x1b[0m at http://${displayBackendHost}:${activeBackendPort}/`);
        console.log(`  \x1b[32m✔ API Health Check:\x1b[0m http://${displayBackendHost}:${activeBackendPort}/api/health/`);
        console.log('================================================================');
      } else if (!backendExitedEarly) {
        console.warn(`[Notice] Backend started; continuing startup at http://${displayBackendHost}:${activeBackendPort}/`);
      }
    }
  }

  if (!isBackendOnly) {
    const viteBin = path.join(frontendDir, 'node_modules', 'vite', 'bin', 'vite.js');
    if (!fs.existsSync(viteBin)) {
      console.log('[Notice] Frontend dependencies missing; running npm install automatically...');
      const npmCmd = process.platform === 'win32' ? 'npm.cmd' : 'npm';
      const installRes = spawnSync(npmCmd, ['install', '--no-audit', '--no-fund'], {
        cwd: frontendDir,
        stdio: 'inherit',
        shell: process.platform === 'win32'
      });
      if (installRes.status !== 0) {
        console.error('[Frontend Error] Could not install frontend dependencies.');
        cleanup();
        return;
      }
    }

    const activeFrontendPort = await findAvailablePort(INITIAL_FRONTEND_PORT, FRONTEND_HOST);
    if (activeFrontendPort !== INITIAL_FRONTEND_PORT) {
      console.log(`[Notice] Port ${INITIAL_FRONTEND_PORT} is busy; launching React frontend on port ${activeFrontendPort}.`);
    }

    const backendTargetUrl = `http://${probeBackendHost}:${activeBackendPort}`;
    const frontendEnv = {
      ...process.env,
      VITE_PORT: String(activeFrontendPort),
      VITE_HOST: FRONTEND_HOST,
      VITE_API_BASE_URL: backendTargetUrl
    };

    const viteProc = spawn(
      process.execPath,
      [viteBin, '--host', FRONTEND_HOST, '--port', String(activeFrontendPort), '--strictPort'],
      {
        cwd: frontendDir,
        env: frontendEnv,
        stdio: 'inherit'
      }
    );
    children.push(viteProc);

    viteProc.on('error', (err) => {
      console.error('[Frontend Error] Failed to start Vite:', err.message);
    });

    viteProc.on('exit', (code) => {
      if (code !== 0 && code !== null) {
        console.error(`[Frontend] Vite server exited with code ${code}`);
      }
    });

    const probeFrontendHost = FRONTEND_HOST === '0.0.0.0' ? '127.0.0.1' : FRONTEND_HOST;
    const displayFrontendHost = FRONTEND_HOST === '0.0.0.0' ? 'localhost' : FRONTEND_HOST;
    const browserUrl = `http://${displayFrontendHost}:${activeFrontendPort}/`;

    let frontendReady = false;
    for (let i = 0; i < 25; i++) {
      await new Promise((r) => setTimeout(r, 400));
      const res = await pingHttp(`http://${probeFrontendHost}:${activeFrontendPort}/`, 1000);
      if (res.ok) {
        frontendReady = true;
        break;
      }
    }

    console.log('\n================================================================');
    console.log(frontendReady ? '  \x1b[32m🚀 StudyAI IS LIVE!\x1b[0m' : '  \x1b[33m⚠ StudyAI Frontend is starting...\x1b[0m');
    console.log(`  \x1b[36m👉 Web App URL:       ${browserUrl}\x1b[0m`);
    console.log(`  \x1b[90mBackend Proxy Target: ${backendTargetUrl}\x1b[0m`);
    console.log('================================================================\n');
    openBrowser(browserUrl);
  }
}

main().catch((err) => {
  console.error('[Fatal Error]', err);
  cleanup();
});
