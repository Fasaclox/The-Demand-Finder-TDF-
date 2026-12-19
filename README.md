# The Demand Finder (TDF)

Finds topics people are actively searching for, where a paid PDF guide could be the answer. It runs twice a week (Monday and Thursday, 06:00 UTC) on GitHub Actions, emails you a PDF summary, and commits a ranked report to [`reports/`](reports/), with the newest always at [`reports/LATEST.md`](reports/LATEST.md).

Markets: **US and UK** are on. Ireland, Germany, Austria, France, Spain, Italy, the Netherlands, Sweden and Poland are set up and switched off.
Health and money topics are filtered out on purpose.

## How it works

1. **Collect** real search demand, per country:
   - **Google search suggestions**: what people type most, ranked by popularity. Seeded with problem and intent openers ("how to get rid of", "how to fix", "checklist for", "why does my"...) expanded a to z, plus about 50 niches (gardening, sourdough, puppy training, crochet, wedding planning, Excel, Canva...).
   - **YouTube search suggestions**: same idea, showing what people want to be *shown*.
   - **Google Trends daily feed**: today's spikes, kept as a watch list.
   - **Stack Exchange**: the week's most-voted questions on DIY, gardening, cooking, pets, crafts, woodworking, travel, bikes, cars and more. They are matched to topics and the rest are listed as raw questions. (Reddit too, if you have an approved API app.)
   - **Google Ads search volumes** (optional, DataForSEO): real monthly searches per country, advertiser competition and the 12-month curve.
2. **Filter** out health, money, news, sport, celebrity and navigational searches (word lists in `config/settings.yaml`).
3. **Group** queries into topics ("how to get rid of fruit flies", "fruit fly trap diy" → *fruit flies*).
4. **Probe product fit.** For the leading topics it checks whether Google completes `<topic> pdf / guide / checklist / template / printable / workbook / planner / book`. If people already search for a downloadable version, that is a strong sign they will pay for one. Searches that ask for something *free* lower the score.
5. **Score** each topic from 0 to 100:

| Part | Weight | Meaning |
|---|---|---|
| Demand | 30% | Real monthly searches when available (60%), plus how many searches and how high they rank in suggestions |
| Intent | 20% | Share of searches with problem or buying intent (fix, learn, choose, plan, ideas) |
| Product fit | 25% | Downloadable-answer searches exist (see step 4) |
| Evergreen | 15% | Steady demand: rises each day the topic shows up again (`data/history.csv`) and when the 12-month curve is flat |
| Breadth | 10% | Seen across several sources and countries |

6. **Report**: top 30 overall, top 10 per country, what people want to download, Trends spikes, Reddit questions, and a suggested PDF angle for each topic (troubleshooting guide, beginner plan, buyer's guide, planner pack or idea book).

The longer it runs, the better the evergreen signal gets, because `data/history.csv` keeps every run's results in git.

## Run it

GitHub: **Actions → Demand report → Run workflow**.

**Change how often it runs:** edit the `cron` line in `.github/workflows/daily.yml`. `"0 6 * * 1,4"` = Monday and Thursday (current), `"0 6 * * 1"` = Mondays only, `"0 6 * * *"` = every day.

When running by hand you can enter markets (e.g. `US,UK,DE`) and tick *quick* for a short test run.

Locally:

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q                       # tests
python -m demand_finder                   # all enabled markets
python -m demand_finder --markets US,UK,DE
python -m demand_finder --quick --no-reddit
```

## Change what it looks for

- **Add a country**: set `enabled: true` in `config/markets.yaml`. German, French, Spanish, Italian and Dutch seed phrases are ready in `config/seeds.yaml`.
- **Add or remove niches**: `niches` in `config/settings.yaml`.
- **Block more topics**: `exclude` in `config/settings.yaml`.
- **Change the score mix**: `weights` in `config/settings.yaml`.

## Setup: keys and email (GitHub secrets)

All keys go in **Settings → Secrets and variables → Actions → New repository secret**. Everything is optional: whatever is missing is skipped and the report says so.

| Secret | What it turns on | Where to get it | Cost |
|---|---|---|---|
| `SMTP_USER` | PDF summary by email (sender) | Your Gmail address | Free |
| `SMTP_PASSWORD` | PDF summary by email | Gmail **app password**: turn on 2-Step Verification, then <https://myaccount.google.com/apppasswords>, create one called "Demand Finder", copy the 16 letters | Free |
| `REPORT_EMAIL_TO` | Who receives the PDF | Any address(es), comma-separated | Free |
| `DATAFORSEO_LOGIN` / `DATAFORSEO_PASSWORD` | Real monthly Google search volumes, Google Ads competition, 12-month trend | Sign up at <https://app.dataforseo.com/register>, then **API Access** in the dashboard shows the API login and password (not your website password) | $1 free credit to test, then a $50 minimum top-up that does not expire. About $0.09 per country per day, so roughly $5-6 a month for US + UK |
| `STACKEXCHANGE_KEY` | Raises the Stack Exchange limit from 300 to 10,000 requests a day | Register an app at <https://stackapps.com/apps/oauth/register> (any name, OAuth domain `localhost`), copy the **Key** | Free |
| `REDDIT_CLIENT_ID` / `REDDIT_CLIENT_SECRET` | Reddit questions | Since November 2025 Reddit approves new API apps by hand and rarely for personal scripts. Only add these if you already have an approved app. | Free |

## PDF summary

Each run builds `reports/YYYY-MM-DD.pdf` (newest also at `reports/LATEST.pdf`): top 20 topics with a *Pick* column, new problems found, top 10 per country, what people want to download, popular questions and the Trends watch list. With the email secrets set, it is emailed to you after each run.

## Limits

- Without DataForSEO keys, demand is ranked from Google's suggestion order, not exact monthly volumes.
- Competition on Etsy, Gumroad and Amazon is checked in the next step (validate). The Google Ads competition figure is a first hint.
- TikTok and Quora have no free public data feed, so they are not included. Stack Exchange replaces Reddit for real questions.
