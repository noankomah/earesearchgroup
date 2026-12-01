# Logo and homepage counter update note

The logo changes are in commit `8365970` on branch `A.KAHAR`. After merging to `main`, follow the normal deployment steps in `OVH_DEPLOY.md`. Make sure `git pull --ff-only origin main` and `collectstatic --noinput` both run, then restart the site.

The favicon files will start working after deployment. The header and footer logos are stored in the database, so they need a quick admin update on production:

1. Open `/admin/` and go to **Content blocks**.
2. Find `header-image-002` and set it to:

   `assets/images/ea-logo-round.png`

3. Find `footer-image-001` and set it to:

   `assets/images/ea-logo-round-footer.png`

4. Save both entries, then hard-refresh the site.

Do not use `ea-logo-round.png` in the footer. It has a white background/corners. The footer copy is `ea-logo-round-footer.png`, which is recoloured to match the green footer.

The local SQLite database is not included in Git, so these admin edits must be made on the production database.

## Homepage counters

The homepage counters are also stored as Content blocks. After deploying the counter changes, run `manage.py seed_site` once so the new entries are created.

Then open `/admin/website/contentblock/` and:

1. Filter **Page** to `index`.
2. Search for `counter`.
3. Open each entry and change only the **Value** field:
   - `Partners counter value` (`index-counter-partners`)
   - `Grants won counter value` (`index-counter-grants-won`)
   - `Fellows counter value` (`index-counter-fellows`)
   - `Mentorships counter value` (`index-counter-mentorships`)
   - `Trainings counter value` (`index-counter-trainings`)
4. Save each entry, then hard-refresh the homepage.

Use whole numbers only, for example `1200`. The page will show it as `1,200` and animate from `0` when the section scrolls into view.
