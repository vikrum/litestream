
Your workflow from here:

cd ~/src/litestream
git switch main
# edit code + bump .VERSION
git commit -am "..."
git push fork main
# then: Update Code on the Micro over normal wifi

A couple of notes for later:
- Work on main, which should track fork/main (one-time setup: git switch main && git merge --ff-only fork/main && git branch -u fork/main). Remotes: fork → your repo, upstream → eichblatt. To pull in the author's future changes: git fetch upstream && git merge upstream/main.
- Leave Update Firmware pointed at the fork but don't run it unless you deliberately build and push firmware images — a bad firmware write is the one thing that's hard to recover without a USB data path.

Nice work getting it flashed — that was a genuinely tricky bootstrap given the dead USB port. Want me to jot any of this into a memory note for next time, or anything else?

