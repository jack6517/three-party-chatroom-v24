# V2.4.1 maintenance release (source)

Fix for a reported failure: V2.4 sent an instruction that required direct model-side GitHub mailbox tools, which ordinary GPT sessions may not possess. V2.4.1 defaults to local mailbox read/write and mailbox-independent response packets. Manual copy/paste works for either AI; optional Edge auto-return is capability-sensitive and fails closed to the manual path. Existing direct-mailbox mode and wire version 3 remain compatible. See README.md and REPRODUCE.md.

The baseline is the exact public V2.4 main commit 4808eb00328a147c943bb1f0ca238177e81de341. No V2.5 components or private account/session data were copied. The Windows build is from source; independent real Windows/Edge/GitHub/AI acceptance has not been performed in the maintenance environment. Offline verification details are recorded in TEST_RESULTS.md.
