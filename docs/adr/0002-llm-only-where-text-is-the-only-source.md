# The language model is used only where text is the only source

Most tender facts exist as structured fields, and companies are identified by business ID through the PRH register.
The model only reads what is found nowhere else, such as the location, requirements and risks in a description. Fields
that TED does provide, region and value, are withheld from the prompt and used as ground truth, so accuracy is measured
without manual labelling.

**Considered options:** letting the model resolve company names or fill in every field. Rejected because a register
lookup is exact and free, and a model that sees the answers cannot be evaluated against them.
