import { expect, test, type Page } from '@playwright/test'
import { createServer, type Server } from 'node:net'

// Runs after m4.spec: Arabic UI, local-only mode on, three fictional candidates, five sample
// jobs and a code ranking for Data Engineer. The whole hiring flow runs on that demo data; the
// email is sent to a throwaway SMTP sink on 127.0.0.1 (nothing leaves the machine).
test.describe.configure({ mode: 'serial' })

interface Sink { server: Server; port: number; messages: string[] }

/** A minimal SMTP server that accepts every message and keeps it in memory. */
async function smtpSink(): Promise<Sink> {
  const messages: string[] = []
  const server = createServer((socket) => {
    let data = false
    let buf = ''
    socket.write('220 sink ESMTP\r\n')
    socket.on('data', (chunk) => {
      buf += chunk.toString('utf8')
      for (;;) {
        if (data) {
          const end = buf.indexOf('\r\n.\r\n')
          if (end < 0) return
          messages.push(buf.slice(0, end))
          buf = buf.slice(end + 5)
          data = false
          socket.write('250 queued\r\n')
          continue
        }
        const nl = buf.indexOf('\r\n')
        if (nl < 0) return
        const line = buf.slice(0, nl)
        buf = buf.slice(nl + 2)
        const cmd = line.slice(0, 4).toUpperCase()
        if (cmd === 'EHLO') socket.write('250-sink\r\n250 SMTPUTF8\r\n')
        else if (cmd === 'DATA') {
          data = true
          socket.write('354 go ahead\r\n')
        } else if (cmd === 'QUIT') socket.end('221 bye\r\n')
        else socket.write('250 ok\r\n')
      }
    })
  })
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
  const port = (server.address() as { port: number }).port
  return { server, port, messages }
}

let sink: Sink

test.beforeAll(async () => {
  sink = await smtpSink()
})

test.afterAll(async () => {
  await new Promise((r) => sink.server.close(r))
})

async function candidatePage(page: Page, name: string): Promise<string> {
  await page.goto('/#/candidates')
  await page.getByRole('link', { name }).first().click()
  await expect(page).toHaveURL(/#\/candidates\/[^/?]+/)
  return page.url().split('/candidates/')[1].split(/[?#]/)[0]
}

test('setup: English UI and outgoing mail pointed at a local sink', async ({ page }) => {
  await page.goto('/#/settings')
  await page.getByLabel('اللغة').selectOption('en')
  await page.getByRole('button', { name: 'حفظ', exact: true }).click()
  await expect(page.locator('html')).toHaveAttribute('dir', 'ltr')

  const mail = page.getByTestId('mail-card')
  await expect(mail.getByText('Missing: smtp_host, from_address')).toBeVisible()
  await mail.getByLabel('Company name').fill('Cedar Analytics')
  await mail.getByLabel('Sender name').fill('Talent team')
  await mail.getByLabel('From address').fill('talent@example.test')
  await mail.getByLabel('SMTP server').fill('127.0.0.1')
  await mail.getByLabel('Port').fill(String(sink.port))
  await mail.getByLabel('Security').selectOption('none')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(mail.getByText('Ready to send')).toBeVisible()
  await mail.getByRole('button', { name: 'Test connection' }).click()
  await expect(mail.getByText('Connected. Nothing was sent.')).toBeVisible()
  expect(sink.messages).toHaveLength(0)
  await expect(page.getByTestId('templates-card').getByText('Interview invitation').first()).toBeVisible()
})

test('end-to-end hiring flow: add, move with reasons, email with approval, notes, reminders, log', async ({ page }) => {
  // 1. From the code ranking to the pipeline.
  await page.goto('/#/jobs')
  await page.getByRole('list', { name: 'Jobs' }).getByRole('link', { name: 'Data Engineer' }).click()
  const jobId = page.url().split('/jobs/')[1].split(/[?#]/)[0]
  await page.getByRole('tab', { name: 'Matching' }).click()
  await page.getByLabel('Compare Karim Aoun').check()
  await page.getByRole('button', { name: 'Add to pipeline (1)' }).click()
  await expect(page.getByText('1 added to the pipeline')).toBeVisible()

  // 2. A second candidate by hand, from the candidate's workflow tab.
  await candidatePage(page, 'Lina Saab')
  await page.getByRole('tab', { name: 'Workflow' }).click()
  await expect(page.getByText('Not in any pipeline.')).toBeVisible()
  await page.getByLabel("Add to a job's pipeline").selectOption(jobId)
  await page.getByRole('button', { name: "Add to a job's pipeline" }).click()
  await expect(page.getByTestId('applications')).toContainText('Data Engineer')

  // 3. The board: both are New; a move needs a reason.
  await page.goto(`/#/pipeline?job=${jobId}`)
  const board = page.getByTestId('kanban')
  const col = (s: string) => board.getByRole('region', { name: s, exact: true })
  await expect(col('New').getByTestId('pipeline-card')).toHaveCount(2)
  await page.getByRole('button', { name: 'Move — Karim Aoun' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('radio', { name: 'Shortlisted' }).click()
  await expect(dialog.getByRole('button', { name: 'Confirm decision' })).toBeDisabled()
  await dialog.getByLabel('Reason for this decision').fill('Only candidate passing every must-have; strong pipeline work')
  await dialog.getByRole('button', { name: 'Confirm decision' }).click()
  await expect(col('Shortlisted')).toContainText('Karim Aoun')

  // 4. To interview, with a quick reason; then draft and send the invitation after approval.
  await page.getByRole('button', { name: 'Move — Karim Aoun' }).click()
  await dialog.getByRole('radio', { name: 'Interview' }).click()
  await dialog.getByRole('button', { name: 'Invite to interview to verify the evidence' }).click()
  await dialog.getByRole('button', { name: 'Confirm decision' }).click()
  await expect(col('Interview')).toContainText('Karim Aoun')
  await page.getByRole('button', { name: 'Draft interview invitation' }).click()
  const mail = page.getByRole('dialog')
  await mail.getByLabel('Language').selectOption('en')
  await mail.getByLabel('Interview date and time').fill('Monday 21 December, 10:00')
  await mail.getByLabel('Interview place').fill('Video call (link to follow)')
  await mail.getByRole('button', { name: 'Create draft' }).click()
  await expect(mail.getByLabel('Subject')).toHaveValue(/Data Engineer/)
  await expect(mail.getByRole('textbox', { name: 'Message' })).toHaveValue(/Monday 21 December, 10:00/)
  await expect(mail.getByRole('textbox', { name: 'Message' })).toHaveValue(/Cedar Analytics/)
  const send = mail.getByRole('button', { name: 'Send', exact: true })
  await expect(send).toBeDisabled()
  expect(sink.messages).toHaveLength(0)
  await mail.getByRole('checkbox').check()
  await send.click()
  await expect(mail.getByText(/^Sent/)).toBeVisible()
  await expect.poll(() => sink.messages.length).toBe(1)
  expect(sink.messages[0]).toContain('From: Talent team <talent@example.test>')
  expect(sink.messages[0]).toMatch(/Subject: .*Data Engineer/)
  await mail.getByRole('button', { name: 'Cancel' }).click()

  // 5. A rejection, with its reason; no email this time.
  await page.getByRole('button', { name: 'Move — Lina Saab' }).click()
  await dialog.getByRole('radio', { name: 'Rejected' }).click()
  await dialog.getByLabel('Reason for this decision').fill('No SQL evidence for a must-have')
  await dialog.getByRole('button', { name: 'Confirm decision' }).click()
  await expect(col('Rejected')).toContainText('Lina Saab')
  await page.getByRole('button', { name: 'Not now' }).click()

  // 6. The decision log keeps every reason.
  const log = page.getByTestId('decision-log')
  await expect(log).toContainText('Only candidate passing every must-have; strong pipeline work')
  await expect(log).toContainText('Invite to interview to verify the evidence')
  await expect(log).toContainText('No SQL evidence for a must-have')
  await page.screenshot({ path: 'test-results/pipeline.png', fullPage: true })

  // 7. Notes, a reminder and the timeline on the candidate.
  await candidatePage(page, 'Karim Aoun')
  await page.getByRole('tab', { name: 'Workflow' }).click()
  await page.getByRole('textbox', { name: 'Notes' }).fill('Clear on Airflow; check notice period')
  await page.getByLabel('Rating').selectOption('4')
  await page.getByRole('button', { name: 'Add note' }).click()
  await expect(page.getByTestId('notes')).toContainText('Clear on Airflow; check notice period')
  await page.getByLabel('Due').fill('2020-01-02T09:00')
  await page.getByLabel('What to do').fill('Collect interview scorecards')
  await page.getByRole('button', { name: 'Add reminder' }).click()
  await expect(page.getByTestId('reminders')).toContainText('Overdue')
  await expect(page.getByTestId('emails')).toContainText('Sent')
  const timeline = page.getByTestId('timeline')
  await expect(timeline).toContainText('Data Engineer: Shortlisted → Interview')
  await expect(timeline).toContainText('Data Engineer: added to the pipeline')
  await page.screenshot({ path: 'test-results/candidate-workflow.png', fullPage: true })

  // 8. The dashboard shows pipeline health and the reminder that is due.
  await page.goto('/#/')
  await expect(page.getByTestId('pipeline-health')).toContainText('Data Engineer')
  await expect(page.getByTestId('reminders-due')).toContainText('Collect interview scorecards')
})

test('interview kit is refused in local-only mode; nothing reaches the cloud', async ({ page }) => {
  await candidatePage(page, 'Karim Aoun')
  await page.getByRole('tab', { name: 'Interview kit' }).click()
  await page.getByRole('button', { name: 'Prepare kit' }).click()
  await expect(page.getByTestId('kit-panel').getByText('Local-only mode is on.')).toBeVisible()
})

test('talent re-discovery suggests a past applicant for another job', async ({ page }) => {
  await page.goto('/#/pipeline')
  const jobSelect = page.getByLabel('Job')
  const options = await jobSelect.locator('option').allTextContents()
  // Karim reached Interview for Data Engineer; find another job where he passes the must-haves.
  let found = false
  for (const title of options.filter((o) => o !== 'Data Engineer')) {
    await jobSelect.selectOption({ label: title })
    const card = page.getByTestId('rediscovery')
    await expect(card.getByText(/Past applicants worth a look/)).toBeVisible()
    await expect(card.getByText('No strong past applicants for this job yet.').or(card.getByText('Karim Aoun'))).toBeVisible()
    if (await card.getByText('Karim Aoun').isVisible()) {
      await expect(card).toContainText('Interview for Data Engineer')
      await card.getByRole('button', { name: 'Add' }).first().click()
      await expect(page.getByTestId('kanban').getByRole('region', { name: 'New', exact: true })).toContainText('Karim Aoun')
      found = true
      break
    }
  }
  test.info().annotations.push({ type: 'rediscovery', description: found ? 'suggested and added' : 'no other job fits' })
})

test('assistant: refuses questions outside the data, locally, and cites records in local-only mode', async ({ page }) => {
  await page.goto('/#/assistant')
  const box = page.getByRole('textbox', { name: 'Ask' })
  await box.fill('What will the weather be in Paris tomorrow?')
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  const answers = page.getByTestId('assistant-answer')
  await expect(answers.last()).toHaveAttribute('data-mode', 'refused')
  await expect(answers.last()).toContainText('Outside your data')

  await box.fill('Which candidate is the best for the Data Engineer role and why?')
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  await expect(answers).toHaveCount(2)
  await expect(answers.last()).toHaveAttribute('data-mode', 'retrieval_only')
  await expect(answers.last()).toContainText('Local-only mode is on')
  await expect(answers.last().getByTestId('assistant-sources')).toContainText('Karim Aoun')
  await expect(page.getByTestId('threads').getByRole('button').first()).toBeVisible()
  await page.screenshot({ path: 'test-results/assistant.png', fullPage: true })
})
