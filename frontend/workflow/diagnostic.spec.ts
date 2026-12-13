import { expect, test } from '@playwright/test'

test('로컬 시스템 진단과 오류 필터 및 다운로드', async ({page}) => {
  await page.goto('/diagnostics')
  await expect(page.getByRole('heading',{name:'시스템 진단 및 로그'})).toBeVisible()
  await expect(page.getByText('PostgreSQL',{exact:true})).toBeVisible()
  await page.request.post('/api/v1/diagnostics/browser',{data:{code:'CLIENT'}})
  await page.getByLabel('로그 레벨').selectOption('ERROR')
  await page.getByLabel('오류 검색').fill('CLIENT')
  await expect(page.getByText('브라우저 실행 오류').first()).toBeVisible()
  const file = page.waitForEvent('download')
  await page.getByRole('button',{name:'다운로드'}).click()
  expect((await file).suggestedFilename()).toBe('masked-error.log')
  await page.getByLabel('로그 파일').selectOption('frontend')
  await expect(page.getByText('브라우저 실행 오류').first()).toBeVisible()
})
