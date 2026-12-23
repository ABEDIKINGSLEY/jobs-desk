# Abedi Kingsley Careers: jobs desk

Collects new job vacancies across Nigeria every day, keeps a free job list website up to date, and sends you a
ready-made post on Telegram. After you tap **Post to both**, it publishes to the Abedi Kingsley Careers Facebook Page
(directly) and LinkedIn Page (through a Make.com scenario).

## What it does each day (07:30 Lagos time)
1. Reads new adverts from Nigerian job sites listed in `SOURCES` (respecting each site's robots.txt).
2. Takes the title, company, location and closing date from each advert (structured job data first, page text second).
3. Removes duplicates, closed jobs and likely scams (adverts asking for fees). Jobs with warning signs
   (personal e-mail addresses, no employer named) stay on the website with a "check carefully" label but never go
   into a post.
4. Rebuilds the website in `docs/` (GitHub Pages): every open job, searchable by state and sector.
5. E-mails every new job, grouped by sector with closing dates and links, to the `EMAIL_TO` addresses.
6. Sends you the draft post plus an image card on Telegram, with buttons to post or skip.

## Files
| File | What it is |
|---|---|
| `jobs_desk.py` | The bot. Settings are at the top. |
| `.github/workflows/jobs-desk.yml` | The schedule (GitHub Actions) |
| `requirements.txt` | One library: matplotlib, for the image card |
| `fonts/` | Fonts for the image card (Open Font Licence) |
| `docs/` | The job list website (rebuilt daily) |
| `data/` | The bot's memory: open jobs, drafts, Telegram position |

## GitHub secrets
| Name | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Token of the **Abedi Kingsley Careers Desk** bot |
| `TELEGRAM_CHAT_ID` | Your Telegram chat number (same as the other bots) |
| `CAREERS_FB_PAGE_ID` | The Abedi Kingsley Careers Facebook Page ID |
| `CAREERS_FB_PAGE_TOKEN` | Never-expiring Page token for that Page |
| `MAKE_WEBHOOK_URL` | Webhook address of the Make.com scenario |
| `EMAIL_ADDRESS` | Gmail address that sends the daily jobs e-mail |
| `EMAIL_APP_PASSWORD` | Its 16-letter Gmail app password |
| `EMAIL_TO` | Recipients, separated by commas (sent as Bcc) |

## Telegram commands
`/draft` makes a fresh post now · `/status` shows sources and job counts.

## Run by hand
Actions → Jobs desk → Run workflow → `test` (checks everything, posts nothing), `daily`, `poll`,
or `makesample` (only while Make.com is waiting for sample data).

The full step-by-step setup is in **Careers_Desk_Setup_Guide.pdf**.
