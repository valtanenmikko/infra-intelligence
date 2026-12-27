# Only names of registered companies are published

Sole traders often trade under their own name, so a public site could expose private persons even though the source is
public. A name is shown only if the PRH register knows it as a company that is not a sole trader; everyone else is
grouped as Muut toimijat, and the pipeline run fails if a withheld name gets through.

**Consequences:** some real companies missing from the register data are hidden too. Hiding a company by mistake is
accepted; exposing a person is not.
