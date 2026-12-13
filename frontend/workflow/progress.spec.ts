import { expect, test } from '@playwright/test'

test('소명 편집, 일괄 변경, 대시보드 연결과 재오픈', async ({page}) => {
  await page.request.post('/api/v1/offenses/collect')
  await page.goto('/responses')
  const dialog = page.getByRole('dialog')
  const close = () => dialog.getByLabel('닫기').click()
  const save = async () => {
    await dialog.getByRole('button',{name:'소명 저장'}).click()
    await expect(dialog.getByText('소명 정보를 저장했습니다.')).toBeVisible()
  }
  const group = page.locator('tbody tr').filter({hasText:'#7001'})
  await expect(group).toHaveCount(4)
  await page.getByRole('searchbox').fill('7001')
  await expect(group).toHaveCount(4)
  await group.first().getByText('가상대상 A').click()
  await dialog.getByLabel('변경할 상태').selectOption('회신 완료')
  await dialog.getByLabel('소명 내용').fill('가상 A 회신')
  await dialog.getByLabel('담당자 검토 의견').fill('검토 자료 확인')
  await save()
  await close()
  await expect(page.getByRole('searchbox')).toHaveValue('7001')
  await expect(group.first()).toContainText('회신 완료')
  for (const idx of [0,1]) await group.nth(idx).getByRole('checkbox').check()
  await page.getByRole('button',{name:'일괄 상태 변경 (2)'}).click()
  await dialog.getByLabel('변경할 상태').selectOption('소명 완료')
  await dialog.getByLabel('변경 사유').fill('검토 종료')
  await dialog.getByText('일괄 적용').click()
  await expect(group.filter({hasText:'소명 완료'})).toHaveCount(2)
  await group.nth(2).getByRole('button',{name:'소명 대기'}).click()
  await dialog.getByLabel('변경할 상태').selectOption('소명 제외')
  await expect(dialog.getByLabel('소명 제외 사유')).toHaveAttribute('required','')
  await dialog.getByLabel('소명 제외 사유').fill('합성 시험 제외')
  await save()
  await close()
  await page.goto('/')
  await expect(page.locator('.case-metrics a')).toHaveCount(10)
  await page.locator('.case-metrics a').filter({hasText:'소명 완료율'}).click()
  await expect(page.getByRole('combobox',{name:'소명 상태',exact:true})).toHaveValue('소명 완료')
  await expect(group).toHaveCount(2)
  await group.first().getByText('가상대상 A').click()
  await expect(dialog.getByLabel('소명 내용')).toHaveValue('가상 A 회신')
  await expect(dialog.getByLabel('담당자 검토 의견')).toHaveValue('검토 자료 확인')
  await expect(dialog.getByText(/^완료일 /)).toBeVisible()
  await dialog.getByRole('button',{name:'재오픈'}).click()
  await expect(dialog.getByLabel('변경할 상태')).toHaveValue('소명 진행 중')
  await dialog.getByLabel('변경 사유').fill('후속 확인')
  await save()
  await expect(dialog.getByText(/^완료일 /)).toHaveCount(0)
  await dialog.getByText('상태 변경 이력 3건').click()
  await expect(dialog.locator('.case-history')).toContainText('후속 확인')
  await close()
  await expect(group).toHaveCount(1)
  await page.getByRole('link',{name:'변경 이력'}).click()
  await expect(page.locator('.case-log tbody').first()).toContainText('로컬 담당자')
  await expect(page.locator('.case-log tbody').first()).toContainText('검토 자료 확인')
})

test('전체 통계 카드와 소명 검색 조건 연결', async ({page}) => {
  await page.request.post('/api/v1/offenses/collect')
  const stats = await (await page.request.get('/api/v1/subjects/stats')).json()
  const counts: Record<string,number> = {
    ...stats.counts, '전체 소명 대상 건수': stats.total,
    '소명 완료율': stats.counts['소명 완료'], '미완료 건수': stats.unfinished,
  }
  const filters: Record<string,string> = {'전체 소명 대상 건수':'', '소명 완료율':'소명 완료', '미완료 건수':'미완료'}
  for (const [label, n] of Object.entries(counts)) {
    await page.goto('/')
    await page.locator('.case-metrics a').filter({has: page.getByRole('heading',{name:label,exact:true})}).click()
    await expect(page.getByRole('combobox',{name:'소명 상태'})).toHaveValue(filters[label] ?? label)
    await expect(page.getByRole('heading',{name:'소명 대상 ' + n + '건'})).toBeVisible()
    await expect(page.locator('tbody input[type=checkbox]')).toHaveCount(n)
  }
  await page.getByRole('button',{name:'초기화'}).click()
  await page.getByRole('combobox',{name:'시스템'}).selectOption('1')
  await page.getByRole('combobox',{name:'정책'}).selectOption('1')
  await page.getByRole('searchbox').fill('demo-a')
  await expect(page.locator('tbody tr').filter({hasText:'#7001'})).toHaveCount(1)
  await page.getByLabel('종료일 (KST)').fill('2000-01-01')
  await expect(page.locator('tbody input[type=checkbox]')).toHaveCount(0)
  await page.reload()
  await expect(page.getByLabel('종료일 (KST)')).toHaveValue('2000-01-01')
  await expect(page.getByRole('combobox',{name:'정책'})).toHaveValue('1')
})

test('KST 날짜 기준, 빠른 기간과 소명 이력 복합검색', async ({page}) => {
  const offenseId = 987654
  const created = await page.request.post('/api/v1/offenses/scenario', {
    data: {offense_id:offenseId, rule_id:3101, source_id:1},
  })
  expect(created.ok()).toBeTruthy()
  const subjects = await (await page.request.get(`/api/v1/offenses/${offenseId}`)).json()
  const subject = subjects.subjects[0]
  const changed = await page.request.patch('/api/v1/subjects/progress', {
    data: {
      targets: [{id:subject.id, version:subject.progress_version}],
      progress: '소명 진행 중',
      reason: '날짜 필터 합성 시험',
    },
  })
  expect(changed.ok()).toBeTruthy()

  await page.goto(`/responses?q=${offenseId}`)
  const matching = page.locator('tbody tr').filter({hasText:`#${offenseId}`})
  await expect(matching).toHaveCount(1)
  await page.getByLabel('날짜 기준').selectOption('requested_at')
  await page.getByLabel('빠른 기간').selectOption('today')
  await expect(matching).toHaveCount(0)
  await page.getByLabel('날짜 기준').selectOption('detected_at')
  await expect(matching).toHaveCount(1)
  await page.getByRole('link', {name:'변경 이력'}).click()
  await page.getByRole('searchbox').fill(String(offenseId))
  await expect(page.locator('.case-log tbody tr')).toHaveCount(1)
  await expect(page.locator('.case-log tbody')).toContainText('날짜 필터 합성 시험')
})
