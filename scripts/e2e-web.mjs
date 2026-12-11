// Test-only production-bundle server. Deployment Nginx is verified in step 6.
import http from 'node:http'
import https from 'node:https'
import { readFile, realpath } from 'node:fs/promises'
import path from 'node:path'

const required = (name) => {
  if (!process.env[name]) throw new Error(`Missing ${name}; use Test-E2E.ps1`)
  return process.env[name]
}
const root = await realpath(required('FSM_E2E_DIST'))
const runDir = required('FSM_E2E_RUN_DIR')
const types = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.ico': 'image/x-icon',
}

function handler(apiPort, protocol) {
  return async (request, response) => {
    if (request.url === '/api' || request.url?.startsWith('/api/') || /^\/fsm2026(?:\?|$)/.test(request.url ?? '')) {
      const upstream = http.request({
        hostname: '127.0.0.1', port: apiPort, path: request.url,
        method: request.method,
        headers: { ...request.headers, 'x-forwarded-proto': protocol },
      }, (received) => {
        response.writeHead(received.statusCode ?? 502, received.headers)
        received.pipe(response)
        received.on('error', () => response.destroy())
      })
      upstream.setTimeout(90_000, () => upstream.destroy(new Error('Upstream timeout')))
      upstream.on('error', () => {
        if (!response.headersSent) response.writeHead(502, { 'content-type': 'application/json' })
        response.end(JSON.stringify({ error: { code: 'proxy_unavailable', message: 'Test API unavailable' } }))
      })
      request.on('aborted', () => upstream.destroy())
      response.on('close', () => { if (!response.writableFinished) upstream.destroy() })
      request.pipe(upstream)
      return
    }
    if (!['GET', 'HEAD'].includes(request.method)) {
      response.writeHead(405).end()
      return
    }
    try {
      const pathname = decodeURIComponent(new URL(request.url, 'http://localhost').pathname)
      const candidate = path.resolve(root, `.${pathname}`)
      if (candidate !== root && !candidate.startsWith(`${root}${path.sep}`)) {
        response.writeHead(403).end()
        return
      }
      let filename = candidate
      try {
        filename = await realpath(candidate)
        if (filename !== root && !filename.startsWith(`${root}${path.sep}`)) throw new Error('Outside root')
        if (candidate === root) filename = path.join(root, 'index.html')
      } catch {
        if (path.extname(pathname)) {
          response.writeHead(404).end()
          return
        }
        filename = path.join(root, 'index.html')
      }
      const content = await readFile(filename)
      response.writeHead(200, {
        'content-type': types[path.extname(filename)] ?? 'application/octet-stream',
        'cache-control': 'no-store',
      })
      response.end(request.method === 'HEAD' ? undefined : content)
    } catch {
      response.writeHead(400).end()
    }
  }
}

const plain = http.createServer(handler(Number(required('FSM_E2E_API_PORT')), 'http'))
const secure = https.createServer({
  cert: await readFile(path.join(runDir, 'localhost.pem')),
  key: await readFile(path.join(runDir, 'localhost.key')),
}, handler(Number(required('FSM_E2E_SECURE_API_PORT')), 'https'))
const servers = [plain, secure]
for (const server of servers) server.on('error', (error) => { console.error(error); process.exit(1) })
plain.listen(Number(required('FSM_E2E_HTTP_PORT')), '127.0.0.1')
secure.listen(Number(required('FSM_E2E_HTTPS_PORT')), '127.0.0.1')
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => {
  for (const server of servers) { server.closeAllConnections(); server.close() }
})
