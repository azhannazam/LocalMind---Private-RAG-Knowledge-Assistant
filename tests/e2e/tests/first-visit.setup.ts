import { expect, test } from '@playwright/test'
import { ADMIN, PASSWORD } from './helpers'

test('the first visit creates the administrator', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Create the administrator' })).toBeVisible()
  await page.getByLabel('Your name').fill('Admin')
  await page.getByLabel('Username').fill(ADMIN)
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByLabel('Repeat password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('textbox', { name: 'Question' })).toBeVisible()
})
