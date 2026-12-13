import { execFileSync } from 'node:child_process'
import { expect, test } from '@playwright/test'

async function addTemplates(page: import('@playwright/test').Page, serviceId: number, policyId: number) {
  const scope = {service_id:serviceId, policy_id:policyId}
  const templates = {
    mail: {
      name:'합성 메일', subject_template:'[{{case_id}}] {{user_id}}',
      body_template:'<p>{{user_name}} · {{summary}}</p>', columns:[], ...scope,
    },
    summary: {
      name:'합성 요약', subject_template:'', body_template:'{{user_id}} · {{count}} · {{log.marker}}',
      columns:[], ...scope,
    },
    excel: {
      name:'합성 Excel', subject_template:'', body_template:'',
      columns:[{label:'대상자',variable:'user_name'},{label:'표식',variable:'log.marker'}], ...scope,
    },
  }
  for (const [kind, body] of Object.entries(templates)) {
    const response = await page.request.post(`/api/v1/templates/${kind}`, {data:body})
    expect(response.status()).toBe(201)
  }
}

test('대상자별 템플릿 미리보기, Excel 다운로드와 템플릿 관리', async ({page}) => {
  const python = process.platform === 'win32' ? '../backend/.venv/Scripts/python.exe' : '../backend/.venv/bin/python'
  const buffer = execFileSync(python, ['-c', [
    'import sys, io, openpyxl',
    'wb = openpyxl.Workbook()',
    'wb.active.append(["mail", "uid", "display"])',
    'wb.active.append(["a@example.invalid", "demo-a", "가상대상 A"])',
    'stream = io.BytesIO()',
    'wb.save(stream)',
    'sys.stdout.buffer.write(stream.getvalue())',
  ].join('\n')])
  const roster = await page.request.post('/api/v1/employees/import', {multipart:{
    file:{name:'synthetic-roster.xlsx', mimeType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer},
    user_id:'uid', user_name:'display', email:'mail',
  }})
  expect(roster.ok()).toBeTruthy()

  const offenseId = 987656
  const created = await page.request.post('/api/v1/offenses/scenario', {
    data:{offense_id:offenseId, rule_id:3101, source_id:1},
  })
  expect(created.ok()).toBeTruthy()
  const offense = await (await page.request.get(`/api/v1/offenses/${offenseId}`)).json()
  const policies = await (await page.request.get('/api/v1/policies')).json()
  const policy = policies.find((row: {id:number}) => row.id === offense.subjects[0].policy_id)
  await addTemplates(page, policy.service_id, policy.id)

  await page.goto(`/responses?q=${offenseId}`)
  const row = page.locator('tbody tr').filter({hasText:`#${offenseId}`}).first()
  await row.getByRole('button').first().click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button',{name:'미리보기'}).click()
  await expect(dialog.getByText(/고유 식별자: \[QRM-/)).toBeVisible()
  await expect(dialog.getByTitle('안전한 메일 본문 미리보기')).toBeVisible()
  await expect(dialog.getByText(/Excel 미리보기 ·/)).toBeVisible()
  const download = page.waitForEvent('download')
  await dialog.getByRole('button',{name:'Excel 다운로드'}).click()
  expect((await download).suggestedFilename()).toMatch(/소명자료-\d+\.xlsx/)

  await page.goto('/templates/mail')
  await expect(page.getByRole('heading',{name:'메일 템플릿 1개'})).toBeVisible()
  await page.getByRole('button',{name:'버전'}).click()
  await expect(page.getByText('버전 이력 1개')).toBeVisible()
  await page.getByRole('button',{name:'템플릿 추가'}).click()
  const editor = page.getByRole('dialog')
  await editor.getByLabel('템플릿 이름').fill('UI 생성 템플릿')
  await editor.getByLabel('메일 제목').fill('[{{case_id}}] 합성 확인')
  await editor.getByLabel('메일 본문 HTML').fill('<p>검증</p>')
  await editor.getByRole('button',{name:'{{case_id}}'}).click()
  await expect(editor.getByLabel('메일 본문 HTML')).toHaveValue('<p>검증</p>{{case_id}}')
  await editor.getByRole('button',{name:'저장'}).click()
  await expect(page.getByRole('heading',{name:'메일 템플릿 2개'})).toBeVisible()
})
