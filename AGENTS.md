# Repository Agent Instructions

## Upstream vs. Our Code

Commit `394a9d27` (tagged `upstream-base`) is the unmodified upstream MTBench baseline. Everything after it — plus any uncommitted or untracked files — is our work.

Before attributing code to upstream vs. our additions, run:

```bash
git diff --name-status 394a9d27..HEAD
git status --short
```

Classify files from the output:
- **Not listed** — original upstream MTBench code.
- **`A` or `??`** — added by us.
- **`M`** — upstream file we edited. Run `git diff 394a9d27 -- <path>` to separate our hunks from original code, or `git show 394a9d27:<path>` to inspect the original upstream version.
