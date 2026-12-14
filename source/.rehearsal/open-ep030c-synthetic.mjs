import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright-core')
const [role, action] = process.argv.slice(2)
const host = process.env.EP030D_ORIGIN || 'http://127.0.0.1:15361'
assert(['http://127.0.0.1:15361','http://127.0.0.1:15362'].includes(host))
const buffers = []
for await (const block of process.stdin) buffers.push(block)
const bytes = Buffer.concat(buffers)
const account = JSON.parse(bytes.toString('utf8'))
bytes.fill(0)
for (const chunk of buffers) chunk.fill(0)
const verify = action === 'verify'
const browser = await chromium.launch({ channel: 'msedge', headless: false })
let page
let signedIn = false
try {
  page = await browser.newPage({ viewport: null, acceptDownloads: false })
  assert.equal(page.viewportSize(), null)
  await page.goto(host + '/login',{waitUntil:'domcontentloaded',timeout:90000})
  assert.equal(page.url(), host + '/login')
  await page.getByText('SYNTHETIC DEMONSTRATION DATA', { exact: true }).waitFor()
  await page.locator('#auth-username').fill(account.user)
  await page.locator('#auth-password').fill(account.password)
  account.password = null
  const login = page.waitForResponse(r => r.url() === host + '/api/auth/login/' && r.request().method() === 'POST')
  await page.getByRole('button', {name:'Sign in', exact:true}).click()
  const loginStatus = (await login).status()
  if (loginStatus !== 200) {
    console.error('Synthetic Semester sign-in was rejected (HTTP ' + loginStatus + ').')
    throw new Error('Synthetic Semester authentication failed.')
  }
  signedIn = true
  const institution = '/institutions/' + account.institution
  await page.getByRole('button', {name:'Open EduPulse Synthetic Semester workspace'}).click()
  await page.waitForURL(host + institution)
  const dismiss = async () => {
    const response = page.waitForResponse(r => r.url() === host + '/api/auth/logout/' && r.request().method() === 'POST', {timeout:5000})
    await page.locator('.ed-account-menu summary').click()
    await page.getByRole('button',{name:'Sign out',exact:true}).click()
    assert.equal((await response).status(),204)
    signedIn = false
  }
  if (verify) {
    if (role === 'administrator') {
      await page.getByRole('heading', { name: 'EduPulse Synthetic Semester', exact: true }).waitFor()
      for (const [section, title] of [
        ['people', 'People'],
        ['structure', 'Academic structure'],
        ['offerings', 'Course offerings'],
        ['access', 'Access and permissions'],
        ['integrations', 'Integrations'],
      ]) {
        await page.goto(host + institution + '/admin/' + section)
        await page.getByRole('heading', { name: title, exact: true }).waitFor()
      }
    } else {
      const { verifyEp025a } = await import("./verify-ep030c-synthetic.mjs")
      await verifyEp025a(page, host, institution, account, role)
    }
    await dismiss()
    console.log(role + ' native viewport, normal sign-in, authorized content and logout verified.')
  } else {
    console.log('EduPulse Synthetic Semester is open. Use Account > Sign out when finished.')
    await new Promise(resolve => browser.on('disconnected', resolve))
  }
} catch (error) {
  console.error('The V3 ' + role + ' review could not finish (' + error.name + ').')
  if (verify) console.error(error.message.split('\n').filter(line => !/fill|locator resolved/.test(line)).slice(0,4).join('\n'))
  if (signedIn && page && !page.isClosed()) {
    try {
      await page.evaluate(()=>window.scrollTo(0,0))
      await page.locator('.ed-account-menu summary').click({timeout:2500})
      await page.getByRole('button',{name:'Sign out',exact:true}).click({timeout:2500})
    } catch {}
  }
  process.exitCode = 1
} finally {
  account.password = null
  if (browser.isConnected()) await browser.close()
}
