import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

function parseDotEnv(filePath) {
  if (!fs.existsSync(filePath)) return {};
  const result = {};
  const content = fs.readFileSync(filePath, 'utf-8');
  for (const rawLine of content.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#')) continue;
    const eqIndex = line.indexOf('=');
    if (eqIndex <= 0) continue;
    const key = line.slice(0, eqIndex).trim();
    let value = line.slice(eqIndex + 1).trim();
    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      value = value.slice(1, -1);
    }
    result[key] = value;
  }
  return result;
}

function loadProxyConfig() {
  const envPath = path.resolve(__dirname, '..', 'signing-security', '.env');
  const env = parseDotEnv(envPath);
  const signingHost = env.APP_HOST || '127.0.0.1';
  const signingPort = env.APP_PORT || '8003';
  const signingUrl = process.env.SIGNING_BACKEND_URL || `http://${signingHost}:${signingPort}`;
  const docgenUrl = process.env.DOCGEN_BACKEND_URL || 'http://127.0.0.1:8002';
  const apiKey = process.env.INTERNAL_API_KEY || env.INTERNAL_API_KEY || '';
  return { signingUrl, docgenUrl, apiKey };
}

function b24ProxyPlugin() {
  return {
    name: 'b24-docsign-proxy',
    configureServer(server) {
      server.middlewares.use('/docgen', (req, res) => {
        const { docgenUrl } = loadProxyConfig();
        const targetUrl = new URL(req.url || '/', docgenUrl);
        const headers = {};
        for (const name of ['content-type', 'content-length', 'accept']) {
          if (req.headers[name]) {
            headers[name] = req.headers[name];
          }
        }
        const proxyReq = http.request(
          {
            protocol: targetUrl.protocol,
            hostname: targetUrl.hostname,
            port: targetUrl.port || 80,
            method: req.method,
            path: `${targetUrl.pathname}${targetUrl.search}`,
            headers,
          },
          (proxyRes) => {
            res.writeHead(proxyRes.statusCode || 502, proxyRes.headers);
            proxyRes.pipe(res);
          }
        );

        proxyReq.on('error', () => {
          if (!res.headersSent) {
            res.writeHead(502, { 'Content-Type': 'application/json; charset=utf-8' });
            res.end(
              JSON.stringify({
                detail: `Сервис генерации документов недоступен (${docgenUrl}).`,
              })
            );
          } else {
            res.end();
          }
        });

        req.pipe(proxyReq);
      });

      server.middlewares.use('/api', (req, res) => {
        const { signingUrl, apiKey } = loadProxyConfig();
        if (!apiKey) {
          res.writeHead(500, { 'Content-Type': 'application/json; charset=utf-8' });
          res.end(
            JSON.stringify({
              detail: 'Не найден INTERNAL_API_KEY в ../signing-security/.env',
            })
          );
          return;
        }

        const targetUrl = new URL(req.url || '/', signingUrl);
        const headers = {};
        for (const name of ['content-type', 'content-length', 'accept']) {
          if (req.headers[name]) {
            headers[name] = req.headers[name];
          }
        }
        headers['X-API-Key'] = apiKey;
        if (req.socket?.remoteAddress) {
          headers['X-Forwarded-For'] = req.socket.remoteAddress;
        }

        const isSignInit = req.method === 'POST' && targetUrl.pathname === '/sign/init';

        const proxyReq = http.request(
          {
            protocol: targetUrl.protocol,
            hostname: targetUrl.hostname,
            port: targetUrl.port || 80,
            method: req.method,
            path: `${targetUrl.pathname}${targetUrl.search}`,
            headers,
          },
          (proxyRes) => {
            const statusCode = proxyRes.statusCode || 502;

            if (isSignInit && statusCode === 200) {
              const chunks = [];
              proxyRes.on('data', (chunk) => chunks.push(chunk));
              proxyRes.on('end', () => {
                const rawBody = Buffer.concat(chunks);
                let outBody = rawBody;
                try {
                  const data = JSON.parse(rawBody.toString('utf-8'));
                  if (data && typeof data === 'object' && 'otp_code_for_delivery' in data) {
                    const otpCode = data.otp_code_for_delivery;
                    const sessionId = data.session_id || 'unknown';
                    console.log(`[DEV OTP] session=${sessionId} code=${otpCode}`);
                    delete data.otp_code_for_delivery;
                    outBody = Buffer.from(JSON.stringify(data), 'utf-8');
                  }
                } catch {
                }

                const outHeaders = { ...proxyRes.headers };
                delete outHeaders['transfer-encoding'];
                outHeaders['content-length'] = String(outBody.length);
                res.writeHead(statusCode, outHeaders);
                res.end(outBody);
              });
              return;
            }

            res.writeHead(statusCode, proxyRes.headers);
            proxyRes.pipe(res);
          }
        );

        proxyReq.on('error', () => {
          if (!res.headersSent) {
            res.writeHead(502, { 'Content-Type': 'application/json; charset=utf-8' });
            res.end(
              JSON.stringify({
                detail: `Сервис подписания недоступен (${signingUrl}).`,
              })
            );
          } else {
            res.end();
          }
        });

        req.pipe(proxyReq);
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), b24ProxyPlugin()],
  server: {
    port: Number(process.env.VITE_PORT) || 5173,
  },
});
