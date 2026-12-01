# Logo update note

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
