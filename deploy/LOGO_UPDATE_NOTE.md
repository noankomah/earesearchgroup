# Branding and homepage counter update note

After merging the reviewed update to `main`, follow the later-updates steps in [OVH_DEPLOY.md](OVH_DEPLOY.md). Run `git pull --ff-only origin main`, `migrate`, `seed_site` and `collectstatic --noinput` with the existing production environment, then restart the site.

## Existing branding

The approved defaults remain the round header logo (`assets/images/ea-logo-round.png`), the original black-and-white footer logo (`assets/images/earg-logo.png`) and the existing white-on-green favicon. The footer retains the registered organisation name and registration number. Seeding adds missing blocks without overwriting saved production branding.

The collaborator's alternate transparent assets are included for optional review:

- `assets/images/earg-logo-transparent-enhanced.png`
- `assets/images/earg-logo-transparent-footer.png`

No production admin edit is required for this update. If an administrator later chooses an alternate logo, change only the appropriate Content block: `header-image-002` or `footer-image-001`. Preserve the current dimensions and registration details. The local SQLite database is not included in Git, so a local admin change does not change production.

## Homepage counters

The homepage counters are stored as Content blocks. Run `manage.py seed_site` as part of the normal update so any missing entries are created.

In `/admin/website/contentblock/`, filter **Page** to `index`, search for `counter`, and edit the **Value**:

- `Partners counter value` (`index-counter-partners`)
- `Grants won counter value` (`index-counter-grants-won`)
- `Fellows counter value` (`index-counter-fellows`)
- `Mentorships counter value` (`index-counter-mentorships`)
- `Trainings counter value` (`index-counter-trainings`)

Use a positive whole number, for example `1200`, optionally with commas or a trailing `+`. The counter animates when it scrolls into view. Zero, blank and invalid values are omitted; when all counters are empty or zero, the entire impact section is hidden.
