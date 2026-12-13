import { expect, test } from '@playwright/test'
import { ask, createUser, expectAnswer, go, signIn, upload } from './helpers'

const POLICY = `1. Payment approval

The department manager approves every payment within three working days.
Payments above 5,000 also need the approval of the finance director.

2. Travel

A hotel may cost 140 per night. Receipts are handed in within 30 days.`

test('upload a document, ask about it and open the cited source', async ({ page, baseURL }) => {
  await signIn(page, await createUser(baseURL!, 'ask'))
  await upload(page, 'Payment policy.txt', POLICY)

  await go(page, 'Documents')
  const opener = page.getByRole('button', { name: 'Open menu' })
  if (await opener.isVisible()) await opener.click()
  await page.getByRole('link', { name: 'New chat' }).last().click()

  const answer = await ask(page, 'Who approves every payment?')
  await expectAnswer(answer, 'The department manager approves every payment')
  await answer.getByRole('button', { name: /^Source 1: Payment policy/ }).first().click()

  const source = page.getByText('The department manager approves every payment within three').last()
  await expect(source).toBeVisible()
  const original = page.getByRole('link', { name: /^Open original/ })
  await expect(original).toBeVisible()
  const file = await page.request.get((await original.getAttribute('href'))!)
  expect(await file.text()).toContain('finance director')
  await page.getByRole('button', { name: 'Close source' }).click()

  const missing = await ask(page, 'Which football club won yesterday evening?')
  await expectAnswer(missing, "couldn't find information about that")
  await expect(missing.getByRole('button', { name: /^Source/ })).toHaveCount(0)

  // Everything is still there after a reload.
  await page.reload()
  await expect(page.getByRole('article', { name: 'Answer' })).toHaveCount(2)
})

test('a file of another type is refused with a reason', async ({ page, baseURL }) => {
  await signIn(page, await createUser(baseURL!, 'refused'))
  await go(page, 'Documents')
  await page.getByLabel('Files to upload').setInputFiles({
    name: 'program.exe',
    mimeType: 'application/octet-stream',
    buffer: Buffer.from('MZ not a document'),
  })
  await expect(page.getByRole('alert')).toContainText('program.exe')
  await expect(page.getByText('Your library is empty')).toBeVisible()
})
