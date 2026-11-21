import https from 'node:https'
import { readFileSync } from 'node:fs'
import path from 'node:path'

// Trust this run's ephemeral certificate only; retain TLS hostname validation.
const url = `https://127.0.0.1:${process.env.FSM_E2E_HTTPS_PORT}/api/health`
const request = https.get(url, {
  ca: readFileSync(path.join(process.env.FSM_E2E_RUN_DIR, 'localhost.pem')),
  timeout: 2000,
}, (response) => {
  let body = ''
  response.setEncoding('utf8')
  response.on('data', (part) => { body += part })
  response.on('error', () => { process.exitCode = 1 })
  response.on('end', () => {
    try {
      process.exitCode = response.statusCode === 200 && JSON.parse(body).status === 'ok' ? 0 : 1
    } catch { process.exitCode = 1 }
  })
})
request.on('timeout', () => request.destroy())
request.on('error', () => { process.exitCode = 1 })
