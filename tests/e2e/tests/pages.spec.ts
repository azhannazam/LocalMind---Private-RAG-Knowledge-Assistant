import { expect, test } from '@playwright/test'
import { ADMIN, expectNoSidewaysScrolling, signIn, upload } from './helpers'

const PAGES = [
  ['/chat', 'textbox', 'Question'],
  ['/documents', 'heading', 'Documents'],
  ['/evaluation', 'heading', 'Evaluation'],
  ['/admin/users', 'heading', 'Admin'],
  ['/admin/settings', 'heading', 'Admin'],
  ['/admin/index', 'heading', 'Admin'],
  ['/admin/audit', 'heading', 'Admin'],
] as const

test('every page opens without errors and fits the screen', async ({ page }, info) => {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await signIn(page, ADMIN)
  await upload(page, `A rather long title ${info.project.name} about purchasing.txt`, `Orders for ${info.project.name} are placed by the purchasing desk only, never by a team itself.`)

  for (const width of info.project.name === 'phone' ? [390, 360] : [1280]) {
    await page.setViewportSize({ width, height: 800 })
    for (const [path, role, name] of PAGES) {
      await page.goto(path)
      await expect(page.getByRole(role, { name }).first()).toBeVisible()
      await page.waitForLoadState('networkidle').catch(() => undefined)
      await expectNoSidewaysScrolling(page)
    }
  }
  expect(errors).toEqual([])
})
