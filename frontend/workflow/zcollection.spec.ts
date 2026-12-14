import { expect, test } from '@playwright/test'

test('QRadar 수집 미리보기와 명시적 승인 후 Mock 수집 진행 및 중복 방지', async ({ page }) => {
  const starts: string[] = []
  page.on('request', request => {
    if (request.method() === 'POST' && request.url().endsWith('/api/v1/collection/runs')) starts.push(request.url())
  })

  await page.goto('/detections')
  await expect(page.getByRole('heading', { name: 'QRadar 수동 수집 · Mock' })).toBeVisible()
  await expect(page.getByText('Mock 준비')).toBeVisible()
  await page.getByLabel('수집 Offense ID').fill('7001')
  await page.getByRole('button', { name: 'Offense 미리보기' }).click()

  const dialog = page.getByRole('dialog', { name: 'QRadar Offense 미리보기' })
  await expect(dialog.getByText('#7001')).toBeVisible()
  await expect(dialog).not.toContainText('demo-a')
  expect(starts).toHaveLength(0)
  await dialog.getByLabel('Offense 7001 선택').check()
  await dialog.getByRole('button', { name: '선택 항목 검토 후 승인' }).click()
  await expect(dialog).toContainText('메일 발송을 하지 않습니다')
  expect(starts).toHaveLength(0)
  await dialog.getByRole('button', { name: '명시적으로 승인하고 수집 시작' }).click()

  await expect(page.getByRole('heading', { name: '수집 진행 · Mock' })).toBeVisible()
  const summary = page.getByText(/진행 1\/1/)
  await expect(summary).toContainText(/성공 1|중복 1/, { timeout: 10000 })
  await expect(summary).not.toContainText('실패 1')
  await expect(page.getByText('Trace ID:')).toBeVisible()
  expect(starts).toHaveLength(1)
})
