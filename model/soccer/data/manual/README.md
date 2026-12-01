# Hand-entered files

Nothing in here is committed except this note. `match` is written "Home v Away" with the clubs' usual names; `date` is the
kick-off date in UTC (YYYY-MM-DD). A row that does not validate is rejected and listed, never repaired.

- `bet365/*.csv` - bet365 prop prices, which no feed in use carries. Columns: `date`, `match`, `player`, `market`,
  `rung or line` (`2+`, or `o2.5` / `u2.5`), `price` (decimal, fractional or American); optional `seen_at` (UTC time the price
  was seen; the file's own time is used when blank). Read by `python3 -m soccer.run_daily sheets`, which adds the rows to
  the price log and the committed archive.

      date,match,player,market,rung or line,price
      2026-12-02,Chelsea v Crystal Palace,Cole Palmer,Shots on target,1+,1/3
      2026-12-02,Chelsea v Crystal Palace,Cole Palmer,Shots,3+,11/10
      2026-12-02,Chelsea v Crystal Palace,Cole Palmer,Anytime scorer,,6/4

- `bet365_settled/*.csv` - how bet365 settled a leg, for the feed bake-off. Columns: `date`, `match`, `player`, `market`,
  `rung or line`, `result` (`won`, `lost` or `void`). Read by `python3 -m soccer.run_daily bakeoff`. The legs that teach the
  most are the close ones: a player who finished exactly on a rung or one short of it, and any leg with a blocked shot, a
  shot against the post or a deflected goal.

      date,match,player,market,rung or line,result
      2026-11-29,Arsenal v Manchester City,Erling Haaland,Shots on target,2+,lost

A rung (`2+`) is stored as a milestone; a line (`o0.5`, `u0.5`) as an over/under. Offsides can be entered both ways.

Markets read: shots, shots on target, assists, offsides, fouls, tackles, anytime scorer, to be carded, score or assist,
corners, total cards, total goals, both teams to score, double chance, match result.
