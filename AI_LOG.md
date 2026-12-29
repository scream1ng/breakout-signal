# AI log

What was tested, what was decided, and what is still open. Written for the next AI or person who wants to improve the rules.

**How to use it**
1. Read this file and the live record (`get_signal_log` over MCP, or `/api/signal-log`) before changing a rule.
2. Write down the pass mark before looking at results. Test on years that were not used to find the idea.
3. Add an entry here, newest first, also for ideas that failed. Change `VERSION` in `app/core/news.py` when a rule changes.
4. This file is changed through the repository only. The MCP connection can read it, not write to it.

**Do not conclude too early.** Under about 30 finished calls in a market the record says almost nothing. It would take years to prove a profit; the record finds broken rules and bad data sooner.

---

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

- Do Thai buys in the record beat the fund after 3 months? Look again at 30 finished buys.
- Does the Australian list beat its own index fund in the live record? If not after a year, drop the list and keep the fund's call.
