# The Demand Finder (TDF)

Finds topics people are actively searching for, where a paid PDF guide could be the answer. It runs every morning on GitHub Actions and commits a ranked report to [`reports/`](reports/), with the newest always at [`reports/LATEST.md`](reports/LATEST.md).

Markets: **US and UK** are on. Ireland, Germany, Austria, France, Spain, Italy, the Netherlands, Sweden and Poland are set up and switched off.
Health and money topics are filtered out on purpose.

## How it works

1. **Collect** real search demand, per country:
   - **Google search suggestions**: what people type most, ranked by popularity. Seeded with problem and intent openers ("how to get rid of", "how to fix", "checklist for", "why does my"...) expanded a to z, plus about 50 niches (gardening, sourdough, puppy training, crochet, wedding planning, Excel, Canva...).
   - **YouTube search suggestions**: same idea, showing what people want to be *shown*.
   - **Google Trends daily feed**: today's spikes, kept as a watch list.
   - **Reddit**: popular question posts from home, hobby, pet, parenting and craft subreddits. These are matched to topics and the rest are listed as raw questions.
2. **Filter** out health, money, news, sport, celebrity and navigational searches (word lists in `config/settings.yaml`).
3. **Group** queries into topics ("how to get rid of fruit flies", "fruit fly trap diy" → *fruit flies*).
4. **Probe product fit.** For the leading topics it checks whether Google completes `<topic> pdf / guide / checklist / template / printable / workbook / planner / book`. If people already search for a downloadable version, that is a strong sign they will pay for one. Searches that ask for something *free* lower the score.
5. **Score** each topic from 0 to 100:

| Part | Weight | Meaning |
|---|---|---|
| Demand | 30% | How many distinct searches, and how high they rank in suggestions |
| Intent | 20% | Share of searches with problem or buying intent (fix, learn, choose, plan, ideas) |
| Product fit | 25% | Downloadable-answer searches exist (see step 4) |
| Evergreen | 15% | Steady search demand, rising each day the topic shows up again (`data/history.csv`) |
| Breadth | 10% | Seen across several sources and countries |

6. **Report**: top 30 overall, top 10 per country, what people want to download, Trends spikes, Reddit questions, and a suggested PDF angle for each topic (troubleshooting guide, beginner plan, buyer's guide, planner pack or idea book).

The longer it runs, the better the evergreen signal gets, because `data/history.csv` keeps every day's results in git.

## Run it

GitHub: **Actions → Daily demand report → Run workflow**. You can enter markets (e.g. `US,UK,DE`) and tick *quick* for a short test run.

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

## Optional: reliable Reddit access

Reddit often blocks anonymous requests from cloud servers. To fix it, create a free "script" app at <https://www.reddit.com/prefs/apps> and add `REDDIT_CLIENT_ID` and `REDDIT_CLIENT_SECRET` as repository secrets (Settings → Secrets and variables → Actions). Without them, the run skips Reddit and carries on.

## Limits

- Google suggestions show *what* people search and rank it, not exact monthly volumes. For exact numbers, add a keyword tool API later (e.g. Google Ads Keyword Planner or DataForSEO).
- Competition on Etsy, Gumroad and Amazon is checked in the next step (validate), not here.
- TikTok and Quora have no free public data feed, so they are not included.
