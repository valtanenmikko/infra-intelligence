# History factors must pass a backtest, so previous winners get no bonus

Each history factor in the score is tested by predicting past awards from earlier ones only. Two intuitive ideas
failed: regional history predicted bid counts no better than the plain category average, and the previous winner won the
next comparable award less often (22 %) than a random bidder would (33 %). The score uses the buyer's average shrunk
toward the category average, and frequent winners are shown as context without affecting it.

**Consequences:** similar tenders from the same buyer get equal scores. That is intended; the site orders them by
deadline rather than inventing a difference.
