# Source registry: distribution preflight

**Status: review only.** Candidate: `data/sourcing-sources.json`, an index of sources for researching regional crafts and sourcing questions. Its source records link out and document what each citation supports and does not support. It is not a supplier directory, live market feed, or product certification. The other seven manifest entries are not in this candidate; in particular, an empty Pink Sheet snapshot is not commodity data.

From a checkout, run `python scripts/distribution_packet.py`. The command reads the committed bytes (not unstaged edits), prints the exact commit, byte count, SHA-256 digest and counts by source type. It does not fetch publisher pages, package source files, certify rights or make network requests. To reproduce an earlier packet, run the script on a checkout of its commit. The output is an inspection aid, not a publisher submission or a license.

At commit `538acfe5056a22f6b9bd8725991891d25b248cad`, the [source file](https://github.com/smresponsibilities/peetal-data/blob/538acfe5056a22f6b9bd8725991891d25b248cad/data/sourcing-sources.json) contains 93 source records, 73,550 bytes, SHA-256 `67fe5e59cd8fa44ded3f255af2483e6a7149acf7fc9ea84a3ecebc313dafb9bf`. Its registry-level review date is not a claim that every linked page was rechecked that day.

## Decision before a deposit

A future research or educational deposit could be considered on Zenodo, not as a commercial directory listing. Its [terms](https://about.zenodo.org/terms/) require the depositor to ensure suitability and rights; record metadata normally permits CC0 reuse. Its [file requirement](https://support.zenodo.org/help/en-gb/1-upload-deposit/36-do-you-support-metadata-only-records) rules out treating a metadata-only draft as a finished deposit.

Before anyone submits, identify the authorized creator and deposited version, verify which compilation and prose can be redistributed, define any required per-source attributions or exclusions, and approve the exact file, terms, access conditions and metadata. If a narrower rights-cleared subset is chosen, checksum and review that subset instead. Public GitHub access, this preflight, or a source citation does not grant redistribution rights. No license, DOI, prior reservation, or acceptance is asserted here.
