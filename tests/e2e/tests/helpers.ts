import { expect, request, type APIRequestContext, type Locator, type Page } from '@playwright/test'

/** Only for the throwaway server that these tests start themselves. */
export const PASSWORD = 'e2e test passphrase'
export const ADMIN = 'admin'

export async function adminApi(baseURL: string): Promise<APIRequestContext> {
  const api = await request.newContext({
    baseURL,
    extraHTTPHeaders: { 'X-Requested-With': 'localmind' },
  })
  const response = await api.post('/api/v1/auth/login', {
    data: { username: ADMIN, password: PASSWORD },
  })
  expect(response.ok()).toBeTruthy()
  return api
}

/** A new person, so that tests and projects do not see each other's documents. */
export async function createUser(baseURL: string, name: string): Promise<string> {
  const username = `${name}-${Math.random().toString(36).slice(2, 8)}`
  const api = await adminApi(baseURL)
  const response = await api.post('/api/v1/users', {
    data: { username, display_name: username, password: PASSWORD, role: 'member' },
  })
  expect(response.ok()).toBeTruthy()
  await api.dispose()
  return username
}

export async function signIn(page: Page, username: string) {
  await page.goto('/login')
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('textbox', { name: 'Question' })).toBeVisible()
}

/** Opens a page through the menu, which is behind a button on a phone. */
export async function go(page: Page, name: string) {
  const opener = page.getByRole('button', { name: 'Open menu' })
  if (await opener.isVisible()) await opener.click()
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name }).click()
}

export async function upload(page: Page, name: string, text: string) {
  await go(page, 'Documents')
  await page
    .getByLabel('Files to upload')
    .setInputFiles({ name, mimeType: 'text/plain', buffer: Buffer.from(text) })
  const row = page.getByRole('listitem').filter({ hasText: name.replace(/\.\w+$/, '') })
  await expect(row.getByText('Ready', { exact: true }).filter({ visible: true })).toBeVisible()
  return row
}

export async function ask(page: Page, question: string) {
  const answers = page.getByRole('article', { name: 'Answer' })
  const before = await answers.count()
  await page.getByRole('textbox', { name: 'Question' }).fill(question)
  await page.getByRole('button', { name: 'Send question' }).click()
  await expect(answers).toHaveCount(before + 1)
  const answer = answers.last()
  await expect(answer.getByRole('button', { name: 'Retrieval details' })).toBeVisible()
  return answer
}

/** The answer as it is seen. The source preview of a citation also contains the words of the document. */
export async function expectAnswer(answer: Locator, text: string) {
  await expect(answer).toContainText(text, { useInnerText: true })
}

export async function expectNoSidewaysScrolling(page: Page) {
  // The content scrolls inside <main>, so the document alone would never show an overflow.
  const overflow = await page.evaluate(() =>
    Math.max(
      ...[document.documentElement, ...document.querySelectorAll('main')].map(
        (element) => element.scrollWidth - element.clientWidth,
      ),
    ),
  )
  expect(overflow, `sideways scrolling on ${page.url()}`).toBeLessThanOrEqual(0)
}
