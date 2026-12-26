# Contributing

1. Read [POSITIONING.md](POSITIONING.md) first. The core promises are: one submit per call,
   verified deliverables, JSON on every failure, least privilege.
2. Do not add automatic retries for the paid POST; recovery goes through `task_id` + `wait`.
3. Any downloaded bytes must pass `save_image()` validation before landing on disk.
4. Run the offline suite before opening a PR:

   ```bash
   python3 -m unittest discover -s tests -v
   ```

   Never use a real paid ModelScope call as a test.
5. Record user-visible changes in CHANGELOG.md and update SKILL.md when Agent behavior changes.
