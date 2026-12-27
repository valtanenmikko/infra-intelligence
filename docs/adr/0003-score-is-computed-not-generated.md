# The go/no-go score is computed, not generated

The model rates fit and three risk factors with reasons. Competition comes from historical bid counts, and a fixed
formula (fit 40 %, competition 30 %, risk 30 %) gives the score and the recommendation. The same ratings always give the
same score, and a bid team can see which factor drove it.

**Considered options:** asking the model for the score or recommendation directly. Rejected because it could not be
reproduced or explained.

**Consequences:** the ratings themselves still move when the prompt changes, so each is stored with its prompt version.
The computed part is refreshed on every run, so a score can change when new awards change the expected competition.
