# AI log

What was tested, what was decided, and what is still open. Written for the next AI or person who wants to improve the rules.

**How to use it**
1. Read this file and the live record (`get_signal_log` over MCP, or `/api/signal-log`) before changing a rule.
2. Write down the pass mark before looking at results. Test on years that were not used to find the idea.
3. Add an entry here, newest first, also for ideas that failed. Change `VERSION` in `app/core/news.py` when a rule changes.
4. This file is changed through the repository only. The MCP connection can read it, not write to it.

**Do not conclude too early.** Under about 30 finished calls in a market the record says almost nothing. It would take years to prove a profit; the record finds broken rules and bad data sooner.

---

## 2026-12-29 (night) · About 150 ideas tested, no rule changed

Pass marks were written first. Thai ideas ran on 2010 to 2018 and 2019 to 2026, each on 24 copies with a random 20% of stocks left out. The closest ones also ran in 11 other countries. Lists hold only companies that still exist.

| Topic | Tested | Result |
|---|---|---|
| Gold | 11 on/off and part-size rules, 3 mixes, also on silver, copper, oil and platinum | no gold-or-cash rule beat just holding in both 2003 to 2013 and 2014 to 2026. Gold or US bonds did, slightly (14.6 and 9.0% against 12.4 and 8.8%). See the longer gold test below |
| Thailand, exits and size | 31 ideas: sell lines of 12 to 30%, lines that follow each stock's swings, average lines, profit taking, time limits, trimming, 6 to 15 places | none passed. Selling half at +100% made falls about 2 points smaller and cost about 0.8 points a year |
| Thailand, when to pause | 28 ideas for the pause and idle cash | none passed. Without any pause: 11.2% a year and −36%, against 13.9% and −20% (2019 to 2026) |
| Thailand, entry | 30 ideas: volume, tight range, not overextended, waiting a day, other highs, big volume days | none passed |
| USA, Australia | 16 rankings in 4 periods, the best also in 11 countries | none beat close ÷ 200-day average. That ranking beat random picks in 21 of 22 tests abroad |
| Bitcoin | 24 settings, 17 other coins | the 200-day rule's falls are smaller than holding at every setting tried |

- **Gold since 1972** (72 combinations, monthly average prices, bonds estimated from yields, trades a month late): the rule in use, with interest on idle cash, made 10.7% a year and −26%, against 8.5% and −62% for holding. It won in 1972 to 1980, 1981 to 2000 and 2001 to 2013, and lost in 2014 to 2026 (6.1% against 9.2%). With no interest on the idle cash it only ties holding (8.7% and −44%), so its benefit is smaller falls, not more profit. No gold-or-cash rule won in all four periods. Two of the 24 that move into US shares did, and most of that gain is the shares.
- **Which day of the month** (trading days 1 to 19, December 2016 to December 2026): USA 18.5 to 27.9% a year, Australia 9.4 to 15.5%; gold since 2002, 8.0 to 10.3%. The best days of 2010 to 2016 were not the best days later (match 0.22 USA, −0.28 Australia, where 1 is perfect), so no day was chosen. Checking weekly or daily made less than the average monthly day, except Australia weekly (12.7 against 12.6%), with more trades. Splitting the money over days 3, 8, 13 and 18 made about the average and removes the luck of one day; not built.
- **Skip the "not overextended" filter.** Refusing Thai stocks more than 15% above their 50-day average cut the yearly gain from 17.7% to 11.9%. The big winners look overextended early.
- Picking Thai stocks at random among the day's new highs did as well as the ranking in use. The new high and the 15% sell line do the work, not the ranking.
- The 15% sell line is a lucky peak in 2019 to 2026: 12, 18 and 20% made 9.5, 11.0 and 11.6% against 13.9%. Expect less than the backtest.
- Thai rule under stress, 2010 to 2026: 20.8% a year in this test, 20.3% at double cost, 13.8 to 20.4% when one to four days late, 15.4% with 40% of stocks missing.
- Thai rule in 11 other countries: ahead of the 50 most traded stocks in 10 of 11 in 2006 to 2015, but only 4 of 11 in 2016 to 2026.
- Closest misses: pause Thai buys unless over half of all stocks are above their own 200-day average (falls smaller in 16 of 22 tests abroad, gain better in 11 of 11 and then 4 of 11). Bitcoin with one third of the money on each of the 100, 200 and 300-day averages (60.2% a year against 53.8% since December 2016, same falls, better on 12 of 17 other coins).
- Bitcoin with a smaller size when prices swing a lot first looked like a win. It was a test error: the code topped up the position every day for free. Done properly: 47.3% and −52%, against 53.8% and −64%.

## 2026-12-29 · News calls for USA, Australia, gold and Bitcoin

Yearly gain and worst fall after costs, following the rule against just holding. Prices from Yahoo, calls followed at the next close.

| Market | Rule | Following | Just holding | Decision |
|---|---|---|---|---|
| Gold since 2001 | own it while above its price 12 months ago, checked monthly | 9.9%, −33% | 10.7%, −44% | used |
| Bitcoin since 2015 | buy 3% above the 200-day average, sell 3% below | 59.2%, −64% | 56.2%, −83% | used |
| Bitcoin since 2021 | same | 14.2%, −47% | 8.9%, −77% | |
| USA since 1994 | same as Bitcoin | 9.8%, −21% | 10.9%, −55% | not used: call is always Hold |
| Australia since 2009 | same as Bitcoin | 3.9%, −19% | 9.4%, −34% | not used: call is always Hold |

- Eight rules were compared on gold and Bitcoin, so the chosen ones look better than they will be. No untouched years are left for them.
- Gold with the 200-day rules made 4.6 to 8.7% a year. Bitcoin with the 12-month rule fell 81%.
- Ethereum fell over 70% with every 200-day rule. Smaller coins were left out.

## 2026-12-29 · Stock rules

- **Thailand** (orders): new 2-year high, sell 15% below the highest close, no buys while the SET50 fund is below its 200-day average. The site's own code made 11.1% a year from December 2016 to December 2026, the fund 3.3%, worst fall −24%. Without 2021: 5.5% against 2.2%. Expect nearer 7%, because failed companies are missing from the data.
- **Australia** (news): 11.3% a year against 8.8%, but 29% against 58% since October 2022, and level with random picks when only companies listed by 2012 are used. Not proven.
- **USA** (news): 22.7% a year against 14.4%, but level with random picks in 2000 to 2005 and behind the fund in 2009 to 2012. Not proven.

## Tried and rejected

- The old breakout rules (2×ATR stop, SMA50 exit): about −38% in ten years.
- RSI dip buying: lost after costs.
- Selling the moment the 15% line is touched: 9.7% a year against 12.9%.
- Sell lines of 10 and 12.5%: much worse. 15 to 25% all work.
- 15 or 20 Thai stocks in place of 10: less profit, no smaller falls.
- Limit orders 2% below the close: missed the winners.

## Data traps

- Yahoo has no failed companies, sometimes loses a day, lists some dividends twice, and shows false large dividends for Australia and the US.
- Choosing stocks by today's turnover or trend makes a losing rule look good.

## Open ideas

- Gold: keep the rule for its smaller falls, although it has trailed holding since 2014? A move into US shares instead of cash looks better but needs a daily test with fresh data.
- Do Thai buys in the record beat the fund after 3 months? Look again at 30 finished buys.
- Does the Australian list beat its own index fund in the live record? If not after a year, drop the list and keep the fund's call.
