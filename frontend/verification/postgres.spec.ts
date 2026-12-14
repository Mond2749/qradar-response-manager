import { expect, test } from '@playwright/test'

test('Compose 가상 시스템 등록 및 재시작 후 동일 데이터 검증', async ({page}) => {
  const get = async (path: string) => {
    const response = await page.request.get('/api/v1/' + path)
    expect(response.ok()).toBeTruthy()
    return response.json()
  }
  expect((await get('integration/settings')).mode).toBe('mock')
  const system = '가상 별빛포털'
  const source = '별빛포털 열람'
  const rule = '별빛 열람 확인'
  const policy = '별빛포털 열람 검토'
  const aql = "SELECT * FROM events WHERE INOFFENSE({{offense_id}}) AND logsourceid = {{logsource_id}} START '{{start_time}}' STOP '{{end_time}}'"
  const click = (name: string) => page.getByRole('button', {name, exact:true}).click()
  const dialog = page.getByRole('dialog')
  const input = (name:string) => dialog.locator('[name=' + name + ']')
  const save = async (name = '저장') => {
    await click(name)
    await expect(dialog).toBeHidden()
  }
  if (!process.env.VERIFY_ONLY) {
    if (!(await get('services')).some((r:{name:string}) => r.name === system)) {
      await page.goto('/services')
      await click('시스템 추가')
      await input('name').fill(system)
      await save()
    }
    if (!(await get('log-sources')).some((r:{id:number}) => r.id === 9601)) {
      await page.goto('/sources')
      await click('로그소스 추가')
      await input('id').fill('9601')
      await input('name').fill(source)
      await input('service_id').selectOption({label:system})
      await input('action').fill('열람')
      await save()
    }
    if (!(await get('rules')).some((r:{id:number}) => r.id === 9651)) {
      await page.goto('/rules')
      await click('룰 등록')
      await dialog.getByLabel('룰 ID').fill('9651')
      await dialog.getByLabel('룰 이름').fill(rule)
      await save('등록')
    }
    expect(await get('rules')).toContainEqual(expect.objectContaining({id:9651,name:rule}))
    expect(await get('log-sources')).toContainEqual(expect.objectContaining({id:9601,name:source}))
    if (!(await get('policies')).some((r:{name:string}) => r.name === policy)) {
      await page.goto('/policies')
      await click('정책 추가')
      await input('name').fill(policy)
      await input('service_id').selectOption({label:system})
      await input('source_ids').selectOption('9601')
      await input('rule_ids').selectOption('9651')
      await input('aql').fill(aql)
      await dialog.getByText('QRadar 반환 필드 매핑',{exact:false}).click()
      await input('map_logsource_id').fill('logsourceid')
      await save()
    }
  }
  const service = (await get('services')).find((r:{name:string}) => r.name === system)
  expect(await get('log-sources')).toContainEqual(expect.objectContaining({id:9601,name:source,service_id:service.id}))
  expect(await get('rules')).toContainEqual(expect.objectContaining({id:9651,name:rule}))
  expect(await get('policies')).toContainEqual(expect.objectContaining({
    name:policy, service_id:service.id, rule_ids:[9651], source_ids:[9601], aql, field_mapping:{logsource_id:'logsourceid'},
  }))
  await page.goto('/detections')
  if (!process.env.VERIFY_ONLY && !(await get('offenses')).some((r:{id:number}) => r.id === 960001)) {
    await click('가상 탐지 생성')
    await input('offense_id').fill('960001')
    await input('rule_id').selectOption('9651')
    await input('source_id').selectOption('9601')
    await save('생성')
  }
  const row = page.locator('tr').filter({hasText:'#960001'})
  for (const term of [system,policy,rule,'수집 완료']) await expect(row).toContainText(term)
  await click('#960001')
  await expect(page.getByText('원본 로그 2건')).toBeVisible()
  await page.getByText('가상대상 A').click()
  await expect(dialog).toContainText('A-01')
  await expect(dialog).toContainText('A-02')
})

test('Mock 연동 설정과 마스킹 미리보기', async ({page}) => {
  await page.goto('/integrations')
  const run = page.getByRole('button',{name:'Mock 테스트 실행'})
  await run.click()
  await expect(page.locator('.probe-result')).toContainText('/api/help/versions')
  await page.getByRole('button',{name:'Offense',exact:true}).click()
  await page.locator('[name=offense_id]').fill('7001')
  await run.click()
  const report = page.locator('.probe-result')
  await expect(report).toContainText('offense_source')
  await expect(report).not.toContainText('demo-a')
  await page.getByRole('button',{name:'Ariel 검색'}).click()
  await page.locator('[name=policy_id]').selectOption('1')
  await page.locator('[name=offense_id]').fill('7001')
  await page.getByRole('button', {name: 'AQL 미리보기'}).click()
  const confirm = page.getByRole('button', {name: '승인하고 Ariel 검색 실행'})
  await expect(confirm).toBeDisabled()
  await page.getByLabel('위 QRadar Offense, 대상, 기간, 결과 제한 및 AQL 검색 실행을 승인합니다.').check()
  await confirm.click()
  await expect(report).toContainText('대상자 4명')
})
