# Forecasts are locked at the deadline and followed in public

The site shows how many bids each open tender is expected to draw. The last forecast before the deadline is locked and
later compared with the published result, and misses stay visible. A deadline moved in time
keeps the forecast open until the new one; a notice published after the deadline does not reopen it. A change of method applies to new forecasts only;
earlier ones keep the method they were made with.

**Considered options:** relying on the backtest alone, which is easier but can be tuned until it looks good, or
following the go/no-go score, which has no outcome to compare with because nobody bids on its advice.

**Consequences:** the record of forecasts is the one table that cannot be rebuilt from raw data. Results arrive about
three months after a deadline, so the record fills slowly.
