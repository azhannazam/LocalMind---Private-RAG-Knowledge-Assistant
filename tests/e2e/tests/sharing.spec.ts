import { expect, test } from '@playwright/test'
import { ask, createUser, expectAnswer, go, signIn, upload } from './helpers'

const SECRET = 'The meeting room in Larkspur is booked through the facilities desk every Monday.'
const QUESTION = 'Who books the meeting room in Larkspur?'

test('a document is shared with one person and taken back', async ({ browser, baseURL }, info) => {
  const { viewport, isMobile, hasTouch, userAgent } = info.project.use
  const open = async (username: string) => {
    const context = await browser.newContext({ baseURL, viewport, isMobile, hasTouch, userAgent })
    const page = await context.newPage()
    await signIn(page, username)
    return page
  }
  const [alice, bob] = [await createUser(baseURL!, 'alice'), await createUser(baseURL!, 'bob')]
  const owner = await open(alice)
  const reader = await open(bob)

  const row = await upload(owner, 'Larkspur notes.txt', SECRET)
  await go(reader, 'Documents')
  await expect(reader.getByText('Larkspur notes')).toHaveCount(0)

  await row.getByRole('link').first().click()
  const address = new URL(owner.url()).pathname
  await reader.goto(address)
  await expect(reader.getByText('Document not available')).toBeVisible()

  const share = async (option: RegExp, person?: string) => {
    await owner.getByRole('button', { name: 'Change sharing' }).click()
    const dialog = owner.getByRole('dialog')
    await dialog.getByRole('radio', { name: option }).check()
    if (person) {
      const search = dialog.getByLabel('Find a person')
      if (await search.isVisible()) await search.fill(person)
      await dialog.getByRole('checkbox', { name: person }).check()
    }
    await dialog.getByRole('button', { name: 'Save' }).click()
    await expect(dialog).toHaveCount(0)
  }

  await share(/Selected people/, bob)
  await reader.goto('/chat')
  const answer = await ask(reader, QUESTION)
  await expectAnswer(answer, 'booked through the facilities desk')
  const conversation = reader.url()

  await share(/Only me/)
  await reader.goto(conversation)
  const earlier = reader.getByRole('article', { name: 'Answer' }).first()
  await expect(earlier.getByText('Source no longer available to you').last()).toBeVisible()
  const again = await ask(reader, QUESTION)
  await expect(again).not.toContainText('facilities desk')
})
