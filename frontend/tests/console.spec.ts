import { expect, test } from '@playwright/test'
import { groups } from '../src/navigation'

test('백엔드 연결 및 전체 메뉴 이동', async ({ page }) => {
  const health = await page.request.get('/api/v1/health')
  expect(health.ok()).toBeTruthy()
  await page.goto('/')
  expect(await health.json()).toEqual({ status: 'ok' })
  await expect(page.getByText('API 연결됨')).toBeVisible()
  await expect(page.getByRole('navigation').getByRole('link')).toHaveCount(26)
  await expect(page.locator('nav h2')).toHaveText(['대시보드','탐지 관리','소명 관리','정책 및 템플릿','환경 설정','운영 관리'])
  for (const item of groups.flatMap(group => group.items)) {
    await page.getByRole('navigation').getByRole('link', { name: item.label, exact: true }).click()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(item.label)
    await expect(page.locator('nav a[aria-current="page"]')).toHaveText(item.label)
    if (item.path === '/unclassified') await expect(page.getByLabel('처리 상태',{exact:true})).toHaveValue('미분류 전체')
    if (item.path === '/audit') await expect(page.getByRole('columnheader',{name:'작업자'})).toBeVisible()
    if (item.path === '/backup') await expect(page.getByRole('button',{name:'기간 저장 및 후보 확인'})).toBeVisible()
    if (item.path === '/delivery') await expect(page.getByLabel('발신자',{exact:true})).toBeVisible()
    if (item.path === '/delivery') await expect(page.getByLabel('SMTP 서버')).toBeVisible()
  }
  await page.reload()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('백업 및 복구')
})

test('기간 변경, 테마 및 사이드바 상태 유지', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByText('API 연결됨')).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: 'test-results/light.png', fullPage: true })
  await page.getByLabel('조회 기간').selectOption('14')
  await expect(page.locator('.marker')).toHaveCount(14)
  await page.getByLabel('사이드바 전환').click()
  await page.getByLabel('어두운 테마로 전환').click()
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await expect(page.locator('aside')).toHaveCSS('width', '72px')
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: 'test-results/dark.png', fullPage: true })
  await page.getByRole('link', { name: '전체 보기' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Offense 조회 및 수집')
  await page.getByLabel('밝은 테마로 전환').click()
  await page.getByLabel('사이드바 전환').click()
  await expect(page.locator('nav h2').first()).toBeVisible()
})

test('좁은 화면의 메뉴와 표 영역', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await expect(page.locator('aside')).toBeHidden()
  await page.getByLabel('사이드바 전환').click()
  await page.getByRole('link', { name: 'Offense 조회 및 수집' }).click()
  await expect(page.locator('aside')).toBeHidden()
  await expect(page.locator('h1')).toHaveText('Offense 조회 및 수집')
  expect(await page.evaluate(() => document.body.scrollWidth)).toBe(390)
})

test('잘못된 응답 표시 및 연결 재확인', async ({ page }) => {
  await page.route('**/api/v1/health', route => route.fulfill({ json: { status: 'invalid' } }))
  await page.goto('/')
  await expect(page.getByText('API 연결 실패')).toBeVisible()
  await page.unroute('**/api/v1/health')
  await page.getByText('API 연결 실패').click()
  await expect(page.getByText('API 연결됨')).toBeVisible()
})

test('QRadar에서 조회한 API Version을 선택 설정에 적용', async ({ page }) => {
  await page.route('**/api/v1/integration/settings', route => route.fulfill({ json: {
    mode: 'real', base_url: 'https://console.example.invalid', version: '', has_token: true,
    has_ca: false, verify_ssl: true, auto_collect: false, connect_timeout: 5,
    search_timeout: 30, max_rows: 10, max_minutes: 60, interval_minutes: 60,
  } }))
  await page.route('**/api/v1/integration/probe', route => route.fulfill({ json: {
    path: '/api/siem/offenses/9234', trace_id: 'trace-example-001',
    success: true, http_status: 200, count: 2, fields: ['user_id'],
    structure: { user_id: '*** (str)' }, normalized: [{ user_id: 'hidden-demo' }],
    elapsed_ms: 12, versions: ['34.5', '34.6'], calls: [],
  } }))
  await page.goto('/integrations')
  await page.getByRole('button', { name: 'Real 테스트 실행' }).click()
  const versions = page.getByLabel('지원 API Version 선택')
  await expect(versions).toBeVisible()
  await page.getByRole('button', { name: '진단 결과 내보내기' }).click()
  const preview = page.getByRole('dialog', { name: '진단 결과 반출 전 검토' }).locator('pre')
  await expect(preview).toContainText('/api/help/versions')
  await expect(preview).toContainText('trace-example-001')
  await expect(preview).not.toContainText('hidden-demo')
  await expect(preview).not.toContainText('9234')
  await page.getByLabel('승인된 환경에서 검토를 마쳤습니다.').check()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'JSON 다운로드' }).click()
  expect((await download).suggestedFilename()).toMatch(/^qradar-diagnostic-/)
  await page.getByRole('button', { name: '닫기' }).click()
  await versions.selectOption('34.6')
  await expect(page.getByRole('textbox', { name: 'API Version' })).toHaveValue('34.6')
})

test('Ariel AQL은 미리보기 후 명시적 승인해야 실행', async ({ page }) => {
  let confirmed = false
  await page.route('**/api/v1/integration/settings', route => route.fulfill({ json: {
    mode: 'real', base_url: 'https://console.example.invalid', version: '34.5', has_token: true,
    has_ca: false, verify_ssl: true, auto_collect: false, connect_timeout: 5,
    search_timeout: 30, max_rows: 10, max_minutes: 60, interval_minutes: 60,
  } }))
  await page.route('**/api/v1/policies', route => route.fulfill({ json: [
    { id: 1, name: '합성 정책', active: true, minutes: 60 },
  ] }))
  await page.route('**/api/v1/integration/ariel/preview', route => route.fulfill({ json: {
    preview_id: 'a'.repeat(32), mode: 'real', offense_id: 9234, policy_id: 1,
    policy_name: '합성 정책', rule_ids: [3101], user_id: 'demo-user', source_ip: '192.0.2.10',
    source_ids: [1], start_time: '2026-03-19T10:00:00+00:00', end_time: '2026-03-19T11:00:00+00:00',
    max_rows: 10, timeout_seconds: 30,
    query: 'SELECT "user_id" FROM events WHERE INOFFENSE(9234) AND logsourceid IN (1) LIMIT 10 START ...',
    expires_at: '2026-03-19T11:02:00+00:00',
  } }))
  await page.route('**/api/v1/integration/ariel/confirm', route => {
    confirmed = true
    return route.fulfill({ json: {
      path: '/api/ariel/searches', trace_id: 'trace-synthetic-001', success: true,
      http_status: 200, count: 1, fields: ['user_id'], elapsed_ms: 20,
      calls: [{ method: 'POST', path: '/api/ariel/searches', status: 201 }],
    } })
  })
  await page.goto('/integrations')
  await page.getByRole('button', { name: 'Ariel 검색' }).click()
  await page.getByLabel('Offense ID').fill('9234')
  await page.getByLabel('등록된 정책').selectOption('1')
  await page.getByRole('button', { name: 'AQL 미리보기' }).click()
  await expect(page.getByRole('heading', { name: 'Ariel AQL 실행 전 검토' })).toBeVisible()
  await expect(page.getByText('SELECT "user_id" FROM events', { exact: false })).toBeVisible()
  await expect(page.getByRole('button', { name: '승인하고 Ariel 검색 실행' })).toBeDisabled()
  expect(confirmed).toBe(false)
  await page.getByLabel('위 QRadar Offense, 대상, 기간, 결과 제한 및 AQL 검색 실행을 승인합니다.').check()
  await page.getByRole('button', { name: '승인하고 Ariel 검색 실행' }).click()
  await expect(page.getByText('trace-synthetic-001')).toBeVisible()
  expect(confirmed).toBe(true)
})

test('인사정보 JDBC 연결은 기본 비활성화', async ({ page }) => {
  const outboundRequests: string[] = []
  page.on('request', request => {
    if (/\/api\/v1\/hr\/(test|query-test)$/.test(request.url())) outboundRequests.push(request.url())
  })
  await page.goto('/hr-integration')
  await expect(page.getByRole('heading', { name: 'JDBC 설정' })).toBeVisible()
  await expect(page.getByText('연결 시험은 기본 비활성화되어 있습니다. 실제 회사 DB에 연결하지 마세요.')).toBeVisible()
  await expect(page.getByRole('button', { name: '연결 시험' })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'SQL 시험' })).toBeDisabled()
  expect(outboundRequests).toEqual([])
})
